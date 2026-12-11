"""Sub-step 8a on the web (02 §19; spec C7 #29 §8.3; approved 2026-10-22): the web twins of tools #137 and #138.

    GET  /api/jobs/{job_id}/matching?filter=all                matching.get     (pg_matching_get)
    POST /api/jobs/{job_id}/matching/{receipt_id}/reject       matching.reject  (pg_match_reject_prepare -> pg_match_reject)

Same code as the MCP tools (pg.compute.match_db), so web and chat give the same answers (U7). Amounts are code's
display strings; the browser formats nothing.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from pg.compute import match_db
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action

router = APIRouter(tags=["matching"], dependencies=[Depends(require_csrf)])


class RejectIn(BaseModel):
    reason: str


@router.get("/api/jobs/{job_id}/matching")
def matching_get(job_id: str, filter: str = "all", user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        out = match_db.view(conn, job_id, filter)
        ctx.client_id, ctx.job_id = out["client_id"], job_id
        return Done({"job_id": job_id, "payments": out["payments"]})
    return run_action(user, "matching.get", work)


@router.post("/api/jobs/{job_id}/matching/{receipt_id}/reject")
def matching_reject(job_id: str, receipt_id: str, body: RejectIn, user: WebUser = Depends(current_user),
                    key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        out = match_db.reject_apply(conn, user, job_id, receipt_id, body.reason, "web", audit=False)
        ctx.job_id = job_id
        return Done(out)
    return run_action(user, "matching.reject", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/matching/{receipt_id}/reject")
