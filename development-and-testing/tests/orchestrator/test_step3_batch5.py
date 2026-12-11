"""Recipe rework batch 5 (2026-11-14): step 3 complete for Excel, CSV, TXT and Word (04 §3 step 3).

1. The person confirms what the plan READS, not its JSON: code keeps a preview of the reading (the fields, the
   first records, how many, each printed total and whether it adds up, the printed balances) and the web shows it.
2. "Code runs it immediately on the file and on its twin if any": a twin of the same format family is read with
   the plan too and must pass as well; a twin in another format cannot use the plan (step 5 compares them).
3. The hand map after three failed tries (pg_recipe_map / recipe.map): the form offers every field of the doc type,
   keeps each mapped column's other settings (date format, line, ...), reaches region columns, and takes a fixed-
   width "13-41".
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.orchestrator import reading, recipe_step

EXT = {"status": "extracted", "doc_type": "bank_statement",
       "records": [{"record_id": f"R-{k:04d}", "date": f"2024-01-0{k}", "description": f"Line {k}",
                    "amount": f"{k}00.00", "flags": [], "cells": {}, "printed": {}, "locator": {}}
                   for k in range(1, 10)],
       "controls": {"opening_balance": "1000.00", "closing_balance": "5500.00",
                    "printed_totals": [{"label": "Total", "fields": {"amount": "4500.00"}, "covers": []}]},
       "skipped": [{"reason": "header"}, {"reason": "title"}]}
LAYER = {"checks": [{"check_id": "A-03", "passed": True, "evidence": {"problems": []}}]}


# --- 1. the preview ------------------------------------------------------------------------------------------------------

def test_the_preview_shows_the_fields_the_first_records_the_count_the_totals_and_the_balances():
    p = reading.preview_of(EXT, LAYER)
    assert p["fields"] == ["date", "description", "amount"]
    assert len(p["records"]) == reading.PREVIEW_ROWS < 9 and p["records"][0] == ["2024-01-01", "Line 1", "100.00"]
    assert p["record_count"] == 9 and p["rows_skipped"] == 2
    assert p["totals"] == [{"label": "Total", "amounts": {"amount": "4500.00"}, "adds_up": True}]
    assert p["balances"] == {"opening_balance": "1000.00", "closing_balance": "5500.00"}


def test_the_web_view_carries_the_preview_and_every_field_of_the_doc_type(monkeypatch):
    from services.api.routes import steps
    view = {"job_id": "j", "file_id": "f", "owner_id": "u", "step_status": "waiting_person", "waiting_for": None,
            "recipe_id": "r", "recipe_status": "tested", "tester_checklist": {}, "can_map_columns": True,
            "recipe": {"doc_type": "bank_statement", "columns": {"date": {"col": 1}, "zz_custom": {"col": 9}}},
            "tie_out": {"passed": True, "checks": [], "preview": reading.preview_of(EXT, LAYER)}}
    monkeypatch.setattr(steps.recipe_step, "recipe_view", lambda conn, user, file_id: view)
    out = steps.recipe_web(None, SimpleNamespace(user_id="u"), "f")
    assert out["preview"]["recordCount"] == 9 and out["preview"]["rows"][0] == ["2024-01-01", "Line 1", "100.00"]
    assert out["preview"]["totals"][0]["addsUp"] is True
    assert {"date", "description", "amount", "balance", "check_number"} <= set(out["columns"])   # the doc type's
    assert "zz_custom" in out["columns"]                                                        # and the plan's


# --- 2. the twin ---------------------------------------------------------------------------------------------------------

def _fake_read(monkeypatch, twin, results):
    monkeypatch.setattr(reading, "twin_of", lambda conn, file_id: twin)
    monkeypatch.setattr(reading, "source", lambda conn, file_id: {"format": "xlsx", "file_id": file_id})
    monkeypatch.setattr(reading, "reading_a", lambda src, recipe: ({"rows": []}, dict(EXT, file=src["file_id"])))
    monkeypatch.setattr(reading.layer_a, "run", lambda ext, inv: results[ext["file"]])
    monkeypatch.setattr(reading.layer_a, "diagnose", lambda *a: [])


PASS = {"result": "pass", "checks": [{"check_id": "A-03", "name": "Line footing", "passed": True, "evidence": {}}]}
FAIL = {"result": "fail", "checks": [{"check_id": "A-03", "name": "Line footing", "passed": False,
                                      "evidence": {"problems": ["x"]}}]}


def test_the_plan_also_reads_a_twin_of_the_same_format_and_both_must_pass(monkeypatch):
    _fake_read(monkeypatch, {"file_id": "t", "format": "xlsx"}, {"f": PASS, "t": FAIL})
    out = reading.tie_out(None, "f", {"format": "xlsx"})
    assert out["passed"] is False
    twin = next(c for c in out["checks"] if c["check_id"] == "twin")
    assert twin["pass"] is False and "A-03" in twin["note"]

    _fake_read(monkeypatch, {"file_id": "t", "format": "xlsm"}, {"f": PASS, "t": PASS})   # same family
    out = reading.tie_out(None, "f", {"format": "xlsx"})
    assert out["passed"] is True and next(c for c in out["checks"] if c["check_id"] == "twin")["pass"] is True


def test_a_twin_in_another_format_is_left_to_step_5(monkeypatch):
    _fake_read(monkeypatch, {"file_id": "t", "format": "pdf"}, {"f": PASS})
    out = reading.tie_out(None, "f", {"format": "xlsx"})
    assert out["passed"] is True
    assert out["twin"] == {"file_id": "t", "read": False, "why": "another format: compared at step 5"}


def test_no_twin_changes_nothing(monkeypatch):
    _fake_read(monkeypatch, None, {"f": PASS})
    out = reading.tie_out(None, "f", {"format": "xlsx"})
    assert out["passed"] is True and "twin" not in out and all(c["check_id"] != "twin" for c in out["checks"])


# --- 3. the hand map -------------------------------------------------------------------------------------------------------

BASE = {"format": "xlsx", "doc_type": "sales_register", "recipe_id": "R-sales",
        "columns": {"date": {"col": 2, "format": "DD/MM/YYYY", "carry_down": True}, "invoice_no": {"col": 1},
                    "value": {"col": 7, "line": True}, "amount": {"col": 8}},
        "regions": [{"id": "main", "header_row_regex": "^Invoice", "columns": {"date": {"col": 2}}}]}


def test_a_hand_map_keeps_each_columns_settings_and_adds_new_fields():
    out = recipe_step.hand_mapped(BASE, {"date": "C", "invoice_no": "1", "value": "7", "amount": "9", "customer": "4"})
    assert out["columns"]["date"] == {"col": "C", "format": "DD/MM/YYYY", "carry_down": True}
    assert out["columns"]["value"] == {"col": 7, "line": True}
    assert out["columns"]["amount"] == {"col": 9} and out["columns"]["customer"] == {"col": 4}
    assert out["regions"][0]["columns"] == out["columns"]          # region columns get the person's map too
    assert out["recipe_id"].endswith("-hand")


def test_a_fixed_width_hand_map_takes_character_positions():
    out = recipe_step.hand_mapped(dict(BASE, format="txt_fixed", regions=[]), {"date": "1-10", "amount": "42-49"})
    assert out["columns"]["date"] == {"col": {"chars": "1-10"}, "format": "DD/MM/YYYY", "carry_down": True}
    assert out["columns"]["amount"] == {"col": {"chars": "42-49"}}


@pytest.mark.parametrize("bad", ["", "0", "ZZZZ", "5-2", "1A"])
def test_a_column_the_form_cannot_place_is_refused(bad):
    with pytest.raises(ValueError):
        recipe_step.hand_mapped(BASE, {"amount": bad})
