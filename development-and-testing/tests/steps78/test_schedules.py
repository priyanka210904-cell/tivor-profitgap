"""Part A3 (2026-10-24): repayment schedules (04 §10.2 `fixed_monthly`, `loan_monthly`, `credit_tranches_overdue`; fact
kind `repayment_schedule`, owner-approved) with the owner's answers of 2026-10-24: each period anchored at its own last
day; loan payments never in fixed_monthly; recurring = each month within 5% of the payee's median, at least 5 of 6
months; a tranche settled only by a same-principal repayment on or before its due date, one each. Contract v22, both
engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: from 1 Mar 2022, a US calendar year, amounts in cents).
Expected values are worked out here from the planted amounts.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from test_match_check import D0, NAMES, _job
from test_purchase_rows import _both

PERSON = "00000000-0000-4000-8000-000000000002"
INV = [(0, "P1", 10_000)]


def _day(y, m, d):
    return (date(y, m, d) - D0).days


def _schedule(fid, lender, rows, facility=None):
    return {"fact_id": fid, "kind": "repayment_schedule", "subject": lender + (f"/{facility}" if facility else ""),
            "statement": "synthetic", "value": {"type": "schedule", "v": rows}, "scope": {"periods": []},
            "status": "active", "recorded_by": PERSON}


def _row(due, principal, interest="", currency="USD"):
    return {"due_date": due, "principal": principal, "interest": interest, "currency": currency}


def _metric(p, mid, period="FY2022"):
    m = next(m for m in p["metrics"] if m["id"] == mid and m["period"] == period)
    return m["value"], m["reason"]


# rent to P2 every month Jul-Dec 2022; salaries to P3: five months of 500.00 and one of 600.00 (outside 5%)
RENT = [(_day(2022, m, 5), "P2", -100_000, "rent") for m in range(7, 13)]
SAL = [(_day(2022, m, 25), "P3", -(60_000 if m == 9 else 50_000), "salaries") for m in range(7, 13)]
ODD = [(_day(2022, 7, 9), "P1", -10_000, "raw_material"), (_day(2022, 9, 9), "P1", -30_000, "raw_material")]
BANK = [(1, "P1", 900_000, "customer_receipts")] + RENT + SAL + ODD


def test_fixed_monthly_is_the_average_month_of_recurring_payments_in_both_engines(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, BANK))
    expected = ((Decimal("6000.00") + Decimal("3100.00")) / 6).quantize(Decimal("1e-6"), ROUND_HALF_EVEN)
    value, _ = _metric(p, "fixed_monthly")
    assert Decimal(value) == expected                                  # P1's two raw-material buys are not recurring
    assert _metric(p, "fixed_monthly", "FY2022Q4") == (None, "period_too_short")


def test_a_lenders_payments_never_count_in_fixed_monthly(tmp_path) -> None:
    jd = _job(tmp_path, INV, BANK, facts=[_schedule("F-1", NAMES["P3"], [_row("2023-01-31", "100.00")])])
    value, _ = _metric(_both(jd), "fixed_monthly")
    assert Decimal(value) == (Decimal("6000.00") / 6).quantize(Decimal("1e-6"))    # P3 now has a schedule: left out


def test_loan_monthly_lists_the_next_three_months_of_the_schedule(tmp_path) -> None:
    sched = _schedule("F-1", NAMES["P2"], [_row("2023-01-15", "1000.00", "50.00"), _row("2023-02-15", "1000.00"),
                                           _row("2023-04-15", "1000.00"), _row("2023-01-20", "70.00", currency="EUR")])
    p = _both(_job(tmp_path, INV, BANK, facts=[sched]))
    assert p["loan_monthly"]["FY2022"] == {
        "months": [{"month": "M2023-01", "amount": "1050.000000"}, {"month": "M2023-02", "amount": "1000.000000"},
                   {"month": "M2023-03", "amount": "0.000000"}],
        "other_currency_rows": 1}


def test_overdue_tranches_are_the_ones_no_same_principal_repayment_settled_in_time(tmp_path) -> None:
    sched = _schedule("F-1", NAMES["P2"], [_row("2022-06-30", "100.00"), _row("2022-09-30", "100.00"),
                                           _row("2022-11-30", "200.00"), _row("2023-03-31", "100.00")])
    bank = [(1, "P1", 900_000, "customer_receipts"), (2, "P2", 500_000, "financing_in"),
            (_day(2022, 6, 20), "P2", -10_000, "loan_principal_repaid"),       # settles the June tranche
            (_day(2022, 10, 5), "P2", -10_000, "loan_principal_repaid")]       # September's, but late
    p = _both(_job(tmp_path, INV, bank, facts=[sched]))
    over = p["credit_tranches_overdue"]["FY2022"]
    assert (over["count"], over["amount"]) == (2, "300.000000")
    assert [(t["due_date"], t["principal"]) for t in over["tranches"]] == [("2022-09-30", "100.000000"),
                                                                           ("2022-11-30", "200.000000")]
