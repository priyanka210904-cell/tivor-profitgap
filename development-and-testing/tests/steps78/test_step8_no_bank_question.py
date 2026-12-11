"""Step 8 in the engine, owner decision E (2026-10-20): a year with no bank records holds the step for a person.

Before this, a step-8 try whose only failures were the no-bank-records rows (X-01, X-02, X-04, cash X-05) escalated
with only "report a bug" offered, and the year's question never reached the job (J-2026-A7D807, 2026-11-19). Now the
step waits for a person, the question is on the job, and only a named person's "go ahead" (option C) becomes the fact
run_xtests reads. Hold (A, the conservative option) keeps it held; send back (B) escalates; any other failure escalates.
The step-8 output files here are written by hand in the shape pg.efm.step8 writes them.
"""

from __future__ import annotations

import json
from pathlib import Path

from pg.core import canonical
from pg.db.connect import connect
from pg.xtests import GO_AHEAD, gap_question
from services.orchestrator.steps78 import NO_BANK, no_bank_answers_to_facts, no_bank_hold
from services.api import mock
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)

YEARS = ("FY24-25", "FY25-26")


def _row(xid: str, period: str, result: str = "fail", **detail) -> dict:
    return {"id": xid, "period": period, "type": "block", "result": result, "detail": detail}


def _job_dir(tmp_path: Path, extra_fail: list[dict] = ()) -> Path:
    out = tmp_path / "step8"
    rows, asked = [_row("X-01", "FY23-24", "pass")], []
    for y in YEARS:
        q = _row("X-01", y, reason="no bank records cover this year")
        q["question"] = gap_question("X-01", f"{NO_BANK}{y}", "No bank records cover this fiscal year, so money in and "
                                     "out cannot be checked for it. What should happen?", "Go ahead without them")
        asked.append(q)
        rows += [q, _row("X-02", y), _row("X-04", y)]
    rows += [_row("X-05", "FY23-24->FY24-25"), _row("X-05", "FY24-25->FY25-26"), *extra_fail]
    canonical.write(out / "evidence.json", {"xtests": rows})
    canonical.write(out / "xtest_questions.json", asked)
    (tmp_path / "facts.json").write_text("[]", encoding="utf-8")
    return tmp_path


def _result(**bad) -> dict:
    checks = {"engines_byte_equal": True, "tester_submission_accepted": True, "tester_recomputations_match": True,
              "inputs_unchanged": True, "efm_hash_written": True, "x01_categories_equal_money_out": False,
              "x04_sources_equal_uses": False, "x05_closing_equals_next_opening": False,
              "all_blocking_xtests_pass": False, **bad}
    return {"status": "escalated", "checks": checks}


def _questions(job_id: str) -> dict[str, str]:
    with connect() as conn:
        return {f: s for f, s in conn.execute(
            "SELECT fork_key, status FROM questions WHERE job_id = %s AND origin_step = 8", (job_id,)).fetchall()}


def _answer(job_id: str, year: str, choice: str, by: str | None = mock.ANALYST_ID) -> None:
    with connect() as conn:
        qid, client = conn.execute("SELECT id, client_id FROM questions WHERE job_id = %s AND fork_key = %s",
                                   (job_id, f"8:X-01:{NO_BANK}{year}")).fetchone()
        conn.execute("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                        VALUES (%s, %s, %s, %s, 'web')""", (qid, client, choice, by))
        conn.execute("UPDATE questions SET answer = %s, status = 'answered' WHERE id = %s", (choice, qid))


def _hold(job_id: str, jd: Path, result: dict | None = None) -> str | None:
    with connect() as conn:
        return no_bank_hold(conn, job_id, jd, result or _result())


def _facts(job_id: str, jd: Path) -> list[dict]:
    with connect() as conn:
        no_bank_answers_to_facts(conn, job_id, jd)
    return json.loads((jd / "facts.json").read_text(encoding="utf-8"))


def test_only_no_bank_failures_hold_the_step_and_ask_once_per_year(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    jd = _job_dir(tmp_path)
    note = _hold(job_id, jd)
    assert note and all(y in note for y in YEARS)
    assert _questions(job_id) == {f"8:X-01:{NO_BANK}{y}": "open" for y in YEARS}
    assert _hold(job_id, jd) and len(_questions(job_id)) == 2          # the next tick asks nothing twice


def test_any_other_failure_still_escalates(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    assert _hold(job_id, _job_dir(tmp_path, [_row("X-03", "FY24-25")])) is None
    assert _hold(job_id, _job_dir(tmp_path, [_row("X-05", "FY23-24->FY24-25", ledger="canara bank book")])) is None
    assert _hold(job_id, _job_dir(tmp_path), _result(tester_recomputations_match=False)) is None
    assert _questions(job_id) == {}


def test_only_a_named_persons_go_ahead_becomes_the_fact(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    jd = _job_dir(tmp_path)
    _hold(job_id, jd)
    _answer(job_id, "FY24-25", "A")                                     # hold: nothing goes ahead
    _answer(job_id, "FY25-26", "C", by=None)                            # no person: never a go-ahead
    assert _facts(job_id, jd) == [] and _hold(job_id, jd)
    _answer(job_id, "FY24-25", "C")
    [fact] = _facts(job_id, jd)
    assert (fact["kind"], fact["subject"], fact["value"]["v"], fact["job_id"], fact["recorded_by"]) == (
        "question_answer", f"{NO_BANK}FY24-25", GO_AHEAD, job_id, mock.ANALYST_ID)
    _answer(job_id, "FY24-25", "A")                                     # changed back: the fact goes away
    assert _facts(job_id, jd) == []


def test_send_back_ends_the_hold(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    jd = _job_dir(tmp_path)
    _hold(job_id, jd)
    _answer(job_id, "FY25-26", "B")
    assert _hold(job_id, jd) is None
