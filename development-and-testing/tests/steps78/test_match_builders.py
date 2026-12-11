"""Sub-step 8a's builders (8a.5; spec C7 #29 §2 and §6): what each task is served, and the question for a payment
8a cannot settle.

Synthetic jobs with real CSV originals (development-and-testing/tests/steps78/test_match_check.py `_job`). Expected values come from the
amounts the tests write; effects are read from the engines' agreed output and compared with the written amounts.
"""

from __future__ import annotations

import json
from decimal import Decimal

from pg.compute import match_check as M
from pg.compute.match_candidates import build_batches
from pg.compute.match_questions import build_questions
from test_match_check import BANK, INV, NAMES, _book, _job, _match

FACT = {"status": "active", "recorded_by": "00000000-0000-4000-8000-000000000002"}


def _alias(fid, a, b):
    return dict(FACT, fact_id=fid, kind="alias", subject=NAMES[a], value={"type": "text", "v": NAMES[b]})


def _related(fid, p):
    return dict(FACT, fact_id=fid, kind="related_party", subject="related_party", value={"type": "text", "v": NAMES[p]})


def _content(batch):
    return json.loads(batch["content"])


# ---------------------------------------------------------------- the candidate builder (§2)

def test_a_partys_payments_are_served_together_with_its_open_invoices_and_deductions(tmp_path) -> None:
    book = _book(_job(tmp_path, INV, BANK))
    [b] = build_batches(book, batch_size=25)
    c = _content(b)
    assert b["receipt_ids"] == ["F1-R0001", "F1-R0002", "F1-R0004"]
    assert [i["record_id"] for i in c["invoices"]] == ["F2-R0001", "F2-R0002", "F2-R0004"]   # P1's open invoices
    assert [d["record_id"] for d in c["deductions"]] == ["F2-R0003", "F1-R0003"]               # credit note, charge
    assert c["invoices"][0]["open_amount_display"] == "$100.00" and c["invoices"][0]["printed_amount"] == "100.00"
    assert b["served"] == {"F1-R0001", "F1-R0002", "F1-R0004", "F2-R0001", "F2-R0002", "F2-R0004", "F2-R0003",
                           "F1-R0003"}


def test_batches_keep_a_party_together_and_never_offer_an_invoice_twice(tmp_path) -> None:
    book = _book(_job(tmp_path, INV, BANK))
    two = build_batches(book, batch_size=2)
    assert [b["receipt_ids"] for b in two] == [["F1-R0001", "F1-R0002"], ["F1-R0004"]]
    one = build_batches(book, batch_size=1)                    # P1's two payments still go in one task
    assert [b["receipt_ids"] for b in one] == [["F1-R0001", "F1-R0002"], ["F1-R0004"]]
    invoices = [i["record_id"] for b in one for i in _content(b)["invoices"]]
    assert len(invoices) == len(set(invoices))


def test_with_no_open_invoice_in_the_job_there_is_nothing_to_match(tmp_path) -> None:
    """J-2026-AFE04F: a bank statement only, no sales register. No task is made (8a passes: nothing to match)."""
    assert build_batches(_book(_job(tmp_path, [], BANK)), batch_size=25) == []


def test_an_alias_brings_the_linked_partys_invoices_and_the_fact(tmp_path) -> None:
    book = _book(_job(tmp_path, INV, BANK, facts=[_alias("F-0901", "P3", "P2")]))
    by = {tuple(b["receipt_ids"]): _content(b) for b in build_batches(book, batch_size=1)}
    c = by[("F1-R0004",)]
    assert [i["record_id"] for i in c["invoices"]] == ["F2-R0005"] and c["link_facts"][0]["fact_id"] == "F-0901"


def test_a_related_party_joins_the_customers_only_when_it_pays_something_itself(tmp_path) -> None:
    pays = _book(_job(tmp_path / "a", INV, BANK, facts=[_related("F-0902", "P3")]))      # P3 sent R4
    assert [b["receipt_ids"] for b in build_batches(pays, batch_size=1)] == [["F1-R0001", "F1-R0002", "F1-R0004"]]
    quiet = _book(_job(tmp_path / "b", INV, BANK, facts=[_related("F-0903", "P2")]))     # P2 sent nothing
    assert [b["receipt_ids"] for b in build_batches(quiet, batch_size=1)] == [["F1-R0001", "F1-R0002"], ["F1-R0004"]]


