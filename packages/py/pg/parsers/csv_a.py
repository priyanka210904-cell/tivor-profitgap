"""Engine A (CSV): gets the file's bytes, splits them into cells with Python's own csv module, gives each cell
an id and its address (line, field), and builds the inventory.
"""

from __future__ import annotations

import csv
import io
import re
import sys
from collections import Counter

from pg.core import inventory
from pg.core.flags import flag
from pg.core.textdecode import decode

ENGINE = f"A:stdlib-csv@{sys.version_info.major}.{sys.version_info.minor}"
DELIMITERS = [",", ";", "\t", "|"]
re_gap = re.compile(r"\S {2,}\S")          # a run of two or more spaces between printed characters


def _rows(text: str, delimiter: str, quotechar: str = '"') -> list[tuple[int, list[str]]] | None:
    """[(line where the row starts, cells)], or None if the text is not valid CSV with this delimiter."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, quotechar=quotechar, strict=True)
    rows, end = [], 0
    try:
        for cells in reader:
            rows.append((end + 1, cells))
            end = reader.line_num
    except csv.Error:
        return None
    return rows


def _detect_delimiter(text: str) -> str | None:
    """The delimiter that gives the most consistent row widths."""
    sample = "\n".join(text.splitlines()[:400])
    best = None
    for d in DELIMITERS:
        widths = [len(c) for _, c in _rows(sample, d) or [] if any(x.strip() for x in c)]
        if widths:
            width, count = Counter(widths).most_common(1)[0]
            if width >= 2 and (best is None or count / len(widths) > best[0]):
                best = (count / len(widths), d)
    return best[1] if best else None


def inventory_csv(data: bytes, file_sha256: str, delimiter: str | None = None, quotechar: str = '"') -> dict:
    text, enc = decode(data)
    flags = [flag("encoding_uncertain", reason) for reason in enc["uncertain"]]
    detected = _detect_delimiter(text)
    if delimiter and detected and detected != delimiter:
        flags.append(flag("delimiter_uncertain", f"recipe says {delimiter!r}, the file looks like {detected!r}"))
    delimiter = delimiter or detected or ","
    rows = _rows(text, delimiter, quotechar)
    if rows is None:
        flags.append(flag("delimiter_uncertain", "the file is not valid CSV with this delimiter"))
    return inventory.build(ENGINE, file_sha256, "csv", delimiter, rows or [], flags)


ENGINE_FIXED = f"A:fixed-width-lines@{sys.version_info.major}.{sys.version_info.minor}"


def looks_fixed_width(data: bytes) -> bool:
    """A text file with no delimiter whose lines are laid out in columns: several lines hold a run of two or more
    spaces between printed characters (04 §5: TXT, delimited or fixed-width)."""
    text, _ = decode(data)
    if _detect_delimiter(text):
        return False
    lines = [ln for ln in text.splitlines()[:400] if ln.strip()]
    spaced = [ln for ln in lines if re_gap.search(ln.strip())]
    return len(lines) >= 2 and len(spaced) * 2 >= len(lines)


def inventory_fixed(data: bytes, file_sha256: str) -> dict:
    """Engine A for a fixed-width file: each line is one cell, exactly as printed (spaces kept), so a plan's `chars`
    columns cut each field out of it with its place (pg.recipes.reader_interpret). Blank lines are left out."""
    text, enc = decode(data)
    flags = [flag("encoding_uncertain", reason) for reason in enc["uncertain"]]
    rows = [(n, [(line.rstrip("\r"), {"kind": "text"})]) for n, line in enumerate(text.split("\n"), 1) if line.strip()]
    return inventory.build(ENGINE_FIXED, file_sha256, "txt_fixed", "", rows, flags)

