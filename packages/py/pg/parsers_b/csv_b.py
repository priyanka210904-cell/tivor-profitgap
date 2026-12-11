"""Engine B (CSV): the same job as engine A, done differently. Its own decoding, clevercsv for the delimiter and the
split, and it is told nothing by recipe A. Same inventory shape, so the two readings can be compared.
"""

from __future__ import annotations

import io

import clevercsv

from pg.core import inventory
from pg.core.flags import flag

ENGINE = f"B:clevercsv@{getattr(clevercsv, '__version__', 'unknown')}"
DELIMITERS = [",", ";", "\t", "|"]


def inventory_csv(data: bytes, file_sha256: str) -> dict:
    flags = []
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
        flags.append(flag("encoding_uncertain", "not UTF-8; read as cp1252"))
    dialect = clevercsv.Detector().detect(text[:100_000], delimiters=DELIMITERS)
    if dialect is None:
        flags.append(flag("delimiter_uncertain", "clevercsv could not detect the delimiter"))
        return inventory.build(ENGINE, file_sha256, "csv", "", [], flags)

    # clevercsv does not report line numbers: count them, skip blank lines, and check the row really is there.
    lines = text.splitlines()
    rows, line = [], 1
    for cells in clevercsv.reader(io.StringIO(text, newline=""), dialect=dialect):
        if not any(c.strip() for c in cells):
            line += 1
            continue
        while line <= len(lines) and not lines[line - 1].strip():
            line += 1
        first = next(c for c in cells if c.strip()).strip().splitlines()[0]
        if line > len(lines) or first not in lines[line - 1]:
            flags.append(flag("row_line_mismatch", f"row starting {first!r} not found on line {line}"))
        rows.append((line, cells))
        line += 1 + sum(c.count("\n") for c in cells)
    return inventory.build(ENGINE, file_sha256, "csv", dialect.delimiter, rows, flags)


ENGINE_FIXED = "B:fixed-width-gutters@1.0"


def _decode(data: bytes) -> tuple[str, list]:
    try:
        return data.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), [flag("encoding_uncertain", "not UTF-8; read as cp1252")]


def looks_fixed_width(data: bytes) -> bool:
    """No delimiter on most lines, and at least one gutter (a blank column running down the lines)."""
    text, _ = _decode(data)
    lines = [ln for ln in text.splitlines()[:400] if ln.strip()]
    if len(lines) < 2 or sum(any(d in ln for d in DELIMITERS) for ln in lines) * 5 >= len(lines):
        return False
    return len(_segments(lines)) >= 2


def _segments(lines: list[str]) -> list[tuple[int, int]]:
    """The columns of a fixed-width layout: runs of character positions between gutters, where a gutter is a
    position blank on at least 80% of the lines (so a title line across the columns does not hide them)."""
    width = max(len(ln) for ln in lines)
    blank = [sum(i >= len(ln) or ln[i] == " " for ln in lines) * 5 >= len(lines) * 4 for i in range(width)]
    out, start = [], None
    for i, b in enumerate(blank + [True]):
        if not b and start is None:
            start = i
        elif b and start is not None:
            out.append((start, i))
            start = None
    return out


def inventory_fixed(data: bytes, file_sha256: str) -> dict:
    """Engine B for a fixed-width file: its own gutter finding cuts every line into the same columns."""
    text, flags = _decode(data)
    numbered = [(n, ln.rstrip("\r")) for n, ln in enumerate(text.split("\n"), 1) if ln.strip()]
    segs = _segments([ln for _, ln in numbered])
    rows = [(n, [ln[a:b].strip() for a, b in segs]) for n, ln in numbered]
    return inventory.build(ENGINE_FIXED, file_sha256, "txt_fixed", "", rows, flags)