def test_an_ambiguous_payment_is_served_for_a_recommendation_with_codes_combinations(tmp_path) -> None:
    book = _book(_job(tmp_path, [(0, "P1", 10_000), (1, "P1", 10_000)], [(10, "P1", 10_000, "customer_receipts")]))
    [b] = build_batches(book, batch_size=25)
    [p] = _content(b)["payments"]
    assert p["recommend_only"] is True and p["code_combinations"] == [["F2-R0001"], ["F2-R0002"]]


# ---------------------------------------------------------------- the question builder (§6)

S1 = {"set_key": "S1", "invoice_ids": ["F2-R0001", "F2-R0002"], "allocation": "all_full",
      "deductions": [{"record_id": "F2-R0003", "kind": "credit_note"}]}
S2 = {"set_key": "S2", "invoice_ids": ["F2-R0001", "F2-R0004"], "allocation": "last_partial", "deductions": []}


def _unclear(rid="F1-R0001", sets=(S1, S2), rec=None, evidence=None):
    it = {"receipt_id": rid, "outcome": "unclear", "reasoning_tpl": "Two sets tie.",
          "evidence": evidence or [{"kind": "record", "ref": rid}],
          "unclear": {"candidate_sets": list(sets), "missing_record_tpl": "A remittance advice would settle it."}}
    if rec is not None:
        it["recommendation"] = rec
    return it


def _rec(option="B", evidence=None):
    return {"recommended_option_key": option, "strength": "weak", "reasoning_tpl": "The narration names INV.",
            "evidence": evidence or [{"kind": "file_locator", "ref": {"kind": "csv", "line": 2, "field": 3,
                                                                      "file_id": "F1"}}],
            "counter_evidence_tpl": "Both sets tie.", "would_change_if_tpl": "A remittance advice."}


def _questions(job, book, items):
    out = M.check(book, items)
    assert out["passed"], out["refused"]
    return build_questions(job, book, out, items, accepted=out["accepted"])


def test_an_unclear_payment_gets_options_a_to_d_with_effects_from_both_engines(tmp_path) -> None:
    job = _job(tmp_path, INV, BANK)
    book = _book(job)
    [q] = _questions(job, book, [_unclear()])["questions"]
    assert [(o["id"], o["kind"]) for o in q["options"]] == [("A", "leave_unmatched"), ("B", "pays"), ("C", "pays"),
                                                             ("D", "not_invoice_payment")]
    assert q["options"][1]["label"] == "It pays INV-0001 and INV-0002, less INV-0003."
    assert (q["kind"], q["origin"], q["conservative_option"], q["blocks_gate"]) == ("fork", "matching", "A", False)
    coll = {o["id"]: Decimal(o["effect"]["customer_collections@FY2022"]) for o in q["options"]}
    assert coll["B"] - coll["A"] == coll["C"] - coll["A"] == Decimal("145.00")      # R1 counted once it is matched
    assert coll["D"] == coll["A"]
    assert q["missing_record_tpl"] == "A remittance advice would settle it."


def test_an_ambiguous_payment_s_options_are_codes_combinations_applied_as_a_pin(tmp_path) -> None:
    job = _job(tmp_path, [(0, "P1", 10_000), (1, "P1", 10_000)], [(10, "P1", 10_000, "customer_receipts")])
    book = _book(job)
    item = _unclear(sets=(), rec=_rec("C"))
    [q] = _questions(job, book, [item])["questions"]
    assert q["ambiguous"] and [o["invoice_ids"] for o in q["options"][1:3]] == [["F2-R0001"], ["F2-R0002"]]
    assert q["options"][1]["apply"] == {"pin": {"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0001"], "pass": "exact"}}
    coll = {o["id"]: Decimal(o["effect"]["customer_collections@FY2022"]) for o in q["options"]}
    assert coll["B"] - coll["A"] == Decimal("100.00")
    assert q["recommendation"]["recommended_option_key"] == "C" and q["recommendation_blocked"] is None


