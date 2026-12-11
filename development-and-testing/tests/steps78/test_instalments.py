"""Part B3 (2026-10-27): agreed instalments in rule D-1 (11 §3.6: "no `exclusion` or `classification` fact marking that
party's payments as instalments"; PR-03) with the owner's answers of 2026-10-27: a `classification` fact with value
`instalments` on a party, for the periods in `scope.periods` (every period when empty); the later payment of a pair
decides whether it is left out. Contract v27, both engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: 1 Mar 2022 onward, a US calendar year). Expected values are
worked out here from the planted amounts, never read from an engine.
"""

from __future__ import annotations

from decimal import Decimal

from pg.compute.inputs import load_inputs
from test_duplicate_payments import INV, RECEIPT, _dup
from test_match_check import NAMES, _job
from test_purchase_rows import _both

PERSON = "00000000-0000-4000-8000-000000000002"
REPEAT = [RECEIPT, (10, "P2", -50_000, "raw_material"), (13, "P2", -50_000, "raw_material")]


def _instalments(subject, periods=(), fact_id="F-1", recorded_by=PERSON):
    return {"fact_id": fact_id, "kind": "classification", "subject": subject, "statement": "synthetic",
            "value": {"type": "enum", "v": "instalments"}, "scope": {"periods": list(periods)},
            "status": "active", "recorded_by": recorded_by}


def test_a_party_marked_as_instalments_has_no_possible_repeat(tmp_path) -> None:
    p = _both(_job(tmp_path, INV, REPEAT, facts=[_instalments(NAMES["P2"])]))
    assert p["contract_version"] == "40"
    assert _dup(p) == (Decimal(0), Decimal(0))
    assert p["possible_duplicate_payments"] == []


def test_another_party_still_counts(tmp_path) -> None:
    bank = REPEAT + [(20, "P3", -7_500, "raw_material"), (22, "P3", -7_500, "raw_material")]
    p = _both(_job(tmp_path, INV, bank, facts=[_instalments(NAMES["P2"])]))
    assert _dup(p) == (Decimal("75.00"), Decimal(1))
    assert [r["party_key"] for r in p["possible_duplicate_payments"]] == ["P3"]


def test_only_the_named_periods_and_the_later_payment_decides(tmp_path) -> None:
    # a pair across the year end: earlier 28 Dec 2022, later 2 Jan 2023 (days from 1 Mar 2022)
    bank = [RECEIPT, (302, "P2", -50_000, "raw_material"), (307, "P2", -50_000, "raw_material")]
    in_2022 = _both(_job(tmp_path / "a", INV, bank, facts=[_instalments(NAMES["P2"], ["FY2022"])]))
    assert _dup(in_2022, "FY2023") == (Decimal("500.00"), Decimal(1))      # the later payment is in 2023: counted
    in_2023 = _both(_job(tmp_path / "b", INV, bank, facts=[_instalments(NAMES["P2"], ["FY2023"])]))
    assert _dup(in_2023, "FY2023") == (Decimal(0), Decimal(0))


def test_a_fact_no_person_recorded_or_naming_no_party_is_not_used(tmp_path) -> None:
    p = _both(_job(tmp_path / "a", INV, REPEAT, facts=[_instalments(NAMES["P2"], recorded_by=None)]))
    assert _dup(p) == (Decimal("500.00"), Decimal(1))
    jd = _job(tmp_path / "b", INV, REPEAT, facts=[_instalments("Nobody Ltd")])
    assert load_inputs(jd).instalments == {"by_party": {}, "problems": [
        {"fact_id": "F-1", "kind": "classification", "problem": "no party named 'Nobody Ltd' in this job"}]}
    assert _dup(_both(jd)) == (Decimal("500.00"), Decimal(1))


def test_a_period_that_is_not_the_clients_is_refused(tmp_path) -> None:
    jd = _job(tmp_path, INV, REPEAT, facts=[_instalments(NAMES["P2"], ["FY22-23"])])
    assert load_inputs(jd).instalments["problems"][0]["problem"].startswith("a period in")
    assert _dup(_both(jd)) == (Decimal("500.00"), Decimal(1))
