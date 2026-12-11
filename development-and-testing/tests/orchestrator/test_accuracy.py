"""The accuracy scoreboard (services/orchestrator/accuracy.py) counts what the engine recorded: first-try passes,
tries to pass and the checks that failed."""

from __future__ import annotations

from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.accuracy import render, scoreboard
from tests.orchestrator.test_engine import FakeStep, _cancel_test_jobs, _defs, _new_job, _run  # noqa: F401


def test_a_step_that_failed_once_then_passed_counts_two_tries_and_its_failed_check():
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job,)).fetchone()[0]
    _run(job, _defs(s2=FakeStep("2", ["fail:planted_check", "pass"])))
    with connect() as conn:
        board = scoreboard(conn, days=1, job=code)
    two = board["steps"]["2"]
    assert (two["rows"], two["first_try"], two["passed"], two["avg_tries"]) == (1, 0, 1, "2.0")
    assert two["top_failures"] == [("planted_check", 1)]
    assert board["steps"]["0"]["first_try_rate"] == "100%"
    text = render(board)
    assert "planted_check (1)" in text and code in text
