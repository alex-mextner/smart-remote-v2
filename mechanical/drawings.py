"""Orthographic, Z-buffered raster drawings from the same OCC solids as the STEP."""

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from enclosure import KEYS, ROOT, colors, parts, refs

BG = (245, 246, 242)
INK = (30, 45, 49)
DIM = (72, 99, 106)
PAL = {
    **colors,
    "upper_shell": "#72888e",
    "lower_shell": "#405862",
    "glass_envelope": "#25444e",
    "module_pcb": "#327b69",
    "module_rear_keepout": "#667274",
    "brass": "#c59c59",
    "protected_cell_limit": "#adbec8",
    "expansion_pcb": "#467964",
    "lra_envelope": "#989eac",
    "beeper_envelope": "#454354",
    "side_switch": "#615f60",
}
OUT = ROOT / "drawings"


def font(size, bold=False):
    return ImageFont.truetype("DejaVuSans" + ("-Bold" if bold else "") + ".ttf", size)


def mesh(shape):
    v, t = shape.val().tessellate(0.07, 0.17)
    return np.array([p.toTuple() for p in v]), np.asarray(t)


meshes = {n: mesh(v) for n, v in {**parts, **refs}.items()}


def unit(v):
    return np.asarray(v) / np.linalg.norm(v)


def projection(names, size, eye, up, delta=None):
    w, h = size
    normal = unit(eye)
    right = unit(np.cross(up, normal))
    vertical = np.cross(normal, right)
    rot = np.array([right, -vertical, normal])
    objects = []
    xyz = []
    for name in names:
        v, t = meshes[name]
        v = v + np.asarray((delta or {}).get(name, (0, 0, 0)))
        projected = v @ rot.T
        objects.append((name, v, t, projected))
        xyz.append(projected)
    allv = np.vstack(xyz)
    lo = allv.min(axis=0)
    hi = allv.max(axis=0)
    scale = min((w - 28) / (hi[0] - lo[0]), (h - 28) / (hi[1] - lo[1]))
    shift = np.array([w, h]) * 0.5 - (lo[:2] + hi[:2]) * 0.5 * scale
    pix = np.empty((h, w, 3), dtype=np.uint8)
    pix[:] = BG
    depth = np.full((h, w), -np.inf)
    light = unit(normal + 0.55 * vertical - 0.4 * right)
    for name, v, faces, p in objects:
        p = p.copy()
        p[:, :2] = p[:, :2] * scale + shift
        hx = PAL.get(name, "#51575c").lstrip("#")
        color = np.array([int(hx[j : j + 2], 16) for j in (0, 2, 4)])
        key_name = name in {k for k, *_ in KEYS}
        for ids in faces:
            a, b, c = p[ids]
            world = v[ids]
            n = np.cross(world[1] - world[0], world[2] - world[0])
            ln = np.linalg.norm(n)
            if ln < 1e-10 or n @ normal <= 0:
                continue
            x0 = max(0, int(np.floor(min(a[0], b[0], c[0]))))
            x1 = min(w - 1, int(np.ceil(max(a[0], b[0], c[0]))))
            y0 = max(0, int(np.floor(min(a[1], b[1], c[1]))))
            y1 = min(h - 1, int(np.ceil(max(a[1], b[1], c[1]))))
            if x1 < x0 or y1 < y0:
                continue
            Y, X = np.ogrid[y0 : y1 + 1, x0 : x1 + 1]
            X = X + 0.5 - a[0]
            Y = Y + 0.5 - a[1]
            dx, dy, dz = b - a
            ex, ey, ez = c - a
            det = dx * ey - ex * dy
            if abs(det) < 1e-10:
                continue
            u = (ey * X - ex * Y) / det
            q = (-dy * X + dx * Y) / det
            z = a[2] + u * dz + q * ez
            buf = depth[y0 : y1 + 1, x0 : x1 + 1]
            mask = (u >= -1e-7) & (q >= -1e-7) & (u + q <= 1.0000001) & (z > buf)
            buf[mask] = z[mask]
            ink = (
                color * 0.48
                if key_name and np.min(meshes[name][0][ids, 2]) > 21.45
                else color
            )
            pix[y0 : y1 + 1, x0 : x1 + 1][mask] = np.clip(
                ink * (0.65 + 0.48 * max(0, n @ light / ln)), 0, 255
            ).astype("uint8")
    return Image.fromarray(pix), scale, shift, rot


def title(img, heading, sub):
    d = ImageDraw.Draw(img)
    d.text((52, 34), heading, font=font(39, True), fill=INK)
    d.text((54, 92), sub, font=font(19), fill=DIM)
    d.line((54, 132, img.width - 54, 132), fill=(178, 191, 187), width=2)


