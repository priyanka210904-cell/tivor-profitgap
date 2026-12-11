"""What an AI session is served of a client file, built from the real readers (03 §6.4 routes).

    sample_slices(conn, job_id, file_id)      step 3, the recipe worker: engine A's view of a sample (first and last
                                              rows), route `cells` (CSV, TSV, TXT, Excel) or `text_layer` (PDF, Word)
    engine_b_slices(conn, job_id, file_id)    step 4, reader B: engine B's view of the whole file, route
                                              `cells_engine_b` or `text_engine_b`; never engine A's, never recipe A
    page_image_slices(conn, job_id, file_id)  steps 1, 3 and 5, the testers: page images (pg.parsers_b.images)

Each returns [slice_id], or None when no engine reads the file (a scan, an unknown format): the step then waits and
says so. Every line shows where each cell is (row / page and line, column letter or field) and its text exactly as
printed.
"""

from __future__ import annotations

import re

from pg.core.file_limits import UnsafeFile
from pg.parsers import inventory_a
from pg.parsers_b import inventory_b
from pg.parsers_b.images import col_letter, page_images
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.reading import source

HEAD_ROWS = 80
TAIL_ROWS = 25
SHAPE_ROWS = 40                             # at most this many middle rows: one per row shape the ends do not show
MAX_CHARS = 60_000                          # about 15k tokens, under the 20k slice limit
PAGED = {"pdf", "docx", "doc"}


def _where(inv: dict, row: dict) -> str:
    if "page" in row:
        return f"p{row['page']} l{row['line']}"
    if row.get("sheet"):
        return f"{row['sheet']}!{row['line']}"
    if row.get("part"):
        return f"{row['part']} l{row['line']}"
    return str(row["line"])


def _cell(inv: dict, cid: str, j: int) -> str:
    loc = inv["cells"][cid]["locator"]
    if "bbox" in loc:                                  # a PDF row skips empty columns: show where the cell sits
        x0, _, x1, _ = loc["bbox"]
        return f"x{x0.split(chr(46))[0]}-{x1.split(chr(46))[0]}: {inv['cells'][cid]['printed_text']}"
    name = loc.get("cell") or col_letter(loc.get("field", j + 1))
    return f"{name}: {inv['cells'][cid]['printed_text']}"


_NUMBER = re.compile(r"^[(\-−]?\s*(?:[₹$£€]|rs\.?|inr|usd)?\s*[\d,]*\d(?:\.\d+)?\s*\)?\s*(?:-|cr|dr)?$", re.I)
_DATE = re.compile(r"^(?:\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[ \-][a-z]{3,9}[ \-,]+\d{2,4}"
                   r"|[a-z]{3,9}\.? \d{1,2},? \d{4})$", re.I)
_TOTAL = re.compile(r"\b(?:total|sub-?total|grand total|b/f|c/f|brought forward|carried forward|balance)\b", re.I)


def cell_kind(text: str) -> str:
    """One letter per cell for a row's shape: N number, D date, T a total or balance word, W other text, E empty."""
    t = (text or "").strip()
    if not t:
        return "E"
    if _NUMBER.match(t):
        return "N"
    if _DATE.match(t):
        return "D"
    return "T" if _TOTAL.search(t) else "W"


def _shape(inv: dict, row: dict) -> tuple:
    """A row's cell kinds; a total cell also keeps its word, so a subtotal ("Total for April") and the grand total
    are different shapes (each needs its own rule in a plan)."""
    def kind(c):
        if not c:
            return "E"
        text = inv["cells"][c]["printed_text"]
        k = cell_kind(text)
        return f"T:{_TOTAL.search(text).group(0).lower()}" if k == "T" else k
    kinds = [kind(c) for c in row["cells"]]
    while kinds and kinds[-1] == "E":
        kinds.pop()
    return tuple(kinds)


def _line(inv: dict, row: dict) -> str:
    return f"{_where(inv, row)} | " + " | ".join(_cell(inv, c, j) for j, c in enumerate(row["cells"]) if c)


