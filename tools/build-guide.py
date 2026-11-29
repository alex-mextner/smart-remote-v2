"""Render the Russian assembly/integration guide and append actual circuit PDFs."""

from pathlib import Path
import re
import sys
import tempfile
import time
import textwrap
from xml.sax.saxutils import escape
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Image,
    Table,
    TableStyle,
    PageBreak,
    Preformatted,
)
from pypdf import PdfReader, PdfWriter
from PIL import Image as PillowImage

rl_config.invariant = 1

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "smart-remote-build-guide.pdf"
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
for name, file in (
    ("Guide", "DejaVuSans.ttf"),
    ("GuideBold", "DejaVuSans-Bold.ttf"),
    ("GuideMono", "DejaVuSansMono.ttf"),
):
    pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / file)))
pdfmetrics.registerFontFamily(
    "Guide", normal="Guide", bold="GuideBold", italic="Guide", boldItalic="GuideBold"
)
INK = colors.HexColor("#19333A")
ACCENT = colors.HexColor("#087E8B")
PALE = colors.HexColor("#ECF3F3")
W, H = A4
WIDTH = W - 84
STYLES = {
    "body": ParagraphStyle(
        "body",
        fontName="Guide",
        fontSize=9.1,
        leading=13.2,
        textColor=INK,
        spaceAfter=6,
    ),
    "h1": ParagraphStyle(
        "h1",
        fontName="GuideBold",
        fontSize=21,
        leading=27,
        textColor=INK,
        spaceAfter=16,
        keepWithNext=True,
    ),
    "h2": ParagraphStyle(
        "h2",
        fontName="GuideBold",
        fontSize=13,
        leading=18,
        textColor=ACCENT,
        spaceBefore=11,
        spaceAfter=8,
        keepWithNext=True,
    ),
    "cell": ParagraphStyle(
        "cell", fontName="Guide", fontSize=8, leading=11.5, textColor=INK
    ),
    "th": ParagraphStyle(
        "th", fontName="GuideBold", fontSize=8.2, leading=11.5, textColor=colors.white
    ),
    "code": ParagraphStyle(
        "code",
        fontName="GuideMono",
        fontSize=7.2,
        leading=10,
        backColor=PALE,
        borderPadding=8,
        spaceAfter=10,
    ),
    "small": ParagraphStyle(
        "small",
        fontName="Guide",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#52666C"),
        spaceAfter=6,
    ),
}


def inline(text):
    text = escape(text)
    text = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        lambda m: (
            f'<link href="{m[2]}">{m[1]}</link>'
            if m[2].startswith("https://")
            else m[1]
        ),
        text,
    )
    text = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", r"<font face='GuideMono'>\1</font>", text)
    return text


def para(text, style="body"):
    return Paragraph(inline(text), STYLES[style])


def md(text):
    lines = text.splitlines()
    result = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        if line.startswith("```"):
            buf = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                buf.extend(
                    textwrap.wrap(
                        lines[i],
                        width=96,
                        replace_whitespace=False,
                        drop_whitespace=False,
                    )
                    or [""]
                )
                i += 1
            result.append(Preformatted("\n".join(buf), STYLES["code"]))
            i += 1
            continue
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r"[:\- ]+", c) for c in cells):
                    rows.append(cells)
                i += 1
            n = len(rows[0])
            widths = [WIDTH / n] * n
            if n == 2:
                widths = [WIDTH * 0.26, WIDTH * 0.74]
            elif n == 3 and rows[0][0] == "Требование":
                widths = [WIDTH * 0.20, WIDTH * 0.43, WIDTH * 0.37]
            data = [
                [para(c, "th" if r == 0 else "cell") for c in row]
                for r, row in enumerate(rows)
            ]
            table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), INK),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                        ("TOPPADDING", (0, 0), (-1, -1), 7),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                        ("LINEBELOW", (0, -1), (-1, -1), 0.5, ACCENT),
                    ]
                )
            )
            result.extend([table, Spacer(1, 10)])
            continue
        if line.startswith("# "):
            result.append(para(line[2:], "h1"))
        elif line.startswith(("## ", "### ")):
            result.append(para(line.split(" ", 1)[1], "h2"))
        elif line.startswith("!["):
            pass
        elif re.match(r"(?:\d+\.\s|-\s)", line):
            result.append(para(line))
        else:
            buf = [line]
            i += 1
            while (
                i < len(lines)
                and lines[i].strip()
                and not lines[i].startswith(("#", "|", "```"))
                and not re.match(r"(?:\d+\.\s|-\s)", lines[i].strip())
            ):
                buf.append(lines[i].strip())
                i += 1
            result.append(para(" ".join(buf)))
            continue
        i += 1
    return result


