"""Fixtures for the analysis input gate tests.

The unit and pipeline tests need nothing here. The database tests (test_input_gate_db.py) use `world`: a
synthetic client, job, files, frozen data, step results, locked model and release, written through the real
tables and storage, and removed afterwards. Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from tests.analysis import model_builder as mb

US_LOCALE = '{"decimal":".","grouping":"3-3","date_order":"MDY"}'
ALL_DAY = '{"tz":"UTC","start":"00:00","end":"23:59"}'


@pytest.fixture(scope="session")
def database() -> None:
    from pg.db.connect import ping
    from pg.db.migrate import migrate

    if not ping():
        pytest.fail("No database. Start it with: python app.py db")
    migrate()
    # Seeded too, as the suite-wide `database` does: in a shard these tests can run first, and some of them use
    # the demo client and people (test_partner_submit's `person`, the API's demo sign-ins). Safe to repeat.
    from scripts.seed import seed_database
    from services.mcp.dev_seed import seed_mcp_dev

    seed_database()
    seed_mcp_dev()


@pytest.fixture()
def storage_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    return tmp_path / "files"


@pytest.fixture()
def metrics_registry(tmp_path: Path, monkeypatch) -> Path:
    """The owner-approved registry/metrics.yaml (S-11; the repo's copy is still a draft): the real registry, copied
    with only its status line changed (tests/registry_copy.py, Task G3). Only `status: approved` makes it the
    registry the gate checks ids against."""
    from tests.registry_copy import use_real_registry

    path = use_real_registry(tmp_path, monkeypatch)   # the real registry (Task G3)
    return path


@dataclass
class World:
    job_id: str
    client_id: str
    owner_id: str
    reviewer_id: str
    model_id: str
    fact_store_id: str
    step8_id: str
    model_key: str
    job_code: str
    sha: str


def _user(conn, role: str) -> str:
    email = f"gate-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, 'Gate test person', %s::role_t[], %s::jsonb) RETURNING id""",
                            (f"test-{email}", email, [role], ALL_DAY)).fetchone()[0])


def build_world(conn, doc: dict | None = None) -> World:
    """Every row a passing decision needs, created the way the pipeline would leave them."""
    from pg import storage

    tag = uuid.uuid4().hex[:8].upper()
    owner, reviewer = _user(conn, "analyst"), _user(conn, "reviewer")
    client_id = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                is_synthetic, created_by)
           VALUES (%s, 'Gate test client (synthetic)', 'US', 'wholesale', 'USD', 1, %s::jsonb, true, %s)
           RETURNING id""", (f"C-G{tag}", US_LOCALE, owner)).fetchone()[0])
    job_code = f"J-G{tag}"
    job_id = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot,
                             status, registry_sha)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running', %s) RETURNING id""",
        (client_id, job_code, owner, reviewer, b"synthetic problem", mb.REGISTRY_SHA)).fetchone()[0])
    for year in mb.YEARS:
        first, last = mb.YEAR_DATES[year]
        conn.execute("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256,
                                           size_bytes, period_from, period_to, original_ext, status, via)
                        VALUES (%s, %s, 'export', 'xlsx', %s, %s, 1, %s, %s, '.xlsx', 'checked', 'web')""",
                     (job_id, client_id, b"synthetic name", mb.FILE_SHAS[year], first, last))
    fact_store_id = str(conn.execute(
        """INSERT INTO fact_store_versions (job_id, client_id, version, merkle_root, record_count, totals_enc,
                                            r2_prefix, trace_sample_passed, code_version)
           VALUES (%s, %s, 1, %s, 9, %s, 'facts/fs-1', true, 'test') RETURNING id""",
        (job_id, client_id, mb.MERKLE, b"synthetic totals")).fetchone()[0])
    step_ids = {}
    # 8a (Match review) is before step 10 since 2bca874 (engine PREREQS "10": ["8", "8a"])
    for step_no, sub_step, max_attempts, efm_version in ((6, None, 1, None), (8, None, 1, 1), (8, "a", 3, None),
                                                         (9, None, 3, None)):
        step_ids[f"{step_no}{sub_step or ''}"] = str(conn.execute(
            """INSERT INTO job_steps (job_id, client_id, step_no, sub_step, status, attempt, efm_version, max_attempts)
               VALUES (%s, %s, %s, %s, 'passed', 1, %s, %s) RETURNING id""",
            (job_id, client_id, step_no, sub_step, efm_version, max_attempts)).fetchone()[0])
    step_ids = {int(k) if k.isdigit() else k: v for k, v in step_ids.items()}
    conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
                    VALUES (%s, 1, true, '[{"check_id":"G8-engines","pass":true}]'::jsonb, 'test')""",
                 (step_ids[8],))

    model_key = f"clients/C-G{tag}/jobs/{job_code}/efm/efm-v1.json"
    doc = dict(doc or mb.base_doc(), job_id=job_code)
    doc, raw, sha = mb.seal(doc)
    storage.put_bytes(model_key, raw)
    for key, data in mb.provenance_files(model_key, doc=doc).items():
        storage.put_bytes(key, data)
    model_id = str(conn.execute(
        """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                     engine_sql_sha, engines_equal, xtests_passed, registry_sha)
           VALUES (%s, %s, 1, %s, %s, %s, %s, %s, true, true, %s) RETURNING id""",
        (job_id, client_id, fact_store_id, bytes.fromhex(sha), model_key, b"\x01" * 32, b"\x01" * 32,
         mb.REGISTRY_SHA)).fetchone()[0])
    conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (model_id, job_id))
    release(conn, job_id, client_id, model_id, sha, reviewer)
    return World(job_id, client_id, owner, reviewer, model_id, fact_store_id, step_ids[8], model_key, job_code, sha)