def view_lines(inv: dict, sample: bool, match_text: bool = False) -> list[str]:
    """The rows a session is served. A sample is the first HEAD_ROWS and the last TAIL_ROWS rows, plus one example
    of every row shape between them that the ends do not show (a subtotal, a heading, a note, a row whose date or
    amount does not read), at most SHAPE_ROWS: a plan can only handle a row its writer has seen (recipe rework,
    2026-11-13)."""
    if match_text:      # the step-3 sample: each row also as the recipe's patterns see it (restored 2026-11-27)
        from pg.recipes.reader_interpret import row_text

        line_of = lambda row: f"{_line(inv, row)}  >>  match text: {row_text(inv, row)}"    # noqa: E731
    else:
        line_of = lambda row: _line(inv, row)                                               # noqa: E731
    rows = inv["rows"]
    if not sample or len(rows) <= HEAD_ROWS + TAIL_ROWS:
        return [line_of(row) for row in rows]
    head, middle, tail = rows[:HEAD_ROWS], rows[HEAD_ROWS:-TAIL_ROWS], rows[-TAIL_ROWS:]
    seen = {_shape(inv, r) for r in head + tail}
    extra = []
    for row in middle:
        shape = _shape(inv, row)
        if shape not in seen and len(extra) < SHAPE_ROWS:
            seen.add(shape)
            extra.append(row)
    lines = [line_of(row) for row in head]
    lines.append(f"... {len(middle)} rows not shown in this sample"
                 + (f"; these {len(extra)} are one example of each other row shape found among them:" if extra
                    else " ..."))
    lines += [line_of(row) for row in extra]
    if extra:
        lines.append("... end of the examples; the last rows of the file follow ...")
    lines += [line_of(row) for row in tail]
    return lines


def _chunks(header: str, lines: list[str]) -> list[str]:
    out, cur = [], [header]
    size = len(header)
    for line in lines:
        if size + len(line) + 1 > MAX_CHARS and len(cur) > 1:
            out.append("\n".join(cur))
            cur, size = [header + " (continued)"], len(header)
        cur.append(line)
        size += len(line) + 1
    out.append("\n".join(cur))
    return out


def _slices(conn, job_id, file_id, inv, route, header, sample, match_text=False) -> list[str]:
    return [add_slice(conn, job_id=job_id, kind="file", route=route, file_id=file_id, content=text,
                      locator_range={"engine": inv["engine"]})
            for text in _chunks(header, view_lines(inv, sample, match_text))]


def sample_slices(conn, job_id: str, file_id: str) -> list[str] | None:
    try:
        src = source(conn, file_id)
        inv = inventory_a(src["data"], src["format"], src["sha256"])
    except (FileNotFoundError, UnsafeFile):
        return None
    if inv is None or not inv["rows"]:
        return None
    route = "text_layer" if src["format"] in PAGED else "cells"
    header = (f"File ({src['format'].upper()}), first reading engine. Each line: where | cell: text exactly as "
              "printed  >>  match text: the same row as the recipe's patterns (header_row_regex, start_regex, "
              "row_text_regex) are matched against. A sample: the first and the last rows, and one example of each "
              "other row shape in between.")
    return _slices(conn, job_id, file_id, inv, route, header, sample=True, match_text=True)


def engine_b_slices(conn, job_id: str, file_id: str) -> list[str] | None:
    try:
        src = source(conn, file_id)
        inv = inventory_b(src["data"], src["format"], src["sha256"])
    except (FileNotFoundError, UnsafeFile):
        return None
    if inv is None or not inv["rows"]:
        return None
    route = "text_engine_b" if src["format"] in PAGED else "cells_engine_b"
    header = (f"File ({src['format'].upper()}), second reading engine's view of the whole file. Each line: where | "
              "cell: text exactly as printed.")
    return _slices(conn, job_id, file_id, inv, route, header, sample=False)


def page_image_slices(conn, job_id: str, file_id: str) -> list[str] | None:
    try:
        src = source(conn, file_id)
        images = page_images(src["data"], src["format"], src["sha256"])
    except (FileNotFoundError, UnsafeFile):
        return None
    if not images:
        return None
    return [add_slice(conn, job_id=job_id, kind="file", route="page_image", file_id=file_id, content=png,
                      locator_range=locator) for locator, png in images]
