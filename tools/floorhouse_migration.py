"""Prepare a private FloorHouse migration, without calling HA or changing inputs.

Requires PyYAML. Run on the owner's host: python floorhouse_migration.py dashboard.json NEW_DIR
The output directory must not exist. Review before an authenticated CAS/preflight
and Lovelace save. If source changed, prepare a new migration from the new input.
"""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import uuid

import yaml


def serialized(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def cards(node):
    if isinstance(node, list):
        for child in node:
            yield from cards(child)
    elif isinstance(node, dict):
        if node.get("type") == "custom:floorhouse-card":
            yield node
            return
        for child in node.values():
            yield from cards(child)


def coordinate(obj, key, default=None):
    value = obj.get(key, default)
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("Explicit finite display coordinates required")
    return value


def prepare(dashboard, scene_id=None, now=0):
    rebound = copy.deepcopy(dashboard)
    found = list(cards(rebound))
    if len(found) != 1:
        raise ValueError("Expected exactly one FloorHouse card; select the dashboard explicitly")
    card, = found
    if "scene_id" in card:
        raise ValueError("Already bound; reload and merge the existing scene")
    scene_id = scene_id or "scene:" + uuid.uuid4().hex
    card.setdefault("id", "floorhouse-" + uuid.uuid4().hex)
    card["scene_id"] = scene_id
    # This is an identity coordinate convention, not a physical survey or origin fix.
    frame = {"id": "world", "parent_id": None, "translation_m": [0, 0, 0],
             "quaternion_wxyz": [1, 0, 0, 0], "accuracy_m": 0,
             "provenance": {"method":"coordinate-convention","source_id":"floorhouse-import",
                            "clock_id":"unix","timestamp":now}}
    scene = {"schema_version":1, "scene_id":scene_id, "revision":1, "units":"m",
             "root_frame_id":"world","frames":[frame],"objects":[],"schematic":{}}
    for floor in card.get("floors", []):
        for obj in floor.get("objects", []):
            if "scene_object_id" in obj:
                raise ValueError("Existing binding needs reconciliation")
            oid = "object:" + uuid.uuid4().hex
            obj["scene_object_id"] = oid
            kind = obj["type"]
            label = obj.get("label") or obj.get("title") or kind
            index = len(scene["objects"])+1
            scene["objects"].append({"id":oid,"kind":kind,"label":f"{label} ({index})","capabilities":[]})
            footprint = 1 if kind == "light" else None
            layout = {"source_space": {"card_id": card["id"], "floor_id": floor["id"]},
                      "x":coordinate(obj,"x"), "y":coordinate(obj,"y"),
                      "width":coordinate(obj,"w",footprint), "height":coordinate(obj,"h",footprint)}
            if "rot" in obj:
                layout["rotation_deg"] = coordinate(obj,"rot")
            scene["schematic"][oid] = layout
    return rebound, scene


def main(log):
    from datetime import datetime, timezone
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dashboard", type=Path)
    parser.add_argument("output", type=Path)
    args=parser.parse_args()
    log("reading private dashboard")
    source = json.loads(args.dashboard.read_text(encoding="utf-8"))
    rebound, scene = prepare(source, now=datetime.now(timezone.utc).timestamp())
    digest = hashlib.sha256(serialized(source)).hexdigest()
    provider = {"scene_only": True, "scene_yaml_file": ".storage/floorhouse-private/room-scene.yaml"}
    files = {}
    for name, value in (("dashboard-before.json", source), ("dashboard-after.json", rebound),
                        ("provider.json", provider)):
        files[name] = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    payload = yaml.safe_dump(scene, allow_unicode=True, sort_keys=False)
    if yaml.safe_load(payload) != scene:
        raise ValueError("Scene did not round-trip through YAML")
    files["room-scene.yaml"] = payload.encode("utf-8")
    log(f"writing migration for {len(scene['objects'])} schematic objects")
    args.output.mkdir(mode=0o700)
    created = []
    try:
        for name, data in files.items():
            path = args.output / name
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                created.append(path)
                out.write(data)
    except BaseException:
        for path in reversed(created):
            path.unlink()
        args.output.rmdir()
        raise
    print("Prepared", len(scene["objects"]), "schematic objects; zero measurements.")
    print("Expected source SHA256:", digest)


if __name__=="__main__":
    from floorhouse_log import progress
    with progress("floorhouse-migration") as log:
        main(log)
