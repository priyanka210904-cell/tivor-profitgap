"""Item 7.3: `days_receivable` (04 §12 "average days from invoice date to matched receipt"; value-weighted and by the
receipt's period, as the pack's related definitions say) with the owner's answers of 2026-10-23: each invoice weighted
by the amount the payment settled on it, a payment dated before its invoice counted with negative days as they are,
every match counted. Contract v13 `days_to_pay`, both engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: day offsets from 1 Mar 2022, amounts in cents). Expected
values are worked out here from the planted dates and amounts, never read from an engine.
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

from pg.compute import match_check as M
from pg.core import canonical
from test_match_check import _book, _job, _match
from test_purchase_rows import _both


def _expected(items: list[tuple[int, str]]) -> Decimal:
    """Σ(days × amount settled) ÷ Σ amount settled, rounded half-even to 10 places (contract §3, §6)."""
    num = sum(Decimal(d) * Decimal(w) for d, w in items)
    den = sum(Decimal(w) for _, w in items)
    return (num / den).quantize(Decimal("1e-10"), ROUND_HALF_EVEN)


def _m(payload, mid, period):
    m = next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)
    return m["value"], m.get("reason"), m.get("record_count")


INV = [(0, "P1", 10_000), (5, "P1", 5_000), (10, "P2", 40_000), (20, "P3", 20_000)]
BANK = [(30, "P1", 15_000, "customer_receipts"),      # pays both P1 invoices in full (exact pass)
        (40, "P2", 10_000, "customer_receipts"),      # part of the P2 invoice (pass 3)
        (17, "P3", 20_000, "customer_receipts"),      # 3 days before its invoice (inside the 7-day window)
        (60, "P1", 7_700, "customer_receipts")]       # nothing left open: unmatched, contributes nothing


def test_days_to_get_paid_are_weighted_by_what_each_payment_settled(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, BANK))
    value, reason, count = _m(p, "days_receivable", "FY2022")
    want = _expected([(30, "100.00"), (25, "50.00"), (30, "100.00"), (-3, "200.00")])
    assert reason is None and Decimal(value) == want == Decimal("14.7777777778")
    assert count == 3                                       # the three receipts that settled invoices


def test_weighting_by_amount_differs_from_a_plain_average(tmp_path) -> None:
    """04 §12 (X-19's reason): the value-weighted figure, not the count-weighted one."""
    p = _both(_job(tmp_path, INV, BANK))
    plain = Decimal(30 + 25 + 30 - 3) / 4
    assert Decimal(_m(p, "days_receivable", "FY2022")[0]) != plain


def test_an_accepted_last_partial_match_counts_the_rest_on_its_last_invoice(tmp_path) -> None:
    """A match accepted in sub-step 8a counts like any match: 144.00 pays 100.00 (day 0) in full and 44.00 of 79.00
    (day 3), on day 11."""
    job = _job(tmp_path, [(0, "P1", 10_000), (3, "P1", 7_900)], [(11, "P1", 14_400, "customer_receipts")])
    before = _both(job)
    assert _m(before, "days_receivable", "FY2022")[:2] == (None, "no_records")       # nothing matched yet
    out = M.check(_book(job), [_match("F1-R0001", ["F2-R0001", "F2-R0002"], "last_partial")])
    assert out["passed"], out["refused"]
    (job / "step8a").mkdir(exist_ok=True)
    canonical.write(job / "step8a" / "accepted_matches.json", {"list_version": "1", "matches": out["accepted"]})
    value, reason, _ = _m(_both(job), "days_receivable", "FY2022")
    assert reason is None and Decimal(value) == _expected([(11, "100.00"), (8, "44.00")])


def test_a_year_with_no_matched_receipt_is_not_measurable(tmp_path) -> None:
    p = _both(_job(tmp_path, [(0, "P1", 10_000)], [(30, "P2", 5_000, "customer_receipts")]))
    assert _m(p, "days_receivable", "FY2022")[:2] == (None, "no_records")
