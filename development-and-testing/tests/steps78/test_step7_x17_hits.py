"""X-17 hits: every qualifying line gets its question, and answers never change money automatically beyond what the
pack defines (04 §9.5 widened by E2E C5; 04 §10.6 X17-T01; 04 §11.3).

Spec-backed (fixed here):
  * the scan covers every record that can count in customer collections, revenue or operating spend, on the FINAL
    labels (after the tester's rules), so a re-label can neither skip a line nor release a held advance;
  * an unanswered customer advance is never counted as a collection (X17-T01).
Owner decisions of 2026-10-15 (build/DECISIONS.md; they replace the developer's proposal of 2026-10-14):
  * payment hits ask "Does this payment relate to an invoice?" (wording approved, decision 11); Yes / No go to a
    person's review, which opens a re-sort question (decision 3; test_owner_decisions_3_6.py); "Not sure", or no
    answer by the timeout, applies the safe option: unsorted, assumed, tag A (decision 2; test_owner_decisions_1_2_7_8.py);
  * an invoice hit is never taken out of sales by an answer (no confirmed exclusion rule exists).
"""

import json

import pytest

from pg import audit
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.freeze.store import freeze
from pg.labels.step7 import Label, _apply_x17_answers, _x17_question
from scripts import sample_steps as S
from test_step7_retries import Scripted, _finding, _run

ADVANCE = "F1-R0426"           # ACH CREDIT BLUEBIRD MARKET ADVANCE: a customer advance in trade receipts (X17-T01)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _tester_rule(rule):
    def test(task, sub):
        sub["findings"] = [_finding("F1", [], rule)]
        return sub
    return Scripted(test=test)


def _receipts(job_dir):
    """Receipts the matching rule considers (CONTRACT.md §4): the only way into customer collections. Both engines
    must agree on them, and on every other output, for the same locked inputs (04 §10.4 rule 2)."""
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    m = p1["matching"]
    return {x["receipt_id"] for x in m["matches"]} | set(m["unmatched_receipts"])


def _x17(out):
    return {q["subject"].split(":", 1)[1]: q for q in _read(out / "questions.json") if q.get("check") == "X-17"}


# ---- spec-backed: the scan sees the final labels (E2E C5 "every record in the category"; X17-T01) ----

def test_a_tester_relabel_does_not_release_a_held_advance(tmp_path):
    r7, out, _ = _run(tmp_path, _tester_rule("description contains 'bluebird market' => customer_receipts"))
    labels = _read(out / "labels.json")
    assert labels[ADVANCE]["label_source"] == "tester_rule:F1"          # the rule did re-label it
    assert labels[ADVANCE]["hold"] == "yes"                             # ... and it is still held
    assert ADVANCE in _x17(out)
    assert ADVANCE not in _receipts(out.parent)                         # never a collection while unanswered


def test_an_unlabelled_receipt_from_a_customer_with_invoices_is_scanned(tmp_path):
    """Matching also takes `unknown` / `unsorted_assumed` receipts of names with invoices (CONTRACT.md §4), so they
    are inside customer collections and must be scanned (E2E C5)."""
    r7, out, _ = _run(tmp_path, _tester_rule("description contains 'bluebird market' => unknown"))
    assert _read(out / "labels.json")[ADVANCE]["category"] == "unknown"
    assert ADVANCE in _x17(out) and _read(out / "labels.json")[ADVANCE]["hold"] == "yes"
    assert ADVANCE not in _receipts(out.parent)


def test_lines_a_tester_rule_moves_into_operating_spend_are_scanned(tmp_path):
    r7, out, _ = _run(tmp_path, _tester_rule("description contains 'interest' => bank_charges"))
    labels = _read(out / "labels.json")
    bank = _read(S.SAMPLE / "proved" / "F1.extraction.json")["records"]
    moved = sorted(r["record_id"] for r in bank if "INTEREST" in r["description"] and r["amount"].startswith("-"))
    assert len(moved) == 21                                             # the lender's interest lines, moved to operating
    questions = _x17(out)
    for rid in moved:
        assert rid in questions and questions[rid]["term"] == "interest"
        assert questions[rid]["text_tpl"] == "Does this payment relate to an invoice?"
        # unanswered by the timeout: owner decision 2 (2026-10-15) keeps the payment out, tagged A
        assert (labels[rid]["category"], labels[rid]["label_source"], labels[rid]["tag"]) == \
            ("unsorted_assumed", "question:x17_timeout", "A")


def test_every_hit_has_exactly_one_question(tmp_path):
    r7, out, _ = _run(tmp_path, _tester_rule("description contains 'interest' => bank_charges"))
    hits = _read(out / "evidence.json")["x17_hits"]
    ids = [h["record_id"] for h in hits]
    assert len(ids) == len(set(ids)) and all(h.get("question_id") for h in hits)
    assert sorted(_x17(out)) == sorted(ids)
    assert r7["checks"]["x17_hits_turned_into_questions"] is True


# ---- answers to payment and invoice hits (developer's proposal: no automatic change) ----

