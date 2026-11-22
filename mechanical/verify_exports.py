"""Independent STEP re-import, manifold mesh, switch travel and PCB contract checks."""

import json
import struct

import cadquery as cq
import numpy as np

from enclosure import KEYS, LED_XY, PCB_Z, ROOT, SCREWS, SEAM, parts, refs


def require(test, msg):
    if not test:
        raise ValueError(msg)


def inspect_stl(path):
    binary = path.read_bytes()
    n = struct.unpack_from("<I", binary, 80)[0]
    require(len(binary) == 84 + 50 * n, "Malformed binary mesh: " + path.name)
    dtype = np.dtype(
        [("normal", "<f4", (3,)), ("p", "<f4", (3, 3)), ("attribute", "<u2")]
    )
    p = np.frombuffer(binary, dtype, offset=84)["p"].astype("float64")
    verts, inverse = np.unique(p.reshape(-1, 3), axis=0, return_inverse=True)
    face = inverse.reshape(-1, 3)
    raw = np.concatenate((face[:, [0, 1]], face[:, [1, 2]], face[:, [2, 0]]))
    folded = np.sort(raw, axis=1)
    edges, counts = np.unique(folded, axis=0, return_counts=True)
    forward = raw[raw[:, 0] < raw[:, 1]]
    require(
        np.all(counts == 2),
        f"{path.name}: open or nonmanifold edges {np.sum(counts != 2)}",
    )
    require(
        np.array_equal(np.unique(forward, axis=0), edges),
        "Inconsistent normals: " + path.name,
    )
    require(len(forward) == len(edges), "Incorrect edge winding: " + path.name)
    vol = float(np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6)
    require(
        vol > 0 and abs(verts[:, 2].min()) < 1e-4,
        "Print datum or winding: " + path.name,
    )
    return {"triangles": n, "volume_mm3": round(vol, 2), "open_or_nonmanifold_edges": 0}


def main():
    iface = json.loads((ROOT.parent / "hardware/interface.json").read_text())["carrier"]
    require(
        iface["size_mm"] == [42, 42, 1.6]
        and iface["center_xy_mm"] == [0, -16]
        and iface["bottom_z_mm"] == PCB_Z,
        "carrier envelope",
    )
    require(
        {tuple(v) for v in iface["mount_xy_mm"]}
        == {(x, y) for x in (-17, 17) for y in (-32, 0)},
        "carrier mounts",
    )
    require(
        all(
            iface["switch_xy_mm"]["play" if k == "play_pause" else k] == [x, y]
            for k, x, y in KEYS
        ),
        "carrier switch pattern",
    )
    stls = {p.stem: inspect_stl(p) for p in sorted((ROOT / "stl").glob("*.stl"))}
    step = cq.importers.importStep(str(ROOT / "handset.step"))
    count = len(step.solids().vals())
    require(
        count == len(parts) + len(refs) and step.val().isValid(),
        "STEP reimport differs",
    )
    body = parts["upper_shell"].val()
    for name, x, y in KEYS:
        for displacement in (0, -0.15, -0.35):
            require(
                parts[name]
                .translate((0, 0, displacement))
                .val()
                .intersect(body)
                .Volume()
                < 0.001,
                "Key motion: " + name,
            )
    for dx in (0, 0.15, 0.35):
        require(
            parts["side_clutch"].translate((dx, 0, 0)).val().intersect(body).Volume()
            < 0.001,
            "Side travel",
        )
    optical = {}
    for side, (x, y) in LED_XY.items():
        guide = parts["lightguide_" + side].val()
        leds = []
        for name, shape in refs.items():
            b = shape.val().BoundingBox()
            if (name.startswith("carrier_part_") and abs((b.xmin+b.xmax)/2-x)<0.05
                    and abs((b.ymin+b.ymax)/2-y)<0.05):
                leds.append(b)
        require(len(leds) == 1, "Carrier LED center: " + side)
        gap = guide.BoundingBox().zmin - leds[0].zmax
        require(0.30 < gap < 0.55, "Pickup gap: " + side)
        require(guide.isInside(cq.Vector(x, y, 21.5)), "Missing face tip: " + side)
        key_clearances = {}
        for name, key_x, key_y in KEYS:
            if key_x*x <= 0:
                continue
            rail_x = float(np.sign(x))*5.0
            require(guide.isInside(cq.Vector(rail_x,key_y,18.0)), "No guide beneath " + name)
            key = parts[name].translate((0,0,-0.35)).val()
            require(key.isInside(cq.Vector(rail_x,key_y,19.1)), "No cap over guide: " + name)
            clearance = guide.distance(key)
            require(clearance >= .24, "Light guide versus pressed key: " + name)
            key_clearances[name] = round(clearance,3)
        optical[side] = {"emitter_gap_mm": round(gap,3), "fully_pressed_key_gap_mm": key_clearances}
    # Screws from underside: start at counterbore seat, terminate below blind pilot.
    for seating_plane in (1.10, 1.40, 1.75):
        tip = seating_plane + 14
        require(SEAM + 4 <= tip < SEAM + 6.59, "case screw length")
    for x, y in SCREWS:
        require(
            not (
                -17.4 - 2.25 < x < 17.4 + 2.25
                and 32 - 23.4 - 2.25 < y < 32 + 23.4 + 2.25
            ),
            "screw over cell",
        )
    report = json.loads((ROOT / "validation.json").read_text())
    require(report["intersection_mm3"] == [], "unexpected static interference")
    report.update(
        step_reimport_solids=count,
        stl_meshes=stls,
        button_shell_travel_checked_mm=[0, 0.15, 0.35],
        carrier_interface_matches=True,
        lightguide_clearance=optical,
    )
    (ROOT / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"{count} STEP solids; {len(stls)} closed, consistently wound STLs; carrier and travel checks passed"
    )


if __name__ == "__main__":
    main()
