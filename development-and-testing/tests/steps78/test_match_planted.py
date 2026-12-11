"""Sub-step 8a's planted cases end to end (8a.8; spec C7 #29 §9: MATCH-T01, T02, T03, T04, T05).

Each case of development-and-testing/testdata/match_planted/cases.json is a synthetic job with one payment no code pass matches. The proposal
a correct AI would make goes through the tie checker (pg.compute.match_check), then, as gate G8a writes it, into both
engines as the accepted list (contract v8 pass 4). Expected values are the generator's answer key in integer cents,
never the output of the code under test.
"""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal

import pytest

from pg.compute import match_check as M
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.core.registry import ROOT
from test_match_check import _book, _job, _match

PLANTED = ROOT / "development-and-testing" / "testdata" / "match_planted"
CASES = json.loads((PLANTED / "cases.json").read_text(encoding="utf-8"))


def _cents(value: str) -> int:
    return int(Decimal(value) * 100)


def _both(job) -> dict:
    inputs = load_inputs(job)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _collections(payload: dict) -> int:
    return _cents(next(m["value"] for m in payload["metrics"]
                       if m["id"] == "customer_collections" and m["period"] == "ALL"))


def test_the_cases_file_is_what_the_generator_writes() -> None:
    spec = importlib.util.spec_from_file_location("planted_gen", PLANTED / "generate.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    assert gen.build() == (PLANTED / "cases.json").read_bytes()


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_a_planted_payment_is_matched_by_its_proposal_as_the_key_says(case, tmp_path) -> None:
    job = _job(tmp_path, [tuple(i) for i in case["invoices"]], [tuple(b) for b in case["bank"]], facts=case["facts"],
               ledger=case.get("ledger"))
    before = _both(job)
    key, p = case["key"], case["proposal"]
    assert key["receipt"] in before["matching"]["unmatched_receipts"]          # no code pass matches it
    if case["test"] == "MATCH-T05":
        assert key["receipt"] in before["matching"]["capped_receipts"]         # the limit cut its invoices off

    out = M.check(_book(job), [_match(p["receipt"], p["invoices"], p["allocation"],
                                      [tuple(d) for d in p["deductions"]], p["link"])])
    assert out["passed"], out["refused"]
    (job / "step8a").mkdir(exist_ok=True)
    canonical.write(job / "step8a" / "accepted_matches.json", {"list_version": "1", "matches": out["accepted"]})
    after = _both(job)

    [m] = [x for x in after["matching"]["matches"] if x["receipt_id"] == key["receipt"]]
    assert (m["pass"], m["invoice_ids"], m["source"]) == ("accepted", p["invoices"], "proposal")
    assert m["deduction_ids"] == [d for d, _ in p["deductions"]]
    open_now = {i["invoice_id"]: _cents(i["open_amount"]) for i in after["matching"]["open_invoices"]}
    for inv, cents in key["open_after_cents"].items():
        assert open_now.get(inv, 0) == cents, inv
    assert _collections(after) - _collections(before) == key["collections_delta_cents"]
    assert key["receipt"] not in after["matching"]["unmatched_receipts"]


def test_matchT04_the_routed_payment_without_the_alias_fact_is_refused(tmp_path) -> None:
    case = next(c for c in CASES if c["test"] == "MATCH-T04")
    job = _job(tmp_path, [tuple(i) for i in case["invoices"]], [tuple(b) for b in case["bank"]])     # no fact
    p = case["proposal"]
    out = M.check(_book(job), [_match(p["receipt"], p["invoices"], p["allocation"], (), p["link"])])
    assert [r["reason"] for r in out["refused"]] == ["MATCH_PARTY_UNLINKED"]


def test_matchT05_no_decision7_question_for_a_capped_payment_8a_matched(tmp_path) -> None:
    """Owner decision D7 (a): step 8 raises its decision-7 question only for capped payments 8a did not match."""
    from pg.efm.step8 import capped_questions
    case = next(c for c in CASES if c["test"] == "MATCH-T05")
    job = _job(tmp_path, [tuple(i) for i in case["invoices"]], [tuple(b) for b in case["bank"]])
    rid, p = case["key"]["receipt"], case["proposal"]
    before = _both(job)
    assert [q["subject"] for q in capped_questions(before, max_candidates=12)] == [f"record:{rid}"]
    out = M.check(_book(job), [_match(p["receipt"], p["invoices"])])
    (job / "step8a").mkdir(exist_ok=True)
    canonical.write(job / "step8a" / "accepted_matches.json", {"list_version": "1", "matches": out["accepted"]})
    after = _both(job)
    assert rid in after["matching"]["capped_receipts"]                  # the engines still report the cut
    assert capped_questions(after, max_candidates=12) == []             # but no question once 8a matched it


def _metric(payload: dict, mid: str) -> str:
    return next(m["value"] for m in payload["metrics"] if m["id"] == mid and m["period"] == "ALL")


def test_matchT02_tax_withheld_in_a_ledger_row_settles_the_payment_and_changes_nothing_else(tmp_path) -> None:
    """Spec §9 MATCH-T02: the receipt is short by a TDS row in the customer's ledger; the proposal names it as
    `tds_withheld`, ties to the cent in the checker and in both engines (pass 4 adds the ledger row's amount); the
    TDS row keeps its label and is not netted into anything; invoiced revenue is unchanged."""
    import pyarrow.parquet as pq
    case = next(c for c in CASES if c["test"] == "MATCH-T02")
    job = _job(tmp_path, [tuple(i) for i in case["invoices"]], [tuple(b) for b in case["bank"]], ledger=case["ledger"])
    labels_before = {r["record_id"]: r for r in pq.read_table(job / "step7" / "labels.parquet").to_pylist()}
    before = _both(job)
    p, key = case["proposal"], case["key"]
    wrong_kind = M.check(_book(job), [_match(p["receipt"], p["invoices"], deductions=[("F3-R0004", "credit_note")])])
    assert [r["reason"] for r in wrong_kind["refused"]] == ["MATCH_DEDUCTION_WRONG_KIND"]   # a ledger row is no credit note
    out = M.check(_book(job), [_match(p["receipt"], p["invoices"], deductions=[tuple(d) for d in p["deductions"]])])
    assert out["passed"], out["refused"]
    (job / "step8a").mkdir(exist_ok=True)
    canonical.write(job / "step8a" / "accepted_matches.json", {"list_version": "1", "matches": out["accepted"]})
    after = _both(job)
    [m] = [x for x in after["matching"]["matches"] if x["receipt_id"] == key["receipt"]]
    assert (m["pass"], m["deduction_ids"]) == ("accepted", ["F3-R0004"])
    assert _metric(after, "revenue_invoiced") == _metric(before, "revenue_invoiced")
    assert _collections(after) - _collections(before) == key["collections_delta_cents"]
    labels_after = {r["record_id"]: r for r in pq.read_table(job / "step7" / "labels.parquet").to_pylist()}
    assert labels_after["F3-R0004"] == labels_before["F3-R0004"]                     # the TDS row keeps its label
    assert "F3-R0004" not in {i["invoice_id"] for i in after["matching"]["open_invoices"]}


def test_matchT02_without_the_ledger_row_the_short_payment_does_not_tie(tmp_path) -> None:
    case = next(c for c in CASES if c["test"] == "MATCH-T02")
    job = _job(tmp_path, [tuple(i) for i in case["invoices"]], [tuple(b) for b in case["bank"]], ledger=case["ledger"])
    p = case["proposal"]
    out = M.check(_book(job), [_match(p["receipt"], p["invoices"])])
    assert [r["reason"] for r in out["refused"]] == ["MATCH_NOT_TIED"]
