"""Engine B (Word .docx): the same job as engine A, done differently. It takes docx2python's view of the document
(a separate library: tables -> rows -> cells -> paragraphs, plus headers, footers and footnotes) and builds the same
inventory shape. Paragraphs outside tables become rows of their own; a tab inside a paragraph starts a new cell; a
cell whose lines hold several dates or amounts is split into one row per line, other wrapped text is joined.
"""

from __future__ import annotations

import io
import re

import docx2python as d2p_package
from docx2python import docx2python

from pg.core import inventory
from pg.core.inventory import kind_of

ENGINE = f"B:docx2python@{getattr(d2p_package, '__version__', '?')}"
MARKER = re.compile(r"----[a-z]+\d*----|----media/[^-]+----")  # docx2python's own markers for notes and images


def inventory_docx(data: bytes, file_sha256: str) -> dict:
    with docx2python(io.BytesIO(data)) as doc:
        parts = [("body", doc.body), ("header", doc.header), ("footer", doc.footer), ("footnotes", doc.footnotes)]
    rows, line = [], 0
    for part, tables in parts:
        for t, table in enumerate(tables or []):
            for r, row in enumerate(table):
                for cells in _rows(row):
                    line += 1
                    rows.append(({"part": part, "line": line},
                                 [(text, {"path": f"{part}/t{t}/r{r}/c{c}",
                                          "flags": sorted(set(fl) | (set() if part == "body" else {"content_outside_table"}))})
                                  for c, (text, fl) in enumerate(cells)]))
    return inventory.build(ENGINE, file_sha256, "docx", "", rows, [])


def _rows(row: list) -> list[list[tuple[str, list]]]:
    """One docx2python row -> printed rows of (cell text, flags)."""
    cells = [[_clean(p) for p in cell if _clean(p)] for cell in row]
    if len(cells) == 1:  # free paragraphs: each one is its own row, cut at tabs
        return [[(x.strip(), []) for x in p.split("\t") if x.strip()] for p in cells[0]] or [[]]
    lines = [[x for p in cell for x in p.split("\n") if x.strip()] for cell in cells]
    stacked = any(len(c) > 1 and sum(kind_of(x) in ("money", "date") for x in c) > 1 for c in lines)
    if not stacked:
        return [[(" ".join(x.replace("\t", " ").strip() for x in c), []) for c in lines]]
    depth = max(len(c) for c in lines)  # a cell with fewer lines than the row: which row it belongs to is unknown
    return [[(c[i].strip(), ["row_line_mismatch"] if len(c) != depth else []) if i < len(c) else ("", [])
             for c in lines] for i in range(depth)]


def _clean(text: str) -> str:
    return MARKER.sub("", text).strip()
