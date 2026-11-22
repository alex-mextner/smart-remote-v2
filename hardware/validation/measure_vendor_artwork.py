"""Infer the 2.06-inch board envelope from manufacturer vector artwork.

Usage: python measure_vendor_artwork.py downloaded-schematic.pdf
Requires PyMuPDF. The result is graphical, not a manufacturing dimension.
"""
import hashlib
import json
import sys
from pathlib import Path
from statistics import linear_regression

import fitz

source = Path(sys.argv[1])
expected = '481511b71da88f57e097de727e7db5f46e5e10e5b25108cb43129fdb127b0b72'
if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
    raise SystemExit('Different drawing revision: inspect scale and layer colors first.')
page = fitz.open(source)[1]
words = {w[4]: w for w in page.get_text('words')}
pads = [words[f'PAU20{i}'] for i in range(1, 11)]
# U2 is ESP32-C6, QFN-40. Ten consecutive pads lie on a 0.4 mm pitch.
fit = linear_regression([i * .4 for i in range(10)], [(w[0]+w[2])/2 for w in pads])
scale = abs(fit.slope)
rectangles = []
for drawing in page.get_drawings():
    color = drawing['color']
    if color and abs(color[0]-.502)<.001 and color[1]==0:
        rectangles.append(drawing['rect'])
# Include horizontal/vertical zero-area line bounds; Rect union would drop them.
outline = fitz.Rect(min(r.x0 for r in rectangles), min(r.y0 for r in rectangles),
                    max(r.x1 for r in rectangles), max(r.y1 for r in rectangles))
result = {
    'source': 'https://raw.githubusercontent.com/waveshareteam/ESP32-C6-Touch-AMOLED-2.06/main/Schematic/ESP32-C6-Touch-AMOLED-2.06-Schematic-V1.0.pdf',
    'sha256': expected,
    'page': 2,
    'scale_basis': 'Least-squares regression of ten ESP32-C6 QFN-40 pad centers at 0.4 mm pitch.',
    'pitch_source': 'https://www.espressif.com/sites/default/files/documentation/esp32-c6_datasheet_en.pdf',
    'points_per_mm': round(scale,5),
    'graphical_outline_bounds_pdf_points': [round(v,4) for v in outline],
    'bare_pcb_outline_xy_mm_approx': [round(outline.width/scale,2), round(outline.height/scale,2)],
    'cad_envelope_xy_mm': [37.2,45.25],
    'limits': 'Untoleranced centerline bounding box includes USB-edge artwork. No glass, connector registration, stack-height or physical measurements.',
    'vendor_cased_envelope_mm': [42,50.8,13.6],
    'vendor_cased_source': 'https://files.waveshare.com/wiki/ESP32-C6-Touch-AMOLED-2.06/Esp32-s3-touch-amoled-2_06_dimensions.pdf',
    'active_area_design_mm': [33.09,40.51],
    'active_area_source': 'https://docs.waveshare.com/assets/images/ESP32-C6-Touch-AMOLED-2.06-details-size-cbde9f8e81d6ec6f2da1e56499a05b15.webp',
    'physical_sample_measured': False
}
print(json.dumps(result,indent=2))
