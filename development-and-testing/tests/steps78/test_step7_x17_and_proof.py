"""Step 7: X-17 answers are applied (04 §9.5, X17-T01; item 57) and recommendation proof is re-read in the original
file before a recommendation is shown (04 §6.8 rule 1; CLAUDE.md W13, item 107).

Audit defects fixed here:
  A1. answers to X-17 questions were never processed, so a held receipt stayed held whatever the person said;
  A2. recommendation evidence had `confirmed: True` hard-coded instead of code reading the value at its locator.
"""

import csv
import hashlib
import io
import json

import pyarrow.parquet as pq
import pytest

from helpers import job_through_step7
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.freeze.locator import OriginalReader
from pg.freeze.store import load_manifest
from pg.labels.step7 import Label, NameInfo, _apply_x17_answers, _evidence_items, run_step7_with_retries
from scripts import sample_steps as S


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _store(job_dir):
    return sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]


def _x17_record(job_dir):
    # the customer receipt's warning-word question (the related party's receipt has its own, owner decision Q15)
    q = next(q for q in _read(job_dir / "step7" / "questions.json") if q.get("check") == "X-17" and q["text_tpl"].startswith("This receipt"))
    return q["subject"].split(":", 1)[1]


def _rerun(job_dir, job, base, extra):
    """Step 7 again with the recorded label answers plus `extra` answers."""
    replay = _read(S.SAMPLE / "replay" / "label_answers.json")
    rows = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + extra
    r7 = S.step7(job_dir, job, data_dir=base, answer_rows=rows, timeout_elapsed=True)
    out = job_dir / "step7"
    labels = {r["record_id"]: r for r in pq.read_table(out / "labels.parquet").to_pylist()}
    q = next(q for q in _read(out / "questions.json") if q.get("check") == "X-17" and q["text_tpl"].startswith("This receipt"))
    return r7, labels, q, _read(out / "signoff_items.json")


def _receipt_ids(job_dir):
    m = engine_py.run(load_inputs(job_dir))["matching"]
    return {x["receipt_id"] for x in m["matches"]} | set(m["unmatched_receipts"])


@pytest.fixture
def job(tmp_path):
    job_dir, job, _, r7 = job_through_step7(tmp_path)
    assert r7["status"] == "passed"
    return job_dir, job, tmp_path, _x17_record(job_dir)


# ---- A1: X-17 answers ----

def test_unanswered_the_advance_stays_out_of_matching(job):
    job_dir, _, _, rid = job
    assert rid not in _receipt_ids(job_dir)


def test_answer_b_releases_the_receipt_for_matching(job):
    job_dir, j, base, rid = job
    r7, labels, q, _ = _rerun(job_dir, j, base, [{"record_id": rid, "option": "B", "by": "u-1"}])
    assert r7["status"] == "passed"
    assert labels[rid]["hold"] == "no" and labels[rid]["label_source"] == "person" and labels[rid]["tag"] == "V"
    assert q["answer"]["choice"] == "B" and q["answer"]["by"] == "u-1"
    assert rid in _receipt_ids(job_dir)            # now a customer receipt the matching rule considers


def test_answer_c_keeps_the_advance_out_for_good(job):
    job_dir, j, base, rid = job
    r7, labels, q, signoff = _rerun(job_dir, j, base, [{"record_id": rid, "option": "C", "by": "u-1"}])
    assert r7["status"] == "passed"
    assert labels[rid]["hold"] == "yes" and labels[rid]["label_source"] == "person" and labels[rid]["tag"] == "V"
    assert q["answer"]["choice"] == "C"
    assert not any(s["kind"] == "deferred_as_assumption" and s["subject"] == q["subject"] for s in signoff)
    assert rid not in _receipt_ids(job_dir)