def header(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(INK)
    canvas.setFont("GuideBold", 8)
    canvas.drawString(42, H - 29, "SMART REMOTE v2")
    canvas.setFont("Guide", 8)
    canvas.drawRightString(W - 42, H - 29, "Revision B · 0.2.0-alpha.2")
    canvas.setStrokeColor(ACCENT)
    canvas.setLineWidth(0.7)
    canvas.line(42, H - 36, W - 42, H - 36)
    canvas.setFillColor(colors.HexColor("#52666C"))
    canvas.setFont("Guide", 7)
    canvas.drawString(
        42, 26, "Инженерный прототип · физические испытания ещё не выполнены"
    )
    canvas.drawRightString(W - 42, 26, str(doc.page))
    canvas.restoreState()


def drawing(name, max_height=600):
    path = ROOT / "mechanical" / "drawings" / name
    with PillowImage.open(path) as image:
        width, height = image.size
    scale = min(WIDTH/width, max_height/height)
    return Image(str(path), width=width*scale, height=height*scale)


def render():
    stage = ROOT / ".work" / "guide-content.pdf"
    stage.parent.mkdir(exist_ok=True)
    flow = [
        Spacer(1, 18),
        para("Пульт для всей комнаты", "h1"),
        para("Сборочный комплект / 29 ноября 2026", "h2"),
        para("ESP32-C6 · Touch AMOLED · Zigbee / ZHA · Home Assistant"),
        drawing("hero-white.png", 335),
        Spacer(1, 14),
        para(
            "146 × 50 × 14,5 мм, с ножками 15,1 мм. Белый PLA + TPU. Увеличенный touch AMOLED, рельефные утопленные кнопки, правая боковая клавиша, LiPo и USB-C. Прошивка, разводка и CAD подготовлены; финальная посадка и поведение требуют первого экземпляра."
        ),
        para(
            "Базовый бюджет: 11 321 RSD. С опциональным компасом: 12 211 RSD. Доставка, импорт и работа задаются отдельно в смете."
        ),
        para(
            "Сборка, установка Home Assistant, API общей сцены и проверки. В конце приведены электрическая и монтажная схемы. Образы двух профилей прошивки находятся в архиве выпуска alpha.2. CAD, плата и базовая смета остаются ревизией B."
        ),
        para("https://github.com/alex-mextner/smart-remote-v2", "small"),
        PageBreak(),
    ]
    for file in (
        "docs/assembly-ru.md",
        "integration/README.md",
        "docs/scene-api.md",
        "docs/verification.md",
        "docs/requirements-status.md",
    ):
        content = (ROOT / file).read_text()
        if file == "docs/verification.md":
            content = content.split("\n## Архив проверок alpha.1", 1)[0]
        if file == "docs/requirements-status.md":
            # The same complete physical cycle is already in the assembly
            # chapter; omit its duplicate after the status tables in this PDF.
            content = content.split("\n## Первый физический цикл", 1)[0]
        flow.extend(md(content))
        flow.append(PageBreak())
    flow.extend(
        [
            para("Габариты и состав", "h1"),
            drawing("dimensions.png"),
            para(
                "Номинальные размеры параметрической модели. Посадки bare-модуля уточняются по реальному экземпляру.",
                "small",
            ),
            PageBreak(),
            para("Сборка корпуса", "h1"),
            drawing("exploded.png"),
            para(
                "Подробная ориентация деталей, винты, клей и printable coupons: mechanical/README.md. Латунный груз отделён от аккумулятора.",
                "small",
            ),
        ]
    )
    for title, name in (("Белый корпус и сравнение", "comparison.png"),
                        ("Правая боковая кнопка", "right-clutch.png"),
                        ("Продольный разрез", "section.png")):
        flow.extend([PageBreak(), para(title, "h1"), drawing(name),
                     para("Геометрия фактической CAD-модели. Посадки и ощущения проверяются на физическом экземпляре.", "small")])
    doc = SimpleDocTemplate(
        str(stage),
        pagesize=A4,
        rightMargin=42,
        leftMargin=42,
        topMargin=54,
        bottomMargin=43,
        title="Smart Remote v2 — инструкция по сборке",
        author="Smart Remote v2",
        pageCompression=1,
    )
    doc.build(flow, onFirstPage=header, onLaterPages=header)
    writer = PdfWriter()
    writer.append(PdfReader(str(stage)))
    for file in ("hardware/schematic.pdf", "hardware/wiring.pdf"):
        writer.append(PdfReader(str(ROOT / file)))
    writer.add_metadata(
        {
            "/Title": "Smart Remote v2 — сборка, интеграция и схемы",
            "/Author": "Smart Remote v2",
            "/Subject": "Revision B engineering prototype",
        }
    )
    with OUT.open("wb") as f:
        writer.write(f)
    return len(writer.pages)


if __name__ == "__main__":
    with tempfile.NamedTemporaryFile(
        mode="w", dir="/tmp", prefix="smart-remote-build-guide-", suffix=".log", delete=False
    ) as log:
        started = time.monotonic()

        def report(message):
            print(message, file=sys.stderr)
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            print(stamp, message, file=log, flush=True)

        report(f"Guide rendering started. Log: {log.name}")
        try:
            pages = render()
            report(f"Rendered {pages} pages ({OUT.stat().st_size} bytes)")
        except BaseException as error:
            report(f"Guide rendering failed with {type(error).__name__}")
            raise
        finally:
            report(f"Guide rendering finished after {time.monotonic() - started:.2f}s. Log: {log.name}")
