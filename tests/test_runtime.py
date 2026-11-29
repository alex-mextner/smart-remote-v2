"""Gateway regressions against real Home Assistant and Zigpy, without owner devices.

Run with Python 3.14 and the exact framework pins in the selected test requirements file:
    python -m unittest discover -s tests -p test_runtime.py -v

The HA event bus, states, service registry, ZCL schemas and durable files are real.
Only physical radio/device I/O and deliberate file-write failures are substituted.
These tests do not establish on-device pairing, radio latency or LVGL appearance.
"""

import asyncio
import copy
import importlib.util
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "integration"))

from homeassistant.core import HomeAssistant
from custom_components.smart_remote_v2 import async_setup
from custom_components.smart_remote_v2.core import scene, wire
from custom_components.smart_remote_v2.core.queue import IntentQueue
from custom_components.smart_remote_v2.durable import DurableState
from custom_components.smart_remote_v2.runtime import Runtime

IEEE = "00:11:22:33:44:55:66:77"
SESSION = 0x11223344
FRAMEWORK_PROFILES = {
    "current": "requirements-test.txt",
    "ha-2026.9.3": "requirements-test-ha-2026.9.3.txt",
}
GOLDEN = bytes.fromhex("010144332211010000000700000002000b00feff0000f401d2040000")


class FrameworkContract(unittest.TestCase):
    def test_test_environment_uses_exact_framework_pins(self):
        self.assertEqual(sys.version_info[:2], (3, 14))
        profile = os.environ.get("SMART_REMOTE_HA_TEST_PROFILE", "current")
        if profile == "ha-2026.9.3":
            self.assertEqual(sys.version_info[:3], (3, 14, 6))
        requirements = ROOT / FRAMEWORK_PROFILES[profile]
        for line in requirements.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            package, expected = line.split("==", 1)
            with self.subTest(profile=profile, package=package):
                self.assertEqual(importlib.metadata.version(package), expected)
        self.assertTrue(callable(async_setup))


