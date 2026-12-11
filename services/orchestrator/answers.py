"""Before step 10 opens: a person's step-9 answers are applied and the model is built again from them (02 §9.2
"Answers rebuild the model"; 04 step 9 gate; owner choice 2026-10-22: step 8 re-runs with `rerun_reason =
answers_applied`; owner Q3b Decision 1: then a second 8a round over payments still unmatched).

The engine calls `before_step10` each tick while step 10 is locked and steps 8, 8a and 9 are done. It returns True
while something is still moving (step 10 stays locked):

    1. the answers changed since they were last applied -> pg.compute.match_answers.apply; when the model must
       change, step 8 runs again (both engines, gate G8's checks, step 8's compute check on version N+1)
    2. step 8 has built that version -> the payments that are unmatched in it and that no 8a round has served go to
       a second 8a round (the 8a row runs again, serving only them); none -> nothing to do
    3. otherwise step 10 opens.

Only matching questions change figures today (questions from other steps carry no registered effect, 04 §11.3:
effect "no figure yet"); their answers are recorded where they were asked.
"""

from __future__ import annotations

from pathlib import Path

from pg.core import canonical


def _job_dir(conn, job_id: str) -> Path | None:
    from pg.efm.verify import job_dir_of
    try:
        jd = job_dir_of(conn, job_id)
    except Exception:                                   # a job with no files folder (no locked model)
        return None
    return jd if any((jd / "step8" / "efm").glob("v*/engine_payload.json")) else None


def _answers_key(conn, job_id: str, steps: dict) -> str:
    """The answers and the labels they rest on: a label change (decision 9, steps 7-8 run again) applies them again."""
    from services.orchestrator.reruns import passed_at
    rows = conn.execute("""SELECT id::text, status, coalesce(answer, '') FROM questions WHERE job_id = %s
                           AND fork_key LIKE '8a:record:%%' AND status IN ('answered', 'assumed')
                           ORDER BY id""", (job_id,)).fetchall()
    t7 = passed_at(conn, steps["7"]) if "7" in steps else None
    return canonical.sha256_hex(canonical.dumps([[list(r) for r in rows], t7.isoformat() if t7 else ""]))


def reopen_for_late_answers(conn, job: dict, steps: dict) -> bool:
    """A matching answer that came after step 10 opened (since 2026-10-29 step 10 follows 8a, and step 9 asks beside
    it): step 10 and every later step that ran go back (rerun_reason answers_applied), step 10 locks again, and
    `before_step10` applies the answers as it does before a first opening. Until sign-off (decision 9)."""
    from services.orchestrator import engine
    from services.orchestrator.rerun import mark_stale
    s10 = steps.get("10")
    if s10 is None or s10["status"] == "locked" or job["status"] in ("approved", "shipping", "delivered"):
        return False
    jd = _job_dir(conn, job["id"])
    if jd is None:
        return False
    from pg.compute import match_answers
    path = jd.joinpath(*match_answers.RECORD)
    record = canonical.read(path) if path.exists() else {}
    if record.get("answers_key") == _answers_key(conn, job["id"], steps):
        return False
    mark_stale(conn, job["id"], from_step="10", reason="answers_applied")
    conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_step_id = %s AND status = 'queued'", (s10["id"],))
    engine._set(conn, job, s10, "locked", "a matching answer came after the analysis opened: it is applied first",
                rerun_reason="answers_applied")
    return True


def _served(conn, job_id: str) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT receipt_record_id FROM match_proposals WHERE job_id = %s",
                                       (job_id,))}


def before_step10(conn, job: dict, steps: dict) -> bool:
    from pg.compute import match_answers
    from pg.compute.match_check import load_book
    from services.orchestrator.engine import rerun
    jd = _job_dir(conn, job["id"])
    if jd is None:
        return False
    path = jd.joinpath(*match_answers.RECORD)
    record = canonical.read(path) if path.exists() else {}
    key = _answers_key(conn, job["id"], steps)
    if record.get("answers_key") != key:
        out = match_answers.apply(conn, job["id"], jd)
        record = dict(canonical.read(path), answers_key=key, state="rebuilding" if out["changed"] else "applied")
        canonical.write(path, record)
        if out["changed"]:
            rerun(conn, job, steps["8"], "answers_applied")
            return True
        return False
    if record.get("state") == "rebuilding":            # step 8 built the version from the answers (it is done)
        book = load_book(jd)
        second = sorted(r for r in book.matching["unmatched_receipts"]
                        if r in book.records and r not in _served(conn, job["id"]))
        canonical.write(path, dict(record, state="rebuilt", second_round=second))
        if second:
            rerun(conn, job, steps["8a"], "answers_applied")
            return True
    return False
