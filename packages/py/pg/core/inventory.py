"""The inventory: every non-empty cell of a file, before any meaning is applied (04 §6.6).

Each cell gets a cell id (just a name, e.g. C000013) that points to its address (locator: line 5, field 3;
for a PDF also the page and the box on the page) and keeps exactly what is printed. Every engine builds this shape:

    rows:  [{"line": 5, "cells": ["C000011", "C000012", "C000013", "", "C000014"]}]   ('' = empty CSV field)
    cells: {"C000013": {"id", "locator": {"kind", "line", "field"}, "printed_text": "1,250.00",
                        "kind": "money", "value": "1250.00", "flags": []}}
"""

from __future__ import annotations

import re

from pg.core import money

DATEISH = re.compile(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[- ][A-Za-z]{3,9}[- ,]+\d{2,4}|[A-Za-z]{3,9} \d{1,2}, \d{4}")


def kind_of(text: str) -> str:
    if DATEISH.fullmatch(text.strip()):
        return "date"
    n = money.tokenize(text)
    return "money" if n is not None and n.kind != "null" else "text"


def build(engine: str, file_sha256: str, fmt: str, delimiter: str, rows: list[tuple], flags: list[dict]) -> dict:
    """rows = [(where, [text or (text, extra), ...])]; where = line number (CSV) or {"page"/"sheet"/"part", "line"}.
    extra: address details for the locator (bbox, cell, path), and optionally the engine's own "kind", exact
    "value" and "flags" for the cell (Excel knows the stored number; a PDF or CSV value is parsed from the text)."""
    rows = [({"line": where} if isinstance(where, int) else where,
             [c if isinstance(c, tuple) else (c, {}) for c in cells]) for where, cells in rows]
    columns: dict[int, list[str]] = {}
    for _, cells in rows:
        for j, (text, extra) in enumerate(cells):
            if text.strip() and "value" not in extra and kind_of(text) == "money":
                columns.setdefault(j, []).append(text)
    style = {j: money.infer_convention(v) for j, v in columns.items()}

    inv = {"engine": engine, "file_sha256": file_sha256, "format": fmt, "delimiter": delimiter,
           "flags": flags, "rows": [], "cells": {}}
    for where, cells in rows:
        ids = []
        for j, (text, extra) in enumerate(cells):
            if not text.strip():
                ids.append("")
                continue
            extra = dict(extra)
            given = {k: extra.pop(k) for k in ("kind", "value", "flags", "glyphs", "formula") if k in extra}
            cid = f"C{len(inv['cells']) + 1:06d}"
            cell = {"id": cid, "locator": {"kind": fmt, **where, "field": j + 1, **extra},
                    "printed_text": text, "kind": given.get("kind") or kind_of(text), "value": given.get("value"),
                    "flags": list(given.get("flags", []))}
            if given.get("formula"):   # an Excel cell's formula text, exactly as stored (D115: a rate inside it)
                cell["formula"] = given["formula"]
            if len(given.get("glyphs") or []) == len(text):   # a PDF: each character's place across the page
                cell["glyphs"] = given["glyphs"]
            if cell["kind"] == "money" and "value" not in given:
                n = money.parse(text, style.get(j))
                if n is not None and n.value is not None:
                    cell["value"] = str(n.value)
                elif n is not None and n.problem:
                    cell["flags"].append(n.problem)
            inv["cells"][cid] = cell
            ids.append(cid)
        if any(ids):
            inv["rows"].append({**where, "cells": ids})
    return inv
