"""Item 7.5: duplicate payments (11 §3.6 spec D-1; 04 §12 `duplicate_payment_amount`; 04 §10.5 X-18) with the owner's
answers of 2026-10-23: one rule under both 04's and 11's ids; the 7-day window alone decides a repeat; the instalment
exclusion is left out (since part B3, 2026-10-27: development-and-testing/tests/steps78/test_instalments.py). Contract v15 `repeat_sum(w)` / `repeat_count(w)` and payload `possible_duplicate_payments`,
both engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: 1 Mar 2022 onward, a US calendar year). Expected values are
worked out here from the planted amounts, never read from an engine.
"""

from __future__ import annotations

from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq

from pg.compute.inputs import load_inputs
from pg.core.decimal_ctx import D
from pg.core.registry import settings
from pg.labels.registry import load_labels
from pg.xtests import run_xtests
from test_match_check import _job
from test_purchase_rows import _both

INV = [(0, "P1", 10_000)]
RECEIPT = (1, "P1", 10_000, "customer_receipts")


def _m(payload, mid, period="FY2022"):
    m = next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)
    return (Decimal(m["value"]) if m["value"] is not None else None), m.get("reason")


def _dup(payload, period="FY2022"):
    """(amount, count) under 04's ids; 11's ids must give the same figures (one rule, owner 2026-10-23)."""
    a, c = _m(payload, "duplicate_payment_amount", period)[0], _m(payload, "duplicate_payment_count", period)[0]
    assert (a, c) == (_m(payload, "possible_duplicate_payments_amount", period)[0],
                      _m(payload, "possible_duplicate_payments_count", period)[0])
    return a, c


def _xtests(job_dir, payload):
    st, band = settings(), settings()["xtests"]["interest_band_us"]
    inputs = load_inputs(job_dir)
    return [x for x in run_xtests(
        payload, fiscal_years=["FY2022"], facts=[], tolerance=D(st["cross_metric_tolerance"]),
        interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
        matched_share_floor=D(st["matching"]["question_below_matched_share"]),
        operating={k for k, c in load_labels().categories.items() if c.operating}, step7_x17=[],
        doc_types={f["doc_type"] for f in inputs.manifest["files"]}, period_range=inputs.period_range)
        if x["id"] == "X-18"]


def test_a_bill_paid_twice_is_the_planted_amount_in_both_engines_and_x18_asks(tmp_path) -> None:
    jd = _job(tmp_path, INV, [RECEIPT, (10, "P2", -50_000, "raw_material"), (13, "P2", -50_000, "raw_material")])
    p = _both(jd)
    assert p["contract_version"] == "40"
    assert _dup(p) == (Decimal("500.00"), Decimal(1))
    assert p["possible_duplicate_payments"] == [
        {"later_id": "F1-R0003", "later_date": "2022-03-14", "earlier_id": "F1-R0002", "earlier_date": "2022-03-11",
         "amount": "500.000000", "party_key": "P2"}]
    x = {r["period"]: r for r in _xtests(jd, p)}
    assert (x["FY2022"]["result"], x["ALL"]["result"]) == ("question", "question")
    assert x["FY2022"]["detail"]["pairs"] == p["possible_duplicate_payments"]


def test_the_window_is_seven_days(tmp_path) -> None:
    for gap, count in ((6, 1), (7, 1), (8, 0)):
        p = _both(_job(tmp_path / str(gap), INV, [RECEIPT, (10, "P2", -50_000, "raw_material"),
                                                   (10 + gap, "P2", -50_000, "raw_material")]))
        assert _dup(p)[1] == count, gap


def test_three_in_a_row_count_as_two(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, [RECEIPT] + [(10 + d, "P2", -50_000, "raw_material") for d in (0, 3, 6)]))
    assert _dup(p) == (Decimal("1000.00"), Decimal(2))
    assert [r["earlier_id"] for r in p["possible_duplicate_payments"]] == ["F1-R0002", "F1-R0003"]   # nearest earlier


def test_another_payee_or_amount_is_not_a_repeat_and_x18_passes(tmp_path) -> None:
    jd = _job(tmp_path, INV, [RECEIPT, (10, "P2", -50_000, "raw_material"), (12, "P3", -50_000, "raw_material"),
                              (14, "P2", -50_001, "raw_material"), (16, "P2", 50_000, "customer_receipts")])
    p = _both(jd)
    assert _dup(p) == (Decimal("0"), Decimal(0)) and p["possible_duplicate_payments"] == []
    assert {r["result"] for r in _xtests(jd, p)} == {"pass"}


def test_own_transfers_taxes_salaries_and_loan_principal_are_left_out(tmp_path) -> None:
    bank = [RECEIPT]
    for n, cat in enumerate(("own_transfer_out", "taxes_paid", "salaries", "loan_principal_repaid")):
        bank += [(10 + 3 * n, "P3", -20_000 - n, cat), (11 + 3 * n, "P3", -20_000 - n, cat)]
    p = _both(_job(tmp_path, INV, bank))
    assert _dup(p) == (Decimal("0"), Decimal(0)) and p["possible_duplicate_payments"] == []


def test_v38_the_new_tax_categories_are_left_out_like_taxes_paid(tmp_path) -> None:
    """Owner answers 5b, 5d and 5bd-excl (2026-11-27): GST or sales tax, income tax and payroll tax are left out of
    the duplicate-payment rule, as taxes paid are; a repeated equal tax payment is normal, not a duplicate."""
    bank = [RECEIPT]
    for n, cat in enumerate(("sales_tax_paid", "income_tax_paid", "payroll_tax")):
        bank += [(10 + 3 * n, "P3", -20_000 - n, cat), (11 + 3 * n, "P3", -20_000 - n, cat)]
    p = _both(_job(tmp_path, INV, bank))
    assert p["contract_version"] == "40"
    assert _dup(p) == (Decimal("0"), Decimal(0)) and p["possible_duplicate_payments"] == []


def test_v38_merchant_fees_are_still_checked_for_repeats(tmp_path) -> None:
    """Only taxes join the list: a processor fee charged twice in a week is still a possible duplicate."""
    p = _both(_job(tmp_path, INV, [RECEIPT, (10, "P3", -3_000, "merchant_fees"), (12, "P3", -3_000, "merchant_fees")]))
    assert _dup(p) == (Decimal("30.00"), Decimal(1))


def test_a_repeat_counts_in_the_period_of_its_own_date(tmp_path) -> None:
    # 30 Mar 2022 (Q1) and 3 Apr 2022 (Q2): found across the quarter boundary, counted in Q2 only
    p = _both(_job(tmp_path, INV, [RECEIPT, (29, "P2", -50_000, "raw_material"), (33, "P2", -50_000, "raw_material")]))
    assert _dup(p, "FY2022Q1") == (Decimal("0"), Decimal(0))
    assert _dup(p, "FY2022Q2") == (Decimal("500.00"), Decimal(1))


def test_a_payment_with_no_payee_never_pairs(tmp_path) -> None:
    jd = _job(tmp_path, INV, [RECEIPT, (10, "P2", -50_000, "raw_material"), (13, "P2", -50_000, "raw_material")])
    path = load_inputs(jd).labels_path
    rows = pq.read_table(path).to_pylist()
    schema = pq.read_schema(path)
    for r in rows:
        if r["record_id"] in ("F1-R0002", "F1-R0003"):
            r["party_key"] = ""
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)
    p = _both(jd)
    assert _dup(p) == (Decimal("0"), Decimal(0)) and p["possible_duplicate_payments"] == []
