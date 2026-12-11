"""Opening an original file on Tivor's site, never through the AI (02 §13 "Raw downloads", "Proof links"; S7-3,
owner 2026-10-27). The web twins of tools #26 and #103, running the same code (`pg.db.view_links`), U7.

    POST /api/files/{file_id}/view-link                          files.viewLink   (pg_file_view_link)
    POST /api/recommendations/{rec_id}/evidence/{ordinal}/open   evidence.open    (pg_evidence_open)
    GET  /api/view/{token}                                       the link itself: single use, 5 minutes, yours only

The link opens the original and names the place in words (header `X-Tivor-Place`). With `?show=place` the same
link opens the highlighted proof view instead: a page the server drew, with the page or the rows around the place
and the place marked only where code can locate it exactly (pg.proof_view; header `X-Tivor-Marked: yes|no`). The
token works once either way; no new route, the same sign-in, refusals and log line.
"""

from __future__ import annotations

from urllib.parse import quote

from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from pg.core.errors import TivorError
from pg.db import view_links as V
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user, user_conn
from services.api.idempotency import Ctx, Done, audit_refusal, run_action

router = APIRouter(tags=["files"], dependencies=[Depends(require_csrf)])


class ViewLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: str | None = Field(default=None, max_length=10)


@router.post("/api/files/{file_id}/view-link")
def file_view_link(file_id: str, body: ViewLinkIn | None = None, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        out = V.for_file(conn, user, file_id, (body or ViewLinkIn()).page)
        return Done(out)
    return run_action(user, "files.viewLink", work)


@router.post("/api/recommendations/{rec_id}/evidence/{ordinal}/open")
def evidence_open(rec_id: str, ordinal: int, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        return Done(V.for_evidence(conn, user, rec_id, ordinal))
    return run_action(user, "evidence.open", work)


# The proof view is a page the server drew around one picture: nothing else may load or run in it.
PROOF_PAGE_POLICY = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"


@router.get("/api/view/{token}")
def view_open(token: str, show: Literal["place"] | None = None,
              user: WebUser = Depends(current_user)) -> Response:
    try:
        with user_conn(user) as conn:
            out = V.open_marked(conn, user, token) if show == "place" else V.open_link(conn, user, token)
    except TivorError as err:
        raise audit_refusal(user, "files.view", err) from None
    if show == "place":
        return HTMLResponse(out["html"], headers={
            "X-Tivor-Place": quote(out["place"]), "X-Tivor-Marked": "yes" if out["marked"] else "no",
            "Cache-Control": "no-store", "Content-Security-Policy": PROOF_PAGE_POLICY,
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
    return Response(out["bytes"], media_type=out["content_type"], headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(out['name'])}",
        "X-Tivor-Place": quote(out["place"]), "Cache-Control": "no-store"})
