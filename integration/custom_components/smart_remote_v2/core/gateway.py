"""Pure command routing and bounded per-paired-device session state."""

from dataclasses import dataclass, field
import copy
import math
import re
from .wire import ACTION_NAMES, Packet


@dataclass(frozen=True)
class Binding:
    slot: int
    object_id: str
    profile: str
    entity_id: str | None
    label: str = ""
    capabilities: int = 0
    overrides: dict = field(default_factory=dict)
    presets: tuple = ((255, 160, 80), (255, 70, 70), (70, 120, 255), (150, 70, 255))
    volume_step: float = 0.02
    pointer_entity: str | None = None
    navigation_entity: str | None = None
    browser_apps: tuple = ()

    def __post_init__(self):
        if (
            type(self.slot) != int
            or not 1 <= self.slot <= 65535
            or self.profile
            not in ("utility", "media", "climate", "light", "plants", "vacuum")
        ):
            raise ValueError("binding")
        if not self.object_id or not isinstance(self.object_id, str):
            raise ValueError("object identity")
        if self.entity_id is not None and not re.fullmatch(
            r"[a-z_]+\.[a-z0-9_]+", self.entity_id
        ):
            raise ValueError("entity_id")
        if not math.isfinite(self.volume_step) or not 0 < self.volume_step <= 0.1:
            raise ValueError("volume step")
        if type(self.capabilities) != int or not 0 <= self.capabilities <= 2047:
            raise ValueError("capabilities")
        if self.navigation_entity is not None and not re.fullmatch(
            r"remote\.[a-z0-9_]+", self.navigation_entity
        ):
            raise ValueError("navigation entity")


@dataclass(frozen=True)
class Action:
    domain: str = ""
    service: str = ""
    data: dict = field(default_factory=dict)
    event: str | None = None


def _numeric(value, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
    ):
        raise ValueError("missing/invalid " + name)
    return float(value)


