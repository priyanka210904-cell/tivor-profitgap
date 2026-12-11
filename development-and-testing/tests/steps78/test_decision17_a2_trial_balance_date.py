"""Owner decision A2 (c), 2026-10-16 (Tasks-7-8-Open-Owner-Decisions-2026-10-15.pdf):

"Both: the printed date when there is one; otherwise a person confirms it." No date is ever invented.

- A trial balance that prints its "as at" date: the reader records it in the file's controls as
  `as_at = {printed, value, locator}`; step 6 refuses a value that is not what the printed characters say, and G6
  re-reads the printed characters at the locator in the original file.
- One that prints none: step 7 asks a person (the step waits, item 92); the answer is kept as a fact so the same
  file is not asked about again. No answer by the timeout: the trial balance is not used (no date is guessed),
  listed for sign-off.

The job is the pack's Indian synthetic sample (06 §3.5 G-IN), dates printed DD-MM-YYYY, April-March years. The date-reader checks below also cover the US order (MDY), which the pack's US clients use.
Made-up data only (S6). Expected dates come from the printed text and the answers the tests give.
"""

from datetime import date

import pytest

from pg.core.dates import parse_printed
import ledger_fixture as LF
from test_decision17_a1_account_classes import AS_AT, TB, _facts


def _run(tmp_path, tb, facts=(), answers=(), timeout=True):
    job_dir, job, r6 = LF.job_with_files(tmp_path, [tb], extra_facts=list(_facts()) + list(facts))
    if r6["status"] != "passed":
        return r6, None, None, None
    r7 = LF.step7(job_dir, job, tmp_path, extra_answers=answers, timeout=timeout)
    out = job_dir / "step7"
    return r6, r7, out, LF.read(out / "labels.json")


def _date_questions(out):
    return [q for q in LF.read(out / "questions.json") if q.get("origin") == "trial_balance_date"]


def _as_at(labels, file_id="F3"):
    got = {lab["as_at"] for rid, lab in labels.items() if rid.startswith(f"{file_id}-")}
    assert len(got) == 1
    return got.pop()


def _signoff(out, kind):
    return [s for s in LF.read(out / "signoff_items.json") if s["kind"] == kind]


def _sha(tb):
    return tb["envelope"]["file_sha256"]


def _date_fact(fid, tb, iso, **kw):
    return LF.fact(fid, "question_answer", f"trial_balance_as_at:{_sha(tb)}", {"type": "date", "v": iso}, **kw)


# ---------------------------------------------------------------- reading a printed date

@pytest.mark.parametrize("printed,order,want", [
    ("12/31/2023", "MDY", date(2023, 12, 31)), ("31/12/2023", "DMY", date(2023, 12, 31)),
    ("2023/12/31", "YMD", date(2023, 12, 31)), ("31.03.2025", "DMY", date(2025, 3, 31)),
    ("31-03-2025", "DMY", date(2025, 3, 31)), ("2025-03-31", "MDY", date(2025, 3, 31)),
    ("31 Mar 2025", "MDY", date(2025, 3, 31)), ("31-Mar-2025", "DMY", date(2025, 3, 31)),
    ("March 31, 2025", "DMY", date(2025, 3, 31)), ("Dec 31 2023", "MDY", date(2023, 12, 31)),
    ("31 December 2023", "MDY", date(2023, 12, 31)),
])
def test_a_printed_date_is_read_in_the_files_date_order(printed, order, want):
    assert parse_printed(printed, order) == want


@pytest.mark.parametrize("printed,order", [
    ("13/31/2023", "MDY"), ("02/30/2024", "MDY"), ("12/31/23", "MDY"),   # impossible date; two-digit year
    ("31 Smarch 2023", "DMY"), ("", "MDY"), ("as at year end", "MDY"), ("12/31/2023 extra", "MDY"),
])
def test_a_date_that_cannot_be_proved_reads_as_nothing(printed, order):
    assert parse_printed(printed, order) is None


