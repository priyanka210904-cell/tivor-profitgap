"""Engine contract v8 (CONTRACT.md §4.1; spec C7 #29 §7.2; 8a.1): ambiguous payments, a person's choice (pinned), and
pass 4 "accepted". Every case runs on BOTH engines, which must give byte-identical output (MATCH-T06, R-036) or both
stop with an error (MATCH-T19).

Expected values come from the amounts the tests write (synthetic only, S6), never from an engine. The builder is the
one the matching-rule tests use (development-and-testing/tests/steps78/test_matching_rule.py `_job`): invoices and receipts of party P1 (and P2),
amounts in cents; a negative invoice amount is a credit note (a sales row with direction out).
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from test_matching_rule import _job

EMPTY = canonical.sha256_hex(canonical.dumps([]))


def _engines(base, invoices, receipts, accepted=None, pinned=None):
    """Both engines on the synthetic job with the given lists in step8a/. Returns the agreed payload."""
    job = _job(base, invoices, receipts)
    if accepted is not None:
        (job / "step8a").mkdir(exist_ok=True)
        canonical.write(job / "step8a" / "accepted_matches.json", {"list_version": "1", "matches": accepted})
    if pinned is not None:
        (job / "step8a").mkdir(exist_ok=True)
        canonical.write(job / "step8a" / "pinned_matches.json", {"pins": pinned})
    inputs = load_inputs(job)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _both_refuse(base, invoices, receipts, accepted=None, pinned=None):
    """MATCH-T19: an entry the record table does not support stops BOTH engines."""
    job = _job(base, invoices, receipts)
    (job / "step8a").mkdir(exist_ok=True)
    canonical.write(job / "step8a" / "accepted_matches.json", {"list_version": "1", "matches": accepted or []})
    canonical.write(job / "step8a" / "pinned_matches.json", {"pins": pinned or []})
    inputs = load_inputs(job)
    for engine in (engine_py, engine_sql):
        with pytest.raises(Exception):
            engine.run(inputs)


def _m(payload):
    m = payload["matching"]
    return {x["receipt_id"]: x for x in m["matches"]}, m


def _metric(payload, mid, period="FY2022"):
    return next(x["value"] for x in payload["metrics"] if x["id"] == mid and x["period"] == period)


def _entry(receipt, invoices, allocation="all_full", deductions=(), link=None, source="proposal"):
    return {"receipt_id": receipt, "invoice_ids": list(invoices), "allocation": allocation,
            "deduction_ids": list(deductions), "party_link_fact_id": link, "source": source,
            "proposal_id": "MP-0001" if source == "proposal" else None, "question_id": None}


# ---------------------------------------------------------------- ambiguity (§4.1 item 1; owner decision Q16)

AMBIGUOUS = ([(0, "P1", 10_000), (1, "P1", 20_000), (2, "P1", 30_000)],     # A 100.00, B 200.00, C 300.00
             [(10, "P1", 30_000), (20, "P1", 30_000)])                      # R1 300.00, R2 300.00


def test_a_payment_two_invoice_sets_fit_is_left_unmatched_and_listed(tmp_path) -> None:
    p = _engines(tmp_path, *AMBIGUOUS)
    by, m = _m(p)
    assert by == {}                                            # Q16: nothing is matched on code's pick
    assert m["unmatched_receipts"] == ["F1-R0001", "F1-R0002"]
    assert m["ambiguous_receipts"] == [
        {"receipt_id": "F1-R0001", "pass": "exact", "combinations": [["F2-R0003"], ["F2-R0001", "F2-R0002"]]},
        {"receipt_id": "F1-R0002", "pass": "exact", "combinations": [["F2-R0003"], ["F2-R0001", "F2-R0002"]]}]
    assert {o["invoice_id"]: o["open_amount"] for o in m["open_invoices"]} == \
        {"F2-R0001": "100.000000", "F2-R0002": "200.000000", "F2-R0003": "300.000000"}
    assert Decimal(_metric(p, "customer_collections")) == 0


def test_one_qualifying_set_still_matches_as_before(tmp_path) -> None:
    by, m = _m(_engines(tmp_path, [(0, "P1", 10_000), (1, "P1", 20_000)], [(10, "P1", 20_000)]))
    assert by["F1-R0001"] == {"receipt_id": "F1-R0001", "pass": "exact", "invoice_ids": ["F2-R0002"],
                              "difference": "0.000000", "deduction_ids": [], "source": "code"}
    assert m["ambiguous_receipts"] == [] and m["accepted_list_sha256"] == m["pinned_list_sha256"] == EMPTY


# ---------------------------------------------------------------- a person's choice (§4.1 item 2; Q3b decision 1)

def test_a_persons_choice_is_matched_and_changes_what_later_payments_match(tmp_path) -> None:
    pins = [{"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0001", "F2-R0002"], "pass": "exact"}]
    p = _engines(tmp_path, *AMBIGUOUS, pinned=pins)
    by, m = _m(p)
    assert by["F1-R0001"] == {"receipt_id": "F1-R0001", "pass": "exact", "invoice_ids": ["F2-R0001", "F2-R0002"],
                              "difference": "0.000000", "deduction_ids": [], "source": "answer"}
    assert by["F1-R0002"]["invoice_ids"] == ["F2-R0003"] and by["F1-R0002"]["source"] == "code"
    assert m["ambiguous_receipts"] == [] and m["open_invoices"] == []
    assert m["pinned_list_sha256"] == canonical.sha256_hex(canonical.dumps(pins))
    assert Decimal(_metric(p, "customer_collections")) == Decimal("600.00")


@pytest.mark.parametrize("pin", [
    {"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0001"], "pass": "exact"},                 # 100.00 does not tie
    {"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0003", "F2-R0003"], "pass": "exact"},     # the same invoice twice
    {"receipt_id": "F2-R0001", "invoice_ids": ["F2-R0003"], "pass": "exact"},                 # not a receipt
])
def test_a_choice_that_no_longer_holds_stops_both_engines(tmp_path, pin) -> None:
    _both_refuse(tmp_path, *AMBIGUOUS, pinned=[pin])


# ---------------------------------------------------------------- pass 4, accepted (§4.1 item 3)

# A 100.00 and B 50.00 to P1, a credit note CN of 5.00 to P1; R 145.00 from P1 (no pass ties it: 145 is no invoice
# set, is outside 0.5 % of 150, and no single invoice is open for at least 145).
BUNDLE = ([(0, "P1", 10_000), (1, "P1", 5_000), (2, "P1", -500)], [(10, "P1", 14_500)])


def test_an_accepted_bundle_with_a_credit_note_is_matched_and_nothing_else_changes(tmp_path) -> None:
    before = _engines(tmp_path / "a", *BUNDLE)
    assert _m(before)[1]["unmatched_receipts"] == ["F1-R0001"]
    after = _engines(tmp_path / "b", *BUNDLE, accepted=[_entry("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=["F2-R0003"])])
    by, m = _m(after)
    assert by["F1-R0001"] == {"receipt_id": "F1-R0001", "pass": "accepted", "invoice_ids": ["F2-R0001", "F2-R0002"],
                              "difference": "0.000000", "deduction_ids": ["F2-R0003"], "source": "proposal"}
    assert m["open_invoices"] == [] and m["unmatched_receipts"] == []
    assert Decimal(_metric(after, "customer_collections")) == Decimal("145.00")
    assert _metric(after, "revenue_invoiced") == _metric(before, "revenue_invoiced")       # the credit note keeps its place


def test_last_partial_leaves_exactly_the_remainder_open(tmp_path) -> None:
    by, m = _m(_engines(tmp_path, [(0, "P1", 10_000), (1, "P1", 5_000)], [(10, "P1", 12_000)],
                        accepted=[_entry("F1-R0001", ["F2-R0001", "F2-R0002"], allocation="last_partial")]))
    assert by["F1-R0001"]["pass"] == "accepted"
    assert m["open_invoices"] == [{"invoice_id": "F2-R0002", "open_amount": "30.000000"}]      # 50.00 - (120.00 - 100.00)


def test_an_invoice_of_another_party_needs_a_link_fact(tmp_path) -> None:
    data = ([(0, "P2", 10_000), (1, "P2", 5_000)], [(10, "P1", 15_000)])  # P1 pays P2's 150.00; no pass crosses parties
    _both_refuse(tmp_path / "a", *data, accepted=[_entry("F1-R0001", ["F2-R0001", "F2-R0002"])])
    by, _ = _m(_engines(tmp_path / "b", *data, accepted=[_entry("F1-R0001", ["F2-R0001", "F2-R0002"], link="F-0901")]))
    assert by["F1-R0001"]["pass"] == "accepted"


@pytest.mark.parametrize("case", ["one_cent_short", "deduction_used_twice", "deduction_is_an_invoice_of_a_match",
                                  "deduction_not_a_record", "receipt_already_matched", "receipt_ambiguous",
                                  "too_many_invoices", "unknown_allocation"])
def test_an_accepted_entry_the_records_do_not_support_stops_both_engines(tmp_path, case) -> None:
    """MATCH-T19 at engine level: G8a already proved every tie, so an entry that fails here is a bug."""
    # A 100.00, B 50.00, CN -5.00, D 70.00, E 79.00; R1 145.00, R2 144.00 (no pass ties either), R3 70.00 pays D
    inv = [(0, "P1", 10_000), (1, "P1", 5_000), (2, "P1", -500), (3, "P1", 7_000), (4, "P1", 7_900)]
    rec = [(10, "P1", 14_500), (11, "P1", 14_400), (12, "P1", 7_000)]
    e1 = _entry("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=["F2-R0003"])
    entries = {
        "one_cent_short": [_entry("F1-R0002", ["F2-R0001", "F2-R0002"], deductions=["F2-R0003"])],
        "deduction_used_twice": [e1, _entry("F1-R0002", ["F2-R0005"], deductions=["F2-R0003"])],
        "deduction_is_an_invoice_of_a_match": [_entry("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=["F2-R0004"])],
        "deduction_not_a_record": [_entry("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=["F9-R0001"])],
        "receipt_already_matched": [_entry("F1-R0003", ["F2-R0004"])],
        "too_many_invoices": [_entry("F1-R0001", ["F2-R0001"] * 6)],
        "unknown_allocation": [_entry("F1-R0001", ["F2-R0001", "F2-R0002"], allocation="netted", deductions=["F2-R0003"])],
    }
    if case == "receipt_ambiguous":
        _both_refuse(tmp_path, *AMBIGUOUS, accepted=[_entry("F1-R0001", ["F2-R0003"])])
        return
    _both_refuse(tmp_path, inv, rec, accepted=entries[case])


def test_the_same_inputs_give_the_same_bytes_twice(tmp_path) -> None:
    """MATCH-T21: same records, same accepted list -> byte-identical payload."""
    acc = [_entry("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=["F2-R0003"])]
    a = _engines(tmp_path / "a", *BUNDLE, accepted=acc)
    b = _engines(tmp_path / "b", *BUNDLE, accepted=acc)
    assert canonical.dumps(a) == canonical.dumps(b)
    assert a["contract_version"] == "40"
    assert a["matching"]["accepted_list_sha256"] == canonical.sha256_hex(canonical.dumps(acc))


def test_step8_stops_with_report_bug_when_an_accepted_entry_does_not_hold(tmp_path) -> None:
    """MATCH-T19 through step 8: the US sample with an accepted entry for a payment passes 1-3 already matched. Both
    engines refuse it, step 8 escalates with report_bug only, and no model version is written."""
    from helpers import SAMPLE, job_through_step7
    from pg.efm.step8 import run_step8
    job_dir, _, _, r7 = job_through_step7(tmp_path)
    assert r7["status"] == "passed"
    payload = engine_py.run(load_inputs(job_dir))
    taken = payload["matching"]["matches"][0]
    (job_dir / "step8a").mkdir()
    canonical.write(job_dir / "step8a" / "accepted_matches.json",
                    {"list_version": "1", "matches": [_entry(taken["receipt_id"], taken["invoice_ids"])]})
    r8 = run_step8(job_dir, replay_dir=SAMPLE / "replay")
    assert r8["status"] == "escalated" and r8["escalation"]["choices"] == ["report_bug"]
    assert all("could not compute" in p for p in r8["problems"]) and len(r8["problems"]) == 2
    assert not any((job_dir / "step8" / "efm").glob("v*/efm.json"))
