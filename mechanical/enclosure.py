"""Parametric handset. Millimetres; +Y points to the display; +Z points out of the face."""

import json
import math
from pathlib import Path

import cadquery as cq
from cadquery import exporters

ROOT = Path(__file__).resolve().parent
W, L, H = 52, 134, 22
SEAM, WALL, FLOOR = 11, 1.8, 2
DISPLAY_Y = 35
# Fit parameters pending a measured bare 33305 sample.
# Board XY estimated from vendor schematic artwork scaled by expansion-pad pitch.
MOD_W, MOD_L, MOD_H = 33.04, 40.64, 8.5
PCB_BOTTOM = 17.7
GLASS_W, GLASS_L = 35.8, 42.8
USB_Y, USB_Z = 32.0, 16.0
# 42 x 42 mm carrier datum agreed with hardware team.
PCB_Z = 11.1
KEYS = [
    ("back", -10, -8),
    ("power", 10, -8),
    ("voice", -10, -24),
    ("play_pause", 10, -24),
]
SCREWS = [(-18, -62), (18, -62), (-16, 63), (16, 63), (21.8, 8.6)]


def rect(w, l, h, x, y, z, r=0):
    b = cq.Workplane("XY").box(w, l, h, centered=(True, True, False))
    if r:
        b = b.edges("|Z").fillet(r)
    return b.translate((x, y, z))


def pin(d, h, x, y, z):
    return cq.Workplane("XY").circle(d / 2).extrude(h).translate((x, y, z))


def ring(w, l, h, x, y, z, wall, r=1):
    return rect(w, l, h, x, y, z, r).cut(
        rect(w - 2 * wall, l - 2 * wall, h + 0.2, x, y, z - 0.1, max(0.3, r - wall))
    )


def stroke(x1, y1, x2, y2, w, z, h):
    length = math.hypot(x2 - x1, y2 - y1)
    return (
        rect(length + w, w, h, 0, 0, z, w * 0.49)
        .rotate((0, 0, 0), (0, 0, 1), math.degrees(math.atan2(y2 - y1, x2 - x1)))
        .translate(((x1 + x2) / 2, (y1 + y2) / 2, 0))
    )


parts = {}
colors = {}
print_rot = {}
refs = {}


def add(name, obj, color, rotation=None):
    parts[name] = obj
    colors[name] = color
    if rotation:
        print_rot[name] = rotation


bottom = (
    rect(W, L, SEAM, 0, 0, 0, 8)
    .edges("<Z")
    .fillet(0.9)
    .cut(rect(W - 2 * WALL, L - 2 * WALL, SEAM, 0, 0, FLOOR, 6.2))
)
top = (
    rect(W, L, H - SEAM, 0, 0, SEAM, 8)
    .edges(">Z")
    .fillet(0.9)
    .cut(rect(W - 2 * WALL, L - 2 * WALL, H - SEAM, 0, 0, SEAM - 2, 6.2))
)
for x, y in SCREWS:
    bottom = (
        bottom.union(pin(5.6, SEAM - 1, x, y, 1))
        .cut(pin(2.4, SEAM + 1, x, y, 0))
        .cut(pin(4.5, 1.4, x, y, 0))
    )
    top = top.union(pin(5.6, H - SEAM - 1, x, y, SEAM)).cut(
        pin(1.7, 6.6, x, y, SEAM - 0.01)
    )
# Short registration tongues key the two shells without running along the USB or clutch opening.
for side, y in ((-1, -30), (1, -30), (-1, 32), (1, 45)):
    bottom = bottom.union(rect(2.5, 8, 1.2, side * 23.65, y, 9.8, 0.5))
    tongue = rect(1.25, 7.5, 2.6, side * 23.32, y, 10.6, 0.4).edges(">Z").chamfer(0.25)
    bottom = bottom.union(tongue)
# Expansion PCB and screws (M2 x 6 pan-head from above).
for x in (-17, 17):
    for y in (0, -32):
        bottom = bottom.union(pin(5, PCB_Z - 1.5, x, y, 1.5)).cut(
            pin(1.7, 5.6, x, y, PCB_Z - 5.6)
        )
# Optional compass pod shares the two nose screws. Recesses retain a 0.25 mm base skin.
for x in (-16, 16):
    bottom = bottom.cut(rect(6.6, 10, 1.75, x, 64, 0, 1))


# Four-conductor optional compass harness exit; closed by a removable TPU plug in the base handset.
def wire_port(w, h, length, y, z):
    return cq.Workplane("XZ").rect(w, h).extrude(length).translate((0, y, z))


