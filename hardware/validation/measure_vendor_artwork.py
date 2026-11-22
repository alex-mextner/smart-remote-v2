"""Infer approximate bare-board dimensions from the Waveshare vector artwork.

Usage: python measure_vendor_artwork.py downloaded-schematic.pdf
Requires PyMuPDF. All derived dimensions are approximate (no fit tolerances).
"""
import hashlib
import json
import sys
from pathlib import Path
from statistics import linear_regression

import fitz

source = Path(sys.argv[1])
expected = "6bc07ff8bd40298e20f60a6f4f99550f5215f85457504c78bbfb16a348f6b56d"
if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
    raise SystemExit("Different drawing revision: inspect its scale and layer colors first.")
document = fitz.open(source)
page = document[1]
words = {word[4]: word for word in page.get_text("words")}
pad_order = [16, 18, 9, 1, 8, 7, 5, 6, 4, 3, 2]
pads = [words[f"PATP{number}01"] for number in pad_order]
scale_fit = linear_regression([i * 1.5 for i in range(11)], [(w[0]+w[2])/2 for w in pads])
scale = scale_fit.slope
outline = fitz.Rect()
hole_centers = set()
for drawing in page.get_drawings():
    color = drawing["color"]
    if color is None or abs(color[0] - 0.502) > 0.001:
        continue
    rect = drawing["rect"]
    if color[1] == 0:
        outline |= rect
    elif rect.width > 29 and rect.height > 29:
        hole_centers.add((round((rect.x0+rect.x1)/2, 3), round((rect.y0+rect.y1)/2, 3)))
xs, ys = zip(*hole_centers)
result = {
    "source": "https://files.waveshare.com/wiki/ESP32-C6-Touch-AMOLED-1.8/ESP32-C6-Touch-AMOLED-1.8-Schematic.pdf",
    "sha256": expected,
    "page": 2,
    "scale_basis": "least-squares regression of eleven Altium pad-center tag positions on nominal 1.5 mm pitch",
    "points_per_mm": round(scale, 5),
    "bare_pcb_outline_xy_mm_approx": [round(outline.width/scale, 2), round(outline.height/scale, 2)],
    "hole_pitch_xy_mm_approx": [round((max(xs)-min(xs))/scale, 2), round((max(ys)-min(ys))/scale, 2)],
    "limits": "Vector centerline bounding box; graphical, not toleranced. No glass, port, thickness, or component-height measurements."
}
print(json.dumps(result, indent=2))
