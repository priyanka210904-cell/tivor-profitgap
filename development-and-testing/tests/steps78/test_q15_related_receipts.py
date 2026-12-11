"""Owner decision Q15 (2026-10-22; 8a.4): a payment that arrives through a related party.

Money in that step 7 sorts as `related_party_in` is scanned for warning words like other receipts (the related
party's own name is on the list, so every such receipt gets a question). The question asks whether it pays a
customer's invoices: B re-sorts it as a customer receipt, labelled by a person, so it goes to matching and, when the
code passes cannot tie it, to sub-step 8a; A, or no answer by the timeout, leaves it as money from the related party.
Nothing is held: money from a related party is never in customer collections.

The job is the US synthetic sample, whose fact file names "Demo Holdings LLC" as a related party. Expected values come
from the sample's files, never from the code under test.
"""

from __future__ import annotations

import json

import pyarrow.parquet as pq
import pytest

from helpers import job_through_step7
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from scripts import sample_steps as S

TEXT = "This money came from a related party."


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _related_question(job_dir):
    return next(q for q in _read(job_dir / "step7" / "questions.json")
                if q.get("check") == "X-17" and q["text_tpl"].startswith(TEXT))


def _rerun(job_dir, job, base, extra, timeout):
    replay = _read(S.SAMPLE / "replay" / "label_answers.json")
    rows = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + extra
    r7 = S.step7(job_dir, job, data_dir=base, answer_rows=rows, timeout_elapsed=timeout)
    labels = {r["record_id"]: r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist()}
    return r7, labels, _read(job_dir / "step7" / "signoff_items.json")


@pytest.fixture
def job(tmp_path):
    job_dir, job, _, r7 = job_through_step7(tmp_path, timeout_elapsed=False)
    assert r7["status"] == "passed"
    q = _related_question(job_dir)
    return job_dir, job, tmp_path, q["subject"].split(":", 1)[1], q


def test_the_related_partys_receipt_gets_a_question_and_is_not_held(job):
    job_dir, _, _, rid, q = job
    facts = _read(job_dir / "facts.json")
    related = [f["value"]["v"] for f in facts if f["kind"] == "related_party" and f["status"] == "active"]
    bank = {r["record_id"]: r for r in _read(S.SAMPLE / "proved" / "F1.extraction.json")["records"]}
    assert any(name.lower() in bank[rid]["description"].lower() for name in related)     # its narration names the party
    assert [(o["id"], o["label"].split(":")[0]) for o in q["options"]] == [("A", "No"), ("B", "Yes")]
    assert q["conservative_option"] == "A" and q["blocks_gate"] is False
    labels = {r["record_id"]: r for r in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist()}
    assert (labels[rid]["category"], labels[rid]["hold"]) == ("related_party_in", "no")


def test_answer_b_re_sorts_it_as_a_customer_receipt_and_it_reaches_matching(job):
    job_dir, job_, base, rid, _ = job
    r7, labels, _ = _rerun(job_dir, job_, base, [{"record_id": rid, "option": "B"}], timeout=True)
    assert r7["status"] == "passed"
    assert {k: labels[rid][k] for k in ("category", "label_source", "tag", "hold")} == \
        {"category": "customer_receipts", "label_source": "person", "tag": "V", "hold": "no"}
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2)
    assert rid in p1["matching"]["unmatched_receipts"]       # the related party has no invoices: it goes to 8a


@pytest.mark.parametrize("answer, how", [([{"option": "A"}], "answered"), ([], "deferred")])
def test_answer_a_or_no_answer_leaves_it_as_money_from_the_related_party(job, answer, how):
    job_dir, job_, base, rid, _ = job
    r7, labels, signoff = _rerun(job_dir, job_, base, [dict(a, record_id=rid) for a in answer], timeout=True)
    assert r7["status"] == "passed"
    assert (labels[rid]["category"], labels[rid]["hold"]) == ("related_party_in", "no")
    if how == "deferred":
        assert any(s["kind"] == "deferred_as_assumption" and s["subject"] == f"record:{rid}" for s in signoff)
    inputs = load_inputs(job_dir)
    assert rid not in engine_py.run(inputs)["matching"]["unmatched_receipts"]     # not a receipt for matching