def _payment():
    hit = {"record_id": "F1-R0005", "term": "interest", "category": "bank_charges", "kind": "payment"}
    q = dict(_x17_question(hit, {}, [], []), question_id="Q7-0001")
    return hit, q


def _invoice():
    hit = {"record_id": "F2-R0001", "term": "deposit", "category": "n/a", "kind": "invoice"}
    q = dict(_x17_question(hit, {}, [], []), question_id="Q7-0002")
    return hit, q


def test_the_payment_question_asks_about_an_invoice_and_offers_not_sure():
    _, q = _payment()
    assert q["text_tpl"] == "Does this payment relate to an invoice?"
    assert [(o["id"], o["label"]) for o in q["options"]] == [
        ("A", "Not sure: leave it unsorted for now (shown as an assumption)"), ("B", "Yes"), ("C", "No")]
    assert q["conservative_option"] == "A" and q["blocks_gate"] is False


def _answer(hit, q, answers):
    labels = {"F1-R0005": Label("bank_charges", "memory:client")}
    signoff = []
    rejected = _apply_x17_answers([q], [hit], answers, labels, signoff)
    return labels, signoff, rejected


@pytest.mark.parametrize("option,choice", [("B", "B"), ("C", "C")])
def test_a_yes_or_no_payment_answer_goes_to_a_persons_review_and_changes_nothing(option, choice):
    hit, q = _payment()
    labels, signoff, rejected = _answer(hit, q, [{"record_id": "F1-R0005", "option": option, "by": "u-1"}])
    assert rejected == [] and q["answer"]["choice"] == choice and q["answer"]["by"] == "u-1"
    assert labels["F1-R0005"] == Label("bank_charges", "memory:client")          # nothing changed
    assert [s["kind"] for s in signoff] == ["x17_answer_needs_review"]


def test_a_not_sure_payment_answer_applies_the_safe_option():
    """Owner decision 2 (X1 a, 2026-10-15) replaced "stays pending": the pack's safe option, tagged A (04 §11.3)."""
    hit, q = _payment()
    labels, signoff, rejected = _answer(hit, q, [{"record_id": "F1-R0005", "option": "A", "by": "u-1"}])
    assert rejected == [] and q["answer"]["choice"] == "A"
    assert labels["F1-R0005"] == Label("unsorted_assumed", "question:x17_not_sure", "A")
    assert [s["kind"] for s in signoff] == ["x17_kept_out"]


def test_a_missing_payment_answer_stays_pending():
    hit, q = _payment()
    labels, signoff, rejected = _answer(hit, q, [])
    assert rejected == [] and q["answer"] is None
    assert [s["kind"] for s in signoff] == ["x17_pending_review"]


@pytest.mark.parametrize("answer,problem", [
    ({"record_id": "F1-R0005", "option": "D"}, "'D' is not an option of this question"),
    ({"record_id": "F1-R0005", "option": None}, "None is not an option of this question"),
    ({"record_id": "F1-R9999", "option": "B"}, "no open X-17 question for this record"),
])
def test_an_invalid_answer_is_rejected_and_the_hit_stays_pending(answer, problem):
    hit, q = _payment()
    labels, signoff, rejected = _answer(hit, q, [answer])
    assert rejected == [{"record_id": answer["record_id"], "problem": problem}]
    assert q["answer"] is None and [s["kind"] for s in signoff] == ["x17_pending_review"]


def test_the_invoice_question_never_promises_to_take_the_invoice_out_of_sales():
    _, q = _invoice()
    assert [(o["id"], o["label"]) for o in q["options"]] == [
        ("A", "Not sure: leave it for a person to review"), ("B", "Yes, it is an ordinary sale"),
        ("C", "No, it is not an ordinary sale")]
    assert not any("out of sales" in o["label"] for o in q["options"])


@pytest.mark.parametrize("option,kinds", [("A", ["x17_pending_review"]), ("B", []), ("C", ["x17_answer_needs_review"])])
def test_invoice_answers_are_recorded_and_routed_without_exclusion(option, kinds):
    hit, q = _invoice()
    labels, signoff, rejected = _answer(hit, q, [{"record_id": "F2-R0001", "option": option, "by": "u-1"}])
    assert rejected == [] and q["answer"]["choice"] == option
    assert [s["kind"] for s in signoff] == kinds


# ---- end to end: an invoice hit answered "not an ordinary sale" stays in sales ----

@pytest.fixture(scope="module")
def invoice_hit_job(tmp_path_factory):
    """The sample with one invoice line described as a deposit, frozen and run through steps 7 and 8."""
    base = tmp_path_factory.mktemp("inv")
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((S.SAMPLE / "proved").glob("*.extraction.json"))]
    sales = next(e for e in envs if e["doc_type"] == "sales_register")
    inv = sales["records"][0]
    inv["lines"][0]["description"] = "Deposit on next season's order"
    freeze(job_dir / "step6" / "fact_store" / "v1", envs, job_id=job["job_id"], trust={"F1": "single", "F2": "single"})
    return job_dir, job, base, inv["record_id"]


def _revenue(job_dir):
    return {(m["id"], m["period"]): m["value"] for m in engine_py.run(load_inputs(job_dir))["metrics"]
            if m["id"] == "revenue_invoiced"}


