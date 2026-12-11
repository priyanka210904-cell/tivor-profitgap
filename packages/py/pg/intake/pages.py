"""The step-1 tester's view: the FIRST and LAST page image of a file (04 step 1 "route = page images of the first
and last page (not the text code used)"; CLAUDE.md §9.2 item 88).

    first_last_images(data, fmt)    # [(locator, png_bytes)] (one or two), or None when this format has no view yet

PDF: the page rendered by pdfium (not pdfminer, which code read). Spreadsheets and delimited text: the cell grid
drawn from the SECOND engine (pg.parsers_b.images on pg.parsers_b's inventory). Word: the paragraphs and
table rows as the second engine (docx2python) reads them, drawn the same way. In every case the tester looks at a
different route from the text code used (engine A, pg.parsers).
"""

from __future__ import annotations

import io



def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _pdf(data: bytes) -> list[tuple[dict, bytes]]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        last = len(pdf)
        pages = [1] if last == 1 else [1, last]
        return [({"page": p}, _png(pdf[p - 1].render(scale=1.5).to_pil())) for p in pages]  # float-ok: render scale
    finally:
        pdf.close()


def _dated(cells: list[str]) -> bool:
    """A row holds a full printed date (any order: only whether a date is there matters, not which)."""
    from pg.core.dates import parse_printed_yy

    return any(parse_printed_yy(str(c or "").strip()[:10], "DMY")[0] is not None for c in cells if c)


def _grid(data: bytes, fmt: str) -> list[tuple[dict, bytes]]:
    """First and last page of the records. A workbook's last sheet is often not records at all (a summary, a list
    of checks): its last page then shows no date, and the tester cannot read the period's end (job J-2026-4255F2,
    2026-11-30: the last sheet was "Data Validation"). The last page is therefore the last block of rows that holds
    a printed date, in sheet order; with no dated block anywhere, the last block as before. The rule reads only the
    second engine's cells, never code's own period, so the tester's reading stays independent."""
    import hashlib

    from pg.parsers_b.images import ROWS_PER_IMAGE, page_images

    images = page_images(data, fmt, hashlib.sha256(data).hexdigest())
    if len(images) <= 2:
        return images
    last = len(images) - 1
    if fmt in ("xlsx", "xlsm"):
        from pg.parsers_b import inventory_b
        from pg.parsers_b.images import grid

        inv = inventory_b(data, fmt, "")
        blocks = [] if inv is None else [rows[i:i + ROWS_PER_IMAGE] for _key, rows in grid(inv)
                  for i in range(0, len(rows), ROWS_PER_IMAGE)]
        if len(blocks) == len(images):                 # the same blocks page_images drew, in the same order
            dated = [i for i, block in enumerate(blocks) if any(_dated(cells) for _n, cells in block)]
            if dated:
                last = dated[-1]
    return [images[0], images[last]] if last else [images[0]]


def first_last_images(data: bytes, fmt: str) -> list[tuple[dict, bytes]] | None:
    if fmt == "pdf":
        return _pdf(data)
    if fmt in ("csv", "tsv", "txt", "xlsx", "xlsm", "docx"):
        return _grid(data, fmt) or None
    return None