def route(t: Binding, action: int, x: int, y: int, state: dict) -> Action | None:
    if not (1 <= action <= 21 or action == 26):
        raise ValueError("unsupported action")
    name = ACTION_NAMES[action]
    if t.profile == "plants":
        if action in (5, 16, 26) and not t.capabilities & (1 << 9):
            raise ValueError("target capability disabled")
        if action == 26:
            if x not in (-1, 1) or y != 0:
                raise ValueError("text page direction")
            return Action(event="plant_page", data={"delta": x})
        if action in (5, 16):
            return Action(event="plant_info", data={"object_id": t.object_id})
        if action == 21:
            return None
        raise ValueError("plants are read-only")
    if action == 21:
        return None
    if action == 26:
        raise ValueError("only plant lists expose pages")
    bit = {
        1: 1,
        2: 1,
        3: 1,
        4: 1,
        5: 1,
        6: 1,
        7: 0,
        8: 4,
        9: 4,
        10: 2,
        11: (1 if t.profile == "climate" else 3),
        12: 3,
        13: 7,
        14: 5,
        15: 6,
        16: 9,
        17: 8,
        18: 8,
        19: 8,
        20: 1,
    }[action]
    if not t.capabilities & (1 << bit):
        raise ValueError("target capability disabled")
    if name in t.overrides:
        v = copy.deepcopy(t.overrides[name])
        if (
            set(v) - {"domain", "service", "data"}
            or not re.fullmatch(r"[a-z_]+", v.get("domain", ""))
            or not re.fullmatch(r"[a-z_]+", v.get("service", ""))
        ):
            raise ValueError("invalid service override")
        return Action(v["domain"], v["service"], v.get("data", {}))
    if action in (8, 9):
        return Action(
            event="voice_start" if action == 8 else "voice_stop",
            data={"object_id": t.object_id},
        )
    if action in (17, 18, 19, 20):
        if action == 20 and t.navigation_entity:
            delta = y if y else x
            if delta == 0:
                return None
            command = (
                ("DPAD_DOWN" if delta > 0 else "DPAD_UP")
                if y
                else ("DPAD_RIGHT" if delta > 0 else "DPAD_LEFT")
            )
            return Action(
                "remote",
                "send_command",
                {
                    "entity_id": t.navigation_entity,
                    "command": command,
                    "num_repeats": min(abs(delta), 10),
                    "delay_secs": 0.05,
                },
            )
        if not t.pointer_entity:
            raise ValueError("no pointer endpoint configured")
        return Action(
            event="pointer",
            data={"endpoint": t.pointer_entity, "action": name, "x": x, "y": y},
        )
    if action == 16:
        return Action(event="info", data={"object_id": t.object_id})
    if action in (1, 2, 3, 4, 5, 6) and t.profile == "media" and t.navigation_entity:
        return Action(
            "remote",
            "send_command",
            {
                "entity_id": t.navigation_entity,
                "command": {
                    1: "DPAD_UP",
                    2: "DPAD_DOWN",
                    3: "DPAD_LEFT",
                    4: "DPAD_RIGHT",
                    5: "DPAD_CENTER",
                    6: "BACK",
                }[action],
            },
        )
    entity = t.entity_id
    if not entity:
        raise ValueError("target has no entity binding")
    current = state.get("state", "unavailable")
    attrs = state.get("attributes", {})
    if current in ("unknown", "unavailable", None):
        raise ValueError("target state unavailable")
    domain = {
        "media": "media_player",
        "climate": "climate",
        "light": "light",
        "vacuum": "vacuum",
    }.get(t.profile)
    if domain is None:
        raise ValueError("explicit action binding required")
    data = {"entity_id": entity}
    if action == 7:
        if t.profile == "vacuum":
            raise ValueError(
                "vacuum power has no implicit meaning; configure explicit action"
            )
        return Action(domain, "turn_on" if current == "off" else "turn_off", data)
    if action == 10 and t.profile == "media":
        return Action(domain, "media_play_pause", data)
    if action == 11 and t.profile == "media":
        old = _numeric(attrs.get("volume_level"), "volume_level")
        if not -10 <= x <= 10 or not 0 <= old <= 1:
            raise ValueError("volume bounds")
        return Action(
            domain,
            "volume_set",
            dict(data, volume_level=min(1, max(0, old + x * t.volume_step))),
        )
    if action == 12 and t.profile == "media":
        if x not in (0, 1):
            raise ValueError("explicit mute")
        return Action(domain, "volume_mute", dict(data, is_volume_muted=bool(x)))
    if action == 13 and t.profile == "light":
        old = 0 if current == "off" else _numeric(attrs.get("brightness"), "brightness")
        if not -100 <= x <= 100 or not 0 <= old <= 255:
            raise ValueError("brightness bounds")
        return Action(
            domain,
            "turn_on",
            dict(data, brightness_pct=round(min(100, max(0, old * 100 / 255 + x)))),
        )
    if action == 14 and t.profile == "light":
        old = _numeric(attrs.get("color_temp_kelvin"), "color temperature")
        lo = _numeric(attrs.get("min_color_temp_kelvin"), "min color temperature")
        hi = _numeric(attrs.get("max_color_temp_kelvin"), "max color temperature")
        if lo <= 0 or hi < lo or not -2000 <= x <= 2000:
            raise ValueError("temperature bounds")
        return Action(
            domain,
            "turn_on",
            dict(data, color_temp_kelvin=round(min(hi, max(lo, old + x)))),
        )
    if action == 15 and t.profile == "light":
        if not 0 <= x < 4 or len(t.presets) != 4:
            raise ValueError("color preset")
        preset = t.presets[x]
        if isinstance(preset, int) and 1000 <= preset <= 20000:
            return Action(domain, "turn_on", dict(data, color_temp_kelvin=preset))
        if (
            not isinstance(preset, (list, tuple))
            or len(preset) != 3
            or any(type(c) != int or not 0 <= c <= 255 for c in preset)
        ):
            raise ValueError("RGB preset")
        return Action(domain, "turn_on", dict(data, rgb_color=list(preset)))
    if action in (1, 2, 11) and t.profile == "climate":
        old = _numeric(attrs.get("temperature"), "setpoint")
        step = _numeric(attrs.get("target_temp_step", 0.5), "step")
        lo = _numeric(attrs.get("min_temp", 16), "minimum")
        hi = _numeric(attrs.get("max_temp", 30), "maximum")
        delta = 1 if action == 1 else -1 if action == 2 else x
        if not 0 < step <= 5 or hi < lo or abs(delta) > 10:
            raise ValueError("climate bounds")
        return Action(
            domain,
            "set_temperature",
            dict(data, temperature=min(hi, max(lo, old + delta * step))),
        )
    if action == 5 and t.profile == "vacuum":
        return Action(event="vacuum_info", data={"entity_id": entity})
    raise ValueError("action needs a configured endpoint binding")


