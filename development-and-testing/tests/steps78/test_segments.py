"""Part A4 (2026-10-24): segments (04 §10.2 `days_to_get_paid_by_segment`, `receivables_aged_by_segment`; X-19; fact kind
`segment`, owner-approved) with the owner's answers of 2026-10-24: segment names from a registry list (draft until
approved); a customer with no segment fact is `no_segment`; age bands 0-30, 31-60, 61-90, over 90 days on the period's
last day; X-19 is this planted test (value-weighted days differ from a count-weighted average). Contract v23, both
engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: from 1 Mar 2022, a US calendar year, amounts in cents).
Expected values are worked out here from the planted amounts and dates.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from pg.compute import fact_kinds
from test_match_check import D0, NAMES, _job
from test_purchase_rows import _both

PERSON = "00000000-0000-4000-8000-000000000002"


def _day(y, m, d):
    return (date(y, m, d) - D0).days


def _segment(fid, customer, name):
    return {"fact_id": fid, "kind": "segment", "subject": customer, "statement": "synthetic",
            "value": {"type": "enum", "v": name}, "scope": {"periods": []}, "status": "active", "recorded_by": PERSON}


FACTS = [_segment("F-1", NAMES["P1"], "export"), _segment("F-2", NAMES["P2"], "domestic")]
# P1 (export): 100.00 paid after 10 days, 1,000.00 after 90 days; P2 (domestic): 500.00 after 30 days
INV = [(0, "P1", 10_000), (1, "P1", 100_000), (5, "P2", 50_000),
       (_day(2022, 10, 20), "P1", 40_000), (_day(2022, 12, 15), "P2", 30_000), (2, "P3", 20_000)]   # unpaid
BANK = [(10, "P1", 10_000, "customer_receipts"), (91, "P1", 100_000, "customer_receipts"),
        (35, "P2", 50_000, "customer_receipts")]


def _q10(x: Decimal) -> str:
    return str(x.quantize(Decimal("1e-10"), ROUND_HALF_EVEN))


def test_x19_days_to_get_paid_are_value_weighted_per_segment_in_both_engines(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, BANK, facts=FACTS))
    rows = {r["key"]: r["days"] for r in p["tables"]["days_to_get_paid_by_segment"]["FY2022"]}
    value_weighted = (Decimal(10) * 100 + Decimal(90) * 1000) / 1100      # 82.7272727273
    assert rows["export"] == _q10(value_weighted)
    assert rows["export"] != _q10(Decimal(10 + 90) / 2)                   # not the count-weighted 50
    assert rows["domestic"] == _q10(Decimal(30))


def test_money_still_owed_is_aged_by_segment_on_the_period_end(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, BANK, facts=FACTS))
    assert p["receivables_aged"]["FY2022"] == [
        {"segment": "domestic", "band": "0-30", "amount": "300.000000"},       # 15 Dec: 16 days old on 31 Dec
        {"segment": "export", "band": "61-90", "amount": "400.000000"},        # 20 Oct: 72 days old
        {"segment": "no_segment", "band": "over-90", "amount": "200.000000"}]  # 3 Mar: no segment fact


def test_a_segment_not_on_the_list_is_refused_and_the_customer_has_none(tmp_path) -> None:
    jd = _job(tmp_path, INV, BANK, facts=[_segment("F-1", NAMES["P1"], "retail")])
    read = fact_kinds.read(jd)
    assert read["segments"] == {}
    assert read["problems"] == [{"fact_id": "F-1", "kind": "segment", "problem": "'retail' is not on the segment list"}]
    rows = {r["key"] for r in _both(jd)["tables"]["days_to_get_paid_by_segment"]["FY2022"]}
    assert rows == {"no_segment"}
