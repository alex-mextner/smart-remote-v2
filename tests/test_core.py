"""Behavioral contracts, independent packet literals, no physical side effects."""

import copy
import json
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(
    0, str(Path(__file__).parents[1] / "integration/custom_components/smart_remote_v2")
)
try:
    from core import wire, gateway, scene
except ImportError:
    wire = gateway = scene = None

GOLDEN = bytes.fromhex("010144332211010000000700000002000b00feff0000f401d2040000")


class Contracts(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(wire, "wire/core implementation is missing")

    def test_wire_signed_step_golden(self):
        p = wire.decode(GOLDEN, "uplink")
        self.assertEqual(
            (p.session, p.sequence, p.action, p.x, p.ttl_ms),
            (0x11223344, 1, 11, -2, 500),
        )
        self.assertEqual(wire.encode(p), GOLDEN)

    def test_malformed_wire_is_rejected(self):
        for b in [
            GOLDEN[:-1],
            GOLDEN + b"0",
            bytes([2]) + GOLDEN[1:],
            GOLDEN[:17] + b"\x80" + GOLDEN[18:],
        ]:
            with self.subTest(b=b), self.assertRaises(ValueError):
                wire.decode(b, "uplink")

    def test_finder_cannot_arrive_as_handset_intent(self):
        b = bytearray(GOLDEN)
        b[16] = 22
        with self.assertRaises(ValueError):
            wire.decode(b, "uplink")

    def test_scene_manifest_unicode_and_crc_roundtrip(self):
        entries = [wire.Target(2, 1, 31, "TV"), wire.Target(7, 4, 512, "Растения")]
        frames = wire.manifest_frames(9, 3, entries)
        stage = wire.ManifestReceiver(9)
        for payload in frames[:-1]:
            self.assertIsNone(stage.feed(payload, 1))
        self.assertEqual(stage.feed(frames[-1], 2), (3, tuple(entries)))

    def test_incomplete_manifest_never_commits(self):
        frames = wire.manifest_frames(9, 3, [wire.Target(1, 1, 15, "TV")])
        stage = wire.ManifestReceiver(9)
        stage.feed(frames[0], 0)
        with self.assertRaises(ValueError):
            stage.feed(frames[-1], 1)

    def test_wrong_crc_does_not_replace_active_map(self):
        frames = wire.manifest_frames(9, 3, [wire.Target(1, 1, 15, "TV")])
        stage = wire.ManifestReceiver(9)
        stage.feed(frames[0], 0)
        damaged = bytearray(frames[1])
        damaged[-1] = ord("X")
        stage.feed(bytes(damaged), 1)
        with self.assertRaises(ValueError):
            stage.feed(frames[-1], 2)
        self.assertIsNone(stage.active)

    def test_text_pages_keep_utf8_boundaries(self):
        text = "Монстера: влажность 34%. Пальма: показания устарели. " * 3
        pages = wire.text_frames(9, 3, 1, 8, text)
        self.assertGreater(len(pages), 1)
        self.assertEqual("".join(wire.decode_text(p)["text"] for p in pages), text)
        self.assertTrue(all(len(p) <= 66 for p in pages))

    def make_gate(self):
        return gateway.SessionGate({"00:11:22:33:44:55:66:77"})

    def hello(self, session=0x11223344):
        return wire.Packet(1, 4, session, 0, 0, 0, 24, 0, 1, 0, 5000, 0)

    def test_no_action_before_explicit_hello(self):
        g = self.make_gate()
        self.assertEqual(
            g.admit("00:11:22:33:44:55:66:77", wire.decode(GOLDEN), 0, 0),
            "unknown_session",
        )

    def test_duplicate_power_is_not_replayed(self):
        g = self.make_gate()
        ieee = "00:11:22:33:44:55:66:77"
        self.assertEqual(g.admit(ieee, self.hello(), 0, 0), "hello")
        p = wire.Packet(1, 1, 0x11223344, 1, 7, 2, 7, 0, 0, 0, 500, 1)
        self.assertEqual(g.admit(ieee, p, 1, 1), "accepted")
        self.assertEqual(g.admit(ieee, p, 1, 1), "duplicate_or_old")
        self.assertEqual(g.admit(ieee, self.hello(), 2, 2), "hello")
        self.assertEqual(g.admit(ieee, p, 2, 2), "duplicate_or_old")

    def test_retired_session_cannot_replace_new_session(self):
        g = self.make_gate()
        i = "00:11:22:33:44:55:66:77"
        g.admit(i, self.hello(1), 0, 0)
        g.admit(i, self.hello(2), 1, 1)
        self.assertEqual(g.admit(i, self.hello(1), 2, 2), "retired_session")
        restored = gateway.SessionGate({i}, g.export())
        self.assertEqual(restored.admit(i, self.hello(1), 3, 3), "retired_session")

    def test_unpaired_source_and_expired_queue_rejected(self):
        g = self.make_gate()
        p = wire.decode(GOLDEN)
        self.assertEqual(g.admit("aa", self.hello(), 0, 0), "unpaired")
        g.admit("00:11:22:33:44:55:66:77", self.hello(), 0, 0)
        self.assertEqual(g.admit("00:11:22:33:44:55:66:77", p, 0, 1), "expired")

    def test_light_brightness_and_temperature_are_independent(self):
        t = gateway.Binding(2, "light:demo", "light", "light.demo", capabilities=225)
        s = {
            "state": "on",
            "attributes": {
                "brightness": 128,
                "color_temp_kelvin": 3000,
                "min_color_temp_kelvin": 2000,
                "max_color_temp_kelvin": 6500,
            },
        }
        self.assertEqual(gateway.route(t, 13, 10, 0, s).data["brightness_pct"], 60)
        self.assertEqual(
            gateway.route(t, 14, -500, 0, s).data["color_temp_kelvin"], 2500
        )

    def test_power_climate_turns_off_without_resetting_temperature(self):
        t = gateway.Binding(3, "ac", "climate", "climate.demo", capabilities=3)
        a = gateway.route(
            t, 7, 0, 0, {"state": "heat", "attributes": {"temperature": 30}}
        )
        self.assertEqual(
            (a.domain, a.service, a.data),
            ("climate", "turn_off", {"entity_id": "climate.demo"}),
        )

    def test_select_target_has_no_actuation(self):
        t = gateway.Binding(2, "tv", "media", "media_player.demo")
        self.assertIsNone(
            gateway.route(t, 21, 0, 0, {"state": "off", "attributes": {}})
        )

    def test_plants_block_all_writes_even_custom_overrides(self):
        t = gateway.Binding(
            4,
            "plants",
            "plants",
            None,
            capabilities=512,
            overrides={
                "power": {
                    "domain": "switch",
                    "service": "turn_on",
                    "data": {"entity_id": "switch.pump"},
                }
            },
        )
        for action in [7, 10, 11, 13, 14, 15, 18]:
            with self.subTest(action=action), self.assertRaises(ValueError):
                gateway.route(t, action, 1, 0, {})
        self.assertEqual(gateway.route(t, 16, 0, 0, {}).event, "plant_info")

    def test_unknown_device_state_does_not_toggle_power(self):
        with self.assertRaises(ValueError):
            gateway.route(
                gateway.Binding(2, "tv", "media", "media_player.demo", capabilities=1),
                7,
                0,
                0,
                {"state": "unavailable"},
            )

    def test_volume_mute_is_explicit_and_step_is_bounded(self):
        t = gateway.Binding(2, "tv", "media", "media_player.demo", capabilities=8)
        state = {"state": "playing", "attributes": {"volume_level": 0.1}}
        self.assertAlmostEqual(
            gateway.route(t, 11, -2, 0, state).data["volume_level"], 0.06
        )
        self.assertTrue(gateway.route(t, 12, 1, 0, state).data["is_volume_muted"])

    def test_capabilities_are_checked_before_override(self):
        t = gateway.Binding(
            2,
            "tv",
            "media",
            "media_player.demo",
            capabilities=2,
            overrides={
                "power": {
                    "domain": "media_player",
                    "service": "turn_on",
                    "data": {"entity_id": "media_player.demo"},
                }
            },
        )
        with self.assertRaises(ValueError):
            gateway.route(t, 7, 0, 0, {"state": "off", "attributes": {}})

    def test_scene_compare_and_swap_preserves_extension_and_layout(self):
        raw = json.loads(
            (Path(__file__).parents[1] / "examples/scene.json").read_text()
        )
        raw["editor_extension"] = {"untouched": 7}
        store = scene.SceneStore(raw)
        candidate = store.snapshot()
        candidate["schematic"]["light:demo"]["x"] = 123
        new = store.replace(candidate, raw["revision"])
        self.assertEqual(new["revision"], raw["revision"] + 1)
        self.assertEqual(new["editor_extension"], {"untouched": 7})
        self.assertEqual(new["objects"], raw["objects"])
        with self.assertRaises(scene.RevisionConflict):
            store.replace(candidate, raw["revision"])

    def test_unknown_height_is_not_filled_with_zero(self):
        raw = json.loads(
            (Path(__file__).parents[1] / "examples/scene.json").read_text()
        )
        raw["objects"][1]["metric"]["position_m"] = [1.4, 1.1]
        raw["objects"][1]["metric"]["dimensions_m"] = [0.4, 0.4]
        raw["objects"][1]["metric"]["aim_points"][0]["position_m"] = [1.4, 1.1]
        store = scene.SceneStore(raw)
        found = store.nearby([1, 1, 0.8], 3, "world", "plant")
        self.assertNotIn("plant:fern", [x["id"] for x in found])
        found2 = store.nearby([1, 1], 3, "world", "plant")
        self.assertIn("plant:fern", [x["id"] for x in found2])

    def test_scene_cycle_is_rejected(self):
        raw = json.loads(
            (Path(__file__).parents[1] / "examples/scene.json").read_text()
        )
        raw["frames"][1]["parent_id"] = "sensor:demo"
        with self.assertRaises(ValueError):
            scene.SceneStore(raw)

    def test_relative_orientation_does_not_automatically_become_world_pose(self):
        with self.assertRaises(ValueError):
            scene.forward_vector((1, 0, 0, 0), quality=1, calibration=None)
        self.assertEqual(
            scene.forward_vector((1, 0, 0, 0), quality=2, calibration=None),
            (0.0, 1.0, 0.0),
        )


if __name__ == "__main__":
    unittest.main()
