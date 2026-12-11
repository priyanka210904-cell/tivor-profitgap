"""Part A2 (2026-10-24): loans by facility and cash available (04 §10.2 `facilities`, `facility_drawn[*]`,
`facility_repaid[*]`, `interest_by_facility[*]`, `cash_available`; fact kind `facility`, owner-approved) with the owner's
answers of 2026-10-24: one facility per lender unless a facility fact's narration text splits a line off; a line naming
two facilities stays on the main one and is listed; cash available = closing cash + the unused limits whose date falls
in the period, the drawn amount read only from a lender statement covering that date. Contract v21, both engines.

Synthetic jobs: development-and-testing/tests/steps78/test_match_check.py `_job` (US calendar year, amounts in cents) for the split, and the
Indian sample plus a made-up lender statement (development-and-testing/tests/steps78/ledger_fixture.py) for cash available. Expected values are
added up here from the planted amounts.
"""

from __future__ import annotations

from decimal import Decimal

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from test_match_check import NAMES, _job
from test_purchase_rows import _both

PERSON = "00000000-0000-4000-8000-000000000002"
INV = [(0, "P1", 10_000)]
BANK = [(1, "P1", 10_000, "customer_receipts"),
        (2, "P2", 500_000, "financing_in", "PCFC PC-1 DRAWDOWN"), (3, "P2", 200_000, "financing_in", "TERM LOAN DRAWN"),
        (30, "P2", -100_000, "loan_principal_repaid", "PC-1 REPAYMENT"), (31, "P2", -1_000, "interest_paid", "INTEREST"),
        (32, "P3", -500, "interest_paid")]


def _facility(fid, lender, name, ref, limit="1000000.00", currency="USD", as_at="2022-06-30"):
    return {"fact_id": fid, "kind": "facility", "subject": lender, "statement": "synthetic",
            "value": {"type": "facility", "v": {"facility_id": name, "facility_type": "packing_credit",
                                                "sanctioned_limit": {"amount": limit, "currency": currency},
                                                "as_at": as_at, "narration_ref": ref}},
            "scope": {"periods": []}, "status": "active", "recorded_by": PERSON}


def _rows(payload, period="FY2022"):
    return {r["key"]: r for r in payload["tables"]["facilities"][period]}


def test_one_facility_per_lender_with_no_facility_fact(tmp_path) -> None:
    rows = _rows(_both(_job(tmp_path, INV, BANK)))
    assert rows["P2"] == {"key": "P2", "facility_drawn": "7000.000000", "facility_repaid": "1000.000000",
                          "interest_by_facility": "10.000000"}
    assert rows["P3"]["interest_by_facility"] == "5.000000"


def test_a_facility_facts_narration_text_splits_its_lines_off(tmp_path) -> None:
    jd = _job(tmp_path, INV, BANK, facts=[_facility("F-1", NAMES["P2"], "PC-1", "PC-1")])
    rows = _rows(_both(jd))
    assert rows["P2/PC-1"] == {"key": "P2/PC-1", "facility_drawn": "5000.000000", "facility_repaid": "1000.000000",
                               "interest_by_facility": "0.000000"}
    assert (rows["P2"]["facility_drawn"], rows["P2"]["interest_by_facility"]) == ("2000.000000", "10.000000")


def test_a_line_naming_two_facilities_stays_on_the_main_one_and_is_listed(tmp_path) -> None:
    jd = _job(tmp_path, INV, BANK, facts=[_facility("F-1", NAMES["P2"], "PC-1", "PC-1"),
                                          _facility("F-2", NAMES["P2"], "PCFC", "PCFC")])
    inputs = load_inputs(jd)
    assert inputs.facility_lines["two_matches"] == ["F1-R0002"]       # "PCFC PC-1 DRAWDOWN" names both
    rows = _rows(_both(jd))
    assert rows["P2"]["facility_drawn"] == "7000.000000"              # 5,000 stays on the main facility
    assert rows["P2/PC-1"]["facility_repaid"] == "1000.000000"


TL = [("10-04-2023", "Loan drawn", "2000000.00"), ("30-09-2023", "Interest", "90000.00"),
      ("31-03-2024", "Repayment", "-500000.00"), ("30-09-2024", "Interest", "70000.00"),
      ("31-03-2025", "Repayment", "-500000.00")]


def _lender_job(tmp_path, facts):
    tl = LF.lender_statement("F7", "State Bank (synthetic)", "TL-001", TL, opening="0.00", statement_date="31-03-2025")
    job_dir, job, r6 = LF.job_with_files(tmp_path, [tl], extra_facts=facts)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _metric(p, mid, period):
    return next(m for m in p["metrics"] if m["id"] == mid and m["period"] == period)["value"]


def test_cash_available_adds_the_unused_limit_read_from_the_lender_statement(tmp_path) -> None:
    lender = "STATE BANK OF INDIA"
    p = _lender_job(tmp_path, [
        _facility("F-1", lender, "TL-001", "", limit="2500000.00", currency="INR", as_at="2024-09-30"),
        _facility("F-2", lender, "NO-STATEMENT", "", limit="100000.00", currency="INR", as_at="2024-10-31"),
        _facility("F-3", lender, "TL-USD", "", limit="100000.00", currency="USD", as_at="2024-11-30")])
    drawn = Decimal("2000000.00") + Decimal("90000.00") - Decimal("500000.00") + Decimal("70000.00")   # on 30 Sep 2024
    unused = Decimal("2500000.00") - drawn
    assert Decimal(_metric(p, "cash_available", "FY24-25")) == Decimal(_metric(p, "closing_cash", "FY24-25")) + unused
    assert _metric(p, "cash_available", "FY23-24") == _metric(p, "closing_cash", "FY23-24")   # no fact dated then
    lim = {r["fact_id"]: r for r in p["facility_limits"]["FY24-25"]}
    assert (lim["F-1"]["status"], Decimal(lim["F-1"]["drawn"]), Decimal(lim["F-1"]["unused"])) == ("used", drawn, unused)
    assert (lim["F-2"]["status"], lim["F-2"]["drawn"], lim["F-2"]["unused"]) == ("no_statement", None, None)
    assert lim["F-3"]["status"] == "other_currency"
