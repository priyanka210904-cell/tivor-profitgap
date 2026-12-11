"""Stage lock at claim time (03 §5.4 rule 9, 02 §10.2 row 9; PROGRESS D16): analysis work (step 10 `analyse` /
`analyse_blind`) is claimed only while the analysis input gate still admits the task's exact model version.
The gate runs again at the claim (pg.analysis.input_gate.require_admitted); a version that is no longer admitted
is refused with REFUSED_STAGE_LOCKED and the task stays queued. Synthetic data only.
"""

from __future__ import annotations

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator.queue import post_task
from services.orchestrator.queue.claim import Claimer, claim
from tests.analysis.conftest import (build_world, database, metrics_registry, remove_world,  # noqa: F401
                                     storage_dir)


@pytest.fixture()
def world(database, storage_dir, metrics_registry):
    with connect() as conn:
        w = build_world(conn)
        conn.execute("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
                        VALUES (%s, now(), 'web_heartbeat')""", (w.owner_id,))
    yield w
    with connect() as conn:
        conn.execute("DELETE FROM leases WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", (w.job_id,))
        conn.execute("DELETE FROM work_sessions WHERE user_id = %s", (w.owner_id,))
        conn.execute("DELETE FROM presence WHERE user_id = %s", (w.owner_id,))
        remove_world(conn, w)


def _post(w, kind: str = "analyse") -> str:
    with connect() as conn:
        return post_task(conn, job_id=w.job_id, step_no=10, kind=kind, role_class="worker", vendor_required="claude",
                         input_slice_ids=[], prompt_id=kind, prompt_version="v2", schema_id="analyst_tree",
                         schema_version="v2", model_tier="judgment", priority=100, efm_version=1)


def _claim(w, task_id: str) -> dict:
    who = Claimer(user_id=w.owner_id, roles=("analyst",), vendor="claude", oauth_client_id="claude-code-dev",
                  plan_tag="business_verified", client_ids=(w.client_id,))
    with connect() as conn:
        session = conn.execute("""INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary,
                                                             expires_at)
                                  VALUES (%s, 'claude-code-dev', 'claude', 'claude_code', 'test-canary-1',
                                          now() + interval '2 hours') RETURNING id""", (w.owner_id,)).fetchone()[0]
    with connect() as conn:
        return claim(conn, who, session, task_id=task_id)


def _supersede(w) -> None:
    """A newer model version appears: version 1 is no longer the one analysis may read."""
    with connect() as conn:
        conn.execute("""INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key,
                                                  engine_py_sha, engine_sql_sha, engines_equal, xtests_passed,
                                                  registry_sha)
                        SELECT job_id, client_id, 2, fact_store_id, sha256, r2_key, engine_py_sha, engine_sql_sha,
                               true, true, registry_sha FROM efm_versions WHERE id = %s""", (w.model_id,))


def _status(task_id: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task_id,)).fetchone()[0]


def test_admitted_version_can_be_claimed(world):
    task = _post(world)
    assert _claim(world, task)["task_id"] == task
    assert _status(task) == "claimed"


@pytest.mark.parametrize("kind", ["analyse", "analyse_blind"])
def test_version_no_longer_admitted_is_refused_at_claim(world, kind):
    task = _post(world, kind)
    _supersede(world)
    with pytest.raises(TivorError) as err:
        _claim(world, task)
    assert err.value.reason == "REFUSED_STAGE_LOCKED"
    assert _status(task) == "queued"
    with connect() as conn:                       # the claim-time decision is on record
        assert conn.execute("""SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'gate.decide'""",
                            (world.job_id,)).fetchone()[0] >= 2
        assert conn.execute("SELECT count(*) FROM leases WHERE task_id = %s", (task,)).fetchone()[0] == 0
