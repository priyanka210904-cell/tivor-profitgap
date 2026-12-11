"""Page images of a file, the testers' visual route (03 §6.4 route `page_image`; CLAUDE.md §9.2 item 88).

PDF: each page rendered by pdfium. XML, OFX/QFX/.qbo, XBRL and inline XBRL: the pretty-printed source, 80 lines per
image, with its line numbers (item 88). Every other readable format (CSV, TSV, TXT, Excel, Word): the cell grid drawn
from the SECOND engine's inventory (pg.parsers_b.inventory_b), never from reader A's, in blocks of rows, each with
its row numbers and column letters, exactly as printed. "First and last page" = the first and last image.

    page_images(data, fmt, file_sha256)   # [(locator, png bytes)]; [] when no engine B reads the format
"""

from __future__ import annotations

import io
from math import ceil

from PIL import Image, ImageDraw, ImageFont

from pg.parsers_b import inventory_b

ROWS_PER_IMAGE = 60
SOURCE_LINES_PER_IMAGE = 80
SOURCE_FORMATS = {"xml_tally", "ofx", "xbrl", "ixbrl"}
MAX_COLS = 26
CELL_CHARS = 36                  # a full company name ("Aarav Industries Ltd. (Fictional)") fits in one cell
# Monospaced faces that carry the rupee sign and the en dash; Pillow's built-in face draws both as an empty box.
FONT_FILES = ("DejaVuSansMono.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "consola.ttf")


def font(size: int):
    for name in FONT_FILES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _pdf(data: bytes) -> list[tuple[dict, bytes]]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    out = []
    try:
        for i in range(len(pdf)):
            img = pdf[i].render(scale=1.5).to_pil()            # float-ok: render scale, not money
            buf = io.BytesIO()
            img.save(buf, "PNG")
            out.append(({"page": i + 1}, buf.getvalue()))
    finally:
        pdf.close()
    return out


def grid(inv: dict) -> list[tuple[str | None, list[tuple[int, list[str]]]]]:
    """[(sheet or part or None, [(row number as printed, [cell text by column])])] from an inventory."""
    groups: dict = {}
    for row in inv["rows"]:
        key = row.get("sheet") or row.get("part")
        texts = [inv["cells"][c]["printed_text"] if c else "" for c in row["cells"]]
        groups.setdefault(key, []).append((row["line"], texts))
    return list(groups.items())


def shown_cells(cells: list[str], widths: list[int]) -> list[str]:
    """The text drawn in each cell. As in a spreadsheet, a long text runs on into the empty cells to its right (each
    lends its width and its 16 px padding = 2 characters); only text longer than that room is cut, marked with "…".
    A cut title lost its units ("Consolidated Balance Sheets - USD ($) $ in Thou…"; J-2026-C3A915). In characters;
    render_block applies the same run-on in measured pixels and widens a column instead of cutting."""
    out = []
    for j, text in enumerate(cells[:len(widths)]):
        room = widths[j]
        k = j + 1
        while k < len(widths) and (k >= len(cells) or cells[k] == ""):
            room += widths[k] + 2
            k += 1
        out.append(text if len(text) <= room else text[:room - 1] + "…")
    return out


def render_block(title: str | None, rows: list[tuple[int, list[str]]]) -> bytes:
    """One block of the cell grid. Every cell is drawn whole, exactly as stored (04 §5.2a, 0b3823e): a column is as
    wide as its longest text up to CELL_CHARS characters; a longer text runs on into the empty cells to its right
    (8f74012), and where that room is still short its column widens. Widths are the face's measured pixels, so no
    text reaches the next drawn cell (test_cannot_see)."""
    face = font(14)
    cap = CELL_CHARS * face.getlength("M")
    ncols = min(MAX_COLS, max((len(r) for _, r in rows), default=1))
    widths = [min(cap, max([face.getlength(col_letter(j + 1))]
                           + [face.getlength(r[j]) for _, r in rows if j < len(r)])) for j in range(ncols)]
    for _, cells in rows:
        for j, text in enumerate(cells[:ncols]):
            if not text:
                continue
            k = j + 1
            while k < ncols and (k >= len(cells) or cells[k] == ""):
                k += 1
            room = sum(widths[j:k]) + 16 * (k - j - 1)        # each empty cell lends its width and its padding
            widths[j] += max(0, face.getlength(text) - room)
    xs = [60]
    for w in widths:
        xs.append(xs[-1] + ceil(w) + 16)
    height = 24 * (len(rows) + 1) + (30 if title else 10)
    img = Image.new("RGB", (max(400, xs[-1] + 10), height), "white")
    draw = ImageDraw.Draw(img)
    top = 10
    if title:
        draw.text((10, 8), title, fill="black", font=face)
        top = 30
    for j in range(ncols):
        draw.text((xs[j] + 4, top), col_letter(j + 1), fill="black", font=face)
    for i, (line, cells) in enumerate(rows, 1):
        y = top + 24 * i
        draw.line((10, y - 2, xs[-1], y - 2), fill=(200, 200, 200))
        draw.text((10, y), str(line), fill="black", font=face)
        for j, text in enumerate(cells[:ncols]):
            if text:
                draw.text((xs[j] + 4, y), text, fill="black", font=face)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def pretty_source(data: bytes, fmt: str) -> list[str]:
    """The file's source, one element per line and indented, decoded as the file declares (never executed: entities,
    DTDs and network access are refused by the hardened parser). OFX 1.x (SGML) is shown line by line as stored."""
    from lxml import etree

    from pg.parsers.xmlsafe import Refused, clean_text, parse
    try:
        root, _ = parse(data)
        text = etree.tostring(root, pretty_print=True, encoding="unicode")
    except (Refused, etree.XMLSyntaxError, ValueError):
        text = clean_text(data)[0]
        if fmt != "ofx":
            return [line.rstrip() for line in text.splitlines()]
        import re
        text = re.sub(r">\s*<", ">\n<", text)
    return [line.rstrip() for line in text.splitlines() if line.strip()]


def render_source(lines: list[tuple[int, str]]) -> bytes:
    face = font(13)
    cw = max(1, round(face.getlength("M")))
    width = max(len(t) for _, t in lines) if lines else 10
    img = Image.new("RGB", (max(400, 70 + cw * min(width, 160)), 20 * len(lines) + 20), "white")
    draw = ImageDraw.Draw(img)
    for i, (n, text) in enumerate(lines):
        y = 10 + 20 * i
        draw.text((10, y), str(n), fill="black", font=face)
        draw.text((60, y), text if len(text) <= 160 else text[:159] + "…", fill="black", font=face)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def page_images(data: bytes, fmt: str, file_sha256: str = "") -> list[tuple[dict, bytes]]:
    if fmt == "pdf":
        return _pdf(data)
    if fmt in SOURCE_FORMATS:
        lines = list(enumerate(pretty_source(data, fmt), 1))
        return [({"source_lines": [block[0][0], block[-1][0]]}, render_source(block))
                for block in (lines[i:i + SOURCE_LINES_PER_IMAGE] for i in range(0, len(lines), SOURCE_LINES_PER_IMAGE))]
    inv = inventory_b(data, fmt, file_sha256)
    if inv is None:
        return []
    out = []
    for key, rows in grid(inv):
        for start in range(0, len(rows), ROWS_PER_IMAGE):
            block = rows[start:start + ROWS_PER_IMAGE]
            first, last = block[0][0], block[-1][0]
            ncols = min(MAX_COLS, max(len(r) for _, r in block))
            locator = ({"sheet": key, "range": f"A{first}:{col_letter(ncols)}{last}"} if key and fmt in ("xlsx", "xlsm", "xls", "xlsb")
                       else {"part": key, "lines": [first, last]} if key else {"lines": [first, last]})
            out.append((locator, render_block(key, block)))
    return out