def main():
    OUT.mkdir(exist_ok=True)
    names = list(meshes)
    img = Image.new("RGB", (1500, 1000), BG)
    title(
        img,
        "Smart Remote",
        "Revision A   /   Assembled enclosure   /   Orthographic views of the CAD solids",
    )
    left, _, _, _ = projection(names, (725, 740), (-110, -130, 165), (0, 1, 0))
    reverse, _, _, _ = projection(names, (580, 660), (85, 90, -160), (0, 1, 0))
    img.paste(left, (65, 150))
    img.paste(reverse, (825, 180))
    d = ImageDraw.Draw(img)
    d.text((80, 903), "Touch face and side clutch", font=font(24, True), fill=INK)
    d.text((830, 903), "Four feet and service screws", font=font(24, True), fill=INK)
    img.save(OUT / "assembled.png", optimize=True)
    # Dimension sheet, explicitly separates shell height from total contact-plane height.
    img = Image.new("RGB", (1320, 1040), BG)
    title(
        img,
        "Handset dimensions",
        "Revision A   /   Millimetres   /   Nominal CAD dimensions",
    )
    front, scale, shift, _ = projection(names, (480, 750), (0, 0, 1), (0, 1, 0))
    px, py = 160, 176
    img.paste(front, (px, py))
    d = ImageDraw.Draw(img)

    def f(x, y):
        return (round(px + shift[0] + scale * x), round(py + shift[1] - scale * y))

    x0, yt = f(-26, 67)
    x1, yb = f(26, -67)
    linex = x0 - 61
    liney = yb + 31
    d.line((linex, yt, linex, yb), fill=DIM, width=2)
    for yy in [yt, yb]:
        d.line((linex - 8, yy, x0 + 8, yy), fill=DIM, width=2)
    d.text(
        (linex - 12, (yt + yb) // 2), "134", font=font(25, True), fill=INK, anchor="rm"
    )
    d.line((x0, liney, x1, liney), fill=DIM, width=2)
    for xx in [x0, x1]:
        d.line((xx, yb - 3, xx, liney + 6), fill=DIM, width=2)
    d.text(
        ((x0 + x1) // 2, liney + 7), "52", font=font(24, True), fill=INK, anchor="mt"
    )
    three, _, _, _ = projection(names, (555, 455), (110, -130, 175), (0, 1, 0))
    img.paste(three, (695, 150))
    for i, (k, v) in enumerate(
        [
            ("Shell thickness", "22.0 mm"),
            ("Including feet", "22.8 mm"),
            ("Side cap projection", "0.46 mm"),
            ("Glass below rim", "0.65 mm"),
            ("Key relief below rim", "0.45 mm"),
        ]
    ):
        y = 651 + i * 47
        d.text((720, y), k, font=font(22), fill=INK)
        d.text((1230, y), v, font=font(22, True), fill=INK, anchor="rt")
    d.text(
        (54, 988),
        "Envelope includes four 0.8 mm proud TPU feet. Glass and module positioning require sample fit.",
        fill=DIM,
        font=font(18),
    )
    img.save(OUT / "dimensions.png", optimize=True)
    # Explode groups vertically; XY is preserved so all parts retain their mating alignment.
    offsets = {}
    for n in names:
        if n == "upper_shell":
            z = 112
        elif n == "edge_marker_optional":
            z = 116
        elif n in [k for k, *_ in KEYS] or n == "side_clutch":
            z = 69
        elif n.startswith("lightguide_"):
            z = 61
        elif n == "glass_envelope":
            z = 56
        elif n.startswith("module_"):
            z = 46
        elif n.startswith("display_saddle"):
            z = 32
        elif n.startswith("switch_") or n == "side_switch":
            z = 30
        elif n == "expansion_pcb" or n.startswith("carrier_part_"):
            z = 25
        elif n in ("protected_cell_limit", "brass", "lra_envelope", "beeper_envelope"):
            z = 10
        elif n.startswith("foot_"):
            z = -8
        else:
            z = 0
        offsets[n] = (0, 0, z)
    img = Image.new("RGB", (1450, 1160), BG)
    title(
        img,
        "Assembly layers",
        "Orthographic CAD view   /   Component bodies are fit envelopes   /   Fasteners omitted",
    )
    drawing, _, _, _ = projection(
        names, (815, 975), (102, -125, 67), (0, 0, 1), offsets
    )
    img.paste(drawing, (42, 150))
    d = ImageDraw.Draw(img)
    rows = [
        ("Upper shell", "Recessed window and key guides"),
        ("Keys, clutch and light guides", "Clear guides feed both key columns"),
        ("Display assembly", "Glass, PCB and rear component space"),
        ("Two saddle bars", "Fasten into upper shell"),
        ("Controls carrier", "Four switches; side switch is wired"),
        ("Floor compartments", "Cell, brass, LRA and vented beeper"),
        ("Lower shell and feet", "Five recessed enclosure screws"),
    ]
    for i, (a, b) in enumerate(rows):
        yy = 200 + i * 116
        d.text((884, yy), a, font=font(24, True), fill=INK)
        d.text((884, yy + 36), b, font=font(17), fill=DIM)
    img.save(OUT / "exploded.png", optimize=True)


if __name__ == "__main__":
    main()
