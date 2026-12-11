"""The "page image" of a format with no pages (04 §5.2a, CLAUDE.md §9.2 item 88): the cell grid as a picture, row
numbers and column letters printed, cell text exactly as the SECOND engine stores it (no number formatting), one
image per block of 60 rows x up to 20 columns, per sheet. Testers on route `page_image` see this, not the cells
reader A's code read.

Second engines: delimited text = the stdlib csv module with its own dialect sniffing (independent of reader A's
scorer); Excel = python-calamine. Drawn with Pillow (PROGRESS.md D43: the spec's headless Chromium is not in the
local stack; the picture's content is the same grid).

    page_image_slices(conn, job_id, file_id)   # the hook step 3 uses: [slice_id] (PNG slices, route page_image)
"""

from __future__ import annotations

import csv
import io

from PIL import Image, ImageDraw, ImageFont

ROWS_PER_IMAGE = 60
MAX_COLS = 20
CELL_W, CELL_H, ROWNUM_W, MAX_CHARS = 150, 22, 56, 22


def col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def engine_b_grid(data: bytes, fmt: str) -> list[tuple[str | None, list[list[str]]]]:
    """[(sheet name or None, rows of cell text)] from the second engine."""
    if fmt in ("csv", "tsv", "txt"):
        text = data.decode("utf-8-sig") if _utf8(data) else data.decode("cp1252")
        try:
            dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel_tab if fmt == "tsv" else csv.excel
        return [(None, [row for row in csv.reader(io.StringIO(text), dialect)])]
    if fmt in ("xlsx", "xlsm"):
        from python_calamine import CalamineWorkbook

        wb = CalamineWorkbook.from_filelike(io.BytesIO(data))
        out = []
        for name in wb.sheet_names:
            rows = wb.get_sheet_by_name(name).to_python(skip_empty_area=False)
            out.append((name, [["" if v is None else str(v) for v in row] for row in rows]))
        return out
    raise NotImplementedError(f"no second engine for {fmt} yet")


def _utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def render_block(sheet: str | None, rows: list[list[str]], first_row: int, first_col: int = 1) -> bytes:
    ncols = min(MAX_COLS, max((len(r) for r in rows), default=1))
    width = ROWNUM_W + ncols * CELL_W + 1
    height = (len(rows) + 2) * CELL_H + 1
    img = Image.new("L", (width, height), 255)
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=13)
    d.text((4, 4), f"{'Sheet ' + sheet if sheet else 'File'}: rows {first_row}-{first_row + len(rows) - 1}",
           fill=0, font=font)
    y0 = CELL_H
    for j in range(ncols):
        x = ROWNUM_W + j * CELL_W
        d.rectangle([x, y0, x + CELL_W, y0 + CELL_H], outline=120, fill=235)
        d.text((x + 4, y0 + 4), col_letter(first_col + j), fill=0, font=font)
    for i, row in enumerate(rows):
        y = y0 + (i + 1) * CELL_H
        d.rectangle([0, y, ROWNUM_W, y + CELL_H], outline=120, fill=235)
        d.text((4, y + 4), str(first_row + i), fill=0, font=font)
        for j in range(ncols):
            x = ROWNUM_W + j * CELL_W
            d.rectangle([x, y, x + CELL_W, y + CELL_H], outline=180)
            value = row[first_col - 1 + j] if first_col - 1 + j < len(row) else ""
            if value:
                d.text((x + 4, y + 4), value if len(value) <= MAX_CHARS else value[: MAX_CHARS - 1] + "…",
                       fill=0, font=font)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def page_images(data: bytes, fmt: str) -> list[tuple[dict, bytes]]:
    images = []
    for sheet, rows in engine_b_grid(data, fmt):
        for start in range(0, len(rows), ROWS_PER_IMAGE):
            block = rows[start:start + ROWS_PER_IMAGE]
            if not any(any(v.strip() for v in r) for r in block):
                continue
            first = start + 1
            ncols = min(MAX_COLS, max((len(r) for r in block), default=1))
            locator = ({"sheet": sheet, "range": f"A{first}:{col_letter(ncols)}{first + len(block) - 1}"} if sheet
                       else {"lines": [first, first + len(block) - 1]})
            images.append((locator, render_block(sheet, block, first)))
    return images


def page_image_slices(conn, job_id: str, file_id: str) -> list[str] | None:
    from pg.crypto.files import read_file
    from services.orchestrator.queue.slices import add_slice

    row = conn.execute("SELECT r2_key, format::text FROM files WHERE id = %s", (file_id,)).fetchone()
    if row is None or row[0] is None:
        return None
    try:
        images = page_images(read_file(conn, file_id), row[1])
    except NotImplementedError:
        return None
    return [add_slice(conn, job_id=job_id, kind="file", route="page_image", file_id=file_id, content=png,
                      locator_range=locator) for locator, png in images]
