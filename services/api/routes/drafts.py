"""Draft outputs for the team (D179, owner request 2026-12-07): the latest playbook step 12 rendered and the latest
dashboard step 12b built, before sign-off, so a team member can look at them and download them for testing.

    GET /api/jobs/{job_id}/draft                         what is there: {"playbook": [...], "dashboard": bool, ...}
    GET /api/jobs/{job_id}/draft/playbook.{pdf|docx|html} the stored render of step 12's last pass
    GET /api/jobs/{job_id}/draft/dashboard                a manifest in the shape of GET /v1/dashboards/<code>
    GET /api/jobs/{job_id}/draft/dashboard/{name}         data.json | provenance.json | spec.json (step 12b's files)

Nothing here changes a step, a gate or the sign-off: drafts are not approved and are never served to viewers (only
signed-in team members who can see the job under row-level security). Every read is audited.
"""

from __future__ import annotations

import hashlib
import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response

from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from services.api.deps import WebUser, audit, current_user, user_conn

router = APIRouter(tags=["drafts"])

PLAYBOOK = {"pdf": "application/pdf",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "html": "text/html; charset=utf-8"}
DASH = ("data.json", "provenance.json", "spec.json")
DRAFT_HEADER = {"X-Tivor-Draft": "not approved", "Cache-Control": "no-store"}


def _job(user: WebUser, job_id: str, what: str) -> dict:
    """The job as this person may see it (row-level security), with its current locked version; audited."""
    try:
        jid = uuid.UUID(job_id)
    except ValueError:
        raise not_found("job")
    with user_conn(user) as conn:
        row = conn.execute("""SELECT j.id::text, j.code, j.client_id::text, e.version FROM jobs j
                              LEFT JOIN efm_versions e ON e.id = j.current_efm_id WHERE j.id = %s""",
                           (jid,)).fetchone()
        if row is None:
            raise not_found("job")
        audit(conn, user, "drafts.get", "ok", reason=what, client_id=row[2], job_id=row[0])
    if row[3] is None:
        raise TivorError("conflict", "NO_DRAFT", "This job has no locked version yet, so there is no draft.",
                         "Wait until the figures are locked (step 8).")
    return {"id": row[0], "code": row[1], "client_id": row[2], "version": row[3]}


def _read(job: dict, key: str) -> bytes | None:
    from pg.crypto.envelope import decrypt_object, is_encrypted_object
    from pg.crypto.keys import client_dek
    from pg.storage import get_bytes

    try:
        blob = get_bytes(key)
    except (FileNotFoundError, OSError):
        return None
    if not is_encrypted_object(blob):
        return blob
    with connect() as conn:
        return decrypt_object(client_dek(conn, job["client_id"], create=False)[0], blob, bind=key)


def _play_key(job: dict, ext: str) -> str:
    return f"jobs/{job['id']}/write/v{job['version']}/out/playbook.{ext}"


def _dash_key(job: dict, name: str) -> str:
    return f"jobs/{job['id']}/dashboard/v{job['version']}/out/{name}"


def _exists(key: str) -> bool:
    from pg.storage import get_bytes
    try:
        get_bytes(key)
        return True
    except (FileNotFoundError, OSError):
        return False


@router.get("/api/jobs/{job_id}/draft")
def draft_index(job_id: str, user: WebUser = Depends(current_user)):
    job = _job(user, job_id, "index")
    play = [e for e in PLAYBOOK if _exists(_play_key(job, e))]
    dash = all(_exists(_dash_key(job, n)) for n in DASH)
    return {"job_code": job["code"], "approved": False, "playbook": play, "dashboard": dash,
            "note": "Drafts for the team: the last playbook step 12 passed and the last dashboard step 12b built. "
                    "Not approved; never sent to the client."}


@router.get("/api/jobs/{job_id}/draft/playbook.{ext}")
def draft_playbook(job_id: str, ext: str, user: WebUser = Depends(current_user)):
    if ext not in PLAYBOOK:
        raise not_found("file")
    job = _job(user, job_id, f"playbook.{ext}")
    data = _read(job, _play_key(job, ext))
    if data is None:
        raise not_found("draft playbook")
    disp = "inline" if ext in ("pdf", "html") else "attachment"
    return Response(data, media_type=PLAYBOOK[ext], headers=DRAFT_HEADER | {
        "Content-Disposition": f'{disp}; filename="{job["code"]}-DRAFT-playbook.{ext}"'})


@router.get("/api/jobs/{job_id}/draft/dashboard")
def draft_dashboard_manifest(job_id: str, user: WebUser = Depends(current_user)):
    import json

    job = _job(user, job_id, "dashboard manifest")
    files = {}
    for n in DASH:
        data = _read(job, _dash_key(job, n))
        if data is None:
            raise not_found("draft dashboard")
        files[n] = {"sha256": hashlib.sha256(data).hexdigest(), "href": f"/api/jobs/{job_id}/draft/dashboard/{n}"}
        if n == "data.json":
            efm = json.loads(data).get("efm_sha256")
    return JSONResponse({"job_code": job["code"], "efm_sha256": efm, "published_at": None, "current": True,
                         "draft": True, "files": files}, headers=DRAFT_HEADER)


@router.get("/api/jobs/{job_id}/draft/dashboard/{name}")
def draft_dashboard_file(job_id: str, name: str, user: WebUser = Depends(current_user)):
    if name not in DASH:
        raise not_found("file")
    job = _job(user, job_id, f"dashboard {name}")
    data = _read(job, _dash_key(job, name))
    if data is None:
        raise not_found("draft dashboard")
    return Response(data, media_type="application/json", headers=DRAFT_HEADER)


# --- where the drafts are shown (05 §6.4.9 item 5, §6.6 item 2) ---------------------------------------------------

def draft_links(conn, job_id: str, job_status: str | None) -> dict:
    """The draft links the job page and the sign-off page show, by the spec's timing:
    - dashboard: from the end of step 12b (passed) until approval (05 §6.4.9 item 5: "See the dashboard draft");
    - playbook PDF: once step 12 passed and its PDF is stored, until approval (05 §6.6 item 2).
    `dashboardPath` is the dashboard app's address (`/draft/<job id>`); the web page puts its own origin in front."""
    if job_status in ("approved", "shipping", "delivered", "cancelled"):
        return {"dashboardPath": None, "playbookPdfUrl": None}
    rows = dict(((r[0], r[1]), r[2]) for r in conn.execute(
        """SELECT DISTINCT ON (step_no, sub_step) step_no, coalesce(sub_step, ''), status FROM job_steps
           WHERE job_id = %s AND step_no = 12 ORDER BY step_no, sub_step, started_at DESC NULLS LAST""",
        (uuid.UUID(job_id),)).fetchall())
    ver = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (uuid.UUID(job_id),)).fetchone()
    job = {"id": job_id, "version": ver[0] if ver else None}
    play = rows.get((12, "")) == "passed" and ver is not None and _exists(_play_key(job, "pdf"))
    dash = rows.get((12, "b")) == "passed" and ver is not None and all(_exists(_dash_key(job, n)) for n in DASH)
    return {"dashboardPath": f"/draft/{job_id}" if dash else None,
            "playbookPdfUrl": f"/api/jobs/{job_id}/draft/playbook.pdf" if play else None}
