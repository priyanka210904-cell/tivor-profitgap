"""Item 1 of the steps 7-8 audit (2026-10-27): what the two step-7 escalation choices do (04 §3.18; owner's answers of
2026-10-27). `label_by_hand`: the card's names skip label memory and the vote and become label questions for the
person, which hold the step until answered (or the timeout makes them assumptions). `send_back`: one more try than the
retry limit, granted by the person (item 78).

The US synthetic sample (development-and-testing/testdata/sample78) with recorded answers, changed per task where a test needs it.
"""

import pytest

from pg.labels.step7 import run_step7_with_retries
from scripts import sample_steps as S
from test_step7_retries import Scripted, _attempt, _category_of, _fill_missing_votes, _finding, _read, _records_of
from test_step7_retries import plain  # noqa: F401  (fixture)

PERSON = "00000000-0000-4000-8000-000000000002"


def _run(tmp_path, provider, *, by_hand=frozenset(), extra=(), extra_tries=0, timeout_elapsed=True,
         drop_fact_kinds=()):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    replay = _read(S.SAMPLE / "replay" / "label_answers.json")
    answers = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + list(extra)
    facts = [f for f in _read(job_dir / "facts.json") if f["kind"] not in drop_fact_kinds]
    r7 = run_step7_with_retries(job_dir, job=job, facts=facts,
                                memory=S.memory_for(job, tmp_path), provider=provider, answers=answers,
                                timeout_elapsed=timeout_elapsed, by_hand=frozenset(by_hand), extra_tries=extra_tries)
    out = job_dir / "step7"
    return r7, out, _read(out / "attempts.json")


def test_a_name_to_label_by_hand_skips_memory_and_the_vote_and_waits_for_the_person(tmp_path):
    r7, out, _ = _run(tmp_path, Scripted(), by_hand={"PK-0001"}, timeout_elapsed=False)
    assert r7["status"] == "waiting_person"
    q = next(q for q in _read(out / "questions.json") if q["subject"] == "party:PK-0001")
    assert q["why_queued"] == ["by_hand"] and q["blocks_gate"] is True
    assert set(q["votes"].values()) == {None}                                   # no AI sorting was asked for it
    assert all(v["party_key"] != "PK-0001" for v in _read(out / "label_votes.json"))
    assert q["recommendation"] is None and q["no_recommendation_text"]


def test_the_persons_label_counts_and_the_step_passes(tmp_path, plain):
    cat = _category_of(plain, "PK-0001")
    answer = {"party_key": "PK-0001", "category": cat, "reason": None, "by": PERSON}
    r7, out, _ = _run(tmp_path, Scripted(), by_hand={"PK-0001"}, extra=[answer], timeout_elapsed=False)
    assert r7["status"] == "passed", r7["problems"]
    labels = _read(out / "labels.json")
    mine = [v for v in labels.values() if v["party_key"] == "PK-0001" and v["category"] != "n/a"]   # bank lines
    assert mine and {(v["category"], v["label_source"]) for v in mine} == {(cat, "person")}


def test_with_no_answer_by_the_timeout_the_names_money_is_an_unsorted_assumption(tmp_path):
    r7, out, _ = _run(tmp_path, Scripted(), by_hand={"PK-0001"}, timeout_elapsed=True)
    labels = _read(out / "labels.json")
    assert {(v["category"], v["tag"]) for v in labels.values()
            if v["party_key"] == "PK-0001" and v["category"] != "n/a"} == {("unsorted_assumed", "A")}   # bank lines


def test_a_granted_extra_try_is_used_before_escalating(tmp_path, plain):
    flagged = {1: "PK-0001", 2: "PK-0003", 3: "PK-0008"}   # a different failing set each try, clean on try 4

    def test(task, sub):
        pk = flagged.get(_attempt(task))
        if pk:
            sub["findings"] = [_finding("F1", _records_of(task, pk)[:1])]
            sub["verdict"] = "fail"
        return sub
    cats = {pk: _category_of(plain, pk) for pk in flagged.values()}
    r7, out, attempts = _run(tmp_path, Scripted(vote=_fill_missing_votes(cats), test=test), extra_tries=1)
    assert [a["status"] for a in attempts] == ["retrying", "retrying", "retrying", "passed"]
    assert r7["status"] == "passed"


@pytest.mark.parametrize("extra_tries, statuses", [(0, ["retrying", "retrying", "escalated"])])
def test_without_a_grant_the_retry_limit_is_unchanged(tmp_path, plain, extra_tries, statuses):
    flagged = {1: "PK-0001", 2: "PK-0003", 3: "PK-0008"}

    def test(task, sub):
        sub["findings"] = [_finding("F1", _records_of(task, flagged[_attempt(task)])[:1])]
        sub["verdict"] = "fail"
        return sub
    cats = {pk: _category_of(plain, pk) for pk in flagged.values()}
    _, _, attempts = _run(tmp_path, Scripted(vote=_fill_missing_votes(cats), test=test), extra_tries=extra_tries)
    assert [a["status"] for a in attempts] == statuses


# --- a name with money both ways (J-2026-C5111D, 2026-11-11): every category is money in or money out, so one answer
# per name left the other direction "unknown" for ever. Such a name is asked once per direction.