# ---------------------------------------------------------------- the printed date

def test_the_printed_date_is_used(tmp_path):
    r6, r7, out, labels = _run(tmp_path, LF.trial_balance("F3", TB, as_at=AS_AT))
    assert r7["status"] == "passed", r7["problems"]
    assert _as_at(labels) == "2025-03-31"
    assert _date_questions(out) == []
    tb = next(t for t in LF.read(out / "evidence.json")["trial_balances"] if t["file_id"] == "F3")
    assert (tb["as_at"], tb["source"]) == ("2025-03-31", "printed")


def test_a_recorded_value_that_is_not_the_printed_date_is_refused_at_step_6(tmp_path):
    r6, *_ = _run(tmp_path, LF.trial_balance("F3", TB, as_at=AS_AT, as_at_value="2025-03-30"))
    assert r6["status"] == "escalated"
    assert any("as_at" in p for p in r6["problems"]), r6["problems"]


def test_a_printed_date_the_original_does_not_show_fails_the_trace(tmp_path):
    tb = LF.trial_balance("F3", TB, as_at=AS_AT)
    tb["envelope"]["controls"]["as_at"].update(printed="30-03-2025", value="2025-03-30")   # the CSV says 31-03-2025
    r6, *_ = _run(tmp_path, tb)
    assert r6["status"] == "escalated"
    assert any("as_at" in p and "original" in p for p in r6["problems"]), r6["problems"]


@pytest.mark.parametrize("bad", [{"printed": AS_AT}, {"printed": "", "value": "2025-03-31", "locator": {}},
                                 {"printed": AS_AT, "value": "2025-13-31",
                                  "locator": {"kind": "csv", "line": 1, "field": 2}}, AS_AT])
def test_a_malformed_as_at_control_is_refused(tmp_path, bad):
    tb = LF.trial_balance("F3", TB, as_at=AS_AT)
    tb["envelope"]["controls"]["as_at"] = bad
    r6, *_ = _run(tmp_path, tb)
    assert r6["status"] == "escalated" and any("as_at" in p for p in r6["problems"]), r6["problems"]


# ---------------------------------------------------------------- no printed date: a person confirms it

def test_with_no_printed_date_a_person_is_asked_and_step_7_waits(tmp_path):
    r6, r7, out, labels = _run(tmp_path, LF.trial_balance("F3", TB), timeout=False)
    qs = _date_questions(out)
    assert len(qs) == 1
    q = qs[0]
    assert (q["kind"], q["subject"], q["blocks_gate"], q["conservative_option"]) == ("intake", "file:F3", True, "A")
    # A: don't use it; then the ends of the job's fiscal years, latest first; then another date a person types
    assert [o["as_at"] for o in q["options"]] == [None, "2027-03-31", "2026-03-31", "other"]
    assert q["recommendation"] is None and q["no_recommendation_text"]
    assert q["question_id"] in LF.read(out / "evidence.json")["waiting_questions"]
    assert r7["status"] != "passed"
    assert _as_at(labels) == ""


def _ask_then_answer(tmp_path, answer, timeout=False):
    tb = LF.trial_balance("F3", TB)
    _run(tmp_path / "ask", tb, timeout=False)
    return tb, _run(tmp_path / "answer", tb, answers=[dict(answer, file_id="F3")], timeout=timeout)


def test_a_persons_date_is_used_and_kept_as_a_fact(tmp_path):
    tb, (_, r7, out, labels) = _ask_then_answer(tmp_path, {"as_at": "2025-03-31", "by": LF.PERSON})
    assert r7["status"] == "passed", r7["problems"]
    assert _as_at(labels) == "2025-03-31"
    new = [f for f in LF.read(out / "new_facts.json") if f["kind"] == "question_answer"]
    assert len(new) == 1
    f = new[0]
    assert (f["subject"], f["value"], f["recorded_by"]) == (
        f"trial_balance_as_at:{_sha(tb)}", {"type": "date", "v": "2025-03-31"}, LF.PERSON)
    ev = next(t for t in LF.read(out / "evidence.json")["trial_balances"] if t["file_id"] == "F3")
    assert (ev["as_at"], ev["source"]) == ("2025-03-31", "person")


