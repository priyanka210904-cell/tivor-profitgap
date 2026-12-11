"""The engine loop: one job that fails never stops the other jobs (found 2026-11-05: a test job whose data folder
was gone crashed every pass, so no other job ever moved)."""

from __future__ import annotations

from contextlib import contextmanager

from services.orchestrator import main


class _Conn:
    def execute(self, *_a, **_k):
        return self

    def fetchone(self):
        return (1,)                       # every job already has its step rows


@contextmanager
def _connect(*_a, **_k):
    yield _Conn()


def test_a_failing_job_is_skipped_and_the_next_job_still_ticks(monkeypatch, caplog):
    ticked: list[str] = []

    def tick(_conn, job_id):
        ticked.append(job_id)
        if job_id == "bad":
            raise FileNotFoundError("data/jobs/bad/job.json")
        return False

    monkeypatch.setattr(main, "connect", _connect)
    monkeypatch.setattr(main, "active_jobs", lambda _conn: ["bad", "good"])
    monkeypatch.setattr(main.monitor, "run_once", lambda _conn: None)
    monkeypatch.setattr(main.engine, "tick", tick)
    assert main.tick_all() == 2
    assert ticked == ["bad", "good"]
    assert any("bad" in r.getMessage() for r in caplog.records)      # the failure is logged with its job
