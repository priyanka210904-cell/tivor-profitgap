"""The lender statement (owner decision C2 (b); the owner's definition approved 2026-10-23, `build/DECISIONS.md`;
contract v9, `packages/py/pg/compute/CONTRACT.md`).

The Indian synthetic sample (its bank-statement version, development-and-testing/tests/steps78/ledger_fixture.py) plus made-up lender
statements, through step 6 (which re-checks each statement's printed totals) and step 7, then both engines. Expected
balances are added up here, in paise, from the amounts the tests write; never read from an engine.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical

TL = [("10-04-2023", "Loan drawn", "2000000.00"), ("30-09-2023", "Interest", "90000.00"),
      ("31-03-2024", "Repayment", "-500000.00"), ("30-09-2024", "Interest", "70000.00"),
      ("31-03-2025", "Repayment", "-500000.00"), ("31-03-2026", "Repayment", "-500000.00")]
CC = [("15-05-2023", "Drawn", "500000.00"), ("31-03-2025", "Repayment", "-100000.00")]


def _paise(lines, upto: str) -> int:
    """The balance owed after every line dated on or before `upto` (ISO), from opening 0, in paise."""
    return sum(int(Decimal(a) * 100) for d, _, a in lines if LF.iso(d) <= upto)


def _job(tmp_path, files):
    job_dir, job, r6 = LF.job_with_files(tmp_path, files)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir


def _both(job_dir) -> dict:
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _debt(payload, period):
    m = next(m for m in payload["metrics"] if m["id"] == "debt_outstanding" and m["period"] == period)
    return m["value"], m.get("reason")


def test_one_facility_gives_the_balance_owed_at_each_year_end(tmp_path) -> None:
    tl = LF.lender_statement("F7", "State Bank (synthetic)", "TL-001", TL, opening="0.00", statement_date="31-03-2026")
    p = _both(_job(tmp_path, [tl]))
    assert p["contract_version"] == "40"
    for fy, end in (("FY23-24", "2024-03-31"), ("FY24-25", "2025-03-31"), ("FY25-26", "2026-03-31")):
        value, _ = _debt(p, fy)
        assert int(Decimal(value) * 100) == _paise(TL, end), fy
    assert _debt(p, "FY26-27") == (None, "source_missing")          # the statement stops before that year's end


def test_two_facilities_add_up_and_one_uncovered_makes_the_year_not_measurable(tmp_path) -> None:
    tl = LF.lender_statement("F7", "State Bank (synthetic)", "TL-001", TL, opening="0.00", statement_date="31-03-2026")
    cc = LF.lender_statement("F8", "Canara Bank (synthetic)", "CC-002", CC, opening="0.00", statement_date="31-03-2025")
    p = _both(_job(tmp_path, [tl, cc]))
    for fy, end in (("FY23-24", "2024-03-31"), ("FY24-25", "2025-03-31")):
        value, _ = _debt(p, fy)
        assert int(Decimal(value) * 100) == _paise(TL, end) + _paise(CC, end), fy
    assert _debt(p, "FY25-26") == (None, "source_missing")          # CC-002 has no statement through that year end


def test_without_a_lender_statement_debt_stays_not_measurable(tmp_path) -> None:
    p = _both(_job(tmp_path, []))
    assert _debt(p, "FY24-25") == (None, "source_missing")


def test_lender_lines_are_no_bank_money(tmp_path) -> None:
    """A lender line is the lender's record of the loan: it adds nothing to the bank figures."""
    tl = LF.lender_statement("F7", "State Bank (synthetic)", "TL-001", TL, opening="0.00", statement_date="31-03-2026")
    with_tl, without = _both(_job(tmp_path / "a", [tl])), _both(_job(tmp_path / "b", []))
    bank = {(m["id"], m["period"]): m["value"] for m in without["metrics"] if m["id"] != "debt_outstanding"}
    assert {(m["id"], m["period"]): m["value"] for m in with_tl["metrics"] if m["id"] != "debt_outstanding"} == bank


@pytest.mark.parametrize("plant, problem", [
    ({"closing_balance": "1.00"}, "opening + lines does not equal the printed closing balance"),
    ({"facility_ref": ""}, "facility_ref is missing"),
    ({"statement_date": ""}, "statement_date is missing"),
])
def test_step_6_refuses_a_statement_whose_printed_totals_do_not_hold(tmp_path, plant, problem) -> None:
    tl = LF.lender_statement("F7", "State Bank (synthetic)", "TL-001", TL, opening="0.00", statement_date="31-03-2026",
                             controls=plant)
    _, _, r6 = LF.job_with_files(tmp_path, [tl])
    assert r6["status"] != "passed" and any(problem in p for p in r6["problems"]), r6["problems"]


def test_step_6_refuses_a_line_whose_balance_does_not_follow(tmp_path) -> None:
    tl = LF.lender_statement("F7", "State Bank (synthetic)", "TL-001", TL, opening="0.00", statement_date="31-03-2026")
    tl["envelope"]["records"][2]["balance"] = "1500000.01"             # one paisa off on the third line
    _, _, r6 = LF.job_with_files(tmp_path, [tl])
    assert r6["status"] != "passed" and any("does not follow from the line before" in p for p in r6["problems"])
