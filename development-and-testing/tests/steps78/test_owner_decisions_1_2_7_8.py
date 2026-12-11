"""Owner decisions of 2026-10-15 (`build/DECISIONS.md`), items 1, 2, 7 and 8.

1: the tolerance pass (04 §10.2b Pass 2) accepts a payment up to 7 days BEFORE the invoice date and up to 120 days
   after it (`tolerance_days_before_invoice`, CONTRACT.md v4 §4).
2 (X1 a): a payment hit answered "Not sure", or unanswered by the timeout, gets the pack's safe option (04 §11.3):
   kept out — "unsorted, assumed", tagged A, listed for sign-off. Invoices are unchanged: the owner ruled that decision 4 wins for invoices.
7: the limit of 12 open invoices tried per payment stays; every payment whose candidate list was cut by the limit,
   in a pass that then did not match it, is listed by both engines (`capped_receipts`) and becomes a question.
8: the largest customers' shares of sales net credit notes in both parts (`top_net_sum`, CONTRACT.md v4 §3).

Expected values are worked out here by hand or from the sample's own files, never from an engine.
"""

import json
from decimal import ROUND_HALF_EVEN, Decimal

import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.core.registry import settings
from pg.labels.step7 import Label, _apply_x17_answers, _x17_question
from scripts import sample_steps as S
from test_matching_rule import _run as _match


# ---------------------------------------------------------------- decision 1

def test_the_setting_is_seven_days_before():
    assert int(settings()["matching"]["tolerance_days_before_invoice"]) == 7


@pytest.mark.parametrize("days_before,matched", [(7, True), (8, False), (0, True)])
def test_the_tolerance_pass_reaches_seven_days_before_the_invoice(tmp_path, days_before, matched):
    """A payment 0.3% over its invoice (so only the tolerance pass can match it), dated before the invoice."""
    by, unmatched, _, _ = _match(tmp_path, [(20, "P1", 100_000)], [(20 - days_before, "P1", 100_300)])
    assert (by.get("F1-R0001", {}).get("pass") == "tolerance") is matched
    assert (unmatched == ["F1-R0001"]) is (not matched)


# ---------------------------------------------------------------- decision 2

def _payment():
    hit = {"record_id": "F1-R0005", "term": "interest", "category": "bank_charges", "kind": "payment"}
    return hit, dict(_x17_question(hit, {}, [], []), question_id="Q7-0001")


def _apply(hit, q, answers, timeout=False):
    labels = {"F1-R0005": Label("bank_charges", "memory:client")}
    signoff = []
    rejected = _apply_x17_answers([q], [hit], answers, labels, signoff, timeout_elapsed=timeout)
    return labels, signoff, rejected


def test_not_sure_on_a_payment_keeps_it_out_as_an_assumption():
    hit, q = _payment()
    assert q["options"][0]["label"] == "Not sure: leave it unsorted for now (shown as an assumption)"
    labels, signoff, rejected = _apply(hit, q, [{"record_id": "F1-R0005", "option": "A", "by": "u-1"}])
    assert rejected == [] and labels["F1-R0005"] == Label("unsorted_assumed", "question:x17_not_sure", "A")
    assert [s["kind"] for s in signoff] == ["x17_kept_out"] and q["review_status"] == "deferred_assumption"


def test_no_answer_on_a_payment_by_the_timeout_keeps_it_out():
    hit, q = _payment()
    labels, signoff, _ = _apply(hit, q, [], timeout=True)
    assert labels["F1-R0005"] == Label("unsorted_assumed", "question:x17_timeout", "A")
    assert [s["kind"] for s in signoff] == ["x17_kept_out"] and q["answer"]["via"] == "timeout"


def test_no_answer_before_the_timeout_waits():
    hit, q = _payment()
    labels, signoff, _ = _apply(hit, q, [])
    assert labels["F1-R0005"] == Label("bank_charges", "memory:client")
    assert [s["kind"] for s in signoff] == ["x17_pending_review"] and q["review_status"] == "pending"


