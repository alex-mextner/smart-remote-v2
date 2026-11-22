"""Optional rigid BMM150 pod. Coordinates register on the unmodified handset assembly datum."""

import json

import cadquery as cq

from enclosure import ROOT, exporters, parts, pin, rect, refs, wire_port
from verify_exports import inspect_stl, require


def build():
    pod_y = 89.0
    tray = rect(39, 27.6, 9.3, 0, pod_y, 0.1, 3).cut(
        rect(36, 24.6, 8, 0, pod_y, 2.2, 1.7)
    )
    for x in (-16.5, 16.5):
        tang = rect(6.0, 12, 2.04, x, 70.1, -0.34, 0.9)
        tray = (
            tray.union(tang)
            .cut(pin(2.4, 3, x, 68, -0.35))
            .cut(pin(4.4, 1.44, x, 68, -0.34))
        )
    tray = tray.cut(wire_port(4.8, 3.4, 6, 79, 3.6))
    for x in (-16.9, 16.9):
        tray = tray.union(pin(4.5, 7.5, x, pod_y, 1.9)).cut(
            pin(1.7, 5.8, x, pod_y, 3.6)
        )
    for x in (-12, 12):
        for y in (pod_y - 8, pod_y + 8):
            tray = tray.union(pin(3, 2.2, x, y, 2.0))
    # Flat perpendicular lands register the board center and its axis convention.
    for x in (-15.35, 15.35):
        for y in (pod_y - 6, pod_y + 6):
            tray = tray.union(rect(1.0, 3.0, 3.8, x, y, 2, 0.4))
    for y in (pod_y - 10.85, pod_y + 10.85):
        tray = tray.union(rect(9, 1, 3.8, 0, y, 2, 0.4))
    lid = rect(39, 27.6, 1.7, 0, pod_y, 9.4, 3).edges(">Z").fillet(0.5)
    for x in (-16.9, 16.9):
        lid = lid.cut(pin(2.3, 2, x, pod_y, 9.35))
    board = rect(29, 20, 1.6, 0, pod_y, 4.5, 0.7)
    return {
        "compass_pod_tray": tray,
        "compass_pod_lid": lid,
        "bmm150_pcb_envelope": board,
    }


def generate():
    shapes = build()
    a = cq.Assembly(name="optional_compass_pod")
    for n, s in shapes.items():
        require(s.val().isValid() and len(s.solids().vals()) == 1, n)
        a.add(s, name=n)
    out = ROOT / "optional_compass"
    out.mkdir(exist_ok=True)
    a.export(str(out / "compass-pod.step"))
    checks = {}
    for n, s in list(shapes.items())[:2]:
        if n.endswith("lid"):
            s = s.rotate((0, 0, 0), (1, 0, 0), 180)
        bb = s.val().BoundingBox()
        s = s.translate((0, -(bb.ymin + bb.ymax) / 2, -bb.zmin))
        path = out / (n + ".stl")
        exporters.export(s, str(path), tolerance=0.04, angularTolerance=0.12)
        checks[n] = inspect_stl(path)
    existing = {**parts, **refs}
    existing.pop("compass_port_plug")
    existing.pop("pod_mount_plug_1")
    existing.pop("pod_mount_plug_2")
    for n, s in shapes.items():
        for m, t in existing.items():
            require(s.val().intersect(t.val()).Volume() < 0.001, n + " / " + m)
        existing[n] = s
    step = cq.importers.importStep(str(out / "compass-pod.step"))
    require(len(step.solids().vals()) == 3 and step.val().isValid(), "pod STEP")
    (out / "validation.json").write_text(
        json.dumps(
            {"step_solids": 3, "intersection_mm3": [], "stl_meshes": checks}, indent=2
        )
        + "\n"
    )
    print("Pod re-import, mesh topology and full assembly interference checks passed")


if __name__ == "__main__":
    generate()
