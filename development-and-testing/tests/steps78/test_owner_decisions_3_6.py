"""Owner decisions of 2026-10-15 (Tasks-7-8-Owner-Decisions-2026-10-15.pdf), items 3 to 6.

3 (X2 a): a reviewed answer on a payment or invoice hit sends that line to the person's question queue to be
          re-sorted (a "re-sort" question). Payments: the person picks the category; no answer by the timeout ->
          the safe option (unsorted, assumed, tag A), listed for sign-off. Invoices: "take it out of sales" only
          happens through a person-confirmed exclusion fact (decision 4).
4 (X3 b): an invoice leaves sales only through an `exclusion` fact recorded by a person (04 §8): step 7 holds it
          (`hold = yes`, `label_source = fact:<id>`); both engines leave a held sales row out of every figure
          (CONTRACT.md §2.1, v3).
5 (X4 b): when a receipt's warning-word question times out, only the figures that would change with the answer
          are assumptions: the figures built on matching (customer collections) and every figure derived from them
          (share matched, cash after interest), in the periods that contain the receipt. Nothing else.
6:        matching runs only over rows dated inside the job's periods (04 §10.2b item 1; CONTRACT.md §4, v3).

Every expected value comes from the generator's answer key (development-and-testing/testdata/sample78/key.json) or the sample's own files,
never from an engine.
"""

import dataclasses
import json
from datetime import date
from decimal import Decimal

import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.efm.step8 import run_step8
from scripts import sample_steps as S
from test_step7_retries import Scripted, _finding