class SessionGate:
    """No duplicate side effects. Retention capacity fails closed, never silently evicts."""

    def __init__(self, paired: set[str], saved: dict | None = None):
        self.paired = {x.lower() for x in paired}
        self.devices = {}
        if len(self.paired) > 32:
            raise ValueError("paired device limit")
        if saved:
            for ieee, v in saved.items():
                if ieee in self.paired and isinstance(v, dict):
                    active = v.get("session")
                    last = v.get("last", 0)
                    retired = v.get("retired", [])
                    if (
                        type(active) == int
                        and 0 < active <= 0xFFFFFFFF
                        and type(last) == int
                        and 0 <= last <= 0xFFFFFFFF
                        and isinstance(retired, list)
                        and len(retired) <= 256
                        and all(type(x) == int and 0 < x <= 0xFFFFFFFF for x in retired)
                    ):
                        self.devices[ieee] = {
                            "session": active,
                            "last": last,
                            "retired": list(retired),
                        }

    def export(self):
        return copy.deepcopy(self.devices)

    def admit(self, ieee: str, p: Packet, received_at: float, now: float, *, matched_voice_release=False) -> str:
        ieee = ieee.lower()
        if ieee not in self.paired:
            return "unpaired"
        if (
            not all(math.isfinite(v) for v in (received_at, now))
            or now < received_at
            or not 1 <= p.ttl_ms <= 10000
            or ((now - received_at) * 1000 > p.ttl_ms
                and not (matched_voice_release and p.kind == 1 and p.action == 9))
        ):
            return "expired"
        d = self.devices.get(ieee)
        hello = (
            p.kind == 4
            and p.action == 24
            and p.x == 1
            and p.y == 0
            and p.sequence == 0
            and p.scene_revision == 0
            and p.target_slot == 0
            and p.flags == 0
        )
        if hello:
            if d and p.session in d["retired"]:
                return "retired_session"
            if d and p.session != d["session"]:
                if len(d["retired"]) >= 256:
                    return "session_capacity"
                d["retired"].append(d["session"])
                d["session"] = p.session
                d["last"] = 0
            elif not d:
                self.devices[ieee] = {"session": p.session, "last": 0, "retired": []}
            return "hello"
        selection = (
            p.kind == 4
            and p.action == 24
            and p.x == 2
            and p.y == 0
            and p.target_slot > 0
            and p.scene_revision > 0
            and p.sequence > 0
            and p.flags == 0
        )
        if p.kind != 1 and not selection:
            return "unexpected_telemetry"
        if not d or d["session"] != p.session:
            return "unknown_session"
        if p.sequence <= d["last"]:
            return "duplicate_or_old"
        d["last"] = p.sequence
        return "selection" if selection else "accepted"


class PendingState:
    """Accumulate relative inputs while authoritative state updates are in flight.

    Unexpected external changes win; known intermediate acknowledgements do not
    erase a later requested value. Expiry bounds optimism when a device is silent.
    """

    def __init__(self, lifetime_s=2.0):
        self.pending = {}
        self.lifetime_s = lifetime_s

    @staticmethod
    def _close(a, b, field):
        tolerance = (
            1.1
            if field == "brightness"
            else 0.005
            if field == "volume_level"
            else 0.001
        )
        return (
            isinstance(a, (int, float))
            and isinstance(b, (int, float))
            and abs(a - b) <= tolerance
        )

    def snapshot(self, entity, state, now):
        result = copy.deepcopy(state)
        attrs = result.setdefault("attributes", {})
        for key, p in list(self.pending.items()):
            if key[0] != entity:
                continue
            field = key[1]
            actual = (
                0
                if field == "brightness" and state.get("state") == "off"
                else attrs.get(field)
            )
            matched_latest = self._close(actual, p["values"][-1], field)
            known = self._close(actual, p["base"], field) or any(
                self._close(actual, v, field) for v in p["values"]
            )
            if now >= p["expires"] or matched_latest or not known:
                self.pending.pop(key, None)
                continue
            attrs[field] = p["values"][-1]
            if field == "brightness":
                result["state"] = "on" if p["values"][-1] > 0 else "off"
        return result

    def record(self, entity, action, actual_state, now):
        field = value = None
        for name, attribute, scale in [
            ("volume_level", "volume_level", 1),
            ("brightness_pct", "brightness", 2.55),
            ("color_temp_kelvin", "color_temp_kelvin", 1),
            ("temperature", "temperature", 1),
        ]:
            if name in action.data:
                field = attribute
                value = action.data[name] * scale
                break
        if field is None:
            return
        key = (entity, field)
        old = self.pending.get(key)
        values = (old["values"] if old else []) + [value]
        base = (
            0
            if field == "brightness" and actual_state.get("state") == "off"
            else actual_state.get("attributes", {}).get(field)
        )
        self.pending[key] = {
            "base": old["base"] if old else base,
            "values": values[-32:],
            "expires": now + self.lifetime_s,
        }
