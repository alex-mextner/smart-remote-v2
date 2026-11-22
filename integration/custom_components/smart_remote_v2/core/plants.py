"""Read-only plant list pagination; transport limits never discard a nearby plant."""

from .wire import _utf8_chunks

# Leave room for the page heading and UTF-8 fragment boundary overhead.
# 64 x 48-byte radio fragments is a limit on encoded fragments, not just text size.
BODY_BYTES = 2700


def summary_text(readings):
    """Return every nearby plant in the same order used by the display and speech."""
    return "\n".join(f"{r['label']}: {r['summary']}" for r in readings) or "Рядом нет растений"


def pages(readings):
    """Keep whole rows together when possible; split very long rows without loss.

    A page is one atomic text snapshot on the handset. The user navigates a list,
    never a write-capable per-pot screen. The full text is separately available
    for speech even if a particular radio transfer fails.
    """
    rows = [f"{r['label']}: {r['summary']}" for r in readings] or ["Рядом нет растений"]
    bodies, current = [], ""
    for row in rows:
        # HA display values and local administrator labels may contain controls.
        row = "".join(c if ord(c) >= 32 or c == "\n" else " " for c in row)
        for part in _utf8_chunks(row, BODY_BYTES):
            candidate = current + ("\n" if current else "") + part
            if len(candidate.encode("utf-8")) > BODY_BYTES:
                bodies.append(current)
                current = part
            else:
                current = candidate
    if current:
        bodies.append(current)
    total = len(bodies)
    return tuple(
        f"Страница {n + 1}/{total} | Растений: {len(readings)}\n{body}"
        for n, body in enumerate(bodies)
    )