def test_a_recommendation_is_shown_only_with_proof_code_confirms(tmp_path) -> None:
    job = _job(tmp_path, INV, BANK)
    book = _book(job)
    wrong_option = _questions(job, book, [_unclear(rec=_rec("E"))])["questions"][0]
    assert wrong_option["recommendation"] is None and "option" in wrong_option["recommendation_blocked"]
    unreadable = _rec("B", evidence=[{"kind": "file_locator", "ref": {"kind": "csv", "line": 99, "field": 3,
                                                                       "file_id": "F1"}}])
    q = _questions(job, book, [_unclear(rec=unreadable)])["questions"][0]
    assert q["recommendation"] is None and q["no_recommendation_text"]
    shown = _questions(job, book, [_unclear(rec=_rec("B"))])["questions"][0]
    assert shown["recommendation"]["recommended_option_key"] == "B" and shown["recommendation_blocked"] is None


def test_matchT18_a_recommendation_citing_a_figure_its_answer_changes_is_blocked(tmp_path) -> None:
    """04 §11.3 "No circular evidence": the question's blocking_metric_ids are worked out by code (every metric that
    counts matched receipts, and every metric built from one, in each period holding the payment's date); citing one
    blocks the recommendation. A figure that does not depend on the answer (invoiced revenue) may be cited."""
    job = _job(tmp_path, INV, BANK)
    book = _book(job)
    [q] = _questions(job, book, [_unclear()])["questions"]
    assert {"customer_collections@FY2022", "collections_matched_share@FY2022", "customer_collections@ALL"}         <= set(q["blocking_metric_ids"])
    assert not any(b.startswith("revenue_invoiced@") for b in q["blocking_metric_ids"])
    circular = _rec("B", evidence=[{"kind": "metric", "ref": "customer_collections@FY2022"}])
    [q] = _questions(job, book, [_unclear(rec=circular)])["questions"]
    assert q["recommendation"] is None and "depends on this question's answer" in q["recommendation_blocked"]
    fine = _rec("B", evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2022"}])
    [q] = _questions(job, book, [_unclear(rec=fine)])["questions"]
    assert q["recommendation"]["recommended_option_key"] == "B" and q["recommendation_blocked"] is None
    absent = _rec("B", evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY1999"}])
    [q] = _questions(job, book, [_unclear(rec=absent)])["questions"]
    assert q["recommendation"] is None and "not in the model" in q["recommendation_blocked"]


def test_a_cited_place_with_no_file_is_confirmed_only_when_one_file_has_it(tmp_path) -> None:
    """04 §6.8 rule 1: the AI's locator names no file; code confirms it when the place exists in exactly one of the
    job's files and keeps the printed characters it read there; a place in two files is blocked, never guessed.
    Here the sales file has six lines and the bank file five, so line 6 is the sales file's only."""
    job = _job(tmp_path, INV, BANK)
    book = _book(job)
    unique = _rec("B", evidence=[{"kind": "file_locator", "ref": {"kind": "csv", "line": 6, "field": 4}}])
    [q] = _questions(job, book, [_unclear(rec=unique)])["questions"]
    [ev] = q["recommendation"]["evidence"]
    assert ev["ref"]["file_id"] == "F2" and ev["printed_value"] == "150.00"          # F 150.00, as printed
    both = _rec("B", evidence=[{"kind": "file_locator", "ref": {"kind": "csv", "line": 2, "field": 3}}])
    [q] = _questions(job, book, [_unclear(rec=both)])["questions"]
    assert q["recommendation"] is None and "more than one file" in q["recommendation_blocked"]
    figure = _rec("B", evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2022"}])
    [q] = _questions(job, book, [_unclear(rec=figure)])["questions"]
    assert q["recommendation"]["evidence"][0]["printed_value"]                        # the model's figure, as stored


def test_not_an_invoice_payment_becomes_a_re_sort_request_and_nothing_is_re_labelled(tmp_path) -> None:
    job = _job(tmp_path, INV, BANK)
    book = _book(job)
    item = {"receipt_id": "F1-R0004", "outcome": "not_invoice_payment", "reasoning_tpl": "A loan drawdown.",
            "evidence": [{"kind": "record", "ref": "F1-R0004"}]}
    out = _questions(job, book, [item])
    assert out == {"questions": [], "resorts": [{"record_id": "F1-R0004", "reasoning_tpl": "A loan drawdown."}]}
