"""Step 12 after its tries, on the web (Task H, owner decision 2026-11-22): the web twins of tools #139 and #140.

    GET  /api/jobs/{job_id}/playbook/sections                 playbook.sections  (pg_playbook_sections_get)
    POST /api/jobs/{job_id}/playbook/sections/{section_id}    playbook.editText  (pg_playbook_edit_text_prepare ->
                                                                                  pg_playbook_edit_text)

Same code as the MCP tools (services.orchestrator.edit_text). The console's "Edit the playbook" screen calls these
(apps/web/src/pages/playbook-edit.ts). Row-level security decides whether the person sees the job; then code reads the
locked model and writes the accepted section on its own connection (02 §5.3), as escalation.decide does.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.orchestrator import edit_text as E

router = APIRouter(tags=["playbook"], dependencies=[Depends(require_csrf)])


class EditIn(BaseModel):
    markdown_with_placeholders: str
    claims: list[dict[str, Any]] | None = None


def _visible(conn, ctx: Ctx, job_id: str) -> None:
    try:
        row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (uuid.UUID(job_id),)).fetchone()
    except ValueError:
        row = None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job id.")
    ctx.client_id, ctx.job_id = row[0], job_id


@router.get("/api/jobs/{job_id}/playbook/sections")
def playbook_sections(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        _visible(conn, ctx, job_id)
        with connect() as code:
            return Done(E.view(code, user, job_id, web=True))
    return run_action(user, "playbook.sections", work)


@router.post("/api/jobs/{job_id}/playbook/sections/{section_id}")
def playbook_edit_text(job_id: str, section_id: str, body: EditIn, user: WebUser = Depends(current_user),
                       key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        args: dict[str, Any] = {"job_id": job_id, "section_id": section_id,
                                "markdown_with_placeholders": body.markdown_with_placeholders}
        if body.claims is not None:
            args["claims"] = body.claims
        _visible(conn, ctx, job_id)
        with connect() as code:
            return Done(E.edit_apply(code, user, args, "web"))
    return run_action(user, "playbook.editText", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/playbook/sections/{section_id}")


@router.post("/api/jobs/{job_id}/playbook/use-ai")
def playbook_use_ai(job_id: str, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    """playbook.useAi: the web twin of pg_playbook_use_ai_prepare -> pg_playbook_use_ai (same code)."""
    def work(conn, ctx: Ctx) -> Done:
        _visible(conn, ctx, job_id)
        with connect() as code:
            return Done(E.use_ai_apply(code, user, {"job_id": job_id}, "web"))
    return run_action(user, "playbook.useAi", work, key=key, body={}, path=f"/api/jobs/{job_id}/playbook/use-ai")
