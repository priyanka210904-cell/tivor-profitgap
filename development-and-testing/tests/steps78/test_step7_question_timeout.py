"""Label questions that no gate needs stay open until the timeout (CLAUDE.md §9.2 item 42; 04 §11.3; D-41).

Item 42: "Setting `questions_timeout_minutes`, default 30, then unanswered questions become marked assumptions
(non-blocking, D-41)." 04 §11.3: "Questions that no gate needs … never hold a step." So such a question never holds
step 7, but it is not turned into an assumption before the timeout either; until then it is open, listed, and the
name's lines carry no label stronger than the evidence (a split vote leaves them `unknown`, tagged A; a unanimous vote
on a sensitive class is kept but tagged A, because a person has not confirmed it yet).
"""

import json

import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from scripts import sample_steps as S
from test_step7_retries import Scripted, _run

SPLIT = "PK-0009"          # GREENLEAF RECYCLING: split vote (side_sales / customer_receipts / cannot tell), below the threshold


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _question(out, pk):
    return next(q for q in _read(out / "questions.json") if q["subject"] == f"party:{pk}")


def _lines(out, pk):
    return {rid: lab for rid, lab in _read(out / "labels.json").items() if lab["party_key"] == pk}


def _kinds(out, pk):
    return {s["kind"] for s in _read(out / "signoff_items.json") if s.get("subject") == f"party:{pk}"}


def _engines_agree(job_dir):
    inputs = load_inputs(job_dir)
    assert canonical.dumps(engine_py.run(inputs)) == canonical.dumps(engine_sql.run(inputs))


def test_a_split_vote_question_below_the_threshold_stays_open_until_the_timeout(tmp_path):
    r7, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    q = _question(out, SPLIT)
    assert q["blocks_gate"] is False and "split_vote" in q["why_queued"]
    assert q["answer"] is None                                           # not turned into an assumption yet
    assert all(lab["category"] == "unknown" and lab["tag"] == "A" for lab in _lines(out, SPLIT).values())
    assert _kinds(out, SPLIT) == {"label_question_pending"}

    job = _read(out.parent / "job.json")
    S.step7(out.parent, job, data_dir=tmp_path, provider=Scripted(), answers=False, timeout_elapsed=True)
    q = _question(out, SPLIT)
    assert q["answer"]["choice"] == "assumption" and q["answer"]["via"] == "timeout" and q["answer"]["by"] is None
    assert all(lab["category"] == "unsorted_assumed" and lab["tag"] == "A" and
               lab["label_source"] == "question:deferred_as_assumption" for lab in _lines(out, SPLIT).values())
    assert _kinds(out, SPLIT) == {"deferred_as_assumption"}
    _engines_agree(out.parent)


def test_a_pending_non_blocking_question_never_holds_the_step(tmp_path):
    """04 §11.3: questions that no gate needs never hold a step, even while they are still open."""
    r7, out, _ = _run(tmp_path, Scripted(), answers=False, timeout_elapsed=False)
    open_ids = {q["question_id"] for q in _read(out / "questions.json")
                if q.get("votes") and not q["blocks_gate"] and q["answer"] is None}
    ev = _read(out / "evidence.json")
    assert open_ids                                                       # some are open ...
    assert not open_ids & set(ev["waiting_questions"])                    # ... none holds the step
    assert not open_ids & set(ev["questions_open_blocking"])
    _engines_agree(out.parent)


def test_a_pending_sensitive_vote_is_kept_but_tagged_as_an_assumption(tmp_path):
    def vote(task, sub):                       # all three variants agree PK-0009 is a related party (sensitive)
        for v in sub["votes"]:
            if v["party_key"] == SPLIT:
                v["category"] = "related_party_in"
        return sub
    r7, out, _ = _run(tmp_path, Scripted(vote=vote), answers=False, timeout_elapsed=False)
    q = _question(out, SPLIT)
    assert q["why_queued"] == ["sensitive_class"] and q["blocks_gate"] is False and q["answer"] is None
    lines = _lines(out, SPLIT).values()
    assert all(lab["category"] == "related_party_in" and lab["label_source"] == "vote:unanimous" for lab in lines)
    assert all(lab["tag"] == "A" for lab in lines)                       # unconfirmed by a person: never V

    job = _read(out.parent / "job.json")
    S.step7(out.parent, job, data_dir=tmp_path, provider=Scripted(vote=vote), answers=False, timeout_elapsed=True)
    assert all(lab["category"] == "unsorted_assumed" and lab["tag"] == "A" for lab in _lines(out, SPLIT).values())
    _engines_agree(out.parent)


@pytest.mark.parametrize("timeout", [False, True])
def test_a_person_answer_is_applied_whatever_the_timeout(tmp_path, timeout):
    rows = [{"party_key": SPLIT, "category": "side_sales", "by": "u-1", "reason": "the owner says so"}]
    r7, out, _ = _run(tmp_path, Scripted(), answer_rows=rows, timeout_elapsed=timeout)
    q = _question(out, SPLIT)
    assert q["answer"]["category"] == "side_sales" and q["answer"]["by"] == "u-1"
    assert all(lab["category"] == "side_sales" and lab["label_source"] == "person" and lab["tag"] == "V"
               for lab in _lines(out, SPLIT).values())
    assert "label_question_pending" not in _kinds(out, SPLIT)