def test_no_invoice_is_taken_out_of_sales_by_an_answer(invoice_hit_job):
    job_dir, job, base, rid = invoice_hit_job
    S.step7(job_dir, job, data_dir=base)
    assert rid in _x17(job_dir / "step7")
    before = _revenue(job_dir)
    replay = _read(S.SAMPLE / "replay" / "label_answers.json")
    rows = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + [{"record_id": rid, "option": "C", "by": "u-1"}]
    S.step7(job_dir, job, data_dir=base, answer_rows=rows, timeout_elapsed=True)
    q = _x17(job_dir / "step7")[rid]
    assert q["answer"]["choice"] == "C"
    assert _revenue(job_dir) == before                                   # no automatic exclusion
    signoff = _read(job_dir / "step7" / "signoff_items.json")
    assert any(s["kind"] == "x17_answer_needs_review" and s["subject"] == f"record:{rid}" for s in signoff)


# ---- pending until the timeout; review status; audit trail (item 42; 04 §11.3; S4, 02 §8) ----

def test_an_unanswered_advance_stays_pending_until_the_question_times_out(tmp_path):
    """Item 42: an unanswered question becomes a marked assumption only after questions_timeout_minutes. Until then
    it stays pending (not cleared) and the advance stays held, in both engines."""
    r7, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    q = _x17(out)[ADVANCE]
    assert q["answer"] is None and q["review_status"] == "pending"
    assert _read(out / "labels.json")[ADVANCE]["hold"] == "yes" and ADVANCE not in _receipts(out.parent)
    signoff = _read(out / "signoff_items.json")
    assert not any(s["kind"] == "deferred_as_assumption" and s["subject"] == f"record:{ADVANCE}" for s in signoff)
    assert any(s["kind"] == "x17_pending_review" and s["subject"] == f"record:{ADVANCE}" for s in signoff)

    job = _read(out.parent / "job.json")
    S.step7(out.parent, job, data_dir=tmp_path, provider=Scripted(), answers=False, timeout_elapsed=True)
    q = _x17(out)[ADVANCE]
    assert q["answer"]["choice"] == "assumption" and q["answer"]["option"] == "A"
    assert q["review_status"] == "deferred_assumption" and ADVANCE not in _receipts(out.parent)


@pytest.mark.parametrize("option,status,held", [("A", "answered", "yes"), ("B", "answered", "no"),
                                                ("C", "answered", "yes")])
def test_a_receipt_answer_sets_its_status_and_hold_in_both_engines(tmp_path, option, status, held):
    rows = [{"record_id": ADVANCE, "option": option, "by": "u-1"}]
    r7, out, _ = _run(tmp_path, Scripted(), answer_rows=rows, timeout_elapsed=True)
    assert _x17(out)[ADVANCE]["review_status"] == status
    assert _read(out / "labels.json")[ADVANCE]["hold"] == held
    assert (ADVANCE in _receipts(out.parent)) is (held == "no")


def test_review_status_reaches_the_evidence_and_the_model(tmp_path):
    from pg.efm.step8 import run_step8
    r7, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    hit = next(h for h in _read(out / "evidence.json")["x17_hits"] if h["record_id"] == ADVANCE)
    assert hit["review_status"] == "pending"
    # step 8 needs step 7 passed: settle the blocking label questions by timeout, keep the X-17 answer missing
    job = _read(out.parent / "job.json")
    S.step7(out.parent, job, data_dir=tmp_path, provider=Scripted(), answers=False, timeout_elapsed=True)
    assert run_step8(out.parent, replay_dir=S.SAMPLE / "replay")["status"] == "passed"
    efm = _read(out.parent / "step8" / "efm" / "v1" / "efm.json")
    row = next(x for x in efm["xtests"] if x["id"] == "X-17" and x["detail"]["record_id"] == ADVANCE)
    assert row["result"] == "question" and row["detail"]["review_status"] == "deferred_assumption"


def test_every_x17_answer_is_audited_with_ids_only(tmp_path):
    rows = [{"record_id": ADVANCE, "option": "B", "by": "u-1"}, {"record_id": ADVANCE, "option": "Z", "by": "u-1"}]
    r7, out, _ = _run(tmp_path, Scripted(), answer_rows=rows, timeout_elapsed=True)
    events = [e for e in audit.read(out.parent) if e["action"] == "labels.x17_answer.apply"]
    assert [(e["outcome"], e["attempt"]) for e in events] == [("ok", 1), ("refused", 1)]
    assert events[0]["reason"].startswith(f"X-17 answer B on record {ADVANCE} (question Q7-")
    assert events[1]["reason"] == f"X-17 answer on record {ADVANCE} refused: not one of the question's options"
    assert events[1]["input_sha256"] == audit.sha256_of(rows[1])                     # the value only as a hash
    assert audit.verify(out.parent) == []
    text = audit.log_path(out.parent).read_text(encoding="utf-8")
    assert "BLUEBIRD" not in text and "ADVANCE REF" not in text and "'Z'" not in text   # no free text