def release(conn, job_id: str, client_id: str, model_id: str, sha: str, user_id: str) -> None:
    """What the (future) release action records: the decision and its audit row (action 'model.release')."""
    from pg.audit import append

    conn.execute("""INSERT INTO human_decisions (job_id, kind, payload_enc, decided_by, via, efm_version_id)
                    VALUES (%s, 'release_for_analysis', %s, %s, 'web', %s)""",
                 (job_id, hashlib.sha256(sha.encode()).digest(), user_id, model_id))
    append(conn, actor_kind="person", channel="web", action="model.release", outcome="ok", user_id=user_id,
           job_id=job_id, client_id=client_id, output_sha256=bytes.fromhex(sha))


def remove_world(conn, w: World) -> None:
    """Delete every row of the world (DELETE stays allowed on the locked tables, for retention)."""
    j = (w.job_id,)
    conn.execute("DELETE FROM metric_results WHERE run_id IN (SELECT id FROM metric_runs WHERE job_id = %s)", j)
    conn.execute("DELETE FROM metric_runs WHERE job_id = %s", j)
    conn.execute("""DELETE FROM slice_serves WHERE lease_id IN (SELECT l.id FROM leases l JOIN tasks t ON t.id = l.task_id
                                                                WHERE t.job_id = %s)""", j)
    conn.execute("DELETE FROM submissions WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", j)
    conn.execute("DELETE FROM leases WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", j)
    conn.execute("DELETE FROM tasks WHERE job_id = %s", j)
    conn.execute("DELETE FROM slices WHERE job_id = %s", j)
    conn.execute("DELETE FROM job_areas WHERE job_id = %s", j)
    conn.execute("DELETE FROM gate_results WHERE job_step_id IN (SELECT id FROM job_steps WHERE job_id = %s)", j)
    conn.execute("DELETE FROM human_decisions WHERE job_id = %s", j)
    conn.execute("DELETE FROM escalations WHERE job_id = %s", j)
    conn.execute("DELETE FROM questions WHERE job_id = %s", j)
    conn.execute("DELETE FROM job_steps WHERE job_id = %s", j)
    conn.execute("UPDATE jobs SET current_efm_id = NULL WHERE id = %s", j)
    conn.execute("DELETE FROM efm_versions WHERE job_id = %s", j)
    conn.execute("DELETE FROM fact_store_versions WHERE job_id = %s", j)
    conn.execute("DELETE FROM files WHERE job_id = %s", j)
    conn.execute("DELETE FROM jobs WHERE id = %s", j)
    conn.execute("DELETE FROM client_members WHERE client_id = %s", (w.client_id,))
    conn.execute("DELETE FROM client_keys WHERE client_id = %s", (w.client_id,))   # made by encrypting (S3, sealed)
    conn.execute("DELETE FROM clients WHERE id = %s", (w.client_id,))
    conn.execute("DELETE FROM work_sessions WHERE user_id = ANY(%s::uuid[])", ([w.owner_id, w.reviewer_id],))
    conn.execute("DELETE FROM users WHERE id = ANY(%s::uuid[])", ([w.owner_id, w.reviewer_id],))


@pytest.fixture()
def world(database, storage_dir, metrics_registry) -> Iterator[World]:
    from pg.db.connect import connect

    with connect() as conn:
        w = build_world(conn)
    yield w
    with connect() as conn:
        remove_world(conn, w)
