"""Bounded little-endian wire codecs. See protocol/ for transport semantics."""

from dataclasses import dataclass
import math
import struct
import zlib

PACKET = struct.Struct("<BBIIIHBBhhHI")
MANIFEST = struct.Struct("<BBIIHBBHIB")
TEXT = struct.Struct("<BIIHIBBB")
POSE = struct.Struct("<BBIII4fBI")
ACTION_NAMES = (
    "",
    "up",
    "down",
    "left",
    "right",
    "ok",
    "back",
    "power",
    "voice_start",
    "voice_stop",
    "play_pause",
    "volume_step",
    "mute",
    "brightness_step",
    "temperature_step",
    "color_preset",
    "info",
    "pointer_delta",
    "pointer_click",
    "pointer_context",
    "scroll",
    "target_select",
    "find",
    "find_stop",
    "state",
    "scene_sync",
    "text_page",
)


@dataclass(frozen=True)
class Packet:
    version: int
    kind: int
    session: int
    sequence: int
    scene_revision: int
    target_slot: int
    action: int
    flags: int
    x: int
    y: int
    ttl_ms: int
    uptime_ms: int


def encode(p: Packet) -> bytes:
    try:
        data = PACKET.pack(*vars(p).values())
    except (struct.error, TypeError) as e:
        raise ValueError("packet fields out of range") from e
    decode(data)
    return data


def decode(data: bytes, direction: str | None = None) -> Packet:
    if not isinstance(data, (bytes, bytearray)) or len(data) != PACKET.size:
        raise ValueError("packet length")
    p = Packet(*PACKET.unpack(data))
    if p.version != 1 or p.kind not in (1, 2, 3, 4) or p.session == 0:
        raise ValueError("packet version/kind/session")
    if not 1 <= p.action <= 26 or p.flags & ~1 or not 1 <= p.ttl_ms <= 10000:
        raise ValueError("packet action/flags/ttl")
    if direction not in (None, "uplink", "downlink"):
        raise ValueError("direction")
    if direction == "uplink" and p.kind not in (1, 4):
        raise ValueError("uplink kind")
    if direction == "downlink" and p.kind not in (2, 3):
        raise ValueError("downlink kind")
    if p.kind == 1 and (
        (p.action >= 22 and p.action != 26) or p.target_slot == 0 or p.scene_revision == 0 or p.sequence == 0
    ):
        raise ValueError("intent scope")
    if p.kind == 4 and p.action != 24:
        raise ValueError("telemetry action")
    if p.kind == 2 and (p.action != 24 or p.x not in (0, 1, 2)):
        raise ValueError("ack")
    if p.kind == 3 and p.action not in (21, 22, 23, 24, 25):
        raise ValueError("control action")
    if p.action == 26 and (p.x not in (-1, 1) or p.y != 0):
        raise ValueError("text page direction")
    if p.action == 12 and p.x not in (0, 1):
        raise ValueError("explicit mute state")
    if p.action == 15 and not 0 <= p.x <= 3:
        raise ValueError("preset range")
    if p.action == 22 and not 1 <= p.x <= 30:
        raise ValueError("finder duration")
    if p.action == 11 and not -10 <= p.x <= 10:
        raise ValueError("volume step bound")
    if p.action == 13 and not -100 <= p.x <= 100:
        raise ValueError("brightness bound")
    if p.action == 14 and not -2000 <= p.x <= 2000:
        raise ValueError("temperature step bound")
    if p.action in (17, 20) and (abs(p.x) > 2048 or abs(p.y) > 2048):
        raise ValueError("motion bound")
    return p


@dataclass(frozen=True)
class Target:
    slot: int
    profile: int
    capabilities: int
    label: str


def _target_bytes(t: Target) -> bytes:
    if (
        type(t.slot) != int
        or not 1 <= t.slot <= 65535
        or type(t.profile) != int
        or not 0 <= t.profile <= 5
    ):
        raise ValueError("target identity/profile")
    if type(t.capabilities) != int or t.capabilities < 0 or t.capabilities & ~2047:
        raise ValueError("capabilities")
    if (
        not isinstance(t.label, str)
        or not t.label.strip()
        or any(ord(c) < 32 or ord(c) == 127 for c in t.label)
    ):
        raise ValueError("label")
    label = t.label.encode("utf-8")
    if len(label) > 32:
        raise ValueError("label exceeds32 UTF8 bytes")
    return struct.pack("<HBBH", t.slot, t.profile, len(label), t.capabilities) + label


def manifest_crc(entries) -> int:
    rows = sorted(entries, key=lambda x: x.slot)
    if not 1 <= len(rows) <= 16 or len({x.slot for x in rows}) != len(rows):
        raise ValueError("manifest count/duplicates")
    return zlib.crc32(b"".join(_target_bytes(x) for x in rows))


