"""The console's own API calls reach the job engine (05 §6 New job; 02 §9 orchestrator). Synthetic data only.

What the web app does when a person starts a job, call for call: New job -> a draft (jobs.createDraft), each file
dropped (uploads.create, multipart, as the browser sends it), Start job with "all files are in" (jobs.create with
files_complete). Then the orchestrator's own loop body (services.orchestrator.main.tick_all), and the Progress page's
data (jobs.technical). It proves the wiring the console relies on: the job gets its steps, the files are identified
by step 1, and the first AI work is on the queue for a person's Claude to pick up.
"""

from __future__ import annotations

from pathlib import Path

from services.orchestrator.main import tick_all
from tests.api.conftest import api, sql, world  # noqa: F401  (fixtures: the API as a signed-in person)

REPO = Path(__file__).resolve().parents[3]
FILES = REPO / "development-and-testing" / "testdata" / "bank36"
CSV = FILES / "aarav_current_account_FY23-24_to_FY25-26.csv"
PDF = FILES / "aarav_current_account_FY23-24_to_FY25-26.pdf"


def _upload(api, job_id: str, path: Path) -> dict:            # noqa: F811
    r = api.client.post(f"/api/jobs/{job_id}/uploads", files={"file": (path.name, path.read_bytes())},
                        headers={"Idempotency-Key": f"up-{job_id}-{path.name}"})
    assert r.status_code == 201, r.text
    return r.json()["file"]


def test_a_job_started_in_the_console_is_picked_up_by_the_engine(api, world):      # noqa: F811
    owner = api.as_(world.owner)
    r = owner.post("/api/jobs/drafts", {"client_id": world.synthetic_client})
    assert r.status_code == 201, r.text
    job_id = r.json()["job"]["id"]
    for path in (PDF, CSV):
        _upload(owner, job_id, path)
    r = owner.post("/api/jobs", {"client_id": world.synthetic_client, "draft_job_id": job_id,
                                 "problem": "Sales look strong and the bank balance keeps growing, but the owners do "
                                            "not know how much of it is profit.",
                                 "reviewer_id": world.reviewer.id, "files_complete": True})
    assert r.status_code == 201, r.text

    assert tick_all() >= 1                                    # the orchestrator's loop body, once

    steps = sql("""SELECT step_no, sub_step, file_id IS NOT NULL, status::text FROM job_steps WHERE job_id = %s
                   ORDER BY step_no, sub_step NULLS FIRST""", (job_id,))
    assert steps, "the engine never created the job's steps"
    per_file_1 = [s for s in steps if s[0] == 1 and s[2]]
    assert len(per_file_1) == 2, steps                        # one step-1 row per uploaded file
    kinds = {k for (k,) in sql("SELECT kind FROM tasks WHERE job_id = %s AND status = 'queued'", (job_id,))}
    assert "intake_test" in kinds, f"no AI work posted for step 1: {kinds} / {steps}"
    detected = {k for (k,) in sql("SELECT kind_detected FROM files WHERE job_id = %s", (job_id,))}
    assert detected == {"bank_statement"}, detected           # both versions read as the bank statement they are

    r = owner.get(f"/api/jobs/{job_id}/technical")            # what the Progress page shows
    assert r.status_code == 200, r.text
    body = r.json()
    shown = {str(s.get("key", s.get("step"))): s for s in body["steps"] if not s.get("fileId")}
    assert shown.get("1", {}).get("status") not in (None, "locked"), body["steps"]
