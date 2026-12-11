"""Step 5's AI check (item 108) is served only values that are printed somewhere: the same rule as code's own re-read
(A-12 re-reads a record's cells). Found 2026-11-30 (0-10 job run): a ledger's blank Debit or Credit side is filled with
"0" by the reader (dr_cr_columns), and the checker was asked to find that 0 on the page; it has no place, so no answer
could be given. A blank side stays covered by reader B (100% compared) and line footing. Owner OK 2026-11-30."""

from __future__ import annotations

import sys
from pathlib import Path

import readers_support  # noqa: F401  (puts packages/py on the path)
from pg.checks import layer_d

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_sample_in_ledgers import _read  # noqa: E402

SAI = "ledger_sai_agro_industries_FY23-24_to_FY26-27Q1"


def _rec(rid, cells, **values):
    return {"record_id": rid, "flags": [], "cells": cells, **values}


def test_a_blank_side_filled_with_zero_is_not_served():
    ext = _read(SAI, "a")
    first = ext["records"][0]
    assert first["debit"] == "0" and "debit" not in first["cells"]          # the reader's fill, printed nowhere
    ids = layer_d.coverage_set(ext, seed="t")
    assert f"{first['record_id']}.credit" in ids and f"{first['record_id']}.debit" not in ids
    assert f"{first['record_id']}.debit" not in layer_d.every_value(ext)


def test_every_served_record_value_has_a_printed_cell():
    ext = _read(SAI, "a")
    for vid in layer_d.coverage_set(ext, seed="t"):
        if not vid.startswith("controls."):
            assert layer_d._value(ext, {}, vid)[1] is not None, vid


def test_an_amount_read_from_money_in_or_out_columns_is_still_served():
    rec = _rec("R1", {"date": "C1", "amount_in": "C2"}, date="2024-01-05", amount="5.00")
    assert layer_d._record_ids(rec) == ["R1.date", "R1.amount"]


def test_a_value_with_no_cell_is_left_out_and_a_printed_one_kept():
    rec = _rec("R1", {"credit": "C2"}, debit="0", credit="5.00")
    assert layer_d._record_ids(rec) == ["R1.credit"]


def test_a_record_without_cell_information_is_served_as_before():
    rec = {"record_id": "R1", "flags": [], "debit": "0", "credit": "5.00"}
    assert layer_d._record_ids(rec) == ["R1.debit", "R1.credit"]


def test_the_of_y_count_uses_the_same_values():
    from services.orchestrator.gate_step import _every_value
    ext = _read(SAI, "a")
    assert _every_value(ext) == layer_d.every_value(ext)
