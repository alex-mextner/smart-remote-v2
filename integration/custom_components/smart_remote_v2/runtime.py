"""Bounded queues and explicit host effects. Never act directly from quirk parsing."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass, replace
import copy
from datetime import datetime, timezone
import json
import logging
import math
import time
import re
import hashlib
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .const import DOMAIN, CLUSTER_ID, PROFILES
from .core import wire, gateway, scene, plants
from .core.queue import IntentQueue

_LOGGER = logging.getLogger(__name__)
_IEEE = re.compile(r"(?:[0-9a-f]{2}:){7}[0-9a-f]{2}")


@dataclass(frozen=True)
class VoicePress:
    session: int
    revision: int
    slot: int
    object_id: str
    press_id: str
    uptime_ms: int


class Runtime:
    def __init__(self, hass, config, scene_data, storage, saved=None):
        self.hass = hass
        self.config = config
        self.storage = storage
        self.scene = scene.SceneStore(scene_data)
        self.scene_only = config.get("scene_only", False)
        if type(self.scene_only) is not bool:
            raise ValueError("scene_only must be boolean")
        remotes = config.get("remotes", [])
        if self.scene_only and (remotes or config.get("targets", [])):
            raise ValueError("scene_only requires empty remotes and targets")
        if not isinstance(remotes, list) or not (0 if self.scene_only else 1) <= len(remotes) <= 32:
            raise ValueError("configure1..32 remotes")
        self.remotes = {r["ieee"].lower(): copy.deepcopy(r) for r in remotes}
        if len(self.remotes) != len(remotes) or not all(
            _IEEE.fullmatch(i) for i in self.remotes
        ):
            raise ValueError("invalid/duplicate IEEE")
        targets = config.get("targets", [])
        if not isinstance(targets, list) or not (0 if self.scene_only else 1) <= len(targets) <= 16:
            raise ValueError("configure1..16 target slots")
        self.bindings = {}
        for row in targets:
            t = gateway.Binding(**row)
            if t.slot in self.bindings or t.object_id not in self.scene.objects:
                raise ValueError("target slot/object mismatch")
            self.bindings[t.slot] = t
        if self.scene.revision < 1:
            raise ValueError("published remote scene requires positive revision")
        self.gate = gateway.SessionGate(
            set(self.remotes), (saved or {}).get("sessions")
        )
        self.queues = {i: IntentQueue(maxsize=32) for i in self.remotes}
        self.radio_locks = {i: asyncio.Lock() for i in self.remotes}
        self.scene_lock = asyncio.Lock()
        self.persist_lock = asyncio.Lock()
        self.control_locks = {i: asyncio.Lock() for i in self.remotes}
        self.send_checks = {}
        self.voice_presses = {}
        self.action_locks = defaultdict(asyncio.Lock)
        self.pending_values = gateway.PendingState()
        self.tasks = []
        self.unsubs = []
        self.selected = {i: min(self.bindings) for i in self.remotes}
        self.host_seq = defaultdict(int)
        self.last_sync = {}
        self.last_pose = {}
        self.pose_sequence = {}
        self.calibrations = {}
        self.positions = {}
        self.candidates = {}
        self.status_handles = {}
        self.closed = False
        self.pending_selection = {}
        self.plant_views = {}
        self.plant_locks = {i: asyncio.Lock() for i in self.remotes}
        self.plant_jobs = {}
        self.background = set()
        self.host_reserved = {}
        self.host_epochs = {}
        for i, row in (saved or {}).get("host_sequences", {}).items():
            if (
                i in self.remotes
                and isinstance(row, dict)
                and type(row.get("reserved")) == int
                and 0 <= row["reserved"] <= 0xFFFFFFFF
                and type(row.get("session")) == int
            ):
                self.host_epochs[i] = row["session"]
                self.host_reserved[i] = row["reserved"]
                self.host_seq[i] = row["reserved"]
        self.binding_digest = hashlib.sha256(
            json.dumps(
                targets, sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()
        previous_digest = (saved or {}).get("binding_digest")
        if (previous_digest is not None and previous_digest != self.binding_digest) or (
            (saved or {}).get("sessions") and previous_digest is None
        ):
            d = self.scene.snapshot()
            self.scene.replace(d, self.scene.revision)

    async def start(self):
        await self.persist()
        if not self.scene_only:
            self.unsubs.append(self.hass.bus.async_listen("zha_event", self.on_event))
            self.unsubs.append(self.hass.bus.async_listen("state_changed", self.on_state))
        self.tasks = [
            asyncio.create_task(self.worker(i), name=f"{DOMAIN}:{i}")
            for i in self.remotes
        ]
        for i in self.gate.devices:
            self.spawn(self._initial_sync(i))

    def snapshot(self):
        return {
            "scene": self.scene.snapshot(),
            "sessions": self.gate.export(),
            "binding_digest": self.binding_digest,
            "host_sequences": {
                i: {"session": self.host_epochs[i], "reserved": n}
                for i, n in self.host_reserved.items()
            },
        }

    async def persist(self, *, closing=False):
        async with self.persist_lock:
            # Cancellation of a draining worker may have faulted a YAML provider.
            if closing and getattr(self.storage, "effects_blocked", False):
                return
            await self.storage.async_save(self.snapshot())

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.background.add(task)
        task.add_done_callback(self.background.discard)
        return task

    async def _initial_sync(self, i):
        try:
            await self.sync(i)
        except Exception:
            self.diagnostic(i, "initial_sync_deferred")

    async def close(self, *, persist=True):
        self.closed = True
        for unsub in self.unsubs:
            unsub()
        for h in self.status_handles.values():
            h.cancel()
        for t in self.tasks:
            t.cancel()
        for t in self.background:
            t.cancel()
        await asyncio.gather(
            *self.tasks, *list(self.background), return_exceptions=True
        )
        # Workers can no longer start another press. Fire every original stop
        # independently; configured HA services already have a five-second bound.
        presses = list(self.voice_presses.items())
        outcomes = await asyncio.gather(
            *(self.close_voice_press(ieee, press) for ieee, press in presses),
            return_exceptions=True,
        )
        for (ieee, _), outcome in zip(presses, outcomes):
            if isinstance(outcome, BaseException):
                self.diagnostic(ieee, "voice_stop_on_close_failed")
        if persist:
            await self.persist(closing=True)

    @callback
    def on_event(self, event):
        d = event.data
        i = str(d.get("device_ieee", "")).lower()
        if (
            i not in self.queues
            or d.get("cluster_id") != CLUSTER_ID
            or d.get("endpoint_id") != 1
        ):
            return
        name = d.get("command")
        if name not in ("smart_remote_intent", "smart_remote_pose"):
            return
        args = d.get("params") or d.get("args") or {}
        value = args.get("payload") if isinstance(args, dict) else None
        if not isinstance(value, str) or len(value) > 132:
            return
        try:
            payload = bytes.fromhex(value)
        except ValueError:
            return
        if name == "smart_remote_pose":
            try:
                self.pose(i, wire.decode_pose(payload))
            except ValueError:
                return
            return
        try:
            p = wire.decode(payload, "uplink")
        except ValueError:
            return
        try:
            self.queues[i].put_nowait((p, time.monotonic()))
        except asyncio.QueueFull:
            self.diagnostic(i, "queue_full")

    def diagnostic(self, ieee, reason):
        self.hass.bus.async_fire(
            DOMAIN + "_diagnostic", {"ieee": ieee, "reason": reason}
        )

    def select_local(self, ieee, slot):
        if self.selected[ieee] != slot:
            self.plant_views.pop(ieee, None)
            job = self.plant_jobs.pop(ieee, None)
            if job and not job.done():
                job.cancel()
        self.selected[ieee] = slot

    def guard_storage(self):
        if getattr(self.storage, "effects_blocked", False):
            raise OSError("Scene publication is pending or faulted; effects are paused")

    def matching_voice_release(self, ieee, packet):
        if packet.kind != 1 or packet.action != 9:
            return False
        press = self.voice_presses.get(ieee)
        target = self.bindings.get(packet.target_slot)
        return (press is not None and target is not None
                and (press.session, press.revision, press.slot, press.object_id) ==
                (packet.session, packet.scene_revision, packet.target_slot, target.object_id))

    async def worker(self, i):
        q = self.queues[i]
        while True:
            p, received = await q.get()
            try:
                press = self.voice_presses.get(i) if self.matching_voice_release(i, p) else None
                result = self.gate.admit(i, p, received, time.monotonic(), matched_voice_release=press is not None)
                if result == "hello":
                    await self.persist()
                    try:
                        await self.close_voice_on_hello(i, p)
                    except Exception:
                        self.diagnostic(i, "voice_stop_on_hello_failed")
                    await self.sync(i)
                    continue
                if result == "selection":
                    if (
                        p.scene_revision == self.scene.revision
                        and p.target_slot in self.bindings
                    ):
                        self.select_local(i, p.target_slot)
                        if (
                            self.pending_selection.get(i, {}).get("slot")
                            == p.target_slot
                        ):
                            self.pending_selection.pop(i, None)
                        await self.persist()
                        await self.send_state(i)
                    continue
                if result != "accepted":
                    self.diagnostic(i, result)
                    continue
                # Persist discrete side-effect sequence before calling any device.
                if p.action not in (17, 20):
                    await self.persist()
                release = press is not None and self.voice_presses.get(i) is press
                if p.target_slot not in self.bindings or (
                    p.scene_revision != self.scene.revision and not release
                ):
                    await self.ack(i, p, 1)
                    self.diagnostic(i, "scene_mismatch")
                    continue
                if not release and (time.monotonic() - received) * 1000 > p.ttl_ms:
                    await self.ack(i, p, 1)
                    self.diagnostic(i, "expired")
                    continue
                t = self.bindings[p.target_slot]
                async with self.action_locks[t.entity_id or t.object_id]:
                    # A matched release must observe the completed publication,
                    # including a fault if the second durable write failed.
                    if release:
                        async with self.persist_lock:
                            self.guard_storage()
                    else:
                        self.guard_storage()
                    if release and (self.voice_presses.get(i) is not press or not self.matching_voice_release(i, p)):
                        raise ValueError("active voice press changed before release")
                    stale = p.scene_revision != self.scene.revision
                    if (
                        not release and (stale or (time.monotonic() - received) * 1000 > p.ttl_ms)
                    ):
                        raise ValueError(
                            "intent expired or scene changed before routing"
                        )
                    state = self.hass.states.get(t.entity_id) if t.entity_id else None
                    actual = (
                        {"state": state.state, "attributes": dict(state.attributes)}
                        if state
                        else {}
                    )
                    snapshot = self.pending_values.snapshot(
                        t.entity_id, actual, time.monotonic()
                    )
                    if release:
                        # Original press cleanup never selects or overrides a target.
                        a = gateway.Action(event="voice_stop", data={"object_id": t.object_id})
                    else:
                        a = gateway.route(t, p.action, p.x, p.y, snapshot)
                        self.select_local(i, p.target_slot)
                    if a is not None:
                        if a.event:
                            await self.event_action(i, t, a, p, received)
                        else:
                            if (time.monotonic() - received) * 1000 > p.ttl_ms:
                                raise ValueError("expired before effect")
                            async with asyncio.timeout(5):
                                await self.hass.services.async_call(
                                    a.domain, a.service, a.data, blocking=True
                                )
                            self.pending_values.record(
                                t.entity_id, a, actual, time.monotonic()
                            )
                if p.action not in (17, 20):
                    await self.ack(i, p, 0)
                if p.action not in (17, 18, 19, 20) and not (
                    t.profile == "plants" and p.action in (5, 16, 26)
                ):
                    await self.send_state(i)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.diagnostic(i, type(error).__name__)
                _LOGGER.warning("Remote command failed: %s", type(error).__name__)
                try:
                    await self.ack(i, p, 2)
                except Exception:
                    pass
            finally:
                q.task_done()

    async def control(
        self, i, action, x=0, y=0, slot=None, *, session=None, revision=None,
        guard=None, ttl_ms=5000, uptime_ms=0
    ):
        # FIND TTL is interpreted from receipt by the handset. SELECT has its
        # own source-acquisition timestamp and deadline in its guard.
        deadline = time.monotonic() + ttl_ms / 1000 if action == 22 else None
        if i not in self.remotes:
            raise ValueError("unconfigured remote")
        d = self.gate.devices.get(i)
        if not d:
            raise ValueError("remote has not announced its boot session")
        session = d["session"] if session is None else session
        revision = self.scene.revision if revision is None else revision
        target_slot = self.selected[i] if slot is None else slot

        def current():
            return (
                self.gate.devices.get(i, {}).get("session") == session
                and self.scene.revision == revision
                and (guard is None or guard())
            )

        def check_context():
            if not current():
                raise ValueError("control context changed")
            if deadline is not None and deadline <= time.monotonic():
                raise ValueError("finder control expired")

        async with self.control_locks[i]:
            check_context()
            async with self.persist_lock:
                check_context()
                if self.host_epochs.get(i) != session:
                    self.host_epochs[i] = session
                    self.host_seq[i] = 0
                    self.host_reserved[i] = 0
                seq = self.host_seq[i] + 1
                if seq > 0xFFFFFFFF:
                    raise ValueError("host sequence exhausted")
                if seq > self.host_reserved.get(i, 0):
                    old = self.host_reserved.get(i, 0)
                    self.host_reserved[i] = min(0xFFFFFFFF, seq + 31)
                    try:
                        await self.storage.async_save(self.snapshot())
                    except BaseException:
                        self.host_reserved[i] = old
                        raise
                self.host_seq[i] = seq
            check_context()
            p = wire.Packet(
                1, 3, session, seq, revision, target_slot, action, 0, x, y, ttl_ms, uptime_ms
            )
            check_key = (i, session, seq)
            self.send_checks[check_key] = (check_context, deadline)
            try:
                await self.send(i, 1, wire.encode(p))
            finally:
                self.send_checks.pop(check_key, None)
            return seq

    async def send(self, i, command, payload):
        if i not in self.remotes:
            raise ValueError("unconfigured remote")
        from homeassistant.components.zha.helpers import get_zha_gateway
        import zigpy.types as t

        app = get_zha_gateway(self.hass).application_controller
        device = app.get_device(ieee=t.EUI64.convert(i))
        cluster = device.endpoints[1].in_clusters[CLUSTER_ID]
        if (
            getattr(device, "manufacturer", None) != "Ultra DIY"
            or getattr(device, "model", None) != "SmartRemoteV2"
        ):
            raise ValueError("configured IEEE is not SmartRemoteV2")
        if command not in cluster.server_commands:
            raise ValueError("custom ZHA quirk is not active")
        async with self.radio_locks[i], asyncio.timeout(3):
            self.guard_storage()
            if command == 1:
                packet = wire.decode(payload, "downlink")
                check = self.send_checks.get((i, packet.session, packet.sequence)) if packet.kind == 3 else None
                if check is not None:
                    check_context, deadline = check
                    check_context()
                    if deadline is not None:
                        remaining = math.floor((deadline - time.monotonic()) * 1000)
                        if remaining <= 0:
                            raise ValueError("finder control expired")
                        payload = wire.encode(replace(packet, ttl_ms=min(packet.ttl_ms, remaining)))
            await cluster.command(
                command, payload, manufacturer=None, expect_reply=False
            )

    async def ack(self, i, p, status):
        ack = wire.Packet(
            1,
            2,
            p.session,
            p.sequence,
            p.scene_revision,
            p.target_slot,
            24,
            0,
            status,
            0,
            1000,
            0,
        )
        await self.send(i, 1, wire.encode(ack))

    def manifest(self):
        rows = []
        for t in sorted(self.bindings.values(), key=lambda x: x.slot):
            label = t.label or self.scene.objects[t.object_id]["label"]
            while len(label.encode()) > 32:
                label = label[:-1]
            rows.append(wire.Target(t.slot, PROFILES[t.profile], t.capabilities, label))
        return rows

    async def sync(self, i):
        i = i.lower()
        d = self.gate.devices.get(i)
        if not d:
            raise ValueError("wake/pair remote first")
        # Repeated HELLO cannot rewind the accepted intent sequence.
        key = (d["session"], self.scene.revision)
        if (
            self.last_sync.get(i, ())[0:2] == key
            and time.monotonic() - self.last_sync[i][2] < 2
        ):
            return
        for payload in wire.manifest_frames(
            d["session"], self.scene.revision, self.manifest()
        ):
            await self.send(i, 2, payload)
        self.last_sync[i] = (*key, time.monotonic())
        await self.send_state(i)

    async def find(self, i, seconds):
        i = i.lower()
        if type(seconds) != int or not 1 <= seconds <= 30:
            raise ValueError("finder duration")
        await self.control(i, 22, seconds, slot=0)

    async def event_action(self, i, t, a, p, received):
        if a.event == "plant_info":
            readings = self.plants(t)
            text = plants.summary_text(readings)
            # Speech contains the complete nearby group and is not gated by the
            # bounded display transport, a lost fragment, or a long group list.
            self.hass.bus.async_fire(
                DOMAIN + "_plant_info", {"ieee": i, "plants": readings, "text": text}
            )
            self.schedule_plants(i, t, readings)
            service = self.config.get("plant_info_service")
            if service:
                async def speech():
                    try:
                        await self.configured_service(service, {"message": text})
                    except Exception:
                        self.diagnostic(i, "plant_speech_failed")

                self.spawn(speech())
        elif a.event == "plant_page":
            self.schedule_plants(i, t, None, delta=a.data["delta"])
        elif a.event == "pointer":
            endpoint = self.config.get("pointer_endpoints", {}).get(a.data["endpoint"])
            if not endpoint:
                raise ValueError("pointer endpoint missing")
            remaining = min(
                100 if p.action in (17, 20) else 600,
                p.ttl_ms - math.ceil((time.monotonic() - received) * 1000),
            )
            if remaining <= 0:
                raise ValueError("pointer intent expired")
            data = {
                "event_id": f"{i}/{p.session}/{p.sequence}",
                "action": a.data["action"],
                "x": p.x,
                "y": p.y,
                "expires_at_ms": int(time.time() * 1000) + remaining,
            }
            async with asyncio.timeout(min(0.4, remaining / 1000)):
                async with async_get_clientsession(self.hass).post(
                    endpoint["url"],
                    json=data,
                    headers={"Authorization": "Bearer " + endpoint["token"]},
                ) as response:
                    if response.status != 200:
                        raise ValueError("pointer endpoint rejected command")
        else:
            data = dict(a.data, ieee=i)
            if a.event == "voice_start":
                previous = self.voice_presses.get(i)
                if previous is not None:
                    try:
                        await self.close_voice_press(i, previous)
                    except Exception:
                        self.diagnostic(i, "voice_handoff_stop_failed")
                        raise
                    self.guard_storage()
                    if p.scene_revision != self.scene.revision or (time.monotonic() - received) * 1000 > p.ttl_ms:
                        raise ValueError("new voice press expired or scene changed during handoff")
                press_id = f"{i.replace(':', '')}_{p.session:08x}_{p.sequence:08x}"
                self.voice_presses[i] = VoicePress(p.session, p.scene_revision, p.target_slot, t.object_id, press_id, p.uptime_ms)
                data["press_id"] = press_id
            elif a.event == "voice_stop":
                press = self.voice_presses.get(i)
                if press is None:
                    return
                if not self.matching_voice_release(i, p):
                    raise ValueError("release does not match the active voice press")
                await self.close_voice_press(i, press)
                return
            await self.dispatch_event(a.event, data, t.object_id)

    async def close_voice_on_hello(self, ieee, packet):
        press = self.voice_presses.get(ieee)
        if press is None:
            return
        elapsed = (packet.uptime_ms - press.uptime_ms) & 0xffffffff
        if packet.session != press.session or 0 < elapsed < 0x80000000:
            await self.close_voice_press(ieee, press)

    async def close_voice_press(self, ieee, press):
        del self.voice_presses[ieee]
        await self.dispatch_event("voice_stop", {
            "ieee": ieee, "object_id": press.object_id, "press_id": press.press_id,
            "session": press.session, "scene_revision": press.revision, "target_slot": press.slot,
        }, press.object_id)

    async def dispatch_event(self, event, data, object_id):
        self.hass.bus.async_fire(DOMAIN + "_" + event, data)
        service = self.config.get(event + "_service")
        if service:
            await self.configured_service(service, {"object_id": object_id})

    async def configured_service(self, spec, extra):
        # Only local administrator configuration chooses a service destination.
        if (
            not isinstance(spec, dict)
            or not re.fullmatch(r"[a-z_]+", spec.get("domain", ""))
            or not re.fullmatch(r"[a-z_]+", spec.get("service", ""))
        ):
            raise ValueError("service mapping")
        data = dict(spec.get("data", {}))
        data.update(extra)
        async with asyncio.timeout(5):
            await self.hass.services.async_call(
                spec["domain"], spec["service"], data, blocking=True
            )

    def plants(self, t):
        obj = self.scene.objects[t.object_id]
        metric = obj.get("metric")
        if not metric:
            raise ValueError("plant group geometry unavailable")
        nearby = self.scene.nearby(
            metric["position_m"],
            float(self.config.get("plant_radius_m", 1.5)),
            metric["frame_id"],
            "plant",
        )
        result = []
        now = datetime.now(timezone.utc)
        mapping = self.config.get("plant_sensors", {})
        for o in nearby:
            values = []
            stale = False
            for name, eid in mapping.get(o["id"], {}).items():
                state = self.hass.states.get(eid)
                if state is None or state.state in ("unknown", "unavailable"):
                    values.append(f"{name} unavailable")
                    stale = True
                    continue
                age = (now - state.last_updated).total_seconds()
                unchanged = (now - state.last_changed).total_seconds()
                is_stale = age >= 43200 or unchanged >= 43200
                stale |= is_stale
                unit = state.attributes.get("unit_of_measurement", "")
                values.append(
                    f"{name} {state.state}{unit}"
                    + (" (stale/unchanged12h)" if is_stale else "")
                )
            result.append(
                dict(
                    o,
                    summary=", ".join(values) or "No sensor binding",
                    stale=stale or not values,
                )
            )
        return result

    def schedule_plants(self, i, t, readings, *, delta=0):
        """Text is lower priority than physical keys; keep only the latest job."""
        context = (self.gate.devices[i]["session"], self.scene.revision, t.slot)
        previous = self.plant_jobs.get(i)
        if previous and not previous.done():
            previous.cancel()

        async def deliver():
            try:
                await self.send_plants(i, t, readings, delta=delta, context=context)
            except Exception:
                self.diagnostic(i, "plant_display_failed")

        self.plant_jobs[i] = self.spawn(deliver())

    async def send_plants(self, i, t, readings, *, delta=0, context=None):
        # Capture context before waiting: an old task must never be re-tagged as
        # a new boot/selection. Serial snapshots are transmitted without overlap.
        context = context or (self.gate.devices[i]["session"], self.scene.revision, t.slot)
        session, revision, _ = context

        def current():
            return not (
                self.gate.devices.get(i, {}).get("session") != session
                or self.scene.revision != revision
                or self.selected[i] != t.slot
            )

        async with self.plant_locks[i]:
            if not current():
                raise ValueError("plant snapshot context changed")
            view = self.plant_views.get(i)
            if view is None or view["context"] != context:
                view = {"context": context, "index": 0}
                readings = self.plants(t) if readings is None else readings
            if readings is not None:
                view = dict(view, pages=plants.pages(readings), readings=readings)
            index = max(0, min(len(view["pages"]) - 1, view["index"] + delta))
            view = dict(view, index=index)
            self.plant_views[i] = view
            serial = await self.control(
                i, 24, len(view["readings"]),
                sum(r["stale"] for r in view["readings"]), slot=t.slot,
                session=session, revision=revision,
            )
            frames = wire.text_frames(session, revision, t.slot, serial, view["pages"][index])
            for payload in frames:
                if not current():
                    raise ValueError("plant snapshot context changed")
                await self.send(i, 4, payload)

    async def send_state(self, i):
        t = self.bindings[self.selected[i]]
        s = self.hass.states.get(t.entity_id) if t.entity_id else None
        x = -1
        y = 0
        a = s.attributes if s else {}
        state = s.state if s else "unavailable"

        def number(value, scale=1):
            if (
                isinstance(value, bool)
                or not isinstance(value, (float, int))
                or not math.isfinite(value)
            ):
                return -1
            return max(-32768, min(32767, round(value * scale)))

        if t.profile == "media":
            x = number(a.get("volume_level"), 100)
            y = (
                int(bool(a.get("is_volume_muted")))
                | ((state == "playing") << 1)
                | ((state not in ("off", "unknown", "unavailable")) << 2)
                | ((bool(t.pointer_entity) and a.get("app_id") in t.browser_apps) << 3)
            )
        elif t.profile == "light":
            x = 0 if state == "off" else number(a.get("brightness"), 100 / 255)
            y = number(a.get("color_temp_kelvin"))
        elif t.profile == "climate":
            x = number(a.get("temperature"), 10)
            y = {
                "off": 0,
                "heat": 1,
                "cool": 2,
                "auto": 3,
                "heat_cool": 3,
                "fan_only": 4,
                "dry": 5,
            }.get(state, 0)
        elif t.profile == "plants":
            self.schedule_plants(i, t, self.plants(t))
            return
        elif t.profile == "vacuum":
            x = number(a.get("battery_level"))
            y = {
                "idle": 0,
                "cleaning": 1,
                "returning": 2,
                "docked": 3,
                "paused": 4,
            }.get(state, 0)
        await self.control(i, 24, x, y, slot=t.slot)

    @callback
    def on_state(self, event):
        eid = event.data.get("entity_id")
        for i, slot in self.selected.items():
            t = self.bindings[slot]
            plant_ids = (
                {
                    value
                    for values in self.config.get("plant_sensors", {}).values()
                    for value in values.values()
                }
                if t.profile == "plants"
                else set()
            )
            if (
                t.entity_id != eid and eid not in plant_ids
            ) or i not in self.gate.devices:
                continue
            if i in self.status_handles:
                self.status_handles[i].cancel()
            self.status_handles[i] = asyncio.get_running_loop().call_later(
                0.15, self._schedule_state, i
            )

    def _schedule_state(self, i):
        self.status_handles.pop(i, None)
        if not self.closed:
            self.spawn(self._safe_state(i))

    async def _safe_state(self, i):
        try:
            await self.send_state(i)
        except Exception:
            self.diagnostic(i, "state_delivery_failed")

    async def replace_scene(self, candidate, expected):
        async with self.scene_lock, self.persist_lock:
            proposed = scene.SceneStore(self.scene.snapshot())
            new = proposed.replace(candidate, expected)
            if any(t.object_id not in proposed.objects for t in self.bindings.values()):
                raise ValueError("scene removed a configured target")
            # Save before publishing; disk failure leaves the previous resource active.
            saved = self.snapshot()
            saved["scene"] = new
            await self.storage.async_save(saved)
            self.scene = proposed
            self.calibrations.clear()
            self.positions.clear()
            self.candidates.clear()
            self.hass.bus.async_fire(
                "spatial_scene_changed",
                {"scene_id": new["scene_id"], "revision": new["revision"]},
            )
        for i in self.gate.devices:
            try:
                await self.sync(i)
            except Exception:
                self.diagnostic(i, "scene_delivery_failed")
        return new

    def set_position(self, i, position, frame_id, accuracy_m, valid_for_s):
        i = i.lower()
        p = scene._vector(position, (3,))
        accuracy = scene._number(accuracy_m, True)
        if (
            i not in self.remotes
            or frame_id not in self.scene.frames
            or not 0 < valid_for_s <= 60
        ):
            raise ValueError("position input")
        self.positions[i] = (p, frame_id, accuracy, time.monotonic() + valid_for_s)

    def calibrate(self, i, slot):
        i = i.lower()
        pose = self.last_pose.get(i)
        position = self.positions.get(i)
        if (
            not pose
            or pose["quality"] == 0
            or not pose.get("orientation_epoch")
            or time.monotonic() - pose["received"] > 1
            or not position
            or position[3] < time.monotonic()
            or position[2] > .25
        ):
            raise ValueError("fresh pose and independent position required")
        t = self.bindings.get(slot)
        if t is None:
            raise ValueError("target slot")
        m = self.scene.objects[t.object_id].get("metric")
        if not m or len(m["position_m"]) != 3:
            raise ValueError("known XYZ target required")
        target = self.scene.transform(m["position_m"], m["frame_id"], position[1])
        source = scene.mv(scene.rotation(pose["quaternion"]), (0, 1, 0))
        # Gravity already fixes tilt in the handset. One known target supplies
        # yaw, not a full 3D rotation. Reject incompatible pitch rather than
        # rotating the gravity vertical to force a one-ray fit.
        root = self.scene.root_frame_id
        up = scene.sub(self.scene.transform((0, 0, 1), root, position[1]),
                       self.scene.transform((0, 0, 0), root, position[1]))
        if math.hypot(*scene.sub(up, (0, 0, 1))) > 1e-6:
            raise ValueError("heading calibration requires a Z-up position frame")
        if position[1] != root or m["frame_id"] != root:
            raise ValueError("automatic pointing requires the common root Z-up frame")
        direction = scene.sub(target, position[0])
        length = math.hypot(*direction)
        if length < .1:
            raise ValueError("calibration target is too close")
        horizontal_distance = math.hypot(*direction[:2])
        geometry_error = position[2] + m["accuracy_m"]
        calibration_accuracy = math.degrees(math.asin(min(1., geometry_error/max(horizontal_distance, 1e-9))))
        if calibration_accuracy > 3:
            raise ValueError("calibration geometry is too uncertain")
        direction = tuple(v/length for v in direction)
        if min(math.hypot(*source[:2]), math.hypot(*direction[:2])) < .15:
            raise ValueError("near-vertical target cannot calibrate yaw")
        pitch_error = abs(math.asin(max(-1, min(1, source[2])))
                          - math.asin(max(-1, min(1, direction[2]))))
        if pitch_error > math.radians(6):
            raise ValueError("calibration pitch disagrees with measured target")
        yaw = math.atan2(direction[1], direction[0])-math.atan2(source[1], source[0])
        q = (math.cos(yaw/2), 0., 0., math.sin(yaw/2))
        self.calibrations[i] = {
            "q": q,
            "session": pose["session"],
            "orientation_epoch": pose["orientation_epoch"],
            "frame_id": position[1],
            "accuracy_deg": calibration_accuracy,
            "expires": time.monotonic() + 120,
        }

    def pose(self, i, pose):
        session = self.gate.devices.get(i, {}).get("session")
        if pose["session"] != session:
            raise ValueError("pose session")
        key = (i, session)
        if pose["sequence"] <= self.pose_sequence.get(key, -1):
            raise ValueError("old pose")
        epoch = pose.get("orientation_epoch")
        if type(epoch) is not int or not 1 <= epoch <= 0xFFFFFFFF:
            raise ValueError("orientation epoch required")
        previous = self.last_pose.get(i)
        same_boot = previous and previous["session"] == session
        if same_boot and epoch < previous["orientation_epoch"]:
            raise ValueError("old orientation epoch")
        epoch_changed = same_boot and epoch != previous["orientation_epoch"]
        self.pose_sequence[key] = pose["sequence"]
        pose["received"] = time.monotonic()
        self.last_pose[i] = pose
        if pose["quality"] == 0 or epoch_changed:
            self.calibrations.pop(i, None)
            self.candidates.pop(i, None)
            self.pending_selection.pop(i, None)
            self.diagnostic(i, "orientation_continuity_lost")
            return
        if not self.config.get("automatic_pointing", False):
            return
        position = self.positions.get(i)
        cal = self.calibrations.get(i)
        now = time.monotonic()
        if (not position or position[3] < now or position[2] > 0.25
                or position[1] != self.scene.root_frame_id):
            return
        if (
            not cal
            or cal["session"] != session
            or cal.get("orientation_epoch") != epoch
            or cal["expires"] < now
            or cal["frame_id"] != position[1]
        ):
            return
        d = scene.forward_vector(pose["quaternion"], pose["quality"], cal["q"])
        found = self.scene.nearby(
            position[0], 12, position[1], direction=d, half_angle_deg=15
        )
        slots = {t.object_id: t.slot for t in self.bindings.values()}
        found = sorted(
            (r for r in found if r["id"] in slots
             and self.scene.objects[r["id"]]["metric"]["frame_id"] == position[1]),
            key=lambda r: r["angle_deg"]
        )
        if not found:
            return
        best = found[0]
        uncertainty = math.degrees(
            math.asin(min(1., (position[2] + best["accuracy_m"])/max(best["distance_m"], .01)))
        ) + cal.get("accuracy_deg", 0.)
        if uncertainty > 6 or (
            len(found) > 1
            and found[1]["angle_deg"] - best["angle_deg"] < max(3, 2 * uncertainty)
        ):
            return
        slot = slots[best["id"]]
        old = self.candidates.get(i)
        if not old or old[0] != slot:
            self.candidates[i] = (slot, now)
            return
        if now - old[1] < 0.2 or self.selected[i] == slot:
            return
        pending = self.pending_selection.get(i)
        if pending and pending["slot"] == slot and now - pending["sent"] < 0.5:
            return
        pending = {"slot": slot, "sent": now}
        self.pending_selection[i] = pending
        self.spawn(self._select_remote(i, slot, cal, pose, position, pending))

    async def _select_remote(self, i, slot, calibration, pose, position, pending):
        # Device uptime starts at acquisition, before host receipt. Basing this
        # deadline on receipt therefore expires early by the uplink latency;
        # it can never extend the captured independent position's lifetime.
        deadline = min(position[3], calibration["expires"], pose["received"]+.1)
        ttl_ms = math.floor((deadline-pose["received"])*1000)

        def valid():
            return (
                ttl_ms > 0
                and self.pending_selection.get(i) is pending
                and self.calibrations.get(i) is calibration
                and self.last_pose.get(i) is pose
                and self.positions.get(i) is position
                and deadline > time.monotonic()
                and pose["quality"] > 0
                and calibration["orientation_epoch"] == pose["orientation_epoch"]
                and position[2] <= .25 and position[1] == calibration["frame_id"]
            )

        def signed16(value):
            value &= 0xffff
            return value if value < 0x8000 else value-0x10000

        try:
            epoch = pose["orientation_epoch"]
            await self.control(i, 21, signed16(epoch), signed16(epoch >> 16), slot=slot,
                               session=pose["session"], guard=valid, ttl_ms=ttl_ms,
                               uptime_ms=pose["uptime_ms"])
        except Exception:
            if self.pending_selection.get(i) is pending:
                self.pending_selection.pop(i, None)
            self.diagnostic(i, "target_delivery_failed")
