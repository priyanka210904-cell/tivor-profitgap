"""Outside sources on the web (change request 2026-11-22 B1-B4; add-on C-10 §7; Settings → Outside sources, admin):

    ext.sources.list     GET  /api/external/sources                          ext.sources_view   (all members)
    ext.refresh          POST /api/external/sources/{source_id}/refresh      ext.refresh        (admin)
    ext.register         POST /api/clients/{client_id}/references            ext.register       (analyst, admin)

The work is pg.ext.actions', shared with the chat tools and the scheduled refresh (U7). No route takes a URL: a refresh
records a request for a registered series of an approved source; the engine asks the publisher through the read-only
adapter. Approval stays the owner's, in the registry (C7 #31); no route approves.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from pg.core.errors import not_found
from pg.ext import actions as A
from pg.ext import references as R
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.api.routes.jobs import UUID
from services.api.routes.solutions import web

router = APIRouter(tags=["ext"], dependencies=[Depends(require_csrf)])
SOURCE_ID = re.compile(r"^[a-z0-9_.]{3,120}$")


def _sid(source_id: str) -> str:
    if not SOURCE_ID.match(source_id or ""):
        raise not_found("outside source")
    return source_id


@router.get("/api/external/sources")
def sources(user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        return Done(web(A.sources_list(conn)))

    return run_action(user, "ext.sources_view", work)


@router.post("/api/external/sources/{source_id}/refresh")
def refresh(source_id: str, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        return Done(web(A.refresh_apply(conn, user.user_id, user.roles, _sid(source_id))), audit_reason=source_id)

    return run_action(user, "ext.refresh", work, key=key)


class Reference(BaseModel):
    """A public figure from a file already uploaded to one of the client's jobs. No value field: code reads it."""
    model_config = ConfigDict(extra="forbid")
    file_id: str = Field(max_length=36)
    source_id: str = Field(max_length=120)
    client_metric: str = Field(max_length=80)
    label: str = Field(max_length=120)
    period: str = Field(max_length=10)
    unit: str = Field(max_length=20)
    downloaded_on: str = Field(max_length=10)
    sheet: str | None = Field(default=None, max_length=80)
    cell: str | None = Field(default=None, max_length=12)
    line: str | None = Field(default=None, max_length=9)
    field: str | None = Field(default=None, max_length=4)


@router.post("/api/clients/{client_id}/references")
def register(client_id: str, body: Reference, user: WebUser = Depends(current_user),
             key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        if not UUID.match(client_id or "") or not conn.execute("SELECT can_see_client(%s::uuid)",
                                                               (client_id,)).fetchone()[0]:
            raise not_found("client")
        ctx.client_id = client_id
        out = R.register_apply(conn, user.user_id, user.roles, client_id, body.model_dump())
        return Done(web(out), audit_reason=f"{body.source_id} {body.period}")

    return run_action(user, "ext.register", work, key=key)
