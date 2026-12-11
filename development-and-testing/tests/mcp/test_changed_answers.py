"""Late or changed answers (owner decision 9 (a), 2026-10-15: "yes, until sign-off: the step runs again, new locked
numbers are built, the change is listed for the reviewer"; services/orchestrator/reruns.py).

The person's database job for the Indian synthetic sample (tests.mcp.test_steps78_engine `job`), run through the real
engine and MCP server with scripted AI sessions. Expected categories come from the person's own choice and the
generator's answer key, never from the code under test.
"""

from __future__ import annotations

import json

from pg.db.connect import connect
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture used by `job`)
from tests.mcp.test_questions_tools import _accept, _call
from tests.mcp.test_queue import _reason
from tests.mcp.test_steps78_engine import _answer_label_questions, _folder, _run_job, _step, job  # noqa: F401


def _rerun_reason(job_id, no):
    with connect() as conn:
        return conn.execute("""SELECT rerun_reason FROM job_steps WHERE job_id = %s AND step_no = %s
                               AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""",
                            (job_id, no)).fetchone()[0]


def _versions(job_id):
    with connect() as conn:
        return conn.execute("SELECT count(*) FROM efm_versions WHERE job_id = %s", (job_id,)).fetchone()[0]


def _to_step8(url, email, job_id):
    _run_job(url, email, job_id, until=7)
    assert _answer_label_questions(url, email, job_id) > 0
    _run_job(url, email, job_id)
    assert [_step(job_id, n)[0] for n in (7, 8)] == ["passed", "passed"]


def test_a_changed_answer_runs_steps_7_and_8_again_and_is_listed_for_the_reviewer(mcp_url, job) -> None:   # noqa: F811
    from services.mcp.tools.signoff import look_list
    email, job_id = job
    _to_step8(mcp_url, email, job_id)
    versions = _versions(job_id)
    with connect() as conn:
        fork = dict(conn.execute("SELECT id::text, fork_key FROM questions WHERE job_id = %s", (job_id,)).fetchall())
    shown = _call(mcp_url, email, "pg_questions", {"job_id": job_id, "filter": "all"}).structured_content["questions"]
    q = next(q for q in shown if fork[q["q_id"]].startswith("7:label:party:") and q["status"] == "answered")
    # each name question offers A "leave it unsorted for now (shown as an assumption)" and B the voted category;
    # the person answered B and now changes to A
    new = next(o for o in q["options"] if o["option_key"] == "A")
    assert q["answer"] == "B" and new["label"].startswith("Leave it unsorted")
    party = fork[q["q_id"]].split(":", 3)[3]
    r = _call(mcp_url, email, "pg_answer_prepare",
              {"job_id": job_id, "answers": [{"q_id": q["q_id"], "choice": new["option_key"],
                                              "reason": "The person looked again."}]}, elicit=_accept())
    assert not r.is_error, r
    _run_job(mcp_url, email, job_id, until=7)                            # step 7 runs again; the AI does its work
    _run_job(mcp_url, email, job_id, until=8)                            # then step 8 builds new locked numbers
    assert [_step(job_id, n)[0] for n in (7, 8)] == ["passed", "passed"]
    assert (_rerun_reason(job_id, 7), _rerun_reason(job_id, 8)) == ("answers_applied", "answers_applied")
    assert _versions(job_id) == versions + 1                              # new locked numbers
    labels = json.loads((_folder() / "step7" / "labels.json").read_text(encoding="utf-8"))
    mine = [lab for lab in labels.values() if lab["party_key"] == party]
    assert mine and {(lab["category"], lab["tag"]) for lab in mine} == {("unsorted_assumed", "A")}
    with connect() as conn:
        history = conn.execute("SELECT answer FROM question_answers WHERE question_id = %s ORDER BY id",
                               (q["q_id"],)).fetchall()
        groups = [i["group"] for i in look_list(conn, job_id, "00000000-0000-4000-8000-000000000000")]
    assert [a for (a,) in history] == [q["answer"], new["option_key"]]   # both kept: the history is never rewritten
    assert "changed_answers" in groups


def test_a_late_answer_after_the_timeout_is_taken_and_the_same_answer_twice_is_not(mcp_url, job) -> None:   # noqa: F811
    email, job_id = job
    _run_job(mcp_url, email, job_id, until=7)
    with connect() as conn:                                   # one question settled by the timeout, as step 7 does
        qid, client = conn.execute("""SELECT id::text, client_id FROM questions WHERE job_id = %s
                                      AND fork_key LIKE '7:label:party:%%' AND status = 'open' LIMIT 1""",
                                   (job_id,)).fetchone()
        conn.execute("UPDATE questions SET answer = 'assumption', status = 'assumed', answered_at = now() WHERE id = %s",
                     (qid,))
        conn.execute("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                        VALUES (%s, %s, 'assumption', NULL, 'timeout')""", (qid, client))
    late = {"job_id": job_id, "answers": [{"q_id": qid, "choice": "A", "reason": "Answered after the timeout."}]}
    assert not _call(mcp_url, email, "pg_answer_prepare", late, elicit=_accept()).is_error
    assert _reason(_call(mcp_url, email, "pg_answer_prepare", late, elicit=_accept())) == "VERSION_MOVED"
    with connect() as conn:
        rows = conn.execute("""SELECT answer, answered_by IS NULL, via FROM question_answers WHERE question_id = %s
                               ORDER BY id""", (qid,)).fetchall()
        status = conn.execute("SELECT status, answer FROM questions WHERE id = %s", (qid,)).fetchone()
    assert [r[:2] for r in rows] == [("assumption", True), ("A", False)] and status == ("answered", "A")