bottom = bottom.cut(wire_port(4.6, 3.4, 4, 68, 6.5))
plug = rect(4.35, 1.8, 3.15, 0, 66.025, 4.925, 0.3).union(
    rect(6.1, 0.7, 4.7, 0, 64.8, 4.15, 0.3)
)
add("compass_port_plug", plug, "#53565a", ("X", 90))
# Battery tray with lead egress towards the display's connector. Nonconductive pull-tab tape fixes the pouch to floor.
battery_y = 32
tray = ring(34.8, 46.8, 5, 0, battery_y, FLOOR, 1.2, 3).cut(
    rect(9, 5, 5, 0, battery_y + 23, FLOOR)
)
bottom = bottom.union(tray)
# Ballast: isolated closed-bottom pocket. Lid posts bear only on corner ledges of metal via compliant pads.
weight_y = -48.1
bottom = bottom.union(ring(40, 19.6, 10.4, 0, weight_y, FLOOR, 1.5, 2))
for x in (-14, 14):
    top = top.union(rect(4, 8, 7.6, x, weight_y, 12.6, 1))
# LRA adhesive seat, split ring leaves wire exit.
mx, my = 9, -21
bottom = bottom.union(
    pin(12.8, 2.3, mx, my, FLOOR)
    .cut(pin(10.6, 2.5, mx, my, FLOOR))
    .cut(rect(4, 5, 3, mx, my + 5, FLOOR))
)
# Beeper faces downward toward five floor vents. Bond with a thin annulus and route leads upward.
bx, by = -8, -19
bottom = bottom.union(
    pin(12.4, 2.5, bx, by, FLOOR)
    .cut(pin(10.1, 2.6, bx, by, FLOOR))
    .cut(rect(3, 4, 3, bx, by + 5, FLOOR))
)
for dx, dy in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2)):
    bottom = bottom.cut(pin(1.3, FLOOR + 0.1, bx + dx, by + dy, 0))
# Retain display on independent supports instead of applying any load to the cell.
# Detachable saddle bars use shell bosses, independent of any hole pattern in the vendor PCB.
# Place soft pads only on bare PCB edge lands after inspecting the physical sample.
for idx, yy in enumerate((DISPLAY_Y - 19.5, DISPLAY_Y + 19.5)):
    bar = rect(45.5, 4.8, 1.8, 0, yy, 15.6, 1.6).cut(rect(26, 5, 2, 0, yy, 15.4))
    # Thin connecting bridge outside the module edge, clear of populated PCB underside.
    outer = yy + (-3.5 if idx == 0 else 3.5)
    bar = bar.union(rect(33.8, 3.6, 1.8, 0, outer, 15.6, 1))
    for x in (-20.75, 20.75):
        top = top.union(pin(4.7, 3.0, x, yy, 17.4)).cut(pin(1.7, 3.5, x, yy, 17.39))
        bar = bar.cut(pin(2.4, 2, x, yy, 15.5))
    add("display_saddle_" + str(idx + 1), bar, "#627d86")
# Underside rebate around the glass, outer protective lip 0.6 mm above glass.
top = top.cut(rect(GLASS_W + 0.6, GLASS_L + 0.6, 2, 0, DISPLAY_Y, 19.4, 5)).cut(
    rect(30, 36.3, 6, 0, DISPLAY_Y, 18, 4.5)
)
# USB plug boot can enter a relieved side tunnel. Actual port Z/Y set after sample inspection.
top = top.cut(rect(14, 13, 7, 24, USB_Y, USB_Z - 3.5, 1.1))
# Hidden service accesses on the USB flank for a nonconductive stylus. Align to sample before fitting.
for yy in (USB_Y - 10.2, USB_Y + 10.2):
    guide = (
        cq.Workplane("YZ")
        .center(yy, USB_Z)
        .circle(1.8)
        .extrude(6.2)
        .translate((19.4, 0, 0))
    )
    bore = (
        cq.Workplane("YZ")
        .center(yy, USB_Z)
        .circle(1.05)
        .extrude(7.2)
        .translate((19.0, 0, 0))
    )
    top = top.union(guide).cut(bore)
# Face keys: sliding faces, captive underside flange, and raised icons.
for name, x, y in KEYS:
    top = top.cut(rect(13.8, 10.8, 4, x, y, 19, 2.3))
    cap = (
        rect(15, 12, 0.8, x, y, 19.05, 2.8)
        .union(rect(13.1, 10.1, 1.35, x, y, 19.85, 2))
        .union(pin(3, 2.05, x, y, 17.05))
    )

    def mark(a, b, c, d, key_x=x, key_y=y):
        return stroke(key_x + a, key_y + b, key_x + c, key_y + d, 0.85, 21.17, 0.38)

    if name == "back":
        sym = mark(-2, 0, 0.2, 2).union(mark(-2, 0, 0.2, -2)).union(mark(-1.8, 0, 2, 0))
    if name == "power":
        sym = (
            pin(5, 0.38, x, y, 21.17)
            .cut(pin(3.3, 0.5, x, y, 21.1))
            .cut(rect(2.1, 2.6, 0.5, x, y + 2, 21.1))
            .union(mark(0, 0.5, 0, 2.8))
        )
    if name == "voice":
        sym = (
            rect(2.1, 3.6, 0.38, x, y + 0.7, 21.17, 1)
            .union(mark(-1.9, -0.4, -1.1, -1.6))
            .union(mark(-1.1, -1.6, 1.1, -1.6))
            .union(mark(1.1, -1.6, 1.9, -0.4))
            .union(mark(0, -1.6, 0, -2.5))
        )
    if name == "play_pause":
        sym = (
            mark(-2, -1.8, -2, 1.8)
            .union(mark(-2, 1.8, 0.2, 0))
            .union(mark(0.2, 0, -2, -1.8))
            .union(mark(1.4, -1.8, 1.4, 1.8))
            .union(mark(3, -1.8, 3, 1.8))
        )
    add(name, cap.union(sym), "#cad2db")
