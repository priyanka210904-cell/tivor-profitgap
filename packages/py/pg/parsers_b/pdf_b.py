"""Engine B (PDF with a text layer): the same job as engine A, done differently. It reads every character with
pdfium (pypdfium2, a separate PDF library from engine A's pdfminer): its box, font size, render mode, fill colour
and whether pdfium could map the glyph to a character. It builds its own words, lines and cells from those
characters, in the same inventory shape, so the two readings can be compared.

Not printed, so dropped and flagged hidden_text: invisible render modes, white fill, text under 1pt, off the page.
The same glyph drawn twice at one place is kept once. A small raised glyph after a number is its own marker cell.
A glyph pdfium cannot map is flagged text_layer_lie.
"""

from __future__ import annotations

import ctypes
import math
import re
import statistics

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from pg.core import inventory
from pg.core.flags import flag

ENGINE = f"B:pdfium@{pdfium.version.PYPDFIUM_INFO}"
DIGITS = set("0123456789,.")


def inventory_pdf(data: bytes, file_sha256: str) -> dict:
    rows, flags = [], []
    pdf = pdfium.PdfDocument(data)
    try:
        for page_no in range(1, len(pdf) + 1):
            page = pdf[page_no - 1]
            glyphs, hidden = _glyphs(page)
            if hidden:
                flags.append(flag("hidden_text", f"page {page_no}: {hidden} characters are not printed"))
            if not glyphs:
                flags.append(flag("cannot_extract_no_text_layer", f"page {page_no} has no printed text layer"))
                continue
            for line_no, line in enumerate(_lines(glyphs), 1):
                rows.append(({"page": page_no, "line": line_no}, _cells(line)))
    finally:
        pdf.close()
    _repeated_lines(rows)
    return inventory.build(ENGINE, file_sha256, "pdf", "", rows, flags)