def manifest_frames(session: int, revision: int, entries) -> list[bytes]:
    rows = sorted(entries, key=lambda x: x.slot)
    crc = manifest_crc(rows)
    if not 1 <= session <= 0xFFFFFFFF or not 1 <= revision <= 0xFFFFFFFF:
        raise ValueError("manifest session/revision")

    def frame(op, t=None):
        label = t.label.encode() if t else b""
        return (
            MANIFEST.pack(
                1,
                op,
                session,
                revision,
                t.slot if t else 0,
                len(rows),
                t.profile if t else 0,
                t.capabilities if t else 0,
                crc,
                len(label),
            )
            + label
        )

    return [frame(1)] + [frame(2, t) for t in rows] + [frame(3)]


class ManifestReceiver:
    """Reference receiver, also used to compare firmware behavior in tests."""

    def __init__(self, session: int):
        self.session = session
        self.active = None
        self.pending = None

    def feed(self, data: bytes, now: float):
        if len(data) < MANIFEST.size or not math.isfinite(now):
            raise ValueError("manifest header")
        version, op, session, revision, slot, count, profile, caps, crc, n = (
            MANIFEST.unpack_from(data)
        )
        if (
            version != 1
            or op not in (1, 2, 3, 4)
            or session != self.session
            or revision < 1
            or not 1 <= count <= 16
            or n > 32
            or len(data) != MANIFEST.size + n
        ):
            raise ValueError("manifest fields")
        key = (session, revision, count, crc)
        if op != 2 and (slot or profile or caps or n):
            raise ValueError("transaction control fields")
        if op == 1:
            self.pending = (key, {}, now)
            return None
        if self.pending is None or self.pending[0] != key:
            raise ValueError("no matching transaction")
        if now - self.pending[2] > 10 or now < self.pending[2]:
            self.pending = None
            raise ValueError("transaction expired")
        if op == 4:
            self.pending = None
            return None
        rows = self.pending[1]
        if op == 2:
            try:
                t = Target(slot, profile, caps, data[MANIFEST.size :].decode("utf-8"))
                _target_bytes(t)
            except (UnicodeError, ValueError) as e:
                raise ValueError("manifest entry") from e
            if slot in rows or len(rows) >= count:
                raise ValueError("duplicate/extra entry")
            rows[slot] = t
            return None
        if len(rows) != count or manifest_crc(rows.values()) != crc:
            raise ValueError("incomplete/CRC mismatch")
        self.active = (revision, tuple(rows[k] for k in sorted(rows)))
        self.pending = None
        return self.active


def _utf8_chunks(text: str, limit: int):
    if not isinstance(text, str) or any(ord(c) < 32 and c != "\n" for c in text):
        raise ValueError("status text")
    chunk = ""
    size = 0
    chunks = []
    for c in text:
        n = len(c.encode())
        if size + n > limit:
            chunks.append(chunk)
            chunk = ""
            size = 0
        chunk += c
        size += n
    chunks.append(chunk)
    return chunks


def text_frames(session, revision, slot, serial, text) -> list[bytes]:
    chunks = _utf8_chunks(text, 48)
    if (
        not 1 <= len(chunks) <= 64
        or not 1 <= slot <= 65535
        or not 1 <= session <= 0xFFFFFFFF
        or not 1 <= revision <= 0xFFFFFFFF
        or not 0 <= serial <= 0xFFFFFFFF
    ):
        raise ValueError("status bounds")
    return [
        TEXT.pack(1, session, revision, slot, serial, i, len(chunks), len(s.encode()))
        + s.encode()
        for i, s in enumerate(chunks)
    ]


def decode_text(data: bytes) -> dict:
    if len(data) < TEXT.size:
        raise ValueError("status header")
    version, session, revision, slot, serial, page, count, n = TEXT.unpack_from(data)
    if (
        version != 1
        or not session
        or not revision
        or not slot
        or not 1 <= count <= 64
        or not 0 <= page < count
        or n > 48
        or len(data) != TEXT.size + n
    ):
        raise ValueError("status fields")
    try:
        text = data[TEXT.size :].decode("utf-8")
    except UnicodeError as e:
        raise ValueError("status UTF8") from e
    _utf8_chunks(text, 48)
    return dict(
        session=session,
        revision=revision,
        slot=slot,
        serial=serial,
        page=page,
        count=count,
        text=text,
    )


def decode_pose(data: bytes) -> dict:
    if len(data) != POSE.size:
        raise ValueError("pose length")
    version, kind, session, seq, uptime, *tail = POSE.unpack(data)
    q = tail[:4]
    quality, orientation_epoch = tail[4:]
    if (
        version != 2
        or kind != 5
        or not session
        or not seq
        or not orientation_epoch
        or quality not in (0, 1, 2)
        or not all(math.isfinite(x) for x in q)
        or abs(math.hypot(*q) - 1) > 0.01
    ):
        raise ValueError("pose fields")
    return dict(
        session=session,
        sequence=seq,
        uptime_ms=uptime,
        quaternion=tuple(q),
        quality=quality,
        orientation_epoch=orientation_epoch,
    )
