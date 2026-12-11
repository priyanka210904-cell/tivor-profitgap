"""The highlighted proof view (02 §13 "Proof links": "a file locator -> page and line box highlighted (PDF) or sheet
and cell selected (Excel/CSV grid)"; 05 §4 "Proof item": "Open goes to the source page image or cell view"; CLAUDE.md
W13, §9.2 items 107-108). Drawn by the server; the browser only shows the picture.

    show(data, fmt, inventory, place, expect=None) -> Shown(png, marked, box, note)
    page(name, place_words, shown) -> the HTML page that holds the picture

The place is matched against engine A's cell inventory of the original (the one step 4 stored, pg.inventories),
with the same rule as the re-read service (pg.checks.locator): every key of the place must equal the cell's own
address. A box is drawn only when exactly ONE cell is there, and only when it can be placed exactly:

- PDF: the cell's box on the page (pg.parsers.pdf_a writes `bbox`, in points from the top-left of the page as
  shown). Before drawing it, the page's own text inside that box is read again by a second, separate PDF library
  (pdfium) and must equal the cell's printed characters; otherwise nothing is marked. A turned page is not marked.
- Excel: the cell's own address (`cell`, e.g. "F22") on its sheet; CSV, TSV, TXT and Word: line and field.
- When the proof carries the printed characters code confirmed (`expect`), the cell must print exactly those.

Zero cells, several cells, no box, a turned page, or any difference: the page (or the rows around the line) is shown
with NOTHING marked, and the note says why in plain words. Never a guess.

Monochrome only (U4): the page is shown in greys; the mark is a heavy black outline, a dashed outer outline and a
hatched band in the margin (pattern, not colour).
"""

from __future__ import annotations

import base64
import html
import io
import re
from dataclasses import dataclass

from PIL import Image, ImageDraw

PDF_SCALE = 2                   # pixels per point of the drawn PDF page
PAD_PT = "0.5"                  # points around a cell's box when its text is read again (bbox is rounded to 0.1)
WINDOW_ROWS = 10                # rows shown above and below the place in a grid
WINDOW_COLS = 5                 # columns shown either side of the place in a grid
CELL_CHARS = 40                 # longest text drawn in a grid cell that is not the marked one
GRID_FORMATS = {"csv", "tsv", "txt", "xlsx", "xlsm", "xls", "xlsb", "docx", "doc"}
EXCEL_REF = re.compile(r"^([A-Z]{1,3})([0-9]+)$")
INK, PAPER, RULE, SHADE = 0, 255, 170, 235       # grey levels (monochrome)


@dataclass
class Shown:
    png: bytes | None           # the picture, or None when nothing can be drawn
    marked: bool                # True only when a box was drawn at exactly one confirmed place
    box: tuple[int, int, int, int] | None    # the marked cell's box in the picture's pixels
    note: str                   # plain words: what is shown and, when nothing is marked, why


def _norm(v):
    """Whole numbers and their digit strings compare equal (page 3 == "3"); nothing else is loosened."""
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return str(v)
    if isinstance(v, (list, tuple)):
        return tuple(_norm(x) for x in v)
    return v


def matches(inventory: dict | None, place: dict | None) -> list[dict]:
    """The cells whose address holds every key of the place (the re-read service's rule)."""
    if not inventory or not place:
        return []
    want = {k: _norm(v) for k, v in place.items()}
    return [c for c in (inventory.get("cells") or {}).values()
            if all(_norm((c.get("locator") or {}).get(k)) == v for k, v in want.items())]


def _whole(v) -> int | None:
    try:
        n = int(str(v))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def show(data: bytes, fmt: str, inventory: dict | None, place: dict | None, expect: str | None = None) -> Shown:
    if not place:
        return Shown(None, False, None, "No single place was named, so there is nothing to mark.")
    hits = matches(inventory, place)
    why = _why_not(inventory, hits, expect)
    if fmt == "pdf":
        return _pdf(data, place, hits[0] if not why else None, why)
    if fmt in GRID_FORMATS:
        return _grid(inventory, place, hits[0] if not why else None, why)
    return Shown(None, False, None, "We cannot draw this kind of file yet. The place is named in words above.")


def _why_not(inventory: dict | None, hits: list[dict], expect: str | None) -> str | None:
    if inventory is None:
        return "We could not read this file again to find the place, so nothing is marked."
    if not hits:
        return "We could not find that exact place in the file, so nothing is marked."
    if len(hits) > 1:
        return "That place matches more than one spot in the file, so nothing is marked."
    if expect is not None and hits[0].get("printed_text") != expect:
        return ("The cell at that place does not print the figure the proof cites (the place may be where its line "
                "starts, not the figure's own cell), so nothing is marked.")
    return None


# ---------------------------------------------------------------- PDF: the page, the cell's box