class RuntimeRegressions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="remote-ha-test-")
        self.hass = HomeAssistant(self.temp.name)
        self.config = json.loads(
            (ROOT / "examples/private-bindings.example.json").read_text()
        )
        self.seed = json.loads((ROOT / "examples/scene.json").read_text())
        # Automatic-pointing fixtures use a surveyed common root frame. The
        # example room frame is an exact identity, so this explicit conversion
        # changes no geometry or uncertainty; general scene API tests keep the
        # original multi-frame example and exercise transforms separately.
        fixture_scene = scene.SceneStore(self.seed)
        for obj in self.seed["objects"]:
            metric = obj.get("metric")
            if metric and metric["frame_id"] == "room:demo":
                metric["position_m"] = list(fixture_scene.transform(
                    metric["position_m"], "room:demo", "world"))
                for aim in metric.get("aim_points", []):
                    aim["position_m"] = list(fixture_scene.transform(
                        aim["position_m"], "room:demo", "world"))
                metric["frame_id"] = "world"
        self.storage = DurableState(self.hass, Path(self.temp.name) / "state.json")
        self.runtimes = []
        self.radio = []
        self.calls = []
        self.diagnostics = []
        self.plant_events = []
        self.next_seq = 1
        self.hass.bus.async_listen(
            "smart_remote_v2_diagnostic", lambda e: self.diagnostics.append(e.data)
        )
        self.hass.bus.async_listen(
            "smart_remote_v2_plant_info", lambda e: self.plant_events.append(e.data)
        )

        async def device_service(call):
            # A real HA service handler representing the device I/O boundary.
            # Intentionally leave HA state unchanged, as with delayed device feedback.
            self.calls.append((call.domain, call.service, dict(call.data)))

        for domain, services in {
            "media_player": (
                "volume_set",
                "volume_mute",
                "turn_on",
                "turn_off",
                "media_play_pause",
            ),
            "light": ("turn_on", "turn_off"),
            "climate": ("set_temperature", "turn_on", "turn_off"),
            "remote": ("send_command",),
            "switch": ("turn_on",),
        }.items():
            for service in services:
                self.hass.services.async_register(domain, service, device_service)
        self.hass.states.async_set(
            "media_player.demo_tv", "playing", {"volume_level": 0.5}
        )
        self.hass.states.async_set(
            "media_player.demo_projector", "playing", {"volume_level": 0.3}
        )
        self.hass.states.async_set(
            "light.demo_sofa",
            "on",
            {
                "brightness": 128,
                "color_temp_kelvin": 3000,
                "min_color_temp_kelvin": 2000,
                "max_color_temp_kelvin": 6500,
            },
        )
        self.hass.states.async_set(
            "climate.demo_ac",
            "cool",
            {
                "temperature": 24.0,
                "target_temp_step": 0.5,
                "min_temp": 16,
                "max_temp": 30,
            },
        )
        self.hass.states.async_set(
            "sensor.demo_fern_moisture", "40", {"unit_of_measurement": "%"}
        )
        self.hass.states.async_set(
            "sensor.demo_palm_moisture", "61", {"unit_of_measurement": "%"}
        )

    async def asyncTearDown(self):
        for rt in reversed(self.runtimes):
            if not rt.closed:
                try:
                    await rt.close()
                except OSError:
                    # Failure-injection cases intentionally poison persistence.
                    if not rt.storage.faulted:
                        raise
        await self.hass.async_stop(force=True)
        self.temp.cleanup()

    async def until(self, predicate, timeout=3):
        async with asyncio.timeout(timeout):
            while not predicate():
                await asyncio.sleep(0.001)

    def frames(self, kind=None):
        rows = [
            wire.decode(raw, "downlink")
            for _, command, raw in self.radio
            if command == 1
        ]
        return rows if kind is None else [p for p in rows if p.kind == kind]

    async def capture(self, ieee, command, payload):
        self.radio.append((ieee, command, bytes(payload)))

    def emit(self, packet):
        self.hass.bus.async_fire(
            "zha_event",
            {
                "device_ieee": IEEE,
                "endpoint_id": 1,
                "cluster_id": 0xFC31,
                "command": "smart_remote_intent",
                "params": {},
                "args": {"payload": wire.encode(packet).hex()},
            },
        )

    async def boot(self, config=None, saved=None, hello=True):
        rt = Runtime(
            self.hass,
            copy.deepcopy(config or self.config),
            copy.deepcopy((saved or {}).get("scene", self.seed)),
            self.storage,
            saved,
        )
        rt.send = self.capture
        self.runtimes.append(rt)
        await rt.start()
        if hello:
            self.emit(wire.Packet(1, 4, SESSION, 0, 0, 0, 24, 0, 1, 0, 5000, 0))
            await self.until(
                lambda: any(p.kind == 3 and p.session == SESSION for p in self.frames())
            )
        return rt

    async def intent(
        self,
        rt,
        action,
        x=0,
        y=0,
        slot=1,
        revision=None,
        sequence=None,
        session=SESSION,
    ):
        seq = self.next_seq if sequence is None else sequence
        self.next_seq = max(self.next_seq, seq + 1)
        packet = wire.Packet(
            1,
            1,
            session,
            seq,
            rt.scene.revision if revision is None else revision,
            slot,
            action,
            0,
            x,
            y,
            1000,
            seq * 10,
        )
        before = len(self.radio)
        self.emit(packet)
        if action not in (17, 20):
            await self.until(
                lambda: any(
                    command == 1
                    and wire.decode(raw).kind == 2
                    and wire.decode(raw).sequence == seq
                    for _, command, raw in self.radio[before:]
                )
            )
        return packet

    def latest_text(self):
        chunks = [
            wire.decode_text(raw) for _, command, raw in self.radio if command == 4
        ]
        for serial in sorted({c["serial"] for c in chunks}, reverse=True):
            chosen = sorted(
                (c for c in chunks if c["serial"] == serial), key=lambda c: c["page"]
            )
            if len(chosen) == chosen[0]["count"]:
                return serial, "".join(c["text"] for c in chosen)
        return -1, ""

    async def test_real_zigpy_quirk_deserializes_and_routes_through_ha_bus(self):
        import zigpy.types as zt
        from zigpy.application import ControllerApplication
        from zigpy.device import Device
        from zigpy.zcl import foundation

        spec = importlib.util.spec_from_file_location(
            "review_remote_quirk", ROOT / "integration/zha_quirks/smart_remote_v2.py"
        )
        quirk = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(quirk)
        cls = quirk.SmartRemoteCluster
        self.assertEqual(
            cls.ClientCommandDefs.intent.schema(payload=GOLDEN).serialize(),
            b"\x1c" + GOLDEN,
        )
        rt = await self.boot()
        device = Device(
            MagicMock(spec=ControllerApplication),
            zt.EUI64.convert(IEEE),
            zt.NWK(0x1234),
        )
        cluster = cls(device.add_endpoint(1))
        hass = self.hass

        class ZhaEventForwarder:
            def zha_send_event(self, command, args):
                hass.bus.async_fire(
                    "zha_event",
                    {
                        "device_ieee": IEEE,
                        "endpoint_id": 1,
                        "cluster_id": 0xFC31,
                        "command": command,
                        "args": args,
                        "params": {},
                    },
                )

        listener = ZhaEventForwarder()
        cluster.add_listener(listener)
        packet = wire.Packet(
            1, 1, SESSION, 1, rt.scene.revision, 1, 11, 0, -1, 0, 1000, 20
        )
        hdr = foundation.ZCLHeader.cluster(
            7, 0, direction=foundation.Direction.Server_to_Client
        )
        raw = (
            hdr.serialize()
            + cls.ClientCommandDefs.intent.schema(
                payload=wire.encode(packet)
            ).serialize()
        )
        parsed_header, args = cluster.deserialize(raw)
        cluster.handle_cluster_request(parsed_header, args)
        await self.until(lambda: len(self.calls) == 1)
        self.assertEqual(self.calls[0][:2], ("media_player", "volume_set"))
        self.assertAlmostEqual(self.calls[0][2]["volume_level"], 0.48)

    async def test_host_controls_and_text_serials_advance_after_reload(self):
        rt = await self.boot()
        for _ in range(35):
            await rt.find(IEEE, 3)
        rt.selected[IEEE] = 9
        await rt.send_state(IEEE)
        await self.until(lambda: self.latest_text()[0] >= 0)
        before_control = max(p.sequence for p in self.frames(3))
        before_text, _ = self.latest_text()
        await rt.close()
        saved = await self.storage.async_load()
        self.radio.clear()
        reloaded = await self.boot(saved=saved, hello=False)
        await self.until(lambda: bool(self.frames(3)))
        await reloaded.find(IEEE, 3)
        reloaded.selected[IEEE] = 9
        await reloaded.send_state(IEEE)
        await self.until(lambda: self.latest_text()[0] > before_text)
        self.assertTrue(all(p.sequence > before_control for p in self.frames(3)))
        self.assertGreater(self.latest_text()[0], before_text)

    async def test_duplicate_command_remains_deduplicated_after_reload(self):
        rt = await self.boot()
        packet = await self.intent(rt, 7)
        self.assertEqual(len(self.calls), 1)
        await rt.close()
        saved = await self.storage.async_load()
        await self.boot(saved=saved, hello=False)
        self.emit(packet)
        await self.until(
            lambda: any(d["reason"] == "duplicate_or_old" for d in self.diagnostics)
        )
        self.assertEqual(len(self.calls), 1)

    async def test_pending_selection_is_retried_and_commits_only_on_confirmation(self):
        config = copy.deepcopy(self.config)
        config["automatic_pointing"] = True
        config["targets"] = config["targets"][:2]
        rt = await self.boot(config=config)
        rt.selected[IEEE] = 2
        rt.set_position(IEEE, [3, 1, 1.2], "world", 0.01, 30)
        rt.calibrations[IEEE] = {
            "q": [1, 0, 0, 0],
            "session": SESSION,
            "orientation_epoch": 1,
            "frame_id": "world",
            "expires": time.monotonic() + 30,
        }
        rt.candidates[IEEE] = (1, time.monotonic() - 0.3)
        pose = {
            "session": SESSION,
            "sequence": 1,
            "quaternion": [1, 0, 0, 0],
            "quality": 1,
            "orientation_epoch": 1,
            "uptime_ms": 1000,
        }
        rt.pose(IEEE, dict(pose))
        await self.until(lambda: any(p.action == 21 for p in self.frames(3)))
        self.assertEqual(rt.selected[IEEE], 2)
        self.assertEqual(rt.pending_selection[IEEE]["slot"], 1)
        rt.pending_selection[IEEE]["sent"] -= 1
        rt.pose(IEEE, dict(pose, sequence=2))
        await self.until(
            lambda: len([p for p in self.frames(3) if p.action == 21]) == 2
        )
        self.assertEqual(rt.selected[IEEE], 2)
        self.emit(
            wire.Packet(1, 4, SESSION, 1, rt.scene.revision, 1, 24, 0, 2, 0, 1000, 100)
        )
        await self.until(
            lambda: rt.selected[IEEE] == 1 and IEEE not in rt.pending_selection
        )
        self.assertFalse(self.calls)

    async def test_write_failure_blocks_actuation_and_poison_blocks_followup(self):
        rt = await self.boot()
        before = await self.storage.async_load()
        with patch.object(
            self.storage, "_write", side_effect=OSError("injected full disk")
        ):
            await self.intent(rt, 7)
        self.assertTrue(self.storage.faulted)
        self.assertEqual(self.frames(2)[-1].x, 2)
        self.assertFalse(self.calls)
        self.assertEqual(await self.storage.async_load(), before)
        await self.intent(rt, 7)
        self.assertFalse(self.calls)
        self.assertEqual(self.frames(2)[-1].x, 2)

    async def test_failed_scene_write_never_publishes_new_revision(self):
        rt = await self.boot()
        before = rt.scene.snapshot()
        candidate = copy.deepcopy(before)
        candidate["schematic"]["light:demo"]["x"] += 1
        with patch.object(
            self.storage, "_write", side_effect=OSError("injected full disk")
        ):
            with self.assertRaises(OSError):
                await rt.replace_scene(candidate, before["revision"])
        self.assertEqual(rt.scene.snapshot(), before)
        self.assertEqual((await self.storage.async_load())["scene"], before)

    async def test_error_after_atomic_replace_poison_blocks_further_effects(self):
        rt = await self.boot()
        before = rt.scene.snapshot()
        candidate = copy.deepcopy(before)
        candidate["schematic"]["light:demo"]["x"] += 1
        real_write = self.storage._write

        def indeterminate_write(payload):
            real_write(payload)
            raise OSError("injected error after rename/directory fsync")

        with patch.object(self.storage, "_write", indeterminate_write):
            with self.assertRaises(OSError):
                await rt.replace_scene(candidate, before["revision"])
        self.assertTrue(self.storage.faulted)
        self.assertEqual(rt.scene.snapshot(), before)
        self.assertEqual(
            (await self.storage.async_load())["scene"]["revision"],
            before["revision"] + 1,
        )
        await self.intent(rt, 7)
        self.assertFalse(self.calls)
        self.assertEqual(self.frames(2)[-1].x, 2)

    async def test_scene_and_session_writes_do_not_restore_old_scene(self):
        rt = await self.boot()
        candidate = rt.scene.snapshot()
        candidate["schematic"]["light:demo"]["x"] += 1
        old_revision = rt.scene.revision
        entered, release = asyncio.Event(), threading.Event()
        loop, real_write = asyncio.get_running_loop(), self.storage._write

        def held_write(payload):
            if (
                json.loads(payload)["data"]["scene"]["revision"] == old_revision + 1
                and not entered.is_set()
            ):
                loop.call_soon_threadsafe(entered.set)
                if not release.wait(3):
                    raise TimeoutError("test did not release scene write")
            real_write(payload)

        with patch.object(self.storage, "_write", held_write):
            replacement = asyncio.create_task(rt.replace_scene(candidate, old_revision))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                self.emit(
                    wire.Packet(
                        1, 1, SESSION, 1, old_revision + 1, 1, 7, 0, 0, 0, 1000, 10
                    )
                )
                await self.until(lambda: rt.gate.devices[IEEE]["last"] == 1)
                self.assertFalse(self.calls)
            finally:
                release.set()
            await replacement
            await self.until(lambda: bool(self.frames(2)))
        disk = await self.storage.async_load()
        self.assertEqual(
            (rt.scene.revision, disk["scene"]["revision"]),
            (old_revision + 1, old_revision + 1),
        )
        self.assertEqual(disk["sessions"][IEEE]["last"], 1)
        self.assertEqual(len(self.calls), 1)
        with self.assertRaises(scene.RevisionConflict):
            await rt.replace_scene(candidate, old_revision)

    async def test_relative_bursts_accumulate_while_real_state_stays_delayed(self):
        rt = await self.boot()
        for action, x, slot in [(11, -1, 1), (13, 5, 5), (14, 500, 5), (1, 0, 4)]:
            await self.intent(rt, action, x=x, slot=slot)
            await self.intent(rt, action, x=x, slot=slot)
        volumes = [
            d["volume_level"] for _, service, d in self.calls if service == "volume_set"
        ]
        self.assertAlmostEqual(volumes[0], 0.48)
        self.assertAlmostEqual(volumes[1], 0.46)
        self.assertEqual(
            [d["brightness_pct"] for _, _, d in self.calls if "brightness_pct" in d],
            [55, 60],
        )
        self.assertEqual(
            [
                d["color_temp_kelvin"]
                for _, _, d in self.calls
                if "color_temp_kelvin" in d
            ],
            [3500, 4000],
        )
        self.assertEqual(
            [d["temperature"] for _, _, d in self.calls if "temperature" in d],
            [24.5, 25.0],
        )
        self.assertEqual(
            self.hass.states.get("media_player.demo_tv").attributes["volume_level"], 0.5
        )
        self.assertTrue(
            all(
                p.x == 50
                for p in self.frames(3)
                if p.action == 24 and p.target_slot == 1
            )
        )
        self.hass.states.async_set(
            "media_player.demo_tv", "playing", {"volume_level": 0.8}
        )
        await self.intent(rt, 11, x=-1)
        self.assertAlmostEqual(self.calls[-1][2]["volume_level"], 0.78)

    async def test_brightness_burst_from_off_accumulates_before_turn_on_feedback(self):
        self.hass.states.async_set("light.demo_sofa", "off", {"brightness": 0})
        rt = await self.boot()
        await self.intent(rt, 13, x=5, slot=5)
        await self.intent(rt, 13, x=5, slot=5)
        self.assertEqual([d["brightness_pct"] for _, _, d in self.calls], [5, 10])
        self.assertEqual(self.hass.states.get("light.demo_sofa").state, "off")

    async def test_binding_changes_advance_manifest_revision_and_reject_old_intents(
        self,
    ):
        rt = await self.boot()
        before = rt.scene.revision
        await rt.close()
        saved = await self.storage.async_load()
        config = copy.deepcopy(self.config)
        config["targets"][0]["label"] = "Renamed TV"
        self.radio.clear()
        changed = await self.boot(config=config, saved=saved, hello=False)
        self.assertEqual(changed.scene.revision, before + 1)
        self.assertEqual(
            (await self.storage.async_load())["scene"]["revision"], before + 1
        )
        await self.intent(changed, 7, revision=before)
        self.assertFalse(self.calls)
        self.assertEqual(self.frames(2)[-1].x, 1)
        await self.intent(changed, 7, revision=before + 1)
        self.assertEqual(len(self.calls), 1)

    async def test_plants_show_complete_readonly_list_on_entry_and_sensor_change(self):
        for obj in self.seed["objects"]:
            if obj["id"] == "plant:fern":
                obj["label"] = "Папоротник возле окна"
            if obj["id"] == "plant:palm":
                obj["label"] = "Пальма справа"
        rt = await self.boot()
        await self.intent(rt, 21, slot=9)
        await self.until(lambda: self.latest_text()[0] >= 0)
        serial, text = self.latest_text()
        self.assertIn("Папоротник возле окна: moisture 40%", text)
        self.assertIn("Пальма справа: moisture 61%", text)
        self.assertGreater(len([r for r in self.radio if r[1] == 4]), 1)
        self.hass.states.async_set(
            "sensor.demo_fern_moisture", "42", {"unit_of_measurement": "%"}
        )
        await self.until(lambda: self.latest_text()[0] > serial)
        self.assertIn("moisture 42%", self.latest_text()[1])
        await self.intent(rt, 16, slot=9)
        await self.until(lambda: bool(self.plant_events))
        self.assertEqual(
            {p["id"] for p in self.plant_events[-1]["plants"]},
            {"plant:fern", "plant:palm"},
        )
        await self.intent(rt, 7, slot=9)
        self.assertEqual(self.frames(2)[-1].x, 2)
        self.assertFalse(self.calls)

    async def test_disabled_capability_blocks_even_configured_override(self):
        config = copy.deepcopy(self.config)
        config["targets"][0]["capabilities"] = 2
        config["targets"][0]["overrides"] = {
            "power": {
                "domain": "switch",
                "service": "turn_on",
                "data": {"entity_id": "switch.demo_pump"},
            }
        }
        rt = await self.boot(config=config)
        await self.intent(rt, 7)
        self.assertFalse(self.calls)
        self.assertEqual(self.frames(2)[-1].x, 2)

    async def test_large_plant_list_pages_reset_and_speech_survives_radio_failure(self):
        template = next(o for o in self.seed["objects"] if o["id"] == "plant:fern")
        for n in range(120):
            item = copy.deepcopy(template)
            item.update(id=f"plant:extra_{n}", label=f"Большое растение номер {n:03d}")
            self.seed["objects"].append(item)
        spoken = []

        async def speak(call):
            spoken.append(call.data["message"])

        self.hass.services.async_register("test_voice", "speak", speak)
        self.config["plant_info_service"] = {"domain": "test_voice", "service": "speak"}
        rt = await self.boot()
        await self.intent(rt, 21, slot=9)
        await self.until(lambda: self.latest_text()[0] >= 0)
        view = rt.plant_views[IEEE]
        count = len(view["pages"])
        self.assertGreater(count, 2)
        all_pages = [self.latest_text()[1]]
        for n in range(1, count):
            before = self.latest_text()[0]
            await self.intent(rt, 26, x=1, slot=9)
            await self.until(lambda: self.latest_text()[0] > before)
            self.assertEqual(rt.plant_views[IEEE]["index"], n)
            all_pages.append(self.latest_text()[1])
        for n in range(120):
            self.assertIn(f"Большое растение номер {n:03d}", "\n".join(all_pages))
        await self.intent(rt, 26, x=1, slot=9)
        self.assertEqual(rt.plant_views[IEEE]["index"], count - 1)
        await self.intent(rt, 21, slot=1)
        before = self.latest_text()[0]
        await self.intent(rt, 21, slot=9)
        # Selection ACK precedes the deliberately independent text job. Wait
        # for its new complete snapshot, not a scheduler-dependent dict write.
        await self.until(lambda: self.latest_text()[0] > before)
        self.assertEqual(rt.plant_views[IEEE]["index"], 0)

        original = rt.send

        async def missing_display(i, command, raw):
            if command == 4:
                raise OSError("deliberate display radio failure")
            await original(i, command, raw)

        rt.send = missing_display
        await self.intent(rt, 16, slot=9)
        await self.until(lambda: bool(spoken) and any(d["reason"] == "plant_display_failed" for d in self.diagnostics))
        self.assertEqual(len(self.plant_events[-1]["plants"]), 122)
        self.assertIn("Большое растение номер 119", spoken[-1])
        self.assertEqual(self.frames(2)[-1].x, 0)
        self.assertTrue(any(d["reason"] == "plant_display_failed" for d in self.diagnostics))

    async def test_plant_display_transfer_never_holds_the_key_worker(self):
        rt = await self.boot()
        blocked, release = asyncio.Event(), asyncio.Event()
        original = rt.send

        async def slow_display(i, command, raw):
            if command == 4:
                blocked.set()
                await release.wait()
            await original(i, command, raw)

        rt.send = slow_display
        await self.intent(rt, 21, slot=9)
        await asyncio.wait_for(blocked.wait(), 1)
        # Target selection and power complete while the long text job is held.
        await asyncio.wait_for(self.intent(rt, 21, slot=1), 0.5)
        await asyncio.wait_for(self.intent(rt, 7, slot=1), 0.5)
        self.assertEqual(rt.selected[IEEE], 1)
        self.assertEqual(self.calls[-1][0:2], ("media_player", "turn_off"))
        self.assertTrue(all(command != 4 for _, command, _ in self.radio))
        release.set()

    async def test_scheduled_plant_job_keeps_original_boot_before_first_await(self):
        rt = await self.boot()
        rt.select_local(IEEE, 9)
        rt.schedule_plants(IEEE, rt.bindings[9], rt.plants(rt.bindings[9]))
        # The asynchronous job has not run yet. A new boot invalidates the
        # captured readings even before the first fragment can be scheduled.
        rt.gate.devices[IEEE]["session"] = SESSION + 1
        await rt.plant_jobs[IEEE]
        await self.hass.async_block_till_done()
        self.assertTrue(all(command != 4 for _, command, _ in self.radio))
        self.assertTrue(any(d["reason"] == "plant_display_failed" for d in self.diagnostics))

    async def test_lost_orientation_continuity_requires_new_calibration(self):
        rt = await self.boot()
        rt.set_position(IEEE, [3, 1, 1.2], "world", 0.01, 30)
        pose = {"session": SESSION, "sequence": 1, "quaternion": [1, 0, 0, 0], "quality": 1, "orientation_epoch": 1}
        rt.pose(IEEE, dict(pose))
        rt.calibrate(IEEE, 1)
        self.assertIn(IEEE, rt.calibrations)
        rt.candidates[IEEE] = (1, time.monotonic())
        rt.pose(IEEE, dict(pose, sequence=2, quality=0))
        self.assertNotIn(IEEE, rt.calibrations)
        self.assertNotIn(IEEE, rt.candidates)
        with self.assertRaisesRegex(ValueError, "fresh pose"):
            rt.calibrate(IEEE, 1)
        rt.pose(IEEE, dict(pose, sequence=3))
        self.assertNotIn(IEEE, rt.calibrations)
        rt.calibrate(IEEE, 1)
        self.assertIn(IEEE, rt.calibrations)

    async def test_orientation_epoch_survives_all_lost_invalid_reports(self):
        rt = await self.boot()
        rt.set_position(IEEE, [3, 1, 1.2], "world", 0.01, 30)
        first = {"session": SESSION, "sequence": 1, "quaternion": [1, 0, 0, 0],
                 "quality": 1, "orientation_epoch": 1}
        rt.pose(IEEE, dict(first))
        rt.calibrate(IEEE, 1)
        rt.candidates[IEEE] = (1, time.monotonic())
        rt.pending_selection[IEEE] = {"slot": 1, "sent": time.monotonic()}
        # Packets 2,3,4 (quality0) never arrive. Packet5 carries lasting epoch2.
        recovered = dict(first, sequence=5, orientation_epoch=2)
        rt.pose(IEEE, recovered)
        self.assertNotIn(IEEE, rt.calibrations)
        self.assertNotIn(IEEE, rt.candidates)
        self.assertNotIn(IEEE, rt.pending_selection)
        rt.calibrate(IEEE, 1)
        self.assertEqual(rt.calibrations[IEEE]["orientation_epoch"], 2)
        with self.assertRaisesRegex(ValueError, "orientation epoch"):
            rt.pose(IEEE, dict(first, sequence=6))
        self.assertEqual(rt.last_pose[IEEE]["orientation_epoch"], 2)

    async def test_latest_pointer_motion_keeps_click_and_context_barriers(self):
        queue = IntentQueue(maxsize=8)
        actions = [
            (17, 1),
            (17, 2),
            (18, 3),
            (17, 4),
            (17, 5),
            (19, 6),
            (20, 7),
            (20, 8),
        ]
        for action, seq in actions:
            queue.put_nowait(
                (
                    wire.Packet(1, 1, SESSION, seq, 1, 1, action, 0, seq, 0, 120, seq),
                    time.monotonic(),
                )
            )
        actual = [(await queue.get())[0].sequence for _ in range(queue.qsize())]
        self.assertEqual(actual, [2, 3, 5, 6, 8])

    async def test_pointer_http_expiry_uses_remaining_queue_lifetime(self):
        from aiohttp import ClientSession, web
        from aiohttp.test_utils import TestServer

        # Keep real HTTP/JSON. Supply its device-I/O client directly because the
        # cloud test kernel forbids the host-adapter enumeration used by HA DNS.
        client = ClientSession()
        self.addAsyncCleanup(client.close)
        self.enterContext(
            patch(
                "custom_components.smart_remote_v2.runtime.async_get_clientsession",
                return_value=client,
            )
        )

        requests = []

        async def pointer_device(request):
            requests.append(
                (
                    await request.json(),
                    request.headers.get("Authorization"),
                    time.time(),
                )
            )
            return web.Response(status=200)

        app = web.Application()
        app.router.add_post("/pointer", pointer_device)
        async with TestServer(app) as server:
            config = copy.deepcopy(self.config)
            config["targets"][0]["pointer_entity"] = "demo_browser"
            config["pointer_endpoints"]["demo_browser"] = {
                "url": str(server.make_url("/pointer")),
                "token": "synthetic-test-token",
            }
            rt = await self.boot(config=config)
            click = wire.Packet(
                1, 1, SESSION, 1, rt.scene.revision, 1, 18, 0, 0, 0, 1000, 10
            )
            rt.queues[IEEE].put_nowait((click, time.monotonic() - 0.75))
            await self.until(lambda: any(p.sequence == 1 for p in self.frames(2)))
            self.assertEqual(self.frames(2)[-1].x, 0)
            self.assertEqual(len(requests), 1)
            data, authorization, received_wall = requests[0]
            self.assertEqual(authorization, "Bearer synthetic-test-token")
            self.assertEqual(data["action"], "pointer_click")
            self.assertEqual(data["event_id"], f"{IEEE}/{SESSION}/1")
            self.assertGreater(data["expires_at_ms"], int(received_wall * 1000))
            self.assertLessEqual(data["expires_at_ms"] - received_wall * 1000, 250)
            expired = wire.Packet(
                1, 1, SESSION, 2, rt.scene.revision, 1, 17, 0, 3, 4, 100, 20
            )
            rt.queues[IEEE].put_nowait((expired, time.monotonic() - 0.2))
            await self.until(
                lambda: any(d["reason"] == "expired" for d in self.diagnostics)
            )
            self.assertEqual(len(requests), 1)

    async def test_status_keeps_captured_target_while_waiting_for_radio_lock(self):
        rt = await self.boot()
        held, release = asyncio.Event(), asyncio.Event()
        original = rt.send

        async def delayed_radio(i, command, payload):
            if command == 1 and wire.decode(payload).action == 22:
                held.set()
                await release.wait()
            await original(i, command, payload)

        rt.send = delayed_radio
        finder = asyncio.create_task(rt.find(IEEE, 3))
        await asyncio.wait_for(held.wait(), 2)
        pending_state = asyncio.create_task(rt.send_state(IEEE))
        await asyncio.sleep(0)
        self.emit(
            wire.Packet(1, 4, SESSION, 1, rt.scene.revision, 2, 24, 0, 2, 0, 1000, 10)
        )
        try:
            await self.until(lambda: rt.selected[IEEE] == 2)
        finally:
            release.set()
        await asyncio.gather(finder, pending_state)
        await self.until(
            lambda: any(p.action == 24 and p.target_slot == 2 for p in self.frames(3))
        )
        states = [p for p in self.frames(3) if p.action == 24]
        self.assertTrue(any(p.target_slot == 1 and p.x == 50 for p in states))
        self.assertFalse(any(p.target_slot == 2 and p.x == 50 for p in states))

    async def test_new_boot_never_inherits_old_boot_control_sequence(self):
        rt = await self.boot()
        # Exhaust the first reserved block through actual controls.
        while rt.host_seq[IEEE] < rt.host_reserved[IEEE]:
            await rt.find(IEEE, 1)
        before = rt.host_seq[IEEE]
        entered, release = asyncio.Event(), threading.Event()
        loop, real_write = asyncio.get_running_loop(), self.storage._write

        def held_write(payload):
            if not entered.is_set():
                loop.call_soon_threadsafe(entered.set)
                if not release.wait(3):
                    raise TimeoutError("test did not release counter write")
            real_write(payload)

        with patch.object(self.storage, "_write", held_write):
            control = asyncio.create_task(rt.find(IEEE, 2))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                self.emit(wire.Packet(1, 4, SESSION + 1, 0, 0, 0, 24, 0, 1, 0, 5000, 0))
                await self.until(
                    lambda: rt.gate.devices[IEEE]["session"] == SESSION + 1
                )
            finally:
                release.set()
            with self.assertRaisesRegex(ValueError, "control context changed"):
                await control
            await self.until(
                lambda: any(
                    p.session == SESSION + 1 and p.action == 24 for p in self.frames(3)
                )
            )
        new_boot = [p for p in self.frames(3) if p.session == SESSION + 1]
        self.assertFalse(any(p.action == 22 and p.sequence > before for p in new_boot))
        self.assertEqual(
            [p.sequence for p in new_boot], sorted({p.sequence for p in new_boot})
        )

    async def test_text_snapshot_is_not_retagged_when_boot_changes_mid_send(self):
        rt = await self.boot()
        rt.selected[IEEE] = 9
        held, release = asyncio.Event(), asyncio.Event()
        original = rt.send

        async def delayed_radio(i, command, payload):
            if command == 1:
                packet = wire.decode(payload)
                if (
                    packet.kind == 3
                    and packet.action == 24
                    and packet.session == SESSION
                    and packet.target_slot == 9
                ):
                    held.set()
                    await release.wait()
            await original(i, command, payload)

        rt.send = delayed_radio
        stale_snapshot = asyncio.create_task(rt.send_plants(IEEE, rt.bindings[9], rt.plants(rt.bindings[9])))
        await asyncio.wait_for(held.wait(), 2)
        self.emit(wire.Packet(1, 4, SESSION + 1, 0, 0, 0, 24, 0, 1, 0, 5000, 0))
        try:
            await self.until(lambda: rt.gate.devices[IEEE]["session"] == SESSION + 1)
        finally:
            release.set()
        with self.assertRaisesRegex(ValueError, "plant snapshot context changed"):
            await stale_snapshot
        await self.until(lambda: any(command == 4 for _, command, _ in self.radio))
        chunks = [
            wire.decode_text(raw) for _, command, raw in self.radio if command == 4
        ]
        self.assertTrue(
            all(c["session"] == SESSION + 1 and c["serial"] == 1 for c in chunks)
        )


if __name__ == "__main__":
    unittest.main()