def _glyphs(page) -> tuple[list[dict], int]:
    """Printed characters of one page (top-left frame, as displayed) and how many were dropped as not printed."""
    rotation = page.get_rotation()
    width, height = page.get_width(), page.get_height()  # as displayed; character boxes are on the unrotated page
    if rotation in (90, 270):
        width, height = height, width
    text = page.get_textpage()
    order, filled = {}, []
    for i, obj in enumerate(page.get_objects(max_depth=5)):  # drawing order, and filled shapes that can cover text
        order[ctypes.cast(obj.raw, ctypes.c_void_p).value] = i
        mode, stroke = ctypes.c_int(), ctypes.c_int()
        if obj.type == raw.FPDF_PAGEOBJ_PATH and raw.FPDFPath_GetDrawMode(obj.raw, ctypes.byref(mode), ctypes.byref(stroke)) and mode.value:
            rgba = [ctypes.c_uint() for _ in range(4)]
            raw.FPDFPageObj_GetFillColor(obj.raw, *(ctypes.byref(c) for c in rgba))
            filled.append((i, obj.get_bounds(), sum(c.value for c in rgba[:3]) < 3 * 128))   # dark: white text reads on it
    out, hidden, kept, word, space = [], 0, {}, 0, False
    fill = [ctypes.c_uint() for _ in range(4)]
    for i in range(text.count_chars()):
        ch = text.get_text_range(i, 1)
        if not ch.strip():
            word, space = word + 1, space or ch == " "  # a printed space, or a line break pdfium made up
            continue
        left, bottom, right, top = text.get_charbox(i, loose=True)
        obj = raw.FPDFText_GetTextObject(text.raw, i)
        index = order.get(ctypes.cast(obj, ctypes.c_void_p).value, -1) if obj else -1
        mode = raw.FPDFTextObj_GetTextRenderMode(obj) if obj else 0
        raw.FPDFText_GetFillColor(text.raw, i, *(ctypes.byref(c) for c in fill))
        size = raw.FPDFText_GetFontSize(text.raw, i)
        cx, cy = (left + right) / 2, (bottom + top) / 2
        over = [(j, dark) for j, (l, b, r, t), dark in filled if l <= cx <= r and b <= cy <= t]
        covered = any(j > index >= 0 for j, _ in over)
        under = [(j, dark) for j, dark in over if j < index]
        white = all(c.value >= 250 for c in fill[:3]) and not (under and max(under)[1])   # white on a dark band is printed
        if mode in (3, 7) or white or covered or size < 1 or not (0 <= cx <= width and 0 <= cy <= height):
            hidden += 1
            continue
        angle = raw.FPDFText_GetCharAngle(text.raw, i)
        x0, y0, x1, y1 = _displayed(left, bottom, right, top, width, height, rotation)
        g = {"c": ch, "w": word, "sp": space, "x0": x0, "x1": x1, "top": y0, "bottom": y1, "size": size,
             "turn": (_quarter(angle) + 4 - rotation // 90) % 4, "i": i,
             "lie": bool(raw.FPDFText_HasUnicodeMapError(text.raw, i)) or ch in "\ufffd\x00"}
        space = False
        same = kept.setdefault((ch, round(y0)), [])
        if any(abs(k["x0"] - x0) <= 0.6 and k["i"] != i - 1 for k in same):  # float-ok: page geometry, not money
            continue  # the same glyph drawn again at the same place (a ligature's letters share one box: kept)
        same.append(g)
        out.append(g)
    for g in out:  # turned text: turn its box so it reads left to right
        if g["turn"]:
            g.update(_turned(g, width, height, rotation))
    return out, hidden


def _displayed(left, bottom, right, top, width, height, rotation):
    """PDF user space (y up) -> the page as displayed (y down), after the page's /Rotate."""
    pts = [(x, height - y) for x in (left, right) for y in (bottom, top)]
    for _ in range(rotation // 90):
        pts = [(height - y, x) for x, y in pts]
        width, height = height, width
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _quarter(angle: float) -> int:  # float-ok: page geometry, not money
    """pdfium's character angle (radians, measured clockwise) -> clockwise quarter turns needed to read it."""
    return -round(angle / (math.pi / 2)) % 4


def _turned(g, width, height, rotation):
    w, h = (height, width) if rotation in (90, 270) else (width, height)
    x0, y0, x1, y1 = g["x0"], g["top"], g["x1"], g["bottom"]
    turn = g["turn"]
    if turn == 1:
        x0, y0, x1, y1 = h - y1, x0, h - y0, x1
    elif turn == 2:
        x0, y0, x1, y1 = w - x1, h - y1, w - x0, h - y0
    elif turn == 3:
        x0, y0, x1, y1 = y0, w - x1, y1, w - x0
    return {"x0": x0, "top": y0, "x1": x1, "bottom": y1}


def _lines(glyphs: list[dict]) -> list[list[dict]]:
    out = []
    for turn in sorted({g["turn"] for g in glyphs}):
        out += _lines_one_way([g for g in glyphs if g["turn"] == turn])
    return out


def _lines_one_way(glyphs: list[dict]) -> list[list[dict]]:
    median = statistics.median(g["size"] for g in glyphs)
    lines: list[list[dict]] = []
    for g in sorted((g for g in glyphs if g["size"] >= 0.8 * median), key=lambda g: (g["bottom"], g["x0"])):  # float-ok: page geometry, not money
        if lines and abs(lines[-1][0]["bottom"] - g["bottom"]) <= max(2.0, 0.3 * g["size"]):  # float-ok: page geometry, not money
            lines[-1].append(g)
        else:
            lines.append([g])
    for g in (g for g in glyphs if g["size"] < 0.8 * median):  # small glyphs: markers on a line, or their own line  float-ok: page geometry, not money
        home = next((ln for ln in lines if min(x["top"] for x in ln) - 1 <= (g["top"] + g["bottom"]) / 2 <= ln[0]["bottom"] + 1), None)
        g["marker"] = home is not None and g["bottom"] < home[0]["bottom"] - 0.15 * median  # float-ok: page geometry, not money
        if home is None:
            home = []
            lines.append(home)
        home.append(g)
    return [sorted(ln, key=lambda g: g["x0"]) for ln in sorted(lines, key=lambda ln: ln[0]["bottom"])]


def _cells(line: list[dict]) -> list[tuple[str, dict]]:
    """Glyphs -> cells: a gap wider than 0.6 x the font size, or a marker, starts a new cell."""
    groups: list[list[dict]] = []
    for g in line:
        if not groups or g.get("marker") or groups[-1][-1].get("marker") or g["x0"] - groups[-1][-1]["x1"] > 0.6 * g["size"]:  # float-ok: page geometry, not money
            groups.append([g])
        else:
            groups[-1].append(g)
    out = []
    for grp in groups:
        text = grp[0]["c"]
        for prev, g in zip(grp, grp[1:]):
            spaced = g["w"] != prev["w"] and (g["sp"] or not (g["c"] in DIGITS and prev["c"] in DIGITS))
            text += (" " if spaced else "") + g["c"]
        extra = {"bbox": [f"{min(g['x0'] for g in grp):.1f}", f"{min(g['top'] for g in grp):.1f}",
                          f"{max(g['x1'] for g in grp):.1f}", f"{max(g['bottom'] for g in grp):.1f}"]}
        if grp[0].get("marker"):
            extra["kind"] = "marker"
        if any(g["lie"] for g in grp):
            extra["flags"] = ["text_layer_lie"]
        if re.fullmatch(r"[\d,]*\d[.,]", text):
            extra["flags"] = extra.get("flags", []) + ["digit_spill_suspect"]
        out.append((text, extra))
    return out


def _repeated_lines(rows: list) -> None:
    """Lines repeated at the same height near the top or bottom of (nearly) every page, with no amount in them,
    are headers or footers."""
    pages = {w["page"] for w, _ in rows}
    if len(pages) < 2:
        return
    count = {}
    for where, _ in rows:
        count[where["page"]] = count.get(where["page"], 0) + 1
    edge = lambda w: w["line"] <= 6 or w["line"] > count[w["page"]] - 6
    key = lambda cells: (re.sub(r"\d", "#", " ".join(t for t, _ in cells)), round(float(cells[0][1]["bbox"][1]) / 3))  # float-ok: page geometry, not money
    seen: dict = {}
    for where, cells in rows:
        if edge(where):
            seen.setdefault(key(cells), set()).add(where["page"])
    for where, cells in rows:
        text = " ".join(t for t, _ in cells)
        if edge(where) and len(seen[key(cells)]) >= max(2, len(pages) - 1) and not re.search(r"\d\.\d\d(?!\d)", text):
            for _, extra in cells:
                extra["kind"] = "text"
                extra["flags"] = extra.get("flags", []) + ["content_outside_table"]
