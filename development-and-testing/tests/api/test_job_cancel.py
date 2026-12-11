"""jobs.cancel through the web (the job page's "Delete this job"): an admin removes a job from every list and its
queued AI work stops; nothing is erased; the person running the job cannot; a delivered job cannot be removed."""

from __future__ import annotations

from tests.api.conftest import audit_rows, new_job, sql


def test_an_admin_removes_the_job_from_every_list(api, world) -> None:
    job = new_job(api, world)
    r = api.as_(world.admin).post(f"/api/jobs/{job['id']}/cancel", {"reason": "test job, not needed"})
    assert r.status_code == 200, r.text
    assert r.json()["job"]["status"] == "cancelled"
    assert sql("SELECT status::text FROM jobs WHERE id = %s", (job["id"],))[0][0] == "cancelled"   # kept, not erased
    for who in (world.admin, world.owner):
        for f in ("mine", "all"):
            listed = api.as_(who).get(f"/api/home?filter={f}").json()
            assert job["id"] not in str(listed), (who.email, f)
    assert any(row[0] == "ok" and row[2] == job["id"] and "test job" in (row[1] or "")
               for row in audit_rows(world.admin.id, "jobs.cancel"))


def test_the_person_running_the_job_cannot_remove_it(api, world) -> None:
    job = new_job(api, world)
    r = api.as_(world.owner).post(f"/api/jobs/{job['id']}/cancel", {"reason": "not needed"})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    assert sql("SELECT status::text FROM jobs WHERE id = %s", (job["id"],))[0][0] != "cancelled"


def test_a_delivered_job_cannot_be_removed(api, world) -> None:
    job = new_job(api, world)
    sql("UPDATE jobs SET status = 'delivered' WHERE id = %s", (job["id"],), fetch=False)
    r = api.as_(world.admin).post(f"/api/jobs/{job['id']}/cancel", {"reason": "not needed"})
    assert r.status_code in (403, 409) and r.json()["error"]["reason"] == "REFUSED_STAGE_LOCKED"


def test_a_reason_is_required(api, world) -> None:
    job = new_job(api, world)
    assert api.as_(world.admin).post(f"/api/jobs/{job['id']}/cancel", {"reason": ""}).status_code == 422