def test_a_person_may_type_another_date_inside_the_job(tmp_path):
    _, (_, r7, _, labels) = _ask_then_answer(tmp_path, {"as_at": "2024-09-30", "by": LF.PERSON})
    assert _as_at(labels) == "2024-09-30" and r7["status"] == "passed"


def test_the_kept_fact_answers_the_same_file_next_time(tmp_path):
    tb = LF.trial_balance("F3", TB)
    _, r7, out, labels = _run(tmp_path, tb, facts=[_date_fact("F-0300", tb, "2025-03-31")], timeout=False)
    assert _date_questions(out) == [] and _as_at(labels) == "2025-03-31"
    ev = next(t for t in LF.read(out / "evidence.json")["trial_balances"] if t["file_id"] == "F3")
    assert ev["source"] == "fact:F-0300"


def test_a_date_fact_no_person_recorded_does_not_count(tmp_path):
    tb = LF.trial_balance("F3", TB)
    _, _, out, labels = _run(tmp_path, tb, facts=[_date_fact("F-0300", tb, "2025-03-31", recorded_by=None)],
                             timeout=False)
    assert len(_date_questions(out)) == 1 and _as_at(labels) == ""


def test_choosing_not_to_use_it_leaves_it_out_and_is_listed(tmp_path):
    _, (_, r7, out, labels) = _ask_then_answer(tmp_path, {"as_at": None, "by": LF.PERSON})
    assert _as_at(labels) == "" and r7["status"] == "passed"
    assert [s["file_id"] for s in _signoff(out, "trial_balance_not_used")] == ["F3"]


def test_no_answer_by_the_timeout_leaves_it_out_never_guessed(tmp_path):
    _, r7, out, labels = _run(tmp_path, LF.trial_balance("F3", TB), timeout=True)
    assert _as_at(labels) == "" and r7["status"] == "passed"
    assert [s["file_id"] for s in _signoff(out, "trial_balance_not_used")] == ["F3"]


@pytest.mark.parametrize("bad", [{"as_at": "2024-02-30"}, {"as_at": "31-03-2025"}, {"as_at": "2019-03-31"},
                                 {"as_at": "2025-03-31", "by": None}])
def test_an_impossible_or_outside_date_is_refused_and_the_question_stays_open(tmp_path, bad):
    _, (_, r7, out, labels) = _ask_then_answer(tmp_path, {"by": LF.PERSON, **bad})
    assert _date_questions(out)[0]["answer"] is None and _as_at(labels) == ""
    assert [s["file_id"] for s in _signoff(out, "rejected_answer")] == ["F3"]


def test_the_printed_date_wins_over_a_different_fact_and_the_difference_is_listed(tmp_path):
    tb = LF.trial_balance("F3", TB, as_at=AS_AT)
    _, r7, out, labels = _run(tmp_path, tb, facts=[_date_fact("F-0300", tb, "2025-02-28")])
    assert _as_at(labels) == "2025-03-31"
    s = _signoff(out, "trial_balance_date_differs")
    assert [(x["file_id"], x["printed"], x["fact_id"], x["fact_date"]) for x in s] == [
        ("F3", "2025-03-31", "F-0300", "2025-02-28")]


def test_two_date_facts_that_disagree_become_a_question(tmp_path):
    tb = LF.trial_balance("F3", TB)
    facts = [_date_fact("F-0300", tb, "2025-03-31"), _date_fact("F-0301", tb, "2024-03-31")]
    _, _, out, labels = _run(tmp_path, tb, facts=facts, timeout=False)
    q = _date_questions(out)[0]
    assert q["why_queued"] == ["facts_disagree"] and _as_at(labels) == ""
