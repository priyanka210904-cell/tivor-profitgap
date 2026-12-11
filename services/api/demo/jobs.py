"""Jobs, their 16 steps, the dashboard numbers and reader output.
MOCK: data comes from services/api/mock.py. Dev 2 replaces it with real queries."""

import json
import uuid

from fastapi import APIRouter

from pg.core.errors import not_found
from services.api import mock
from services.api.schemas import JobIn, Step7AnswerIn, Step7EscalationIn
from services.orchestrator import real_steps
from services.orchestrator.main import run_job
from pg.parsers.reading import readings_dir
from services.orchestrator.steps import PLACEHOLDER, STEPS

router = APIRouter(prefix="/api/demo/jobs", tags=["demo console (mock)"])


def _job(job_id: str) -> dict:
    if job_id not in mock.JOBS:
        raise not_found("job")
    return mock.JOBS[job_id]


@router.get("")
def list_jobs() -> dict:
    return {"mock": True, "items": [mock.job_view(j) for j in mock.JOBS.values()], "next_cursor": None}


@router.post("", status_code=201)
def create_job(body: JobIn) -> dict:
    if body.client_id not in mock.CLIENTS:
        raise not_found("client")
    job_id = str(uuid.uuid4())
    mock.JOBS[job_id] = {
        "id": job_id, "code": f"J-{job_id[:8].upper()}", "client_id": body.client_id,
        "owner_id": mock.ANALYST_ID, "reviewer_id": mock.REVIEWER_ID, "problem": body.problem,
        "status": "waiting_files", "steps": {s.no: "ready" if s.no == 0 else "locked" for s in STEPS},
    }
    return {"mock": True, **mock.job_view(mock.JOBS[job_id])}


@router.get("/{job_id}")
def get_job(job_id: str) -> dict:
    return {"mock": True, **mock.job_view(_job(job_id))}


def _job_status(job: dict) -> str:
    """02 job_status_t. `delivered` only when every step really passed: a skipped (not built) step never counts."""
    states = list(job["steps"].values())
    if all(s == "passed" for s in states):
        return "delivered"
    for step_status, job_status in (("escalated", "escalated"), ("waiting_person", "waiting_human"),
                                    ("waiting_files", "waiting_files")):
        if step_status in states:
            return job_status
    return "running"


def _ranges(numbers: list[int]) -> str:
    """[0, 1, 2, 8, 9] -> "0 to 2 and 8 to 9"."""
    runs, start = [], None
    for i, n in enumerate(numbers):
        start = n if start is None else start
        if i + 1 == len(numbers) or numbers[i + 1] != n + 1:
            runs.append(str(n) if start == n else f"{start} to {n}")
            start = None
    return ", ".join(runs[:-1]) + (" and " if len(runs) > 1 else "") + runs[-1] if runs else ""


def _set_status(job: dict) -> None:
    job["status"] = _job_status(job)
    skipped = [s.no for s in STEPS if job["steps"][s.no] == "skipped"]
    job["status_note"] = (f"Not finished: steps {_ranges(skipped)} are not built yet, so they were skipped."
                          if job["status"] == "running" and skipped else None)


@router.post("/{job_id}/run")
def run_all_steps(job_id: str) -> dict:
    """Runs the job through steps 0-15 in order, stopping at the first step that does not pass.
    Steps 6-8 are real, step 10 waits for the analysis input gate; placeholders are skipped and say so."""
    job = _job(job_id)
    results = run_job(job)
    job.setdefault("notes", {})
    for result in results:
        job["steps"][result["step"]] = result["status"]
        job["notes"][result["step"]] = result["note"]
    for s in STEPS[len(results):]:          # nothing after a step that did not pass has run
        job["steps"][s.no] = "locked"
        job["notes"].pop(s.no, None)
    _set_status(job)
    return {"mock": True, **mock.job_view(job)}


@router.get("/{job_id}/labels")
def labels_queue(job_id: str) -> dict:
    """`labels.queue` (02 §19): step 7's questions for a person, its checks, and the money by category."""
    return real_steps.step7_view(_job(job_id))


@router.get("/{job_id}/compute")
def compute_status(job_id: str) -> dict:
    """`compute.status` (02 §19): step 8's checks, the headline figures with their trust labels, matching, questions."""
    return real_steps.compute_view(_job(job_id))


@router.post("/{job_id}/labels")
def labels_decide(job_id: str, body: Step7AnswerIn) -> dict:
    """`labels.decide` (02 §19; owner or analyst): one answer to a step-7 question, audited; step 7 then runs again
    with every answer so far (each try is kept)."""
    job = _job(job_id)
    real_steps.answer_step7(job, body.question_id, option=body.option, category=body.category, reason=body.reason,
                            account_class=body.account_class, as_at=body.as_at)
    status, note = real_steps.run_step7(job)
    job["steps"][7] = status
    job.setdefault("notes", {})[7] = note
    if job["steps"][8] in ("passed", "escalated", "stale"):
        # item 93: step 7 changed, so what step 8 worked out is out of date until the steps run again
        job["steps"][8], job["notes"][8] = "stale", real_steps.STALE_TEXT
    elif status == "passed" and job["steps"][8] == "locked":   # step 8 can run now ("Run all")
        job["steps"][8] = "ready"
    _set_status(job)
    return real_steps.step7_view(job)


@router.post("/{job_id}/step7/escalation")
def step7_escalation_decide(job_id: str, body: Step7EscalationIn) -> dict:
    """`escalation.decide` for step 7 on the console stand-in (04 §3.18; owner 2026-10-27; the job engine's twin is
    POST /api/escalations/{escalation_id}/decide): keep the decision, audited, then run step 7 again with it."""
    job = _job(job_id)
    real_steps.decide_step7_escalation(job, choice=body.choice, reason=body.reason)
    status, note = real_steps.run_step7(job)
    job["steps"][7] = status
    job.setdefault("notes", {})[7] = note
    if status == "passed" and job["steps"][8] == "locked":
        job["steps"][8] = "ready"
    _set_status(job)
    return real_steps.step7_view(job)


@router.get("/{job_id}/figures")
def job_figures(job_id: str) -> dict:
    """Numbers for the dashboard, as figure objects (schemas/figure.v1.json)."""
    _job(job_id)
    return {"mock": True, "items": mock.figures(job_id)}


@router.get("/{job_id}/extraction/{file_id}")
def job_extraction(job_id: str, file_id: str, reader: str = "a") -> dict:
    """What a reader got out of one file (schemas/extraction.v1.json). `reader` is "a" or "b".
    Returns the real reading saved by step 4, or mock data if step 4 has not run on this file yet."""
    _job(job_id)
    if file_id not in mock.FILES:
        raise not_found("file")
    saved = readings_dir(job_id, file_id) / f"extraction_{reader}.json"
    if reader in ("a", "b") and saved.exists():
        return {"mock": False, "extraction": json.loads(saved.read_text(encoding="utf-8"))}
    return {"mock": True, "extraction": mock.extraction(job_id, file_id)}