def _pdf(data: bytes, place: dict, hit: dict | None, why: str | None) -> Shown:
    import pypdfium2 as pdfium

    page_no = _whole(place.get("page"))
    if page_no is None:
        return Shown(None, False, None, why or "No page was named, so there is nothing to show.")
    pdf = pdfium.PdfDocument(data)
    try:
        if page_no > len(pdf):
            return Shown(None, False, None, "This file has no such page.")
        page = pdf[page_no - 1]
        img = page.render(scale=PDF_SCALE).to_pil().convert("L")          # greys only (U4)
        box, why = _pdf_box(page, hit, img.size, why) if hit is not None else (None, why)
        only_page = set(place) <= {"page", "kind"}
    finally:
        pdf.close()
    if box is not None:
        _mark(img, box, outer=True)
        return Shown(_png(img), True, box, "The box marks the place on the page. We read the page's own text inside "
                                           "the box again, a different way, and it matches.")
    if only_page:
        return Shown(_png(img), False, None, "The whole page is shown. No single place on it was named.")
    return Shown(_png(img), False, None, f"{why} The whole page is shown.")


def _pdf_box(page, hit: dict, size: tuple[int, int], why: str | None):
    """The cell's box in pixels, or (None, reason). pdfminer's frame: points from the top-left of the media box;
    pdfium draws the crop box. The text pdfium finds inside the box must be the cell's printed characters."""
    if page.get_rotation() % 360:
        return None, "This page is turned, so we could not mark the place exactly. Nothing is marked."
    bbox = (hit.get("locator") or {}).get("bbox")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None, "This place has no box on the page, so nothing is marked."
    try:
        x0, y0, x1, y1 = (float(v) for v in bbox)                         # float-ok: page geometry, not money
    except (TypeError, ValueError):
        return None, "This place has no box on the page, so nothing is marked."
    mx0, _, _, my1 = page.get_mediabox()
    cx0, _, _, cy1 = page.get_cropbox()
    pad = float(PAD_PT)                                                     # float-ok: page geometry, not money
    seen = page.get_textpage().get_text_bounded(left=mx0 + x0 - pad, bottom=my1 - y1 - pad,
                                                right=mx0 + x1 + pad, top=my1 - y0 + pad)
    if _squash(seen) != _squash(hit.get("printed_text", "")):
        return None, "The page's own text at that place did not match exactly, so nothing is marked."
    px0 = int((mx0 + x0 - cx0) * PDF_SCALE)
    px1 = int((mx0 + x1 - cx0) * PDF_SCALE) + 1
    py0 = int((cy1 - my1 + y0) * PDF_SCALE)
    py1 = int((cy1 - my1 + y1) * PDF_SCALE) + 1
    if px0 < 0 or py0 < 0 or px1 > size[0] or py1 > size[1] or px1 <= px0 or py1 <= py0:
        return None, "That place is outside the printed page, so nothing is marked."
    return (px0, py0, px1, py1), None


# ---------------------------------------------------------------- grid: Excel by address, text by line and field

def _address(cell: dict) -> tuple[str | None, int, int] | None:
    """(sheet or part, row, column) of a cell: Excel by its own address, everything else by line and field."""
    loc = cell.get("locator") or {}
    group = loc.get("sheet") or loc.get("part")
    ref = loc.get("cell")
    if isinstance(ref, str) and (m := EXCEL_REF.match(ref)):
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        return group, int(m.group(2)), col
    line, field = _whole(loc.get("line")), _whole(loc.get("field"))
    if line is None or field is None:
        return None
    return group, line, field


def _grid(inventory: dict | None, place: dict, hit: dict | None, why: str | None) -> Shown:
    excel = False
    if hit is not None:
        at = _address(hit)
        if at is None:
            return Shown(None, False, None, "This place has no row and column, so nothing is marked.")
        group, row, col = at
        excel = isinstance((hit.get("locator") or {}).get("cell"), str)
    else:                                       # nothing to mark: show the rows around the named line, if any
        ref = place.get("cell")
        m = EXCEL_REF.match(ref) if isinstance(ref, str) else None
        row = int(m.group(2)) if m else _whole(place.get("row") or place.get("line"))
        group, col, excel = place.get("sheet") or place.get("part"), 1, bool(m) or "sheet" in place
        if row is None or inventory is None:
            return Shown(None, False, None, why or "Nothing is marked.")
    cells = {}
    for c in (inventory or {}).get("cells", {}).values():
        a = _address(c)
        if a is not None and a[0] == group:
            cells[(a[1], a[2])] = c.get("printed_text", "")
    rows = list(range(max(1, row - WINDOW_ROWS), row + WINDOW_ROWS + 1))
    first = max(1, col - WINDOW_COLS)
    last = max([col] + [k for (r, k) in cells if r in rows and first <= k <= col + WINDOW_COLS])
    cols = list(range(first, last + 1))
    mark = (row, col) if hit is not None else None
    img, box = _draw_grid(group, rows, cols, cells, mark, excel)
    if box is not None:
        what = "cell" if excel else "line and field"
        return Shown(_png(img), True, box, f"The box marks the {what} where we read it in the original file.")
    return Shown(_png(img), False, None, f"{why} The rows around that place are shown.")


