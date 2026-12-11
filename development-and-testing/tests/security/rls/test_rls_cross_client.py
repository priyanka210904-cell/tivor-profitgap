"""AT-2.1 (06-TESTING rls/cross-client; 02 §5.3; CLAUDE.md S3, §9.2 item 26).

Row-level security through the API's own connection (`services.api.db.rls_connection`): Postgres itself refuses a
row of a client the person may not see, even if API code has a bug.

Two synthetic clients A and B, four synthetic people:
  admin            role admin, member of nothing          -> sees A and B always
  member_a         role analyst, member of A only          -> members_only: sees A only
  outsider         role analyst, member of nothing         -> members_only: sees nothing; all_team: sees A and B
  builder          role builder only                       -> never sees a client (02 §5.3 builders)

Every row made here is synthetic (is_synthetic = true, codes start with RLS-) and removed at the end. Audit rows
cannot be removed (append-only by design); they carry ids only.
"""

from __future__ import annotations

import json
import secrets
import uuid

import psycopg
import pytest

from pg.db.connect import connect
from services.api.db import rls_connection

WORKING_HOURS = json.dumps({"tz": "UTC", "start": "07:00", "end": "21:00"})
US_LOCALE = json.dumps({"decimal": ".", "grouping": "3-3", "date_order": "MDY"})

# The CI RLS test exempts audit_events BY NAME and only it (02 §5.3): it is readable only through the audit
# reader role and the admin audit views.
RLS_EXEMPT = {"audit_events"}


# ---------------------------------------------------------------- fixtures

