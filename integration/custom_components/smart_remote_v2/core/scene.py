"""Universal, lossless scene resource compatible with spatial-fusion scene v1.

Pure Python transforms keep the HA scene provider independent of SciPy.
Unknown extensions are retained; projection() emits the strict public schema.
"""

import copy
import math

ROOT_FIELDS = {
    "schema_version",
    "scene_id",
    "revision",
    "units",
    "root_frame_id",
    "synthetic",
    "frames",
    "objects",
    "schematic",
}
FRAME_FIELDS = {
    "id",
    "parent_id",
    "translation_m",
    "quaternion_wxyz",
    "accuracy_m",
    "orientation_accuracy_rad",
    "provenance",
}
OBJECT_FIELDS = {"id", "kind", "label", "capabilities", "metric"}
METRIC_FIELDS = {
    "frame_id",
    "position_m",
    "accuracy_m",
    "provenance",
    "quaternion_wxyz",
    "dimensions_m",
    "aim_points",
}
PROVENANCE_FIELDS = {"method", "source_id", "timestamp", "clock_id"}
LAYOUT_FIELDS = {"x", "y", "width", "height", "rotation_deg"}


class RevisionConflict(ValueError):
    pass


def _number(x, nonnegative=False):
    if (
        isinstance(x, bool)
        or not isinstance(x, (int, float))
        or not math.isfinite(x)
        or (nonnegative and x < 0)
    ):
        raise ValueError("finite metric number required")
    return float(x)


def _id(x):
    if (
        not isinstance(x, str)
        or not x.strip()
        or len(x) > 256
        or any(ord(c) < 32 for c in x)
    ):
        raise ValueError("nonempty identifier/label required")
    return x


def _vector(x, sizes=(2, 3)):
    if not isinstance(x, (list, tuple)) or len(x) not in sizes:
        raise ValueError("vector dimension")
    return tuple(_number(v) for v in x)


def rotation(q):
    w, x, y, z = _vector(q, (4,))
    if abs(math.hypot(w, x, y, z) - 1) > 1e-6:
        raise ValueError("unit quaternion required")
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )


def mv(a, v):
    return tuple(sum(a[i][j] * v[j] for j in range(3)) for i in range(3))


def mm(a, b):
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
        for i in range(3)
    )


def transpose(a):
    return tuple(zip(*a))


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def forward_vector(quaternion, quality, calibration=None):
    if quality not in (1, 2):
        raise ValueError("orientation quality unavailable")
    if quality == 1 and calibration is None:
        raise ValueError("relative heading needs explicit calibration")
    result = mv(rotation(quaternion), (0, 1, 0))
    return mv(rotation(calibration), result) if calibration is not None else result


def align_quaternion(source, target):
    a = _vector(source, (3,))
    b = _vector(target, (3,))
    na = math.hypot(*a)
    nb = math.hypot(*b)
    if na < 1e-9 or nb < 1e-9:
        raise ValueError("zero alignment direction")
    a = tuple(x / na for x in a)
    b = tuple(x / nb for x in b)
    dot = sum(x * y for x, y in zip(a, b))
    if dot < -0.999999:
        axis = (1, 0, 0) if abs(a[0]) < 0.8 else (0, 0, 1)
        cross = (
            a[1] * axis[2] - a[2] * axis[1],
            a[2] * axis[0] - a[0] * axis[2],
            a[0] * axis[1] - a[1] * axis[0],
        )
        n = math.hypot(*cross)
        return (0, *(x / n for x in cross))
    cross = (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )
    q = (1 + dot, *cross)
    n = math.hypot(*q)
    return tuple(x / n for x in q)


def _provenance(v):
    if not isinstance(v, dict):
        raise ValueError("provenance required")
    for k in ("method", "source_id", "clock_id"):
        _id(v.get(k))
    _number(v.get("timestamp"), True)