# Two independent optical paths. Each transparent guide picks up one top-emitting
# carrier LED and feeds the inner undersides of the two keys in its column.
# A recessed face tip remains visible even if printed caps scatter light poorly.
LED_XY = {"left": (-9.0, 1.0), "right": (9.0, 1.0)}
for side_name, (x, y) in LED_XY.items():
    inner_x = math.copysign(5.0, x)
    top = top.cut(pin(2.8, 3, x, y, 19.8))
    pickup = pin(2.8, 5.81, x, y, 14.2)
    flange = pin(4.0, 0.65, x, y, 19.35)
    face_tip = pin(2.45, 1.65, x, y, 19.95)
    rail = stroke(x, y, inner_x, -3.5, 2.3, 17.55, 0.9).union(
        stroke(inner_x, -3.5, inner_x, -24.5, 2.3, 17.55, 0.9)
    )
    # This pad glues against the solid roof land between rows; it carries no button load.
    tab = rect(2.3, 2.8, 1.65, inner_x, -16, 18.35, 0.35)
    guide = pickup.union(flange).union(face_tip).union(rail).union(tab)
    add("lightguide_" + side_name, guide, "#a7d3c1" if x < 0 else "#efd39a", ("X", 180))
# Side clutch: wired switch body slides into cradle from above; removable captive plunger rides in side wall.
sy = 7.5
sz = 16.0
side = (
    rect(1.05, 10.8, 6, -25.93, sy, sz - 3, 0.45)
    .union(rect(0.95, 13, 7.4, -24.98, sy, sz - 3.7, 0.35))
    .union(rect(1.45, 3, 3, -23.98, sy, sz - 1.5, 0.5))
)
top = top.cut(rect(5, 11.4, 6.6, -25, sy, sz - 3.3, 0.5)).cut(
    rect(1.5, 13.6, 8, -24.73, sy, sz - 4, 0.4)
)
# Side-mounted 6x6 switch front points toward -X. Rear backing and two rail ledges; wrap with polyimide tape after wiring.
for yy in (sy - 3.8, sy + 3.8):
    top = top.union(rect(3.4, 1.3, 7.25, -20.75, yy, 12.95, 0.4))
top = top.union(rect(1.4, 2.4, 7.25, -18.12, sy, 12.95, 0.4))
add("side_clutch", side, "#e4ad49", ("Y", 90))
# Feet press into recessed rounded pockets; elastomer-safe adhesive.
for i, (x, y) in enumerate([(-19, -46), (19, -46), (-19, 46), (19, 46)]):
    bottom = bottom.cut(rect(7.4, 17.4, 0.65, x, y, 0, 3.4))
    add("foot_" + str(i + 1), rect(7, 17, 1.45, x, y, -0.8, 3.2), "#53565a")
# Speaker port, outboard of battery tray. Locate actual onboard speaker before choosing final acoustic foam.
for y in (22, 25, 28):
    bottom = bottom.cut(rect(2.8, 0.9, FLOOR + 0.2, 20.9, y, 0, 0.4))
