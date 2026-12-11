"""Locator re-read (04 A-12): every value must really be in the cell it names.

A record says "my amount came from C000013"; C000013 says "I'm at line 5, field 3 and I print 1,250.00".
A value cut out of a longer text names its characters too ("span": [start, end]). A wrapped description names
the cells of the lines below it ("description#2"), so those may sit lower down, never above the record.
Used by step 5 on every value, and to accept a reader B that hands in records instead of a recipe.
"""

from __future__ import annotations

PLACE = ("page", "sheet", "part")


def check_records(extraction: dict, inv: dict) -> list[str]:
    """Problems found (empty = every printed value is exactly at its cell, on the record's page/sheet and line)."""
    problems = []
    for rec in extraction.get("records", []):
        spans = rec.get("spans", {})
        for field, cell_id in rec.get("cells", {}).items():
            cell = inv["cells"].get(cell_id)
            where = f"{rec['record_id']}.{field}"
            if cell is None:
                problems.append(f"{where}: unknown cell {cell_id}")
                continue
            text = cell["printed_text"]
            if field in spans:
                text = text[spans[field][0]:spans[field][1]]
            if text != rec["printed"].get(field):
                problems.append(f"{where}: says {rec['printed'].get(field)!r}, file has {text!r}")
                continue
            loc, at = cell["locator"], rec["locator"]
            same_place = all(loc.get(k) == at.get(k) for k in PLACE if k in at)
            # a value from a row below the record's own: a wrapped text ("description#2") or a later invoice line
            later_row = "#" in field or (field.startswith("lines[") and not field.startswith("lines[0]."))
            line_ok = loc.get("line") == at.get("line") or (later_row and (loc.get("line") or 0) > (at.get("line") or 0)) \
                or (later_row and loc.get("page", 0) > at.get("page", 0))
            if not line_ok or (not same_place and not later_row):
                problems.append(f"{where}: cell is on {_at(loc)}, record on {_at(at)}")
    return problems


def _at(loc: dict) -> str:
    place = next((f"{k} {loc[k]} " for k in PLACE if k in loc), "")
    return place + f"line {loc.get('line')}"
