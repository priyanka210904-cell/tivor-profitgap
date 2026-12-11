"""Things the client did not ask about (step 10a) on the web (02 §19.5; 11-PROACTIVE §10.4; 05 §5.5, §6.4.9 card 3):

    radar.list   GET /api/jobs/{job_id}/radar?include=shown|all     audit radar.view     MCP pg_radar_list (#120), C18

Members of the client only (load_job: a job the person may not see is "not found", S3). Everyone on the team sees
the items shown to the client; the job owner and admins also see items still waiting for their separate check
(`include=all`, their default). Asking for `all` as anyone else is refused (REFUSED_ROLE) and audited.

The rows come from part a's `pg.prescribe.radar.list_items` (display strings made by code, N3). This route renames
their keys to the web's camelCase (05 §5.5 RadarRow: id, headline, why, proof, next, isForecast; plus status,
statusText, figure, who, assumptions, strength), turns every JSON number into a string, and adds no words of its own
beyond the fixed plain sentences below ("radar" is a banned word on screens, 05 §3.2).
"""

from __future__ import annotations

import importlib
import re
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends

from pg.core.errors import TivorError
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, run_action
from services.api.routes.jobs import load_job

router = APIRouter(tags=["jobs"], dependencies=[Depends(require_csrf)])

OWNER_MODULE = "pg.prescribe.radar"
INTRO = "These will appear on the client's dashboard under 'Also worth your attention'."
EMPTY = "Nothing the client didn't ask about for this job yet."
NOT_READY = "Nothing to show yet: this part of Tivor is still being built."
STATUS_TEXT = {
    "shown": "Shown to the client",
    "proposed": "Waiting for its separate check; not shown to the client yet",
    "held_back": "Held back; not shown to the client",
    "stale": "Out of date after new numbers came in",
    "withdrawn": "Taken back",
}
RENAME = {"next_step": "next", "owner_role": "who"}      # 05 §5.5 RadarRow names


def _owner_module():
    try:
        return importlib.import_module(OWNER_MODULE)
    except ImportError as exc:
        if getattr(exc, "name", None) in (OWNER_MODULE, "pg.prescribe", None):
            return None
        raise


def _camel(key: str) -> str:
    key = RENAME.get(key, key)
    return re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), key)


def _web(node: Any) -> Any:
    """camelCase keys; every number a string (N3); booleans and None unchanged."""
    if isinstance(node, bool) or node is None:
        return node
    if isinstance(node, (int, Decimal)):
        return str(node)
    if isinstance(node, float):                          # never expected: part a hands over display strings
        raise TivorError("server", "INTERNAL", "A figure was not ready to show.", "Try again in a minute.",
                         retryable=True)
    if isinstance(node, dict):
        return {_camel(str(k)): _web(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_web(v) for v in node]
    return node


def _row(item: dict) -> dict:
    row = _web(dict(item))
    if isinstance(row.get("isForecast"), str):            # radar.v1 spells it yes / no
        row["isForecast"] = row["isForecast"] == "yes"
    row.setdefault("statusText", STATUS_TEXT.get(row.get("status"), ""))
    return row


@router.get("/api/jobs/{job_id}/radar")
def radar_list(job_id: str, include: Literal["shown", "all"] | None = None, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        may_see_all = job["owner_id"] == user.user_id or "admin" in user.roles
        if include == "all" and not may_see_all:
            raise TivorError("refused", "REFUSED_ROLE",
                             "Only the person running this job or an admin can see items that are not shown yet.",
                             "Look at the items shown to the client, or ask the person running the job.")
        include_proposed = may_see_all if include is None else include == "all"
        body = {"jobId": job["id"], "include": "all" if include_proposed else "shown", "intro": INTRO}
        module = _owner_module()
        if module is None or not hasattr(module, "list_items"):
            return Done(body | {"ready": False, "items": [], "note": NOT_READY})
        items = [_row(i) for i in module.list_items(conn, job["id"], include_proposed=include_proposed)]
        return Done(body | {"ready": True, "items": items, "note": "" if items else EMPTY})

    return run_action(user, "radar.view", work)