def test_answer_a_keeps_it_held_and_leaves_the_label_alone(job):
    job_dir, j, base, rid = job
    before = {r["record_id"]: r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist()}[rid]
    _, labels, q, _ = _rerun(job_dir, j, base, [{"record_id": rid, "option": "A", "by": "u-1"}])
    assert q["answer"]["choice"] == "A"
    assert labels[rid]["hold"] == "yes" and labels[rid]["label_source"] == before["label_source"]


@pytest.mark.parametrize("answer,problem", [
    ({"record_id": "F1-R9999", "option": "B"}, "no open X-17 question"),
    ({"record_id": None, "option": "Z"}, "is not an option"),
])
def test_a_bad_x17_answer_is_rejected_and_the_receipt_stays_held(job, answer, problem):
    job_dir, j, base, rid = job
    answer = dict(answer, record_id=answer["record_id"] or rid)
    _, labels, q, signoff = _rerun(job_dir, j, base, [answer])
    assert labels[rid]["hold"] == "yes" and q["answer"]["choice"] == "assumption"
    assert any(s["kind"] == "rejected_answer" and problem in s["problem"] for s in signoff), signoff


def _x17_q(rid, options=("A", "B")):
    return {"subject": f"record:{rid}", "check": "X-17", "conservative_option": "A", "question_id": "Q7-0001",
            "options": [{"id": o} for o in options], "answer": None}


def test_invoice_and_payment_answers_never_change_money():
    """Updated 2026-10-14 (developer's proposal; see test_step7_x17_hits.py): invoice and payment answers are no
    longer rejected as "not built"; they are recorded and routed to a person, and still change nothing."""
    hits = [{"record_id": "F2-R0001", "kind": "invoice"}, {"record_id": "F2-R0002", "kind": "invoice"},
            {"record_id": "F1-R0001", "kind": "payment"}]
    qs = [_x17_q("F2-R0001", "ABC"), _x17_q("F2-R0002", "ABC"), _x17_q("F1-R0001", "ABC")]
    labels = {"F1-R0001": Label("rent", "rule:x")}
    signoff = []
    rejected = _apply_x17_answers(qs, hits, [{"record_id": "F2-R0001", "option": "B"},
                                             {"record_id": "F2-R0002", "option": "A"},
                                             {"record_id": "F1-R0001", "option": "B"}], labels, signoff)
    assert rejected == []
    assert [q["answer"]["choice"] for q in qs] == ["B", "A", "B"]
    assert labels["F1-R0001"] == Label("rent", "rule:x")                     # label and hold untouched
    assert {(s["kind"], s["subject"]) for s in signoff} == {("x17_pending_review", "record:F2-R0002"),
                                                          ("x17_answer_needs_review", "record:F1-R0001")}


# ---- A2: recommendation proof re-read in the original ----

def _cell(job_dir, ref):
    doc = next(f["doc"] for f in load_manifest(_store(job_dir))["files"] if f["file_id"] == ref["file_id"])
    rows = list(csv.reader(io.StringIO((job_dir / "files" / doc).read_text(encoding="utf-8"))))
    return job_dir / "files" / doc, rows, rows[ref["line"] - 1][ref["field"] - 1]


def test_every_shown_recommendation_cites_values_read_in_the_original(job):
    job_dir = job[0]
    recs = [q["recommendation"] for q in _read(job_dir / "step7" / "questions.json") if q.get("recommendation")]
    assert recs, "the sample must have at least one recommendation"
    for rec in recs:
        for e in rec["evidence"]:
            assert e["confirmed"] is True
            assert e["printed_value"] == _cell(job_dir, e["ref"])[2]       # read independently here


