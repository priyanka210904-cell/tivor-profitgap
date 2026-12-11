"""AT-2.4: the audit chain verifies, and editing one row makes `ops/audit/verify.py` fail and name that row
(08 Phase 2; 02 §8, A-10; 07 §7.3).

The audit table is shared by every test and every agent, so these tests never leave a change behind: the
synthetic rows are real appends (append-only, they stay), and every tamper happens inside a transaction that is
rolled back, with the verify run inside that same transaction (the "copy" of AT-2.4).
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from ops.audit.verify import verify_chain
from pg.audit import append
from pg.db.connect import connect

REPO_ROOT = Path(__file__).resolve().parents[4]


def _append_synthetic(n: int = 3) -> tuple[str, list[int]]:
    """Commit n synthetic audit rows for one made-up job; returns (job_id, their seqs)."""
    job_id = str(uuid.uuid4())
    with connect() as conn:
        seqs = [append(conn, actor_kind="system", channel="system", action="test.audit_verify", outcome="ok",
                       job_id=job_id, reason=f"synthetic row {i}") for i in range(n)]
    return job_id, seqs


def _tamper_session(conn) -> None:
    """Switch off ordinary triggers for this transaction only (superuser), as an attacker with owner rights would."""
    conn.execute("SET LOCAL session_replication_role = replica")


def test_untampered_chain_verifies_ok():
    _, seqs = _append_synthetic()
    with connect() as conn:
        result = verify_chain(conn)
    assert result.ok, result.first_break
    assert result.rows >= len(seqs)
    assert result.last_seq >= seqs[-1]


def test_edited_row_is_named():
    _, seqs = _append_synthetic()
    target = seqs[1]
    with connect() as conn:
        _tamper_session(conn)
        changed = conn.execute("UPDATE audit_events SET reason = 'edited later' WHERE seq = %s", (target,)).rowcount
        assert changed == 1
        result = verify_chain(conn)
        conn.rollback()
    assert not result.ok
    assert result.first_break.seq == target
    assert "changed" in result.first_break.problem
    with connect() as conn:                                  # the rollback left the shared chain intact
        assert verify_chain(conn, from_seq=seqs[0]).ok


def test_edited_row_hash_is_named():
    _, seqs = _append_synthetic()
    target = seqs[1]
    with connect() as conn:
        _tamper_session(conn)
        conn.execute("UPDATE audit_events SET row_hash = sha256(row_hash) WHERE seq = %s", (target,))
        result = verify_chain(conn)
        conn.rollback()
    assert not result.ok
    assert result.first_break.seq == target


def test_deleted_row_is_named():
    _, seqs = _append_synthetic()
    target = seqs[1]
    with connect() as conn:
        _tamper_session(conn)
        conn.execute("DELETE FROM audit_events WHERE seq = %s", (target,))
        result = verify_chain(conn)
        conn.rollback()
    assert not result.ok
    assert result.first_break.seq == target
    assert "missing" in result.first_break.problem


def test_anchor_mismatch_is_reported():
    _, seqs = _append_synthetic()
    with connect() as conn:
        conn.execute("INSERT INTO audit_anchors (up_to_seq, head_hash, r2_key) VALUES (%s, %s, 'test/not-a-real-key')",
                     (seqs[0], b"\x01" * 32))
        result = verify_chain(conn, from_seq=seqs[0])
        conn.rollback()
    assert not result.ok
    assert result.first_break.seq == seqs[0]
    assert "anchor" in result.first_break.problem


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run([sys.executable, "-m", "ops.audit.verify", *args], cwd=REPO_ROOT, env=env,
                          capture_output=True, text=True, timeout=300)


def test_cli_prints_ok_with_row_count():
    _, seqs = _append_synthetic()
    proc = _run_cli("--from-seq", str(seqs[0]))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.startswith("OK")
    assert "rows" in proc.stdout


@pytest.mark.parametrize("bad", ["0", "abc"])
def test_cli_refuses_bad_start(bad):
    proc = _run_cli("--from-seq", bad)
    assert proc.returncode == 2