top = top.cut(rect(3.2, 4.6, 0.8, -15.45, DISPLAY_Y, 21.35, 0.8))
add("lower_shell", bottom, "#344558")
add("upper_shell", top, "#576775", ("X", 180))
# Separate translucent optional edge locator: adhesive dot outside the active image. Print or cut optical silicone.
add(
    "edge_marker_optional", rect(1.4, 4, 0.3, -15.75, DISPLAY_Y, 21.35, 0.65), "#a6c6bc"
)
# Component envelopes exported for bench layout, assembled STEP, and clash analysis. Measured values override defaults.
refs["protected_cell_limit"] = rect(31.5, 43, 6.5, 0, battery_y, 2.2, 2)
refs["brass"] = rect(36.4, 16, 10, 0, weight_y, 2.2, 1)
# Use the routed KiCad assembly, including solder tails as modeled by its library.
# Largest solid is the PCB; the four tall bodies are assigned by their known XY pattern.
carrier_path = ROOT.parent / "hardware" / "carrier-assembled.step"
carrier_solids = sorted(
    cq.importers.importStep(str(carrier_path)).solids().vals(),
    key=lambda v: -v.Volume(),
)
for i, solid in enumerate(carrier_solids):
    shape = cq.Workplane(obj=solid).translate((0, -16, PCB_Z))
    bb = shape.val().BoundingBox()
    if i == 0:
        name = "expansion_pcb"
    elif bb.zmax > PCB_Z + 5:
        cx, cy = (bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2
        name = "switch_" + min(KEYS, key=lambda k: math.hypot(k[1] - cx, k[2] - cy))[0]
    else:
        name = "carrier_part_" + str(i).zfill(2)
    refs[name] = shape
refs["lra_envelope"] = pin(10.4, 4.1, mx, my, 2.05)
refs["beeper_envelope"] = pin(9.9, 5.3, bx, by, 2.25)
refs["glass_envelope"] = rect(GLASS_W, GLASS_L, 1.15, 0, DISPLAY_Y, 20.2, 5.5)
refs["module_pcb"] = rect(MOD_W, MOD_L, 1, 0, DISPLAY_Y, PCB_BOTTOM, 2)
refs["module_rear_keepout"] = rect(
    25, 33, PCB_BOTTOM - (21.35 - MOD_H), 0, DISPLAY_Y, 21.35 - MOD_H, 2
)
refs["side_switch"] = rect(3.5, 6, 6, -20.65, sy, sz - 3).union(
    rect(0.8, 3, 3, -22.8, sy, sz - 1.5)
)


def coupons():
    # Physical datum strip checks face opening, plug passage, panel depth and saddle screws.
    display = top.intersect(rect(52, 54, 12, 0, DISPLAY_Y, 10))
    key = top.intersect(rect(19, 16, 5, -10, -8, 18))
    boss = rect(24, 10, 6, 0, 0, 0, 1)
    for x, d in ((-7, 1.6), (0, 1.7), (7, 1.8)):
        boss = boss.cut(pin(d, 5.2, x, 0, 0.8))
    foot = bottom.intersect(rect(10.5, 21, 3, 19, -46, 0, 1))
    spacer = rect(36.4, 16, 5, 0, 0, 0, 1)
    return {
        "coupon_display": display,
        "coupon_key": key,
        "coupon_m2_pilots": boss,
        "coupon_foot": foot,
        "ballast_half_spacer": spacer,
    }


def print_shape(name, shape):
    if name in print_rot:
        axis, ang = print_rot[name]
        shape = shape.rotate((0, 0, 0), (1, 0, 0) if axis == "X" else (0, 1, 0), ang)
    if name == "coupon_display" or name == "coupon_key":
        shape = shape.rotate((0, 0, 0), (1, 0, 0), 180)
    bb = shape.val().BoundingBox()
    return shape.translate(
        (-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, -bb.zmin)
    )


def export():
    out = ROOT / "stl"
    out.mkdir(exist_ok=True)
    assembly = cq.Assembly(name="handset")
    solid_report = {}
    for name, shape in {**parts, **refs}.items():
        assert shape.val().isValid() and len(shape.solids().vals()) == 1, (
            name,
            len(shape.solids().vals()),
        )
        color = colors.get(name, "#78a197")
        rgb = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        assembly.add(shape, name=name, color=cq.Color(*rgb))
        solid_report[name] = round(shape.val().Volume() / 1000, 3)
    assembly.export(str(ROOT / "handset.step"))
    for name, shape in {**parts, **coupons()}.items():
        assert len(shape.solids().vals()) == 1, name
        exporters.export(
            print_shape(name, shape),
            str(out / (name + ".stl")),
            tolerance=0.04,
            angularTolerance=0.12,
        )
    # Broad phase + exact OCC volume. Contact at mounting, screw and switch surfaces is permitted.
    shapes = {**parts, **refs}
    clashes = []
    for i, (n, a) in enumerate(shapes.items()):
        aa = a.val().BoundingBox()
        for m, b in list(shapes.items())[i + 1 :]:
            bb = b.val().BoundingBox()
            if any(
                getattr(aa, k + "max") <= getattr(bb, k + "min") + 1e-5
                or getattr(bb, k + "max") <= getattr(aa, k + "min") + 1e-5
                for k in "xyz"
            ):
                continue
            vol = a.val().intersect(b.val()).Volume()
            if vol > 0.001:
                clashes.append((n, m, round(vol, 4)))
    report = {
        "dimensions_mm": [W, L, H],
        "volumes_cm3": solid_report,
        "intersection_mm3": clashes,
    }
    (ROOT / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    assert not clashes, clashes


if __name__ == "__main__":
    export()
