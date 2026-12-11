"""The quarterly re-check on the web (change request 2026-11-22 A-11, A-12; add-on F-11 §7, D-14 §7):

    rediagnosis.get                 GET  /api/jobs/{job_id}/since-last-time            rediagnosis.view
    rediagnosis.plan                GET  /api/clients/{client_id}/rediagnosis          rediagnosis.plan_view
    rediagnosis.report              GET  /api/jobs/{job_id}/before-after               rediagnosis.report_view
    rediagnosis.restatementConfirm  POST /api/jobs/{job_id}/restatements/confirm      rediagnosis.restatement_confirm
    rediagnosis.restart             POST /api/clients/{client_id}/rediagnosis/restart rediagnosis.restart

Starting the re-check is jobs.create with `recheck_of_job_id` (the New job page opens pre-filled from the plan).
Every route runs as the signed-in person under row-level security; the work is pg.rediagnosis's, shared with the
chat tools (U7). Keys are camelCase and every number is a string (N3). No route sends an email: the plan carries
the draft a person sends (W11).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from pg.core.errors import not_found
from pg.rediagnosis import actions as A
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.api.routes.jobs import UUID, load_job
from services.api.routes.solutions import web

router = APIRouter(tags=["rediagnosis"], dependencies=[Depends(require_csrf)])


@router.get("/api/jobs/{job_id}/since-last-time")
def since_last_time(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        from pg.rediagnosis.view import since_last_time as view
        job = load_job(conn, job_id, ctx)
        v = view(conn, job["id"])
        if v is None:
            return Done(web({"job_id": job["id"], "is_recheck": False,
                             "note": "This job is not a quarterly re-check, so there is nothing to compare."}))
        return Done(web(dict(v, is_recheck=True)))

    return run_action(user, "rediagnosis.view", work)


@router.get("/api/clients/{client_id}/rediagnosis")
def client_plan(client_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        if not UUID.match(client_id or "") or not conn.execute("SELECT can_see_client(%s::uuid)",
                                                               (client_id,)).fetchone()[0]:
            raise not_found("client")
        ctx.client_id = client_id
        return Done(web(A.plan_view(conn, client_id)))

    return run_action(user, "rediagnosis.plan_view", work)


@router.get("/api/jobs/{job_id}/before-after")
def before_after(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        return Done(web(A.report_view(conn, job["id"])))

    return run_action(user, "rediagnosis.report_view", work)


class RestatementConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")
    period: str = Field(pattern=r"^[A-Za-z0-9-]{1,20}$")


@router.post("/api/jobs/{job_id}/restatements/confirm")
def restatement_confirm(job_id: str, body: RestatementConfirm, user: WebUser = Depends(current_user),
                        key: str = Depends(idempotency_key)):
    """H-3: a person confirms that a figure of last quarter changed in this quarter's records. Both values stay on
    record; the earlier value is never replaced. The job owner, its reviewer or an admin confirms."""
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        done = A.restatement_apply(conn, user.user_id, user.roles, job["id"], body.metric_id, body.period)
        return Done(web(done), audit_reason=f"{body.metric_id}@{body.period}")

    return run_action(user, "rediagnosis.restatement_confirm", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/restatements/confirm")


@router.post("/api/clients/{client_id}/rediagnosis/restart")
def restart(client_id: str, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    """Owner decision 2026-12-02 ("ask a person"): the person who ran the delivered job, or an admin, restarts a lapsed
    quarterly plan. It never restarts by itself."""
    def work(conn, ctx: Ctx) -> Done:
        if not UUID.match(client_id or "") or not conn.execute("SELECT can_see_client(%s::uuid)",
                                                               (client_id,)).fetchone()[0]:
            raise not_found("client")
        ctx.client_id = client_id
        return Done(web(A.restart_apply(conn, user.user_id, user.roles, client_id)), audit_reason="lapsed plan")

    return run_action(user, "rediagnosis.restart", work, key=key, body={},
                      path=f"/api/clients/{client_id}/rediagnosis/restart")
