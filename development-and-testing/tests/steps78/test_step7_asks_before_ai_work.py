"""Step 7 asks a person first, and never posts a label check with nothing in it (2026-11-19, job J-2026-A7D807).

Found on a live job: a bank book with no class fact made an account-class question that holds step 7 (item 92), so
its lines were not yet bank lines. Step 7 still posted the label check, with an empty sample, and the question was
only written after that check came back, so the person never saw it and the step could not move.

Now:
- While an account-class question holds the step, step 7 writes the question and stops: no vote, no person vote and
  no label check is asked for (which lines are bank lines depends on the answer).
- When no line needs a category, no label check is posted; the evidence says it was not run and the sign-off list
  says why.

The job is the pack's Indian synthetic sample (06 §3.5 G-IN). Made-up data only (S6).
"""

import json

from pg.freeze.step6 import run_step6
from pg.labels.tasks import ReplayProvider
from pg.labels.step7 import run_step7_with_retries
from scripts import sample_steps as S

import ledger_fixture as LF
from test_decision17_stage1_step6_ledgers import BANK

BOOK_NAME = "Current account - bank"


class SpyProvider(ReplayProvider):
    """The recorded submissions, plus a list of every task step 7 asked for."""

    def __init__(self, replay_dir):
        super().__init__(replay_dir)
        self.asked: list[str] = []

    def prepare(self, tasks):
        self.asked += [t["kind"] for t in tasks]

    def submit(self, task):
        self.asked.append(task["kind"])
        return super().submit(task)


def _step7(job_dir, job, base, provider, timeout):
    return run_step7_with_retries(job_dir, job=job, facts=LF.read(job_dir / "facts.json"),
                                  memory=S.memory_for(job, base, LF.SAMPLE), provider=provider, answers=[],
                                  timeout_elapsed=timeout)


def test_an_account_question_is_asked_before_any_ai_work(tmp_path):
    book = LF.account_ledger("F5", BOOK_NAME, BANK, opening="1250000.00", side="Dr")
    job_dir, job, r6 = LF.job_with_files(tmp_path, [book])        # no class fact for the bank book
    assert r6["status"] == "passed", r6["problems"]
    spy = SpyProvider(LF.SAMPLE / "replay")
    r7 = _step7(job_dir, job, tmp_path, spy, timeout=False)
    assert r7["status"] == "waiting_person"
    assert spy.asked == []                                          # no vote, person vote or label check
    questions = LF.read(job_dir / "step7" / "questions.json")
    asked = [q for q in questions if q.get("origin") == "account_class"]
    assert [q["account"] for q in asked] == [BOOK_NAME]
    assert asked[0]["blocks_gate"] is True and asked[0]["answer"] is None
    assert LF.read(job_dir / "step7" / "names.json") == []          # the orchestrator records questions from these


def _book_key(job_dir):
    [q] = [q for q in LF.read(job_dir / "step7" / "questions.json") if q.get("origin") == "account_class"]
    return q["subject"].split(":", 1)[1]


def test_after_the_timeout_a_possible_bank_book_still_holds_until_a_person_answers(tmp_path):
    book = LF.account_ledger("F5", BOOK_NAME, BANK, opening="1250000.00", side="Dr")
    job_dir, job, _ = LF.job_with_files(tmp_path, [book])
    spy = SpyProvider(LF.SAMPLE / "replay")
    r7 = _step7(job_dir, job, tmp_path, spy, timeout=True)          # the timeout never leaves a book unclassified
    assert r7["status"] == "waiting_person" and spy.asked == []
    # a person may still leave it unclassified on purpose (option A): then the votes and the check run as before
    spy = SpyProvider(LF.SAMPLE / "replay")
    run_step7_with_retries(job_dir, job=job, facts=LF.read(job_dir / "facts.json"),
                           memory=S.memory_for(job, tmp_path, LF.SAMPLE), provider=spy, timeout_elapsed=True,
                           answers=[{"account_key": _book_key(job_dir), "account_class": "unclassified",
                                     "by": LF.PERSON}])
    assert "label_test" in spy.asked


def test_the_timeout_no_longer_passes_step_7_with_a_bank_book_unlabelled(tmp_path):
    """Today's hollow pass on J-2026-A7D807: the sales register plus a bank book with no class. After the timeout the
    book became `unclassified`, no line needed a category, the label check was skipped and the gate passed with
    money in and out both zero. Now the book's question holds step 7 and no AI work is asked for."""
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=LF.SAMPLE)
    book = LF.account_ledger("F5", BOOK_NAME, BANK, opening="1250000.00", side="Dr")
    (job_dir / "files" / book["envelope"]["doc"]).write_bytes(book["bytes"])
    envs = [json.loads((LF.SAMPLE / "proved" / "F2.extraction.json").read_text(encoding="utf-8")), book["envelope"]]
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs},
                   originals={e["file_id"]: job_dir / "files" / e["doc"] for e in envs})
    assert r6["status"] == "passed", r6["problems"]
    spy = SpyProvider(LF.SAMPLE / "replay")
    r7 = _step7(job_dir, job, tmp_path, spy, timeout=True)
    assert r7["passed"] is False and r7["status"] == "waiting_person"
    assert r7["waiting_for"] == "account_questions" and spy.asked == []
    [q] = [q for q in LF.read(job_dir / "step7" / "questions.json") if q.get("origin") == "account_class"]
    assert q["account"] == BOOK_NAME and q["answer"] is None          # not settled by the timeout


def test_no_label_check_is_posted_when_no_line_needs_a_category(tmp_path):
    # Only the sales register: invoices carry party keys but no line is labelled, so the sample is empty.
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=LF.SAMPLE)
    envs = [json.loads((LF.SAMPLE / "proved" / "F2.extraction.json").read_text(encoding="utf-8"))]
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={"F2": "single"},
                   originals={"F2": job_dir / "files" / envs[0]["doc"]})
    assert r6["status"] == "passed", r6["problems"]
    spy = SpyProvider(LF.SAMPLE / "replay")
    r7 = _step7(job_dir, job, tmp_path, spy, timeout=True)
    assert "label_test" not in spy.asked
    evidence = LF.read(job_dir / "step7" / "evidence.json")
    assert evidence["tester"]["verdict"] == "not_run"
    signoff = [s["kind"] for s in LF.read(job_dir / "step7" / "signoff_items.json")]
    assert "label_check_not_needed" in signoff
    assert r7["checks"]["tester_accepted"] is True
