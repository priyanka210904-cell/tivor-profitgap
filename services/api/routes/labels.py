"""Step 7's sorting by hand on the web (02 §19 `labels.decide`; the web twin of pg_label_decide_prepare ->
pg_label_decide, U7 parity). Running the same code as chat (`pg.labels.decide`): any category that fits the money's
direction, for one open label question. Step 7 reads the decision as the answer on its next look.

    POST /api/jobs/{job_id}/labels           labels.decide
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from pg.db import questions as Q
from pg.labels import decide
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action

router = APIRouter(tags=["labels"], dependencies=[Depends(require_csrf)])


class LabelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q_id: str = Field(min_length=1, max_length=64)
    category: str = Field(min_length=1, max_length=64)


class LabelsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[LabelIn] = Field(min_length=1, max_length=100)


@router.post("/api/jobs/{job_id}/labels")
def labels_decide(job_id: str, body: LabelsIn, user: WebUser = Depends(current_user),
                  key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        client_id, _, _ = Q.job_row(conn, job_id)
        ctx.client_id, ctx.job_id = client_id, job_id
        out = decide.decide_apply(conn, user, job_id, [i.model_dump() for i in body.items], "web", audit=False)
        return Done({"saved": len(out["saved"])}, audit_reason=f"{len(out['saved'])} names sorted")
    return run_action(user, "labels.decide", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/labels")
