"""S4: the audit log is append-only in the database itself (db/migrations/0008_audit_role.sql; 02 §5.3, §8;
07 §7.3 "INSERT only; no UPDATE/DELETE").

Every write attempt runs inside a transaction that is rolled back, so the shared chain is never changed.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest

from pg.audit import append
from pg.db.connect import connect

SERVICE_ROLES = ("tivor_api", "tivor_mcp", "tivor_worker", "tivor_orch", "tivor_conn", "tivor_retention",
                 "tivor_audit_reader")
AUDIT_TABLES = ("audit_events", "audit_events_default")


def _one_seq() -> int:
    with connect() as conn:
        return append(conn, actor_kind="system", channel="system", action="test.audit_append_only", outcome="ok",
                      job_id=str(uuid.uuid4()))


@pytest.mark.parametrize("role", SERVICE_ROLES)
@pytest.mark.parametrize("table", AUDIT_TABLES)
def test_no_service_role_may_change_or_empty_audit_rows(role, table):
    with connect() as conn:
        for privilege in ("UPDATE", "DELETE", "TRUNCATE"):
            assert not conn.execute("SELECT has_table_privilege(%s, %s, %s)", (role, table, privilege)).fetchone()[0], \
                f"{role} has {privilege} on {table}"


@pytest.mark.parametrize("statement", [
    "UPDATE audit_events SET reason = 'edited' WHERE seq = %s",
    "DELETE FROM audit_events WHERE seq = %s",
    "UPDATE audit_events_default SET reason = 'edited' WHERE seq = %s",
    "DELETE FROM audit_events_default WHERE seq = %s",
])
def test_api_role_cannot_update_or_delete(statement):
    seq = _one_seq()
    with connect() as conn:
        conn.execute("SET LOCAL ROLE tivor_api")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement, (seq,))
        conn.rollback()


def test_api_role_cannot_truncate():
    with connect() as conn:
        conn.execute("SET LOCAL ROLE tivor_api")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("TRUNCATE audit_events")
        conn.rollback()


def test_api_role_can_append_and_read():
    """The API appends as tivor_api (services/api/db.py runs SET ROLE tivor_api): it needs SELECT for the chain
    head and INSERT, nothing more."""
    with connect() as conn:
        conn.execute("SET LOCAL ROLE tivor_api")
        seq = append(conn, actor_kind="system", channel="web", action="test.audit_append_only", outcome="ok")
        assert conn.execute("SELECT count(*) FROM audit_events WHERE seq = %s", (seq,)).fetchone()[0] == 1
        conn.rollback()


@pytest.mark.parametrize("statement", [
    "UPDATE audit_events SET reason = 'edited' WHERE seq = %s",
    "DELETE FROM audit_events WHERE seq = %s",
])
def test_even_the_owner_cannot_change_a_row(statement):
    """The trigger holds for the table owner and superusers too (only switching triggers off gets past it, which
    the chain verify then catches)."""
    seq = _one_seq()
    with connect() as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute(statement, (seq,))
        conn.rollback()


@pytest.mark.parametrize("table", AUDIT_TABLES + ("audit_anchors",))
def test_even_the_owner_cannot_truncate(table):
    with connect() as conn:
        conn.execute("SET LOCAL lock_timeout = '10s'")
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute(f"TRUNCATE {table}")
        conn.rollback()


def test_anchors_are_append_only():
    with connect() as conn:
        conn.execute("INSERT INTO audit_anchors (up_to_seq, head_hash, r2_key) VALUES (1, %s, 'test/anchor')",
                     (b"\x00" * 32,))
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("UPDATE audit_anchors SET r2_key = 'edited' WHERE r2_key = 'test/anchor'")
        conn.rollback()
