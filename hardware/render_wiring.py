"""Render this project's rect/line/text wiring SVG as a vector PDF.
Uses ReportLab and DejaVu Sans; does not rasterize or alter coordinates.
"""
from pathlib import Path
import xml.etree.ElementTree as ET
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
root=Path(__file__).resolve().parent
pdfmetrics.registerFont(TTFont('DejaVu','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'))
pdfmetrics.registerFont(TTFont('DejaVu-Bold','/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'))
svg=ET.parse(root/'wiring.svg').getroot();w,h=float(svg.attrib['width']),float(svg.attrib['height'])
c=canvas.Canvas(str(root/'wiring.pdf'),pagesize=(w,h));c.setTitle('Smart Remote v2: carrier A with 2.06-inch host, handset B')
for e in svg:
 a=e.attrib;t=e.tag.split('}')[-1]
 def num(n,d=0):return float(a.get(n,d))
 fill=a.get('fill','none');stroke=a.get('stroke','none')
 if fill!='none':c.setFillColor(HexColor(fill))
 if stroke!='none':c.setStrokeColor(HexColor(stroke));c.setLineWidth(num('stroke-width',1))
 if t=='rect':c.roundRect(num('x'),h-num('y')-num('height'),num('width'),num('height'),num('rx'),stroke=int(stroke!='none'),fill=int(fill!='none'))
 elif t=='line':c.line(num('x1'),h-num('y1'),num('x2'),h-num('y2'))
 elif t=='text':c.setFont('DejaVu-Bold' if a.get('font-weight')=='700' else 'DejaVu',num('font-size',16));c.drawString(num('x'),h-num('y'),e.text or '')
c.showPage();c.save()