def _set_visibility(value: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT value #>> '{}' FROM settings WHERE key = 'client_visibility'").fetchone()
        conn.execute(
            """INSERT INTO settings (key, value) VALUES ('client_visibility', to_jsonb(%s::text))
               ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()""", (value,))
    return row[0] if row else None


@pytest.fixture
def world():
    """Two synthetic clients with one job and one file each, and four synthetic people."""
    tag = secrets.token_hex(4)
    ids = {k: str(uuid.uuid4()) for k in ("admin", "member_a", "outsider", "builder",
                                          "client_a", "client_b", "job_a", "job_b", "file_a", "file_b")}
    people = {"admin": "admin", "member_a": "analyst", "outsider": "analyst", "builder": "builder"}
    with connect() as conn:
        for key, role in people.items():
            conn.execute(
                """INSERT INTO users (id, workos_user_id, email, display_name, roles, working_hours)
                   VALUES (%s, %s, %s, %s, ARRAY[%s]::role_t[], %s::jsonb)""",
                (ids[key], f"rls-test-{tag}-{key}", f"rls-{tag}-{key}@example.test", f"RLS test {key}", role,
                 WORKING_HOURS))
        for side in ("a", "b"):
            conn.execute(
                """INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month, locale,
                                        is_synthetic, created_by)
                   VALUES (%s, %s, %s, 'US', 'generic', 'USD', 1, %s::jsonb, true, %s)""",
                (ids[f"client_{side}"], f"RLS-{tag}-{side.upper()}", f"Synthetic RLS client {side.upper()}",
                 US_LOCALE, ids["admin"]))
            conn.execute(
                """INSERT INTO jobs (id, client_id, code, owner_id) VALUES (%s, %s, %s, %s)""",
                (ids[f"job_{side}"], ids[f"client_{side}"], f"RLS-{tag}-J{side.upper()}", ids["admin"]))
            conn.execute(
                """INSERT INTO files (id, job_id, client_id, source_type, original_name_enc, sha256, size_bytes,
                                      original_ext, via, uploaded_by)
                   VALUES (%s, %s, %s, 'export', %s, %s, 1, '.csv', 'web', %s)""",
                (ids[f"file_{side}"], ids[f"job_{side}"], ids[f"client_{side}"], secrets.token_bytes(16),
                 secrets.token_bytes(32), ids["admin"]))
        conn.execute("INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)",
                     (ids["client_a"], ids["member_a"], ids["admin"]))
    yield ids
    with connect() as conn:
        clients = [ids["client_a"], ids["client_b"]]
        conn.execute("DELETE FROM files WHERE client_id = ANY(%s::uuid[])", (clients,))
        conn.execute("DELETE FROM jobs WHERE client_id = ANY(%s::uuid[])", (clients,))
        conn.execute("DELETE FROM client_members WHERE client_id = ANY(%s::uuid[])", (clients,))
        conn.execute("DELETE FROM clients WHERE id = ANY(%s::uuid[])", (clients,))
        conn.execute("DELETE FROM users WHERE id = ANY(%s::uuid[])",
                     ([ids[k] for k in people],))


@pytest.fixture
def members_only():
    before = _set_visibility("members_only")
    try:
        yield
    finally:
        _set_visibility(before or "all_team")


@pytest.fixture
def all_team():
    before = _set_visibility("all_team")
    try:
        yield
    finally:
        _set_visibility(before or "all_team")


def _visible(user_id: str, ids: dict) -> dict[str, set[str]]:
    """Which of the two synthetic clients' rows the person sees in clients, jobs and files."""
    both = [ids["client_a"], ids["client_b"]]
    with rls_connection(user_id) as conn:
        return {
            "clients": {str(r[0]) for r in conn.execute(
                "SELECT id FROM clients WHERE id = ANY(%s::uuid[])", (both,))},
            "jobs": {str(r[0]) for r in conn.execute(
                "SELECT client_id FROM jobs WHERE client_id = ANY(%s::uuid[])", (both,))},
            "files": {str(r[0]) for r in conn.execute(
                "SELECT client_id FROM files WHERE client_id = ANY(%s::uuid[])", (both,))},
        }


# ---------------------------------------------------------------- the connection itself

def test_rls_connection_runs_as_tivor_api_with_user_id(world):
    with rls_connection(world["member_a"]) as conn:
        role, user_id, client_id = conn.execute(
            "SELECT current_user, current_setting('app.user_id', true), current_setting('app.client_id', true)"
        ).fetchone()
    assert role == "tivor_api"
    assert user_id == world["member_a"]
    assert not client_id          # the API never acts as a worker for one client (02 §5.3 (d))


def test_rls_connection_commits_on_success_and_rolls_back_on_error(world):
    note = f"rls-{secrets.token_hex(4)}"
    with rls_connection(world["admin"]) as conn:
        conn.execute("UPDATE clients SET industry_note = %s WHERE id = %s", (note, world["client_a"]))
    with pytest.raises(RuntimeError):
        with rls_connection(world["admin"]) as conn:
            conn.execute("UPDATE clients SET industry_note = 'rolled-back' WHERE id = %s", (world["client_a"],))
            raise RuntimeError("boom")
    with connect() as conn:
        assert conn.execute("SELECT industry_note FROM clients WHERE id = %s",
                            (world["client_a"],)).fetchone()[0] == note


def test_commit_or_rollback_inside_the_block_keeps_row_level_security(world):
    """A refusal commits its audit row mid-request, and error handling may roll back: neither may drop the
    connection back to the login role (which bypasses row-level security)."""
    with rls_connection(world["member_a"]) as conn:
        conn.commit()
        assert conn.execute("SELECT current_user, current_setting('app.user_id', true)").fetchone() == (
            "tivor_api", world["member_a"])
        conn.rollback()
        assert conn.execute("SELECT current_user, current_setting('app.user_id', true)").fetchone() == (
            "tivor_api", world["member_a"])


def test_rls_connection_refuses_a_user_id_that_is_not_a_uuid():
    with pytest.raises(ValueError):
        with rls_connection("x' OR true --"):
            pass


def test_connection_is_closed_after_the_block(world):
    with rls_connection(world["member_a"]) as conn:
        pass
    assert conn.closed


# ---------------------------------------------------------------- members_only

def test_members_only_non_member_sees_zero_rows_of_client_b(world, members_only):
    seen = _visible(world["member_a"], world)
    assert seen == {"clients": {world["client_a"]}, "jobs": {world["client_a"]}, "files": {world["client_a"]}}


def test_members_only_outsider_sees_nothing(world, members_only):
    assert _visible(world["outsider"], world) == {"clients": set(), "jobs": set(), "files": set()}


def test_members_only_update_of_client_b_affects_zero_rows(world, members_only):
    with rls_connection(world["member_a"]) as conn:
        assert conn.execute("UPDATE clients SET industry_note = 'x' WHERE id = %s",
                            (world["client_b"],)).rowcount == 0
        assert conn.execute("UPDATE jobs SET eta_minutes = 1 WHERE id = %s", (world["job_b"],)).rowcount == 0
        assert conn.execute("UPDATE files SET kind_detected = 'x' WHERE id = %s",
                            (world["file_b"],)).rowcount == 0
        # The same statements on the person's own client do change a row (the test above is not vacuous).
        assert conn.execute("UPDATE jobs SET eta_minutes = 1 WHERE id = %s", (world["job_a"],)).rowcount == 1


def test_members_only_cannot_insert_a_row_into_client_b(world, members_only):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with rls_connection(world["member_a"]) as conn:
            conn.execute("INSERT INTO jobs (client_id, code, owner_id) VALUES (%s, %s, %s)",
                         (world["client_b"], f"RLS-{secrets.token_hex(4)}", world["member_a"]))


def test_members_only_cannot_move_a_row_into_client_b(world, members_only):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with rls_connection(world["member_a"]) as conn:
            conn.execute("UPDATE files SET client_id = %s WHERE id = %s", (world["client_b"], world["file_a"]))


def test_admin_sees_both_clients(world, members_only):
    both = {world["client_a"], world["client_b"]}
    assert _visible(world["admin"], world) == {"clients": both, "jobs": both, "files": both}


def test_builder_only_person_sees_no_client(world, all_team):
    assert _visible(world["builder"], world) == {"clients": set(), "jobs": set(), "files": set()}


def test_unknown_or_missing_user_sees_nothing(world, all_team):
    assert _visible(str(uuid.uuid4()), world) == {"clients": set(), "jobs": set(), "files": set()}


def test_suspended_member_sees_nothing(world, members_only):
    with connect() as conn:
        conn.execute("UPDATE users SET status = 'suspended' WHERE id = %s", (world["member_a"],))
    assert _visible(world["member_a"], world) == {"clients": set(), "jobs": set(), "files": set()}


# ---------------------------------------------------------------- all_team (the default)

def test_all_team_analyst_sees_both_clients(world, all_team):
    both = {world["client_a"], world["client_b"]}
    assert _visible(world["outsider"], world) == {"clients": both, "jobs": both, "files": both}


# ---------------------------------------------------------------- every table (02 §5.3 CI RLS test)

def test_every_client_table_has_row_level_security():
    """Every table with a uuid client_id column (plus clients itself) has RLS on and at least one policy.
    audit_events is the only exemption, by name."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
                      (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid)
                 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
                  AND (c.relname = 'clients' OR EXISTS (
                        SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'client_id'
                           AND NOT a.attisdropped AND a.atttypid = 'uuid'::regtype))""").fetchall()
    names = {r[0] for r in rows}
    assert {"clients", "jobs", "files", "tasks", "job_steps", "questions", "question_options", "approvals",
            "escalations", "client_keys"} <= names
    missing = [r[0] for r in rows if r[0] not in RLS_EXEMPT and not (r[1] and r[2] and r[3] > 0)]
    assert missing == [], f"tables with client_id but no forced row-level security and policy: {missing}"