def _label(n: int, excel: bool) -> str:
    if not excel:
        return str(n)
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _draw_grid(group, rows, cols, cells, mark, excel):
    from pg.parsers_b.images import font

    face = font(14)
    text = {k: (v if k == mark or len(v) <= CELL_CHARS else v[:CELL_CHARS - 1] + "…") for k, v in cells.items()}
    widths = []
    for k in cols:
        w = max([face.getlength(_label(k, excel))] + [face.getlength(text.get((r, k), "")) for r in rows])
        widths.append(int(w) + 16)
    xs = [70]
    for w in widths:
        xs.append(xs[-1] + w)
    title_h, row_h = 34, 26
    height = title_h + row_h * (len(rows) + 1) + 12
    img = Image.new("L", (max(420, xs[-1] + 12), height), PAPER)
    d = ImageDraw.Draw(img)
    title = ("Sheet " + str(group)) if excel and group else (str(group) if group else "File")
    d.text((10, 8), title + ("  (column letters across, row numbers down)" if excel
                             else "  (field numbers across, line numbers down)"), fill=INK, font=face)
    top = title_h
    d.rectangle((0, top, xs[-1], top + row_h), fill=SHADE)
    for j, k in enumerate(cols):
        d.text((xs[j] + 6, top + 5), _label(k, excel), fill=INK, font=face)
    box = None
    for i, r in enumerate(rows, 1):
        y = top + row_h * i
        d.line((0, y, xs[-1], y), fill=RULE)
        d.text((16, y + 5), str(r), fill=INK, font=face)
        for j, k in enumerate(cols):
            d.line((xs[j], top, xs[j], top + row_h * (len(rows) + 1)), fill=RULE)
            if (r, k) in text:
                d.text((xs[j] + 6, y + 5), text[(r, k)], fill=INK, font=face)
            if (r, k) == mark:
                box = (xs[j], y, xs[j + 1], y + row_h)
    if box is not None:
        _mark(img, box, outer=False)
        _hatch(d, (0, box[1] + 2, 10, box[3] - 2))                         # a patterned strip at the row number
        _hatch(d, (box[0] + 2, top + row_h - 7, box[2] - 2, top + row_h - 1))   # and under the column heading
    return img, box


# ---------------------------------------------------------------- the mark (outline + pattern, no colour)

def _hatch(d: ImageDraw.ImageDraw, area: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = area
    if x1 <= x0 or y1 <= y0:
        return
    step = 6
    for s in range(x0 - (y1 - y0), x1, step):
        a = (max(s, x0), y0 + max(0, x0 - s))
        b = (min(s + (y1 - y0), x1), y0 + min(y1 - y0, x1 - s))
        if a[0] <= b[0]:
            d.line((a, b), fill=INK, width=1)


def _mark(img: Image.Image, box: tuple[int, int, int, int], outer: bool) -> None:
    """A heavy black outline; on a page also a dashed outer outline and a hatched band in the left margin, so the
    place is found at a glance on a full page."""
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    w, h = img.size
    d.rectangle((max(0, x0 - 3), max(0, y0 - 3), min(w - 1, x1 + 3), min(h - 1, y1 + 3)), outline=INK, width=3)
    if not outer:
        return
    ox0, oy0, ox1, oy1 = max(0, x0 - 9), max(0, y0 - 9), min(w - 1, x1 + 9), min(h - 1, y1 + 9)
    for x in range(ox0, ox1, 8):                                            # dashed outer outline
        d.line((x, oy0, min(x + 4, ox1), oy0), fill=INK)
        d.line((x, oy1, min(x + 4, ox1), oy1), fill=INK)
    for y in range(oy0, oy1, 8):
        d.line((ox0, y, ox0, min(y + 4, oy1)), fill=INK)
        d.line((ox1, y, ox1, min(y + 4, oy1)), fill=INK)
    _hatch(d, (2, max(0, y0 - 6), 20, min(h - 1, y1 + 6)))


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


# ---------------------------------------------------------------- the page around the picture

def page(name: str, place_words: str, shown: Shown) -> str:
    """A plain, monochrome page: the file's name, the place in words, the note and the picture. No script, nothing
    loaded from elsewhere (the picture is inside the page)."""
    title = "Where this figure is" if shown.marked else "The place in the original file"
    img = ("" if shown.png is None else
           f'<img src="data:image/png;base64,{base64.b64encode(shown.png).decode()}" alt="{html.escape(title)}: '
           f'{html.escape(place_words)}">')
    status = "Marked" if shown.marked else "Not marked"
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)}</title><style>"
        "body{margin:0;padding:16px;background:#fff;color:#000;font:16px/1.5 Inter,system-ui,sans-serif}"
        "h1{font-size:20px;margin:0 0 8px}p{margin:4px 0}.status{font-weight:600}"
        "figure{margin:16px 0 0;overflow:auto;border:1px solid #000}img{display:block;max-width:none}"
        "@media (prefers-color-scheme:dark){body{background:#000;color:#fff}figure{border-color:#fff}}"
        "</style></head><body>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(name)} · {html.escape(place_words)}</p>"
        f"<p class=\"status\">{'✓' if shown.marked else '!'} {status}</p>"
        f"<p>{html.escape(shown.note)}</p>"
        "<p>This link worked once. Open the proof again to see it again or to get the original file.</p>"
        f"<figure>{img}</figure></body></html>")