def test_an_unanswered_invoice_is_not_taken_out_of_sales_by_the_timeout():
    """Owner ruling (2026-10-15): decision 4 wins over decision 2 for invoices. A timed-out invoice leaves sales only through a person's exclusion fact
    (decision 4). Until the owner decides, it stays in sales and pending."""
    hit = {"record_id": "F2-R0001", "term": "deposit", "category": "n/a", "kind": "invoice"}
    q = dict(_x17_question(hit, {}, [], []), question_id="Q7-0002")
    signoff = []
    _apply_x17_answers([q], [hit], [], {}, signoff, timeout_elapsed=True)
    assert q["review_status"] == "pending" and [s["kind"] for s in signoff] == ["x17_pending_review"]


# ---------------------------------------------------------------- decision 7

def _thirteen(tmp_path, count):
    """`count` open invoices of one customer in the window, all different; the payment equals only the LAST one,
    which the limit of 12 cuts off in passes 1 and 2 (pass 3, part payment, has no limit)."""
    invoices = [(i, "P1", 100_000 + 700 * i) for i in range(count)]
    return _match(tmp_path, invoices, [(count + 5, "P1", 100_000 + 700 * (count - 1))]), count


def _capped(tmp_path, invoices, receipts):
    from test_matching_rule import _job
    inputs = load_inputs(_job(tmp_path / "c", invoices, receipts))
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1["matching"]


def test_a_payment_cut_by_the_limit_is_listed(tmp_path):
    invoices = [(i, "P1", 100_000 + 700 * i) for i in range(13)]
    m = _capped(tmp_path, invoices, [(18, "P1", 100_000 + 700 * 12)])
    assert m["capped_receipts"] == ["F1-R0001"]
    assert {x["receipt_id"]: x["pass"] for x in m["matches"]} == {"F1-R0001": "partial"}   # not exact: it was cut


def test_twelve_open_invoices_are_not_cut(tmp_path):
    invoices = [(i, "P1", 100_000 + 700 * i) for i in range(12)]
    m = _capped(tmp_path, invoices, [(18, "P1", 100_000 + 700 * 11)])
    assert m["capped_receipts"] == []
    assert {x["receipt_id"]: x["pass"] for x in m["matches"]} == {"F1-R0001": "exact"}


def test_a_payment_matched_in_the_pass_that_cut_it_is_not_listed(tmp_path):
    invoices = [(i, "P1", 100_000 + 700 * i) for i in range(13)]
    m = _capped(tmp_path, invoices, [(18, "P1", 100_000)])          # equals the first invoice: found despite the cut
    assert m["capped_receipts"] == [] and m["matches"][0]["pass"] == "exact"


def test_every_listed_payment_becomes_a_question():
    from pg.efm.step8 import matching_questions
    qs = matching_questions(["F1-R0007", "F1-R0002"], max_candidates=12)
    assert [q["subject"] for q in qs] == ["record:F1-R0002", "record:F1-R0007"]
    assert [q["question_id"] for q in qs] == ["Q8-0001", "Q8-0002"]
    assert all(q["kind"] == "gap" and "12" not in q["text_tpl"] and q["blocks_gate"] is False for q in qs)


# ---------------------------------------------------------------- decision 8

def _q10(x: Decimal) -> str:
    return str(x.quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_EVEN))


def test_top_customer_shares_net_credit_notes_in_both_parts(tmp_path):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    S.step7(job_dir, job, data_dir=tmp_path)
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    got = {(m["id"], m["period"]): m["value"] for m in p1["metrics"]}
    sales = json.loads((S.SAMPLE / "proved" / "F2.extraction.json").read_text(encoding="utf-8"))["records"]
    differs = False
    for period, (lo, hi) in {"FY2022": ("2022-01-01", "2022-12-31"), "FY2023": ("2023-01-01", "2023-12-31"),
                             "ALL": ("2022-01-01", "2023-12-31")}.items():
        rows = [r for r in sales if lo <= r["date"] <= hi]
        net, gross = {}, {}
        for r in rows:
            net[r["customer"]] = net.get(r["customer"], Decimal(0)) + Decimal(r["amount"])
            if Decimal(r["amount"]) > 0:
                gross[r["customer"]] = gross.get(r["customer"], Decimal(0)) + Decimal(r["amount"])
        revenue = sum(net.values())
        for mid, n in (("top_customer_share", 1), ("top3_customer_share", 3)):
            want = _q10(sum(sorted(net.values(), reverse=True)[:n]) / revenue)
            assert got[(mid, period)] == want, (mid, period)
            differs |= want != _q10(sum(sorted(gross.values(), reverse=True)[:n]) / revenue)
    assert differs, "the sample's credit note should change at least one share"
