"""The analysis input gate reads step 8's check from its latest run (pg.db.queries.analysis_input_gate.latest_step_gate).

A re-run starts a step's try count again (CLAUDE.md §9.2 item 93). On job J-2026-AFD31D step 8 had passed on try 4
of its first run and then on try 1 of a re-run; the gate picked the highest attempt (the old try 4), compared it with
the step's attempt 1 and blocked analysis with "Step 8's latest check is not for its latest attempt".
"""

from __future__ import annotations

from pg.db.connect import connect
from pg.db.queries.analysis_input_gate import latest_step_gate
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)


def _step8(conn, job_id) -> str:
    return conn.execute(
        """INSERT INTO job_steps (job_id, client_id, step_no, status, attempt, max_attempts, run)
           SELECT id, client_id, 8, 'passed', 1, 1, 1 FROM jobs WHERE id = %s RETURNING id::text""",
        (job_id,)).fetchone()[0]


def _gate(conn, step_id, *, run, attempt, passed) -> str:
    return conn.execute(
        """INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version, run, decided_at)
           VALUES (%s, %s, %s, '[{"check_id": "x", "pass": true}]'::jsonb, 'test', %s,
                   now() - make_interval(mins => %s)) RETURNING id::text""",
        (step_id, attempt, passed, run, 10 - run * 5)).fetchone()[0]


def test_the_latest_run_is_read_not_the_highest_attempt(person) -> None:  # noqa: F811
    _, job_id = person
    with connect() as conn:
        step = _step8(conn, job_id)
        _gate(conn, step, run=0, attempt=4, passed=True)          # the first run passed on try 4
        new = _gate(conn, step, run=1, attempt=1, passed=True)    # the re-run passed on try 1
        got = latest_step_gate(conn, step)
    assert (got["id"], got["attempt"]) == (new, 1)


def test_within_one_run_the_highest_attempt_is_read(person) -> None:  # noqa: F811
    _, job_id = person
    with connect() as conn:
        step = _step8(conn, job_id)
        _gate(conn, step, run=1, attempt=1, passed=False)
        two = _gate(conn, step, run=1, attempt=2, passed=True)
        assert latest_step_gate(conn, step)["id"] == two