def test_a_changed_original_blocks_the_recommendation(job):
    job_dir, j, base, _ = job
    q = next(q for q in _read(job_dir / "step7" / "questions.json") if q.get("recommendation"))
    path, rows, _ = _cell(job_dir, q["recommendation"]["evidence"][0]["ref"])
    ref = q["recommendation"]["evidence"][0]["ref"]
    rows[ref["line"] - 1][ref["field"] - 1] = "9,999.99"
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")

    r7 = S.step7(job_dir, j, data_dir=base)
    assert r7["status"] == "passed"                # the locked data did not change, only the original
    after = next(x for x in _read(job_dir / "step7" / "questions.json") if x["subject"] == q["subject"])
    assert after["recommendation"] is None
    assert after["recommendation_blocked"] and not all(e["confirmed"] for e in after["recommendation_blocked"]["evidence"])
    assert after["no_recommendation_text"] == "We don't have a recommendation for this one."
    signoff = _read(job_dir / "step7" / "signoff_items.json")
    assert any(s["kind"] == "recommendation_blocked" and s["subject"] == q["subject"] for s in signoff)


def test_with_no_originals_no_recommendation_is_shown(job, tmp_path_factory):
    job_dir, j, base, _ = job
    empty = tmp_path_factory.mktemp("no_originals")
    assert any(q.get("recommendation") for q in _read(job_dir / "step7" / "questions.json"))   # before
    replay = _read(S.SAMPLE / "replay" / "label_answers.json")
    run_step7_with_retries(job_dir, job=j, facts=_read(job_dir / "facts.json"), memory=S.memory_for(j, base),
                           provider=S.ReplayProvider(S.SAMPLE / "replay"),
                           answers=[dict(a, by=replay["decided_by"]) for a in replay["answers"]],
                           timeout_elapsed=True, originals_dir=empty)
    qs = _read(job_dir / "step7" / "questions.json")
    assert not any(q.get("recommendation") for q in qs)
    assert any(q.get("recommendation_blocked") for q in qs)


# ---- the reader itself ----

@pytest.fixture
def one_file(tmp_path):
    data = "Date,Description,Amount\n01/02/2022,ACME,\"1,250.00\"\n".encode("utf-8")
    store, originals = tmp_path / "store", tmp_path / "files"
    store.mkdir()
    originals.mkdir()
    (originals / "a.csv").write_bytes(data)
    manifest = {"files": [{"file_id": "F1", "doc": "a.csv", "source_sha256": hashlib.sha256(data).hexdigest()}]}
    (store / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return store, originals


def test_the_reader_returns_the_printed_characters(one_file):
    assert OriginalReader(*one_file).reread("F1", {"kind": "csv", "line": 2, "field": 3}) == "1,250.00"


@pytest.mark.parametrize("file_id,loc", [
    ("F1", {"kind": "csv", "line": 9, "field": 3}),
    ("F1", {"kind": "csv", "line": 2, "field": 9}),
    ("F1", {"kind": "csv", "line": 0, "field": 1}),
    ("F1", {"kind": "page_box", "page": 1}),
    ("F1", {"kind": "csv", "line": "2", "field": 3}),
    ("F9", {"kind": "csv", "line": 2, "field": 3}),
])
def test_the_reader_refuses_what_it_cannot_read(one_file, file_id, loc):
    assert OriginalReader(*one_file).reread(file_id, loc) is None


def test_the_reader_refuses_an_original_changed_after_locking(one_file):
    store, originals = one_file
    (originals / "a.csv").write_text("Date,Description,Amount\n01/02/2022,ACME,\"1,250.00\"\n\n", encoding="utf-8")
    assert OriginalReader(store, originals).reread("F1", {"kind": "csv", "line": 2, "field": 3}) is None


def test_evidence_is_unconfirmed_when_the_original_shows_another_value(one_file):
    rec = {"record_id": "F1-R0001", "file_id": "F1", "seq": 1, "abs_amount": 1250,
           "locator": {"kind": "csv", "line": 2, "field": 3}, "printed": {"amount": "1,205.00"}}
    item = _evidence_items(NameInfo("acme", "PK-0001", records=[rec]), OriginalReader(*one_file))[0]
    assert item == {"kind": "file_locator", "ref": {"kind": "csv", "line": 2, "field": 3, "file_id": "F1"},
                    "record_id": "F1-R0001", "printed_value": "1,250.00", "confirmed": False}
