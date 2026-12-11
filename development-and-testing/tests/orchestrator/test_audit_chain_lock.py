"""The audit chain lock is held for moments, not for a whole tick (02 §8; found in the G-US run of 2026-12-01).

Every row of the audit chain is written under one advisory lock, held until the writing transaction ends. The job
engine's tick is one transaction per pass; it used to write its first audit row early and then keep the lock while it
did slow work (reading and decrypting every file of a step), so every other audit write in the system (each MCP tool
call, each refusal) waited for the whole pass, with no time limit.

1. A tick writes its audit rows at the end, just before it commits (`pg.audit.deferred`): another connection can
   write to the audit log while the tick is busy, and the tick's rows keep their order, their time and the chain.
2. A refused recommendation (`recommend._refuse`) inside a transaction that already holds the lock writes its row in
   that transaction. Before, it opened a second connection and waited for the lock its own transaction held: forever.

Every wait in these tests is bounded (`lock_timeout`, a thread deadline), so a regression fails, never hangs.
Synthetic data only.
"""

from __future__ import annotations

import threading

import psycopg
import pytest

from pg.audit import append, append_now, holds_chain_lock
from pg.db.connect import connect
from services.api import mock
from tests.orchestrator.test_engine import FakeStep, _cancel_test_jobs, _defs, _new_job, _run  # noqa: F401


def _audit(conn, job_id: str) -> list[tuple]:
    return conn.execute("""SELECT seq, action, reason, at, prev_hash, row_hash FROM audit_events
                           WHERE job_id = %s ORDER BY seq""", (job_id,)).fetchall()


def _lock_taken(conn) -> bool:
    """The chain lock itself (02 §8: advisory lock 4242), as pg_locks shows it."""
    return conn.execute("""SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory'
                             AND pid = pg_backend_pid() AND granted AND objid = 4242)""").fetchone()[0]


def _started() -> str:
    from services.orchestrator import engine
    job_id = _new_job()
    with connect() as conn:
        engine.start_job(conn, job_id)
    return job_id


# --- 1. the tick ---------------------------------------------------------------------------------------------------

class BusyStep(FakeStep):
    """Step 0's gate, in the middle of a tick: the step writes its own audit row, then another connection writes one
    (as an MCP tool call would) with a two-second limit on the wait."""

    other: list = []

    def gate(self, ctx):
        append(ctx.conn, actor_kind="code", channel="code", action="test.busy_step", outcome="ok",
               job_id=ctx.job["id"], client_id=ctx.job["client_id"], reason="step 0 is busy")
        try:
            append_now(lock_timeout="2s", actor_kind="code", channel="code", action="test.other_connection",
                       outcome="ok", job_id=ctx.job["id"], client_id=ctx.job["client_id"], reason="during the tick")
            self.other.append("written")
        except psycopg.errors.LockNotAvailable:
            self.other.append("waited for the tick")
        return super().gate(ctx)


def test_another_connection_can_write_to_the_audit_log_during_a_tick() -> None:
    job_id = _started()
    busy = BusyStep("0")
    busy.other = []
    _run(job_id, _defs(s0=busy), ticks=3)
    assert busy.other and set(busy.other) == {"written"}, busy.other
    with connect() as conn:
        rows = _audit(conn, job_id)
    actions = [r[1] for r in rows]
    other = actions.index("test.other_connection")
    assert actions.index("test.busy_step") > other    # the tick's row is written when the tick commits, after it


def test_a_ticks_rows_keep_their_order_time_and_chain() -> None:
    job_id = _started()
    _run(job_id, _defs(), ticks=3)
    with connect() as conn:
        rows = _audit(conn, job_id)
        chain = conn.execute("SELECT seq, prev_hash, row_hash FROM audit_events WHERE seq >= %s ORDER BY seq",
                             (rows[0][0],)).fetchall()
    assert rows and all(r[1].startswith("step.") for r in rows)
    assert [r[0] for r in rows] == sorted(r[0] for r in rows)
    for a, b in zip(chain, chain[1:]):
        assert b[0] == a[0] + 1 and bytes(b[1]) == bytes(a[2])                  # no gap, each row links to the last


def test_deferred_rows_are_written_in_order_at_the_end_with_the_transactions_time() -> None:
    from pg.audit import deferred
    job_id = _new_job(clock=False)
    with connect() as conn:
        started = conn.execute("SELECT now()").fetchone()[0]
        with deferred(conn):
            for n in range(3):
                assert append(conn, actor_kind="code", channel="code", action="test.deferred", outcome="ok",
                              job_id=job_id, client_id=mock.CLIENT_ID, reason=f"row {n}") is None
            assert not _lock_taken(conn)                                         # nothing written yet
            assert holds_chain_lock(conn)              # but the rows count as this transaction's
            append_now(lock_timeout="2s", actor_kind="code", channel="code", action="test.other_connection",
                       outcome="ok", job_id=job_id, client_id=mock.CLIENT_ID, reason="meanwhile")
        assert _lock_taken(conn)                                                 # written at the end, before commit
    with connect() as conn:
        rows = _audit(conn, job_id)
    assert [r[2] for r in rows] == ["meanwhile", "row 0", "row 1", "row 2"]
    assert all(r[3] == started for r in rows if r[1] == "test.deferred")         # each row keeps its time


