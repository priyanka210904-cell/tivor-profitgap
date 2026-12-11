"""analysis.release (the job page's "Release for analysis"; step 10's gate A01-A05 and S08; PROGRESS D27, owner OK
2026-11-20): the job page shows the release card while step 10 waits for it; only an active Reviewer or Admin who is
not the job owner may release (W3); the release names the exact version shown; with no approved metric registry the
same click confirms the figure names (S08); afterwards the card is gone and the analysis can start.
Needs DATABASE_URL (TEST_DATABASE_URL). Synthetic data only.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from tests.api.conftest import Api, Person

DEFS = {"10": AnalyseStep()}


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _settle(w) -> None:
    for _ in range(10):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, DEFS):
                return


@pytest.fixture()
def waiting(world):
    """Step 10 waits for the release of version 1 (the world's release removed)."""
    _sql("DELETE FROM human_decisions WHERE job_id = %s AND kind = 'release_for_analysis'", (world.job_id,))
    _sql("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (world.job_id,))
    with connect() as conn:
        engine.start_job(conn, world.job_id)
    _settle(world)
    yield world
    _sql("DELETE FROM idempotency_keys WHERE user_id = ANY(%s::uuid[])", ([world.owner_id, world.reviewer_id],))


@pytest.fixture()
def api():
    from services.api.auth import require_csrf
    from services.api.deps import current_user
    from services.api.main import app

    with TestClient(app, raise_server_exceptions=False) as client:
        yield Api(client)
    app.dependency_overrides.pop(current_user, None)
    app.dependency_overrides.pop(require_csrf, None)


def _person(user_id: str, role: str) -> Person:
    return Person(user_id, f"{user_id}@tivor.local", "Gate test person", (role,))


def test_only_someone_other_than_the_owner_can_release_and_the_card_then_goes(waiting, api):
    w = waiting
    owner, reviewer = _person(w.owner_id, "analyst"), _person(w.reviewer_id, "reviewer")
    got = api.as_(owner).get(f"/api/jobs/{w.job_id}")
    assert got.status_code == 200, got.text
    view = got.json()
    assert view["release"] == {"version": "1", "confirmNames": False, "canRelease": False,
                               "blockedReason": "Someone else must release it. You ran this job."}
    assert not any(n["type"] == "release" for n in view["needs"])
    r = api.as_(owner).post(f"/api/jobs/{w.job_id}/release-for-analysis", {"version": "1"})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_MAKER_CHECKER"

    view = api.as_(reviewer).get(f"/api/jobs/{w.job_id}").json()
    assert view["release"]["canRelease"] is True and any(n["type"] == "release" for n in view["needs"])
    r = api.as_(reviewer).post(f"/api/jobs/{w.job_id}/release-for-analysis", {"version": "2"})
    assert r.status_code == 409 and r.json()["error"]["reason"] == "VERSION_MOVED"     # not the version shown
    r = api.as_(reviewer).post(f"/api/jobs/{w.job_id}/release-for-analysis", {"version": "1"})
    assert r.status_code == 200, r.text
    assert _sql("""SELECT count(*) FROM human_decisions WHERE job_id = %s AND kind = 'release_for_analysis'
                   AND decided_by = %s AND via = 'web'""", (w.job_id, w.reviewer_id))[0][0] == 1
    assert _sql("SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'analysis.release' AND outcome = 'ok'",
                (w.job_id,))[0][0] == 1
    assert api.as_(reviewer).get(f"/api/jobs/{w.job_id}").json()["release"] is None
    _settle(w)
    assert _sql("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 10 AND sub_step IS NULL
                   AND file_id IS NULL AND area_key IS NULL""", (w.job_id,))[0][0] == "waiting_ai"


def test_with_no_approved_registry_the_same_click_confirms_the_figure_names(waiting, api, monkeypatch, tmp_path):
    from pg.analysis.input_gate import evidence

    monkeypatch.setattr(evidence, "METRICS_REGISTRY", tmp_path / "missing.yaml")      # a draft / absent registry
    w = waiting
    reviewer = _person(w.reviewer_id, "reviewer")
    got = api.as_(reviewer).get(f"/api/jobs/{w.job_id}")
    assert got.status_code == 200, got.text
    assert got.json()["release"]["confirmNames"] is True
    r = api.as_(reviewer).post(f"/api/jobs/{w.job_id}/release-for-analysis", {"version": "1"})
    assert r.status_code == 200, r.text
    assert _sql("""SELECT count(*) FROM human_decisions WHERE job_id = %s AND kind = 'confirm_metric_ids'""",
                (w.job_id,))[0][0] == 1
    _settle(w)
    assert _sql("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 10 AND sub_step IS NULL
                   AND file_id IS NULL AND area_key IS NULL""", (w.job_id,))[0][0] == "waiting_ai"
