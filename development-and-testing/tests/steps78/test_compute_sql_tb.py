"""Engine 2 (pg.compute_sql, DuckDB SQL), contract v5: trial-balance rows (owner decisions A1-A3, 2026-10-16).

Imports only engine 2 (never engine 1; CONTRACT.md §1, §8). Expected values come from the made-up trial balance's
own numbers in `test_decision17_a1_account_classes.TB` (independent truth), never from either engine. The job is the
pack's Indian synthetic sample (06 §3.5 G-IN) with that trial balance added as at 31-03-2025 (end of FY24-25).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_sql import engine
from test_decision17_a1_account_classes import AS_AT, TB, _facts

TB_IDS = ("tb_revenue", "tb_bank_balance", "tb_revenue_lines", "tb_bank_lines", "tb_unclassified_lines")


def _money(text: str) -> str:
    return f"{Decimal(text):.6f}"


def _payload(tmp_path, files, facts=None, answers=(), timeout=True):
    facts = _facts() if facts is None else facts
    job_dir, job, r6 = LF.job_with_files(tmp_path, files, extra_facts=facts)
    assert r6["status"] == "passed", r6["problems"]
    LF.step7(job_dir, job, tmp_path, extra_answers=answers, timeout=timeout)
    return engine.run(load_inputs(job_dir))


def _m(payload, mid, period):
    return next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)


def _dated(tmp_path, accounts=TB, facts=None):
    return _payload(tmp_path, [LF.trial_balance("F3", accounts, as_at=AS_AT)], facts=facts)


def _sum(accounts, cls_accounts, side):
    i = 2 if side == "debit" else 3
    return sum((Decimal(a[i]) for a in accounts if a[0] in cls_accounts), Decimal(0))


# ------------------------------------------------------------------------------ dated trial balance

def test_payload_is_contract_version_7(tmp_path):
    assert _dated(tmp_path)["contract_version"] == "40"


def test_tb_revenue_and_bank_balance_in_the_year_of_the_as_at_date(tmp_path):
    p = _dated(tmp_path)
    rev = _sum(TB, {"Sales"}, "credit") - _sum(TB, {"Sales"}, "debit")
    bank = _sum(TB, {"Current account - bank"}, "debit") - _sum(TB, {"Current account - bank"}, "credit")
    assert _m(p, "tb_revenue", "FY24-25")["value"] == _money(str(rev)) == "45178680.000000"
    assert _m(p, "tb_bank_balance", "FY24-25")["value"] == _money(str(bank)) == "22566956.960000"
    for mid in ("tb_revenue", "tb_bank_balance"):
        m = _m(p, mid, "FY24-25")
        assert (m["status"], m["reason"], m["record_count"]) == ("ok", None, 1)
    assert _m(p, "tb_revenue_lines", "FY24-25")["value"] == "1"
    assert _m(p, "tb_bank_lines", "FY24-25")["value"] == "1"
    assert _m(p, "tb_unclassified_lines", "FY24-25")["value"] == "0"


def test_a_year_without_the_as_at_date_is_source_missing(tmp_path):
    p = _dated(tmp_path)
    for mid in TB_IDS:
        m = _m(p, mid, "FY23-24")
        assert (m["value"], m["status"], m["reason"], m["record_count"]) == (
            None, "not_measurable", "source_missing", None)


def test_the_quarter_holding_the_as_at_date_equals_the_year_and_other_quarters_are_missing(tmp_path):
    p = _dated(tmp_path)
    for mid in TB_IDS:
        assert _m(p, mid, "FY24-25Q4")["value"] == _m(p, mid, "FY24-25")["value"]
        assert _m(p, mid, "FY24-25Q4")["status"] == "ok"
        for q in ("FY24-25Q1", "FY24-25Q2", "FY24-25Q3"):
            assert (_m(p, mid, q)["status"], _m(p, mid, q)["reason"]) == ("not_measurable", "source_missing")
    assert _m(p, "tb_revenue", "ALL")["value"] == "45178680.000000"


def test_an_unclassified_account_is_counted_and_left_out_of_revenue(tmp_path):
    p = _payload(tmp_path, [LF.trial_balance("F3", TB, as_at=AS_AT)], facts=_facts(skip=["Rent"]),
                 timeout=True)
    assert _m(p, "tb_unclassified_lines", "FY24-25")["value"] == "1"
    assert _m(p, "tb_revenue", "FY24-25")["value"] == "45178680.000000"


def test_a_debit_balance_revenue_account_reduces_revenue(tmp_path):
    # A sales-return account classed as revenue: debit 1,20,000.00; Rent lowered by the same so the TB still balances.
    accounts = [a if a[0] != "Rent" else ("Rent", "6000", "1200000.00", "0.00") for a in TB]
    accounts.append(("Sales returns", "4100", "120000.00", "0.00"))
    facts = _facts() + [LF.classification("F-0190", "Sales returns", "revenue")]
    p = _dated(tmp_path, accounts=accounts, facts=facts)
    revenue = {"Sales", "Sales returns"}
    expected = _sum(accounts, revenue, "credit") - _sum(accounts, revenue, "debit")
    assert _m(p, "tb_revenue", "FY24-25")["value"] == _money(str(expected)) == "45058680.000000"
    assert _m(p, "tb_revenue", "FY24-25")["record_count"] == 2
    assert _m(p, "tb_revenue_lines", "FY24-25")["value"] == "2"


# ------------------------------------------------------------------------------ undated trial balance

def _non_tb(p):
    return ([m for m in p["metrics"] if m["id"] not in TB_IDS], p["tables"], p["matching"])


def test_an_undated_trial_balance_adds_no_rows_and_changes_nothing_else(tmp_path):
    base = _payload(tmp_path / "base", [])
    undated = _payload(tmp_path / "undated", [LF.trial_balance("F3", TB)], timeout=True)
    dated = _dated(tmp_path / "dated")
    for m in (m for m in undated["metrics"] if m["id"] in TB_IDS):
        assert (m["status"], m["reason"]) == ("not_measurable", "source_missing"), m
    assert _non_tb(undated) == _non_tb(base)
    assert _non_tb(dated) == _non_tb(base)
    assert undated["periods"] == base["periods"] == dated["periods"]


# ------------------------------------------------------------------------------ still refused

def test_a_general_ledger_file_is_accepted_with_a_trial_balance(tmp_path):
    """Contract v6 (decision 17 stage 1): a general ledger is no longer refused; the trial-balance figures are unchanged."""
    gl = LF.general_ledger("F4", [
        ("4000 Sales", "30-03-2025", "Sales", "1001", "Kaveri Foods Pvt Ltd", "", "-50000.00", "-50000.00")])
    job_dir, job, r6 = LF.job_with_files(tmp_path, [LF.trial_balance("F3", TB, as_at=AS_AT), gl],
                                         extra_facts=_facts() + [LF.classification("F-0196", "4000 Sales", "revenue")])
    assert r6["status"] == "passed", r6["problems"]
    LF.step7(job_dir, job, tmp_path, timeout=True)
    p = engine.run(load_inputs(job_dir))
    assert p["contract_version"] == "40"
    assert _m(p, "tb_revenue", "FY24-25")["value"] == "45178680.000000"