def test_deferred_rows_are_dropped_with_a_rolled_back_transaction() -> None:
    from pg.audit import deferred
    job_id = _new_job(clock=False)
    with pytest.raises(RuntimeError):
        with connect() as conn:
            with deferred(conn):
                append(conn, actor_kind="code", channel="code", action="test.deferred", outcome="ok",
                       job_id=job_id, client_id=mock.CLIENT_ID, reason="never kept")
                raise RuntimeError("the tick failed")
    with connect() as conn:
        assert [r for r in _audit(conn, job_id) if r[1] == "test.deferred"] == []


def test_a_row_held_inside_a_rolled_back_savepoint_is_never_written() -> None:
    """The tick's steps use savepoints ("half-built inputs never stay behind"): a row they held must go with them."""
    from pg.audit import deferred
    job_id = _new_job(clock=False)
    with connect() as conn:
        with deferred(conn):
            append(conn, actor_kind="code", channel="code", action="test.deferred", outcome="ok",
                   job_id=job_id, client_id=mock.CLIENT_ID, reason="kept")
            with pytest.raises(RuntimeError):
                with conn.transaction():
                    append(conn, actor_kind="code", channel="code", action="test.deferred", outcome="ok",
                           job_id=job_id, client_id=mock.CLIENT_ID, reason="rolled back")
                    raise RuntimeError("half-built inputs")
            append(conn, actor_kind="code", channel="code", action="test.deferred", outcome="ok",
                   job_id=job_id, client_id=mock.CLIENT_ID, reason="kept too", input_sha256="ab" * 32)
    with connect() as conn:
        rows = _audit(conn, job_id)
        sha = conn.execute("SELECT input_sha256 FROM audit_events WHERE job_id = %s AND reason = 'kept too'",
                           (job_id,)).fetchone()[0]
    assert [r[2] for r in rows] == ["kept", "kept too"]
    assert bytes(sha) == bytes.fromhex("ab" * 32)                                # stored exactly as a direct write


def test_a_caller_that_needs_the_rows_number_gets_it_inside_a_deferral() -> None:
    from pg.audit import append_seq, deferred
    job_id = _new_job(clock=False)
    with connect() as conn:
        with deferred(conn):
            append(conn, actor_kind="code", channel="code", action="test.deferred", outcome="ok",
                   job_id=job_id, client_id=mock.CLIENT_ID, reason="queued first")
            seq = append_seq(conn, actor_kind="code", channel="code", action="test.needs_seq", outcome="ok",
                             job_id=job_id, client_id=mock.CLIENT_ID, reason="needs its number")
            assert isinstance(seq, int)
            after = append(conn, actor_kind="code", channel="code", action="test.deferred", outcome="ok",
                           job_id=job_id, client_id=mock.CLIENT_ID, reason="after the number")
            assert isinstance(after, int)                                        # the lock is held now: written at once
        rows = _audit(conn, job_id)
    assert [r[2] for r in rows] == ["queued first", "needs its number", "after the number"]
    assert rows[1][0] == seq


# --- 2. a refused recommendation inside a transaction that holds the lock ----------------------------------------------

def _refused_store(conn, job_id: str, done: list) -> None:
    from pg.core.errors import TivorError
    from pg.prescribe.recommend import store_recommendation
    try:
        store_recommendation(conn, job_id=job_id, efm_version=1, subject_type="not_a_subject",
                             subject_id="00000000-0000-0000-0000-000000000000", options=[],
                             recommended_option_key=None, strength="strong", reasoning_tpl="",
                             counter_evidence_tpl="", would_change_if_tpl="", evidence=[], created_by_rule="r")
    except TivorError as e:
        done.append(e.reason)


def test_a_refused_recommendation_in_a_transaction_holding_the_lock_returns_and_is_recorded() -> None:
    job_id = _new_job(clock=False)
    with connect() as conn:
        append(conn, actor_kind="code", channel="code", action="test.holds_lock", outcome="ok", job_id=job_id,
               client_id=mock.CLIENT_ID, reason="this transaction holds the chain lock")
        assert holds_chain_lock(conn)
        done: list = []
        t = threading.Thread(target=_refused_store, args=(conn, job_id, done), daemon=True)
        t.start()
        t.join(timeout=10)
        stuck = t.is_alive()
        if stuck:
            conn.rollback()                    # frees the lock, so the waiting second connection ends
            t.join(timeout=10)
        assert not stuck, "the refusal waited for the lock its own transaction holds"
        assert done == ["SCHEMA"]
        mine = [r for r in _audit(conn, job_id) if r[1] == "recommendation.store"]
        assert mine and "SCHEMA" in mine[0][2]                                   # written in this transaction


def test_a_refused_recommendation_outside_a_lock_is_kept_even_when_the_caller_rolls_back() -> None:
    job_id = _new_job(clock=False)
    done: list = []
    with connect() as conn:
        _refused_store(conn, job_id, done)
        conn.rollback()
    assert done == ["SCHEMA"]
    with connect() as conn:
        assert [r for r in _audit(conn, job_id) if r[1] == "recommendation.store"]
