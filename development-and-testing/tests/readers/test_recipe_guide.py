"""The recipe guide served at step 3 must describe a row's text exactly as the interpreter builds it.

A Claude session that followed the old guide ("cells joined by single spaces" for PDF) wrote a header pattern the
interpreter could never match, and the reading plan failed with "the recipe's header row is not in this file".
"""

from __future__ import annotations

import re


from pg.recipes.grammar import recipe_guide
from pg.recipes.reader_interpret import row_text


def _inventory(cells: list[str | None]) -> tuple[dict, dict]:
    ids = [f"c{i}" if text is not None else None for i, text in enumerate(cells)]
    inv = {"cells": {cid: {"printed_text": text} for cid, text in zip(ids, cells) if cid}}
    return inv, {"cells": ids}


def test_the_guide_says_commas_for_every_format() -> None:
    for fmt in ("pdf", "docx", "xlsx", "csv", "txt"):
        line = next(x for x in recipe_guide(fmt).splitlines() if "header_row_regex" in x)
        assert "commas" in line and "single spaces" not in line, (fmt, line)


def test_the_guide_example_is_what_the_interpreter_builds() -> None:
    guide = recipe_guide("pdf")
    example = re.search(r'reads like "([^"]+)"', guide).group(1)
    inv, row = _inventory(["Date", "  Description ", "Withdrawal", "Deposit", "Balance"])
    assert row_text(inv, row) == example
    inv, row = _inventory(["Date", None, "Balance"])                 # an empty cell: two commas side by side
    assert row_text(inv, row) == "Date,,Balance"


def test_a_missing_header_says_what_was_tried_and_what_is_there() -> None:
    from pg.recipes.reader_interpret import _no_header_reason

    inv: dict = {"cells": {}}
    rows = []
    for n, cells in enumerate((["Statement of account", "Page"], ["Date", "Narration", "Withdrawal (Dr)", "Balance"],
                               ["01/04/2023", "OPENING BALANCE", None, "100.00"])):
        ids = [f"r{n}c{i}" if t is not None else None for i, t in enumerate(cells)]
        inv["cells"].update({cid: {"printed_text": t} for cid, t in zip(ids, cells) if cid})
        rows.append({"cells": ids})
    inv["rows"] = rows
    reason = _no_header_reason({"columns": {}, "regions": [{"header_row_regex": "^Date Narration"}]}, inv)
    assert "header_row_regex '^Date Narration' matched no row" in reason
    assert '"Date,Narration,Withdrawal (Dr),Balance"' in reason
    assert "100.00" not in reason and "01/04/2023" not in reason        # no amount or date from the file is quoted


def test_the_step3_sample_shows_each_row_as_the_patterns_see_it() -> None:
    from services.orchestrator.views import view_lines

    inv = {"cells": {"a": {"printed_text": "Date", "locator": {"field": 1}},
                     "b": {"printed_text": " Narration ", "locator": {"field": 2}}},
           "rows": [{"line": 1, "page": 1, "cells": ["a", "b"]}]}
    assert view_lines(inv, sample=True, match_text=True)[0].endswith(">>  match text: Date,Narration")
    assert ">>" not in view_lines(inv, sample=False)[0]              # reader B's full view is unchanged
