"""Migration 0037 (quarterly re-check, slice 0): the re-check link, the three tables, row-level security, and the
rules the database itself holds (a not-comparable row has a reason and no direction; both engines agreed)."""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest

pytestmark = pytest.mark.usefixtures("database")


@pytest.fixture
def conn():
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()


def test_jobs_have_the_recheck_link(conn):
    row = conn.execute("SELECT data_type, is_nullable FROM information_schema.columns "
                       "WHERE table_name = 'jobs' AND column_name = 'recheck_of_job_id'").fetchone()
    assert row == ("uuid", "YES")


@pytest.mark.parametrize("table", ["rediag_plans", "rediag_diffs", "rediag_restatements"])
def test_tables_have_forced_row_level_security(conn, table):
    assert conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = %s",
                        (table,)).fetchone() == (True, True)


def _diff(conn, **over):
    values = dict(client_id=uuid.uuid4(), job_id=uuid.uuid4(), baseline_job_id=uuid.uuid4(),
                  efm_sha256_before=b"\x01" * 32, efm_sha256_after=b"\x02" * 32, metric_id="sales", view="quarter",
                  period_before="FY26-27Q1", period_after="FY26-27Q2", basis_before="{}", basis_after="{}",
                  comparable=False, not_comparable_reason=None, direction="improved", engines_equal=True,
                  rule_version="rediagnosis@1")
    values.update(over)
    cols = ", ".join(values)
    conn.execute(f"INSERT INTO rediag_diffs ({cols}) VALUES ({', '.join(['%s'] * len(values))})",
                 list(values.values()))


def test_a_not_comparable_row_needs_a_reason_and_no_direction(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _diff(conn)                                   # checks run before the foreign keys


def test_a_row_the_engines_disagreed_on_cannot_be_stored(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        _diff(conn, engines_equal=False, not_comparable_reason="definition changed", direction=None)


def test_a_job_cannot_recheck_itself(conn):
    job = conn.execute("SELECT id FROM jobs LIMIT 1").fetchone()
    if job is None:
        pytest.skip("no job in the test database")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE jobs SET recheck_of_job_id = id WHERE id = %s", job)