def test_tables_reached_through_a_parent_are_scoped_too(world, members_only):
    """Tables with no client_id of their own follow their parent row (02 §5.3 list: via jobs, files, tasks)."""
    with connect() as conn:
        conn.execute("INSERT INTO job_areas (job_id, area_key, proposed) VALUES (%s, 'cash', true)",
                     (world["job_b"],))
    try:
        with rls_connection(world["member_a"]) as conn:
            assert conn.execute("SELECT count(*) FROM job_areas WHERE job_id = %s",
                                (world["job_b"],)).fetchone()[0] == 0
        with rls_connection(world["admin"]) as conn:
            assert conn.execute("SELECT count(*) FROM job_areas WHERE job_id = %s",
                                (world["job_b"],)).fetchone()[0] == 1
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM job_areas WHERE job_id = %s", (world["job_b"],))


# ---------------------------------------------------------------- grants

def test_api_role_cannot_change_or_delete_audit_rows(world):
    with rls_connection(world["admin"]) as conn:
        for sql in ("DELETE FROM audit_events WHERE false", "UPDATE audit_events SET reason = reason WHERE false",
                    "DELETE FROM approvals WHERE false", "DELETE FROM client_facts WHERE false"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(sql)


def test_api_role_cannot_read_audit_content(world):
    """audit_events is read only through the audit reader role and the admin audit views (02 §5.3)."""
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with rls_connection(world["admin"]) as conn:
            conn.execute("SELECT action, reason FROM audit_events LIMIT 1")


def test_api_role_cannot_write_gate_results_or_step_status(world):
    """Only code (tivor_orch) writes gate results and changes job_steps.status (02 §5.3)."""
    with rls_connection(world["admin"]) as conn:
        for sql in ("UPDATE job_steps SET status = 'passed' WHERE false",
                    "INSERT INTO gate_results (job_step_id) SELECT NULL WHERE false"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(sql)


def test_api_role_cannot_read_connector_tokens(world):
    """Only tivor_conn may SELECT connector_grants.token_enc (02 §5.3)."""
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with rls_connection(world["admin"]) as conn:
            conn.execute("SELECT token_enc FROM connector_grants LIMIT 1")
    with rls_connection(world["admin"]) as conn:
        conn.execute("SELECT id, client_id, connector, status FROM connector_grants LIMIT 1")


# ---------------------------------------------------------------- refused and logged (S3, S4)

def test_cross_client_attempt_is_refused_and_logged(world, members_only):
    """The API finds no row of client B for this person (RLS), refuses, and writes a refused audit row through the
    same tivor_api connection with services.api.deps.audit (pg.audit.append: chain lock + head read + insert)."""
    from pg.core.errors import TivorError
    from services.api.deps import WebUser, audit

    user = WebUser(user_id=world["member_a"], email="rls@example.test", display_name="RLS test member_a",
                   roles=("analyst",))
    with pytest.raises(TivorError):
        with rls_connection(user.user_id) as conn:
            found = conn.execute("SELECT id FROM jobs WHERE id = %s", (world["job_b"],)).fetchone()
            assert found is None
            audit(conn, user, "jobs.get", "refused", reason="not a member of this client",
                  client_id=world["client_b"], job_id=world["job_b"])
            conn.commit()                       # keep the refusal row; the raise below rolls back the rest
            raise TivorError("not_found", "NOT_FOUND", "We could not find that job.", "Check the link.")

    with connect() as conn:
        row = conn.execute(
            """SELECT outcome::text, action, user_id::text, client_id::text, channel::text, actor_kind::text
                 FROM audit_events WHERE job_id = %s ORDER BY seq DESC LIMIT 1""", (world["job_b"],)).fetchone()
    assert row == ("refused", "jobs.get", world["member_a"], world["client_b"], "web", "person")


def test_audit_chain_stays_linked_after_api_writes(world):
    """A row written by tivor_api links to the previous row's hash exactly like a row written by any service."""
    from services.api.deps import WebUser, audit

    user = WebUser(user_id=world["admin"], email="rls@example.test", display_name="RLS test admin",
                   roles=("admin",))
    with rls_connection(user.user_id) as conn:
        audit(conn, user, "clients.list", "ok", client_id=world["client_a"])
    with connect() as conn:
        mine = conn.execute(
            """SELECT seq, prev_hash FROM audit_events WHERE user_id = %s AND action = 'clients.list'
                ORDER BY seq DESC LIMIT 1""", (world["admin"],)).fetchone()
        before = conn.execute("SELECT row_hash FROM audit_events WHERE seq = %s", (mine[0] - 1,)).fetchone()
    assert before is not None
    assert bytes(mine[1]) == bytes(before[0])
