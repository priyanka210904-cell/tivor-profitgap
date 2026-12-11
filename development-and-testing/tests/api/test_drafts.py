"""D179: the team's drafts of the playbook and dashboard, shown where the spec puts them (05 §6.4.9 item 5: the job
page's dashboard line from the end of step 12b until approval; 05 §6.6 item 2: the sign-off page's draft links).
Read-only, signed-in team members only, every read audited, never once the job is approved or cancelled.
Synthetic client and made-up file contents."""

from __future__ import annotations

import json
import uuid

import pytest

from pg.db.connect import connect
from pg.storage import put_bytes
from services.api.routes.drafts import DASH, draft_links
from tests.api.conftest import api, audit_rows, new_job, world  # noqa: F401  (the api tests' fixtures)

PDF = b"%PDF-1.7 made-up draft"


def _lock_model(job_id: str) -> None:
    """A locked version (step 6 freeze + step 8 model), as tests/api/test_signoff_step14.py makes it."""
    with connect() as conn:
        client = conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        fs = conn.execute(
            """INSERT INTO fact_store_versions (job_id, client_id, version, merkle_root, record_count, totals_enc,
                                                r2_prefix, code_version)
               VALUES (%s, %s, 1, %s, 0, %s, 'test/', 'test') RETURNING id""",
            (job_id, client, b"\x01" * 32, b"{}")).fetchone()[0]
        efm = conn.execute(
            """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                         engine_sql_sha, engines_equal, xtests_passed, registry_sha)
               VALUES (%s, %s, 1, %s, %s, 'test/efm', %s, %s, true, true, 'test') RETURNING id""",
            (job_id, client, fs, uuid.uuid4().bytes * 2, b"\x02" * 32, b"\x02" * 32)).fetchone()[0]
        conn.execute("UPDATE jobs SET current_efm_id = %s, status = 'running' WHERE id = %s", (efm, job_id))


def _step(job_id: str, sub: str | None, status: str) -> None:
    with connect() as conn:
        client = conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        n = conn.execute("""UPDATE job_steps SET status = %s, started_at = coalesce(started_at, now())
                            WHERE job_id = %s AND step_no = 12 AND sub_step IS NOT DISTINCT FROM %s
                              AND file_id IS NULL AND area_key IS NULL""", (status, job_id, sub)).rowcount
        if n == 0:
            conn.execute("""INSERT INTO job_steps (job_id, client_id, step_no, sub_step, status, started_at, max_attempts)
                            VALUES (%s, %s, 12, %s, %s, now(), 2)""", (job_id, client, sub, status))


def _files(job_id: str) -> None:
    for name in DASH:
        put_bytes(f"jobs/{job_id}/dashboard/v1/out/{name}",
                  json.dumps({"efm_sha256": "ab" * 32, "made_up": name}).encode())
    put_bytes(f"jobs/{job_id}/write/v1/out/playbook.pdf", PDF)


@pytest.fixture
def job(api, world):
    job_id = new_job(api, world)["id"]
    _lock_model(job_id)
    yield job_id
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job_id,))


def _job_view(api, world, job_id: str) -> dict:
    r = api.as_(world.owner).get(f"/api/jobs/{job_id}")
    assert r.status_code == 200, r.text
    body = r.json()
    return body.get("job", body)


def test_no_links_before_step_12b_passes(api, world, job):
    _files(job)
    _step(job, "b", "working")
    with connect() as conn:
        assert draft_links(conn, job, "running") == {"dashboardPath": None, "playbookPdfUrl": None}
    assert _job_view(api, world, job)["dashboardEdit"] is None


def test_the_job_page_line_and_the_signoff_links_appear_once_12_and_12b_passed(api, world, job):
    _files(job)
    _step(job, None, "passed")
    _step(job, "b", "passed")
    with connect() as conn:
        assert draft_links(conn, job, "running") == {"dashboardPath": f"/draft/{job}",
                                                     "playbookPdfUrl": f"/api/jobs/{job}/draft/playbook.pdf"}
    line = _job_view(api, world, job)["dashboardEdit"]
    assert line == {"available": True, "canEdit": False, "changes": "", "href": f"/draft/{job}"}
    view = api.as_(world.reviewer).get(f"/api/jobs/{job}/signoff")
    assert view.status_code == 200, view.text
    assert view.json()["dashboardDraftPath"] == f"/draft/{job}"
    assert view.json()["playbookDraftUrl"] == f"/api/jobs/{job}/draft/playbook.pdf"


def test_a_passed_step_without_its_files_shows_no_link(api, world, job):
    _step(job, None, "passed")
    _step(job, "b", "passed")
    with connect() as conn:
        assert draft_links(conn, job, "running") == {"dashboardPath": None, "playbookPdfUrl": None}


@pytest.mark.parametrize("status", ["approved", "shipping", "delivered", "cancelled"])
def test_no_draft_links_once_the_job_is_approved_or_closed(api, world, job, status):
    _files(job)
    _step(job, None, "passed")
    _step(job, "b", "passed")
    with connect() as conn:
        assert draft_links(conn, job, status) == {"dashboardPath": None, "playbookPdfUrl": None}


def test_the_draft_files_are_served_marked_not_approved_and_audited(api, world, job):
    _files(job)
    a = api.as_(world.owner)
    man = a.get(f"/api/jobs/{job}/draft/dashboard")
    assert man.status_code == 200, man.text
    assert man.headers["X-Tivor-Draft"] == "not approved"
    body = man.json()
    assert body["draft"] is True and set(body["files"]) == set(DASH)
    assert body["files"]["data.json"]["href"] == f"/api/jobs/{job}/draft/dashboard/data.json"
    data = a.get(f"/api/jobs/{job}/draft/dashboard/data.json")
    assert data.status_code == 200 and data.json()["made_up"] == "data.json"
    pdf = a.get(f"/api/jobs/{job}/draft/playbook.pdf")
    assert pdf.status_code == 200 and pdf.content == PDF
    assert pdf.headers["X-Tivor-Draft"] == "not approved" and "DRAFT-playbook.pdf" in pdf.headers["Content-Disposition"]
    assert len(audit_rows(world.owner.id, "drafts.get")) >= 3


def test_unknown_names_and_missing_files_are_refused(api, world, job):
    a = api.as_(world.owner)
    assert a.get(f"/api/jobs/{job}/draft/dashboard/secrets.json").status_code == 404
    assert a.get(f"/api/jobs/{job}/draft/playbook.exe").status_code == 404
    assert a.get(f"/api/jobs/{job}/draft/dashboard").status_code == 404          # nothing stored yet
    assert a.get(f"/api/jobs/{uuid.uuid4()}/draft").status_code == 404