class SceneStore:
    def __init__(self, raw):
        self._data = copy.deepcopy(raw)
        self._validate()
        self._transforms = {}

    def _validate(self):
        d = self._data
        if (
            not isinstance(d, dict)
            or d.get("schema_version") != 1
            or d.get("units") != "m"
        ):
            raise ValueError("scene schema/units")
        _id(d.get("scene_id"))
        _id(d.get("root_frame_id"))
        if "synthetic" in d and type(d["synthetic"]) is not bool:
            raise ValueError("synthetic flag must be boolean")
        if type(d.get("revision")) != int or not 0 <= d["revision"] < 0xFFFFFFFF:
            raise ValueError("scene revision")
        frames = d.get("frames")
        objects = d.get("objects")
        if (
            not isinstance(frames, list)
            or not 1 <= len(frames) <= 128
            or not isinstance(objects, list)
            or len(objects) > 2048
        ):
            raise ValueError("scene bounds")
        self.frames = {}
        self.objects = {}
        for f in frames:
            if not isinstance(f, dict):
                raise ValueError("frame record")
            fid = _id(f.get("id"))
            if fid in self.frames:
                raise ValueError("duplicate frame")
            _vector(f.get("translation_m"), (3,))
            rotation(f.get("quaternion_wxyz"))
            _number(f.get("accuracy_m"), True)
            _provenance(f.get("provenance"))
            if "orientation_accuracy_rad" in f:
                _number(f["orientation_accuracy_rad"], True)
            self.frames[fid] = f
        root = self.frames.get(d["root_frame_id"])
        if (
            not root
            or root.get("parent_id") is not None
            or root["translation_m"] != [0, 0, 0]
            or root["quaternion_wxyz"] != [1, 0, 0, 0]
        ):
            raise ValueError("identity root frame required")
        for fid in self.frames:
            seen = set()
            cur = fid
            while cur != d["root_frame_id"]:
                if cur in seen or cur not in self.frames or len(seen) > 64:
                    raise ValueError("invalid frame hierarchy")
                seen.add(cur)
                cur = self.frames[cur].get("parent_id")
        for o in objects:
            if not isinstance(o, dict):
                raise ValueError("object record")
            oid = _id(o.get("id"))
            if oid in self.objects:
                raise ValueError("duplicate object")
            _id(o.get("kind"))
            _id(o.get("label"))
            caps = o.get("capabilities")
            if not isinstance(caps, list) or len(caps) > 64:
                raise ValueError("object capabilities")
            for cap in caps:
                _id(cap)
            if len(set(caps)) != len(caps):
                raise ValueError("duplicate capability")
            if "metric" in o:
                m = o["metric"]
                if not isinstance(m, dict) or m.get("frame_id") not in self.frames:
                    raise ValueError("metric frame")
                pos = _vector(m.get("position_m"))
                _number(m.get("accuracy_m"), True)
                _provenance(m.get("provenance"))
                if "quaternion_wxyz" in m:
                    rotation(m["quaternion_wxyz"])
                if "dimensions_m" in m:
                    dims = _vector(m["dimensions_m"], (len(pos),))
                    if any(v < 0 for v in dims):
                        raise ValueError("negative dimensions")
                aims = m.get("aim_points", [])
                if not isinstance(aims, list) or len(aims) > 64:
                    raise ValueError("aim points")
                ids = set()
                for a in aims:
                    aid = _id(a.get("id"))
                    _vector(a.get("position_m"), (len(pos),))
                    if aid in ids:
                        raise ValueError("duplicate aim point")
                    ids.add(aid)
            self.objects[oid] = o
        layout = d.get("schematic", {})
        if not isinstance(layout, dict) or set(layout) - set(self.objects):
            raise ValueError("schematic references")
        for entry in layout.values():
            if not isinstance(entry, dict):
                raise ValueError("schematic record")
            for k in ("x", "y", "width", "height"):
                _number(entry.get(k), k in ("width", "height"))
            if "rotation_deg" in entry:
                _number(entry["rotation_deg"])

    @property
    def revision(self):
        return self._data["revision"]

    @property
    def root_frame_id(self):
        return self._data["root_frame_id"]

    def snapshot(self):
        return copy.deepcopy(self._data)

    def projection(self):
        d = {k: copy.deepcopy(v) for k, v in self._data.items() if k in ROOT_FIELDS}
        d["frames"] = [
            {k: v for k, v in f.items() if k in FRAME_FIELDS} for f in d["frames"]
        ]
        for f in d["frames"]:
            f["provenance"] = {
                k: v for k, v in f["provenance"].items() if k in PROVENANCE_FIELDS
            }
        d["objects"] = [
            {k: v for k, v in o.items() if k in OBJECT_FIELDS} for o in d["objects"]
        ]
        for o in d["objects"]:
            if "metric" in o:
                o["metric"] = {
                    k: v for k, v in o["metric"].items() if k in METRIC_FIELDS
                }
                m = o["metric"]
                m["provenance"] = {
                    k: v for k, v in m["provenance"].items() if k in PROVENANCE_FIELDS
                }
                if "aim_points" in m:
                    m["aim_points"] = [
                        {k: v for k, v in p.items() if k in {"id", "position_m"}}
                        for p in m["aim_points"]
                    ]
        d["schematic"] = {
            oid: {k: v for k, v in value.items() if k in LAYOUT_FIELDS}
            for oid, value in d.get("schematic", {}).items()
        }
        return d

    def replace(self, candidate, expected_revision):
        if type(expected_revision) != int or expected_revision != self.revision:
            raise RevisionConflict("scene changed; reload before saving")
        d = copy.deepcopy(candidate)
        if (
            d.get("revision") != expected_revision
            or d.get("scene_id") != self._data["scene_id"]
        ):
            raise RevisionConflict("candidate identity/revision mismatch")
        # Preserve editor-owned extension data omitted by a normalized API client.
        for k, v in self._data.items():
            if k not in ROOT_FIELDS:
                d.setdefault(k, copy.deepcopy(v))
        for key, fields in (("frames", FRAME_FIELDS), ("objects", OBJECT_FIELDS)):
            old = {x["id"]: x for x in self._data[key]}
            for obj in d.get(key, []):
                previous = old.get(obj.get("id"), {})
                for k, v in previous.items():
                    if k not in fields:
                        obj.setdefault(k, copy.deepcopy(v))
                if key == "frames":
                    for k, v in previous.get("provenance", {}).items():
                        if k not in PROVENANCE_FIELDS:
                            obj.get("provenance", {}).setdefault(k, copy.deepcopy(v))
                if key == "objects" and "metric" in obj:
                    for k, v in previous.get("metric", {}).items():
                        if k not in METRIC_FIELDS:
                            obj["metric"].setdefault(k, copy.deepcopy(v))
                    for k, v in (
                        previous.get("metric", {}).get("provenance", {}).items()
                    ):
                        if k not in PROVENANCE_FIELDS:
                            obj["metric"].get("provenance", {}).setdefault(
                                k, copy.deepcopy(v)
                            )
                    old_aims = {
                        a["id"]: a
                        for a in previous.get("metric", {}).get("aim_points", [])
                    }
                    for a in obj["metric"].get("aim_points", []):
                        for k, v in old_aims.get(a.get("id"), {}).items():
                            if k not in {"id", "position_m"}:
                                a.setdefault(k, copy.deepcopy(v))
        for oid, layout in d.get("schematic", {}).items():
            for k, v in self._data.get("schematic", {}).get(oid, {}).items():
                if k not in LAYOUT_FIELDS:
                    layout.setdefault(k, copy.deepcopy(v))
        d["revision"] = expected_revision + 1
        new = SceneStore(d)
        self._data = new._data
        self.frames = new.frames
        self.objects = new.objects
        self._transforms = {}
        return self.snapshot()

    def _world(self, fid):
        if fid not in self.frames:
            raise ValueError("unknown frame")
        if fid in self._transforms:
            return self._transforms[fid]
        f = self.frames[fid]
        r = rotation(f["quaternion_wxyz"])
        t = tuple(f["translation_m"])
        if f["parent_id"] is not None:
            pr, pt = self._world(f["parent_id"])
            t = add(mv(pr, t), pt)
            r = mm(pr, r)
        self._transforms[fid] = (r, t)
        return r, t

    def transform(self, point, from_frame, to_frame):
        p = _vector(point)
        rs, ts = self._world(from_frame)
        rt, tt = self._world(to_frame)
        inv = transpose(rt)
        r = mm(inv, rs)
        t = mv(inv, sub(ts, tt))
        if len(p) == 2 and (abs(r[0][2]) > 1e-9 or abs(r[1][2]) > 1e-9):
            raise ValueError("unknown height mixes into XY")
        result = add(mv(r, (*p, 0) if len(p) == 2 else p), t)
        return result[: len(p)]

    def nearby(
        self, origin, radius, frame_id, kind=None, direction=None, half_angle_deg=180
    ):
        p = _vector(origin)
        radius = _number(radius, True)
        if frame_id not in self.frames or not 0 <= half_angle_deg <= 180:
            raise ValueError("query frame/cone")
        d = None
        if direction is not None:
            d = _vector(direction, (len(p),))
            n = math.hypot(*d)
            if n < 1e-9:
                raise ValueError("zero direction")
            d = tuple(x / n for x in d)
        result = []
        for o in self.objects.values():
            if kind is not None and o["kind"] != kind:
                continue
            m = o.get("metric")
            if not m or len(m["position_m"]) < len(p):
                continue
            try:
                pos = self.transform(m["position_m"], m["frame_id"], frame_id)[: len(p)]
            except ValueError:
                continue
            delta = sub(pos, p)
            distance = math.hypot(*delta)
            if distance > radius:
                continue
            angle = (
                0
                if distance < 1e-9 or d is None
                else math.degrees(
                    math.acos(
                        min(1, max(-1, sum(x * y for x, y in zip(d, delta)) / distance))
                    )
                )
            )
            if angle <= half_angle_deg:
                result.append(
                    {
                        "id": o["id"],
                        "label": o["label"],
                        "distance_m": distance,
                        "angle_deg": angle,
                        "position_m": list(pos),
                        "accuracy_m": m["accuracy_m"],
                        "provenance": copy.deepcopy(m["provenance"]),
                    }
                )
        return sorted(result, key=lambda x: (x["distance_m"], x["id"]))
