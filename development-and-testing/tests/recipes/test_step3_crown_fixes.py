"""Three step-3 gaps found on job J-2026-C3A915 (Crown Crafts 10-K statements, public data), 2026-11-14.

1. A-12 re-reads every value at its cell with the file's scale. A line the plan prints in another scale (a per-share
   line in a statement in thousands) was refused even when the plan was right, so the plan writer could not win. A
   record now carries its own scale when it differs, and A-12 uses it; a wrong exception is still caught, by the
   footing of the total it belongs to (A-03).
2. A plan whose header pattern matches no row failed with only "the recipe's header row is not in this file"; the
   retry learned nothing. Code now keeps the file's first rows exactly as row patterns see them (cells joined by
   commas, empty cells included) and the retry is shown them.
3. The hand map started from the failed plan and kept its per-line scale exceptions, so the person's map failed the
   same way. The hand map drops them.
"""

from __future__ import annotations

from test_reader_batch3 import _checks, _csv, _plan, _read

from services.orchestrator import reading, recipe_step


# --- 1. A-12 and a line's own scale ---------------------------------------------------------------------------------------

ROWS = [["Date", "Description", "Amount"], ["03/31/2024", "Net sales", "87,632"],
        ["03/31/2024", "Earnings per share - basic", "0.48"]]


def test_a_right_per_line_exception_passes_the_re_read():
    plan = _plan(foots=[], scale={"default": "thousands",
                                  "per_line_exceptions": [{"label_regex": "per share", "scale": "units"}]})
    inv, ext = _read(_csv(ROWS), "csv", plan)
    eps = ext["records"][1]
    assert eps["amount"] == "0.48" and eps["scale"] == "units"
    assert "scale" not in ext["records"][0]                      # the file's own scale is not repeated
    assert _checks(inv, ext)["A-12"]["passed"] is True


def test_a_wrong_per_line_exception_is_still_caught_by_the_footing():
    rows = [["Date", "Description", "Amount"], ["03/31/2024", "Common stock - $0.01 par value per share", "132"],
            ["03/31/2024", "Retained earnings", "9,402"], ["", "Total", "9,534"]]
    plan = _plan(scale={"default": "thousands",
                        "per_line_exceptions": [{"label_regex": "per share", "scale": "units"}]})
    inv, ext = _read(_csv(rows), "csv", plan)
    checks = _checks(inv, ext)
    assert checks["A-12"]["passed"] is True                      # each value is what its cell prints, at its scale
    assert checks["A-03"]["passed"] is False                     # but 132 + 9,402,000 is not the printed 9,534,000


# --- 2. the first rows when the header is not found ------------------------------------------------------------------------

def _inv(rows):
    cells, out = {}, []
    for n, texts in enumerate(rows, start=1):
        ids = []
        for j, t in enumerate(texts):
            if t == "":
                ids.append(None)
                continue
            cid = f"c{n}_{j}"
            cells[cid] = {"printed_text": t, "locator": {"cell": f"{chr(65 + j)}{n}"}}
            ids.append(cid)
        out.append({"line": n, "cells": ids})
    return {"rows": out, "cells": cells, "engine": "a", "format": "xlsx"}


def test_a_plan_whose_header_matches_no_row_keeps_the_first_rows_as_patterns_see_them(monkeypatch):
    inv = _inv([["Crown Crafts, Inc. - Consolidated Balance Sheets", "", "", ""],
                ["", "Mar. 31, 2024", "Apr. 02, 2023", "Apr. 03, 2022"], ["Cash", "829", "1742", "1598"]])
    ext = {"status": "cannot_extract", "flags": [{"code": "excluded_row",
                                                  "detail": "the recipe's header row is not in this file"}],
           "records": [], "controls": {}}
    monkeypatch.setattr(reading, "source", lambda conn, file_id: {"format": "xlsx"})
    monkeypatch.setattr(reading, "reading_a", lambda src, recipe: (inv, ext))
    out = reading.tie_out(None, "f", {"format": "xlsx"})
    assert out["passed"] is False
    assert out["first_rows"][:2] == ["Crown Crafts, Inc. - Consolidated Balance Sheets,,,",
                                     ",Mar. 31, 2024,Apr. 02, 2023,Apr. 03, 2022"]


def test_the_retry_is_shown_the_first_rows_when_the_header_was_not_found():
    tie = {"passed": False, "checks": [{"check_id": "extracted", "pass": False,
                                        "note": "the recipe's header row is not in this file"}],
           "first_rows": ["Title,,,", ",Mar. 31, 2024,Apr. 02, 2023,Apr. 03, 2022"]}
    text = recipe_step.retry_feedback(2, tie, {"recipe": None, "tester": None})
    assert "header row is not in this file" in text
    assert ",Mar. 31, 2024,Apr. 02, 2023,Apr. 03, 2022" in text and "commas" in text


# --- 3. the hand map drops the failed plan's per-line scale exceptions -------------------------------------------------

def test_the_hand_map_starts_without_the_failed_plans_line_scale_exceptions():
    base = {"format": "csv", "doc_type": "financial_statements", "recipe_id": "R-x",
            "columns": {"label": {"col": 2}, "value": {"col": 6}},
            "scale": {"default": "thousands", "per_line_exceptions": [{"label_regex": "share", "scale": "units"}]}}
    out = recipe_step.hand_mapped(base, {"label": "2", "value": "6"})
    assert out["scale"] == {"default": "thousands"}
