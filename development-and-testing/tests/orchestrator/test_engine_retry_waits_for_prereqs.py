"""W6, stages lock in order: a person's "Try again" never starts a try while a step before it is not done.

Found on job J-2026-AFD31D (2026-11-12): steps 6 and 7 were stale after a late file; the person sent step 8 back;
the engine started step 8's try two seconds later, on inputs that were still changing, and it failed at once on
inputs_unchanged, using up a try. The unlock pass already waited for earlier steps; starting a `retrying` (or
`ready`) row did not. The engine's own fake steps and rerun.mark_stale (the call a late file makes).
"""

from __future__ import annotations

from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine, rerun
from tests.orchestrator.test_engine import FakeStep, _cancel_test_jobs, _defs, _new_job, _run, _steps  # noqa: F401


def _escalation(job: str) -> str:
    with connect() as conn:
        return str(conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL",
                                (job,)).fetchone()[0])


def test_a_sent_back_step_waits_until_the_steps_before_it_pass_again() -> None:
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    s7 = FakeStep("7", ["pass"])
    s8 = FakeStep("8", ["fail:a", "pass"])
    defs = _defs(s7=s7, s8=s8)
    _run(job, defs)
    assert _steps(job)["8"][0] == "escalated" and s8.calls == 1

    s7.script = ["person"]                            # step 7 will wait for a person when it runs again
    with connect() as conn:                           # a late file passed step 5: 6 onward re-run (8 keeps its card)
        rerun.mark_stale(conn, job, from_step="6", reason="late_file")
        engine.decide_escalation(conn, _escalation(job), decided_by=mock.ANALYST_ID, kind="send_back", via="web")
    _run(job, defs)
    steps = _steps(job)
    assert steps["7"][0] == "waiting_person"
    assert steps["8"][0] == "retrying" and s8.calls == 1     # did not start: step 7 is not done

    s7.script = ["pass"]                              # the person answers; step 7 passes
    _run(job, defs)
    steps = _steps(job)
    assert steps["7"][0] == "passed"
    assert steps["8"][0] == "passed" and s8.calls == 2       # now its try ran, on the new inputs