TWO_WAY = "PK-0004"          # related party: money in and money out in the sample
NO_FACT = ("related_party",)  # without the related-party fact no rule sorts it, as on the live job


def test_a_name_with_money_both_ways_is_asked_once_per_direction(tmp_path):
    r7, out, _ = _run(tmp_path, Scripted(), by_hand={TWO_WAY}, timeout_elapsed=False, drop_fact_kinds=NO_FACT)
    assert r7["status"] == "waiting_person"
    qs = [q for q in _read(out / "questions.json") if q["subject"] == f"party:{TWO_WAY}"]
    assert sorted(q["direction"] for q in qs) == ["in", "out"]
    assert len({q["text_tpl"] for q in qs}) == 2 and len({q["question_id"] for q in qs}) == 2


def test_each_directions_answer_labels_its_own_lines_and_the_step_passes(tmp_path):
    extra = [{"party_key": TWO_WAY, "category": "related_party_in", "direction": "in", "reason": None, "by": PERSON},
             {"party_key": TWO_WAY, "category": "related_party_out", "direction": "out", "reason": None, "by": PERSON}]
    r7, out, _ = _run(tmp_path, Scripted(), by_hand={TWO_WAY}, extra=extra, timeout_elapsed=False, drop_fact_kinds=NO_FACT)
    assert r7["status"] == "passed", r7["problems"]
    mine = {(v["category"], v["label_source"]) for v in _read(out / "labels.json").values()
            if v["party_key"] == TWO_WAY and v["category"] != "n/a"}
    assert mine == {("related_party_in", "person"), ("related_party_out", "person")}


def test_an_answer_without_a_direction_finds_its_question_by_the_categorys_direction(tmp_path):
    extra = [{"party_key": TWO_WAY, "category": "related_party_in", "reason": None, "by": PERSON},
             {"party_key": TWO_WAY, "category": "related_party_out", "reason": None, "by": PERSON}]
    r7, _, _ = _run(tmp_path, Scripted(), by_hand={TWO_WAY}, extra=extra, timeout_elapsed=False, drop_fact_kinds=NO_FACT)
    assert r7["status"] == "passed", r7["problems"]


def test_the_two_questions_have_their_own_keys_and_answers_carry_the_direction():
    from pg.labels.db import _one, fork_key
    q = {"origin": "label", "subject": f"party:{TWO_WAY}", "conservative_option": "A",
         "options": [{"id": "A", "category": "unsorted_assumed"}]}
    assert fork_key(dict(q, direction="in")) != fork_key(dict(q, direction="out"))
    assert fork_key(q) == f"7:label:party:{TWO_WAY}"                       # a one-way name keeps its key
    got = _one(dict(q, direction="out"), "A", None, "u", "t", None)
    assert got["party_key"] == TWO_WAY and got["direction"] == "out"


def test_a_later_answer_with_its_direction_replaces_an_earlier_one(tmp_path):
    """A name first asked once (one answer, no direction) and then per direction: the newer answer counts."""
    extra = [{"party_key": TWO_WAY, "category": "other_income", "reason": None, "by": PERSON},
             {"party_key": TWO_WAY, "category": "related_party_in", "direction": "in", "reason": None, "by": PERSON},
             {"party_key": TWO_WAY, "category": "related_party_out", "direction": "out", "reason": None, "by": PERSON}]
    r7, out, _ = _run(tmp_path, Scripted(), by_hand={TWO_WAY}, extra=extra, timeout_elapsed=False, drop_fact_kinds=NO_FACT)
    assert r7["status"] == "passed", r7["problems"]
    mine = {v["category"] for v in _read(out / "labels.json").values()
            if v["party_key"] == TWO_WAY and v["category"] != "n/a"}
    assert mine == {"related_party_in", "related_party_out"}


# --- the person decides (W13; J-2026-C5111D try 8, 2026-11-12): a tester doubting a label a person chose, with no rule
# code can apply, cannot be settled by another vote. It goes on the sign-off list; it does not hold the step for ever.

def test_a_tester_doubt_about_a_persons_label_goes_to_sign_off_and_does_not_block(tmp_path, plain):
    from test_step7_retries import _finding, _records_of
    cat = _category_of(plain, "PK-0001")

    def test(task, sub):
        sub["findings"] = [_finding("F2", _records_of(task, "PK-0001")[:2])]
        sub["verdict"] = "fail"
        return sub
    answer = {"party_key": "PK-0001", "category": cat, "reason": None, "by": PERSON}
    r7, out, _ = _run(tmp_path, Scripted(test=test), by_hand={"PK-0001"}, extra=[answer], timeout_elapsed=False)
    assert r7["status"] == "passed", r7["problems"]
    items = [i for i in _read(out / "signoff_items.json") if i["kind"] == "tester_questioned_person_label"]
    assert [i["finding_id"] for i in items] == ["F2"] and items[0]["party_keys"] == ["PK-0001"]


def test_a_tester_doubt_about_a_vote_label_still_sends_the_name_back(tmp_path):
    def test(task, sub):
        sub["findings"] = [_finding("F3", _records_of(task, "PK-0008")[:1])]
        sub["verdict"] = "fail"
        return sub
    r7, _, attempts = _run(tmp_path, Scripted(test=test), extra_tries=0)
    assert attempts[0]["status"] == "retrying" and "PK-0008" in attempts[0]["failing_set"]["wrong_label_names"]