KEY = json.loads((S.SAMPLE / "key.json").read_text(encoding="utf-8"))
SALES = {r["record_id"]: r for r in json.loads((S.SAMPLE / "proved" / "F2.extraction.json").read_text(encoding="utf-8"))["records"]}
BANK = {r["record_id"]: r for r in json.loads((S.SAMPLE / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))["records"]}
ADVANCE = "F1-R0426"     # ACH CREDIT BLUEBIRD MARKET ADVANCE, 2023-09-12, 5,000.00


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _job(tmp_path, extra_facts=()):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    if extra_facts:
        facts = _read(job_dir / "facts.json") + list(extra_facts)
        (job_dir / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    S.step6(job_dir, job)
    return job_dir, job


def _step7(job_dir, job, tmp_path, provider=None, extra_answers=(), timeout=False):
    replay = _read(S.SAMPLE / "replay" / "label_answers.json")
    rows = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + list(extra_answers)
    return S.step7(job_dir, job, data_dir=tmp_path, provider=provider, answer_rows=rows, timeout_elapsed=timeout)


def _both(job_dir, **override):
    inputs = load_inputs(job_dir)
    if override:
        inputs = dataclasses.replace(inputs, **override)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _metric(payload, mid, period):
    return next(m["value"] for m in payload["metrics"] if m["id"] == mid and m["period"] == period)


def _exclusion(fid, invoice_no, recorded_by="00000000-0000-4000-8000-000000000002"):
    """An `exclusion` fact (04 §8): the invoice number as printed is the subject; `v = sales` = take it out of sales."""
    return {"fact_id": fid, "kind": "exclusion", "subject": invoice_no,
            "statement": f"{invoice_no} is not a sale (synthetic test).", "value": {"type": "text", "v": "sales"},
            "client_id": "00000000-0000-4000-8000-0000000000c1", "job_id": None, "scope": {"periods": ["FY2022", "FY2023"]},
            "source": {"who": "owner", "channel": "call", "date": "2026-10-15", "evidence_ref": None},
            "confidence": "owner_stated", "status": "active", "supersedes": None,
            "recorded_by": recorded_by, "recorded_at": "2026-10-15T10:00:00Z"}


def _signoff(out, kind):
    return [s for s in _read(out / "signoff_items.json") if s["kind"] == kind]


# ---------------------------------------------------------------- decision 4: exclusion facts

INVOICE = "F2-R0005"     # an ordinary FY2022 invoice of the sample


def test_a_confirmed_exclusion_fact_takes_the_invoice_out_of_sales(tmp_path):
    inv = SALES[INVOICE]
    job_dir, job = _job(tmp_path, [_exclusion("F-0099", inv["invoice_no"])])
    _step7(job_dir, job, tmp_path, timeout=True)
    lab = _read(job_dir / "step7" / "labels.json")[INVOICE]
    assert lab["hold"] == "yes" and lab["label_source"] == "fact:F-0099"
    assert [s["record_id"] for s in _signoff(job_dir / "step7", "invoice_excluded")] == [INVOICE]
    p = _both(job_dir)
    amount = Decimal(inv["amount"])
    for period in ("FY2022", "ALL"):
        assert Decimal(_metric(p, "revenue_invoiced", period)) == Decimal(KEY["metrics"][period]["revenue_invoiced"]) - amount
        assert int(_metric(p, "invoice_count", period)) == int(KEY["metrics"][period]["invoice_count"]) - 1
    assert Decimal(_metric(p, "revenue_invoiced", "FY2023")) == Decimal(KEY["metrics"]["FY2023"]["revenue_invoiced"])
    m = p["matching"]
    assert INVOICE not in {i for x in m["matches"] for i in x["invoice_ids"]}
    assert INVOICE not in {x["invoice_id"] for x in m["open_invoices"]}


def test_an_exclusion_fact_no_person_recorded_changes_nothing(tmp_path):
    inv = SALES[INVOICE]
    job_dir, job = _job(tmp_path, [_exclusion("F-0099", inv["invoice_no"], recorded_by=None)])
    _step7(job_dir, job, tmp_path, timeout=True)
    assert _read(job_dir / "step7" / "labels.json")[INVOICE]["hold"] == "no"
    assert [s["fact_id"] for s in _signoff(job_dir / "step7", "exclusion_fact_unconfirmed")] == ["F-0099"]
    assert Decimal(_metric(_both(job_dir), "revenue_invoiced", "ALL")) == Decimal(KEY["metrics"]["ALL"]["revenue_invoiced"])


def test_an_exclusion_fact_for_an_unknown_invoice_is_listed(tmp_path):
    job_dir, job = _job(tmp_path, [_exclusion("F-0099", "INV-9999")])
    _step7(job_dir, job, tmp_path, timeout=True)
    assert [s["fact_id"] for s in _signoff(job_dir / "step7", "exclusion_fact_matched_nothing")] == ["F-0099"]
    assert all(lab["hold"] == "no" for rid, lab in _read(job_dir / "step7" / "labels.json").items() if rid in SALES)


# ---------------------------------------------------------------- decision 3: re-sort questions

def _interest_as_bank_charges():
    """A tester rule moves the lender's interest lines into operating spend, where "interest" is a warning word."""
    def test(task, sub):
        sub["findings"] = [_finding("F1", [], "description contains 'interest' => bank_charges")]
        return sub
    return Scripted(test=test)


def _payment_hit(out):
    qs = [q for q in _read(out / "questions.json") if q.get("check") == "X-17"]
    return next(q for q in qs if q["text_tpl"].startswith("Does this payment"))


def _resort(out, rid):
    return next((q for q in _read(out / "questions.json")
                 if q.get("check") == "X-17-resort" and q["subject"] == f"record:{rid}"), None)


@pytest.fixture
def payment(tmp_path):
    job_dir, job = _job(tmp_path)
    _step7(job_dir, job, tmp_path, provider=_interest_as_bank_charges())
    q = _payment_hit(job_dir / "step7")
    return job_dir, job, q["subject"].split(":", 1)[1]


def test_a_reviewed_payment_answer_opens_a_resort_question(payment, tmp_path):
    job_dir, job, rid = payment
    assert _resort(job_dir / "step7", rid) is None                            # no review yet, no re-sort
    _step7(job_dir, job, tmp_path, provider=_interest_as_bank_charges(),
           extra_answers=[{"record_id": rid, "option": "C", "by": "p"}])
    q = _resort(job_dir / "step7", rid)
    assert q is not None and q["kind"] == "label" and q["blocks_gate"] is False and q["answer"] is None
    assert {o["category"] for o in q["options"]} >= {"unsorted_assumed", "bank_charges"}
    assert q["conservative_option"] == "A" and q["options"][0]["category"] == "unsorted_assumed"
    assert _read(job_dir / "step7" / "labels.json")[rid]["category"] == "bank_charges"   # unchanged while open
    assert [s["record_id"] for s in _signoff(job_dir / "step7", "x17_resort_pending")] == [rid]


def test_the_person_resorts_the_line(payment, tmp_path):
    job_dir, job, rid = payment
    _step7(job_dir, job, tmp_path, provider=_interest_as_bank_charges(),
           extra_answers=[{"record_id": rid, "option": "C", "by": "p"},
                          {"record_id": rid, "resort": True, "option": "by_hand", "category": "interest_paid", "by": "p"}])
    lab = _read(job_dir / "step7" / "labels.json")[rid]
    assert (lab["category"], lab["label_source"], lab["tag"]) == ("interest_paid", "person", "V")
    assert _resort(job_dir / "step7", rid)["answer"]["category"] == "interest_paid"
    assert [s["record_id"] for s in _signoff(job_dir / "step7", "x17_resorted")] == [rid]


def test_a_resort_that_does_not_fit_the_money_is_refused(payment, tmp_path):
    job_dir, job, rid = payment
    _step7(job_dir, job, tmp_path, provider=_interest_as_bank_charges(),
           extra_answers=[{"record_id": rid, "option": "C", "by": "p"},
                          {"record_id": rid, "resort": True, "option": "by_hand", "category": "customer_receipts", "by": "p"}])
    assert _read(job_dir / "step7" / "labels.json")[rid]["category"] == "bank_charges"
    assert any(s.get("record_id") == rid for s in _signoff(job_dir / "step7", "rejected_answer"))


def test_no_resort_answer_by_the_timeout_applies_the_safe_option(payment, tmp_path):
    job_dir, job, rid = payment
    _step7(job_dir, job, tmp_path, provider=_interest_as_bank_charges(), timeout=True,
           extra_answers=[{"record_id": rid, "option": "B", "by": "p"}])
    lab = _read(job_dir / "step7" / "labels.json")[rid]
    assert (lab["category"], lab["tag"]) == ("unsorted_assumed", "A")
    assert lab["label_source"] == "question:x17_resort_timeout"
    assert [s["record_id"] for s in _signoff(job_dir / "step7", "x17_resort_deferred")] == [rid]


def test_an_invoice_review_waits_for_an_exclusion_fact(tmp_path):
    """Invoice hits: the re-sort question offers keep / take out; taking out needs the confirmed fact (decision 4)."""
    customer = SALES[INVOICE]["customer"]
    related = {**_exclusion("F-0098", customer), "kind": "related_party", "subject": "related_party",
               "value": {"type": "text", "v": customer}}                     # makes this customer's invoices hits
    job_dir, job = _job(tmp_path, [related])
    _step7(job_dir, job, tmp_path, timeout=True,
           extra_answers=[{"record_id": INVOICE, "option": "C", "by": "p"},
                          {"record_id": INVOICE, "resort": True, "option": "B", "by": "p"}])
    q = _resort(job_dir / "step7", INVOICE)
    assert q is not None and [o["id"] for o in q["options"]] == ["A", "B"]
    assert _read(job_dir / "step7" / "labels.json")[INVOICE]["hold"] == "no"       # still in sales
    assert [s["record_id"] for s in _signoff(job_dir / "step7", "x17_resort_needs_exclusion_fact")] == [INVOICE]
    # with the person's exclusion fact the invoice leaves sales
    facts = _read(job_dir / "facts.json") + [_exclusion("F-0099", SALES[INVOICE]["invoice_no"])]
    (job_dir / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    _step7(job_dir, job, tmp_path, timeout=True,
           extra_answers=[{"record_id": INVOICE, "option": "C", "by": "p"},
                          {"record_id": INVOICE, "resort": True, "option": "B", "by": "p"}])
    assert _read(job_dir / "step7" / "labels.json")[INVOICE]["hold"] == "yes"
    assert _resort(job_dir / "step7", INVOICE)["review_status"] == "answered"


# ---------------------------------------------------------------- decision 5: which figures are assumptions

def _efm(job_dir):
    return {(m["id"], m["period"]): m for m in _read(sorted((job_dir / "step8" / "efm").glob("v*"))[-1] / "efm.json")["metrics"]}


def test_a_timed_out_receipt_question_tags_only_the_figures_it_could_change(tmp_path):
    job_dir, job = _job(tmp_path)
    assert _step7(job_dir, job, tmp_path, timeout=True)["status"] == "passed"
    assert run_step8(job_dir, replay_dir=S.SAMPLE / "replay")["status"] == "passed"
    figs = _efm(job_dir)
    hit = {"FY2023", "FY2023Q3", "ALL"}                                     # the advance is dated 2023-09-12
    for mid in ("customer_collections", "collections_matched_share", "after_interest_cash"):
        for period in hit:
            assert figs[(mid, period)]["tag"] == "A", (mid, period)
            assert figs[(mid, period)]["status"] == "assumption"
        for period in ("FY2022", "FY2023Q4", "FY2023Q2"):
            assert figs[(mid, period)]["tag"] != "A", (mid, period)
    assert ADVANCE in figs[("customer_collections", "FY2023")]["assumption_records"]
    for mid in ("customer_receipts_total", "revenue_invoiced", "operating_spend"):    # do not depend on the answer
        assert figs[(mid, "FY2023")]["tag"] != "A", mid


def test_an_answered_receipt_question_tags_nothing(tmp_path):
    job_dir, job = _job(tmp_path)
    _step7(job_dir, job, tmp_path, timeout=True, extra_answers=[{"record_id": ADVANCE, "option": "C", "by": "p"}])
    assert run_step8(job_dir, replay_dir=S.SAMPLE / "replay")["status"] == "passed"
    figs = _efm(job_dir)
    assert figs[("customer_collections", "FY2023")]["tag"] != "A"
    assert not figs[("customer_collections", "FY2023")].get("assumption_records")


# ---------------------------------------------------------------- decision 6: matching inside the job's periods

def test_matching_only_uses_rows_inside_the_job_periods(tmp_path):
    job_dir, job = _job(tmp_path)
    _step7(job_dir, job, tmp_path, timeout=True)
    whole = _both(job_dir)["matching"]
    lo, hi = date(2023, 1, 1), date(2023, 12, 31)
    narrow = _both(job_dir, all_range=(lo, hi))["matching"]
    inside = lambda rid: lo.isoformat() <= (BANK.get(rid) or SALES[rid])["date"] <= hi.isoformat()  # noqa: E731
    used = [x["receipt_id"] for x in narrow["matches"]] + [i for x in narrow["matches"] for i in x["invoice_ids"]] \
        + narrow["unmatched_receipts"] + [x["invoice_id"] for x in narrow["open_invoices"]]
    assert used and all(inside(rid) for rid in used)
    # a receipt whose candidates are all inside matches exactly as before
    both_inside = [x for x in whole["matches"] if inside(x["receipt_id"]) and all(inside(i) for i in x["invoice_ids"])
                   and x["pass"] == "exact"]
    assert both_inside and all(x in narrow["matches"] for x in both_inside)
    assert _both(job_dir)["contract_version"] == "40"          # v3 added this rule; v4 to v29 kept it
