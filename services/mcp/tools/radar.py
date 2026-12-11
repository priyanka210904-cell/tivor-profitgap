"""Step 10a in chat (03 §8 #119, #120; CLAUDE.md §9.2 items 122, 126; 11-PROACTIVE §10.1):

    #119 pg_submit_radar   W  registered with the partner submit tools (partner_submit.py); `submit_handler` below is
                              its owner hook: it runs pg.prescribe.radar.handle_radar(conn, task, payload)
    #120 pg_radar_list     R  the job's items the client did not ask about, members of the client only

Who sees what (11-PROACTIVE §10.1 `include: shown|all`; the pack keeps the 03 contract `job_id` only, 13 §9 #15):
everyone on the client's team sees the items shown to the client; the job owner and admins also see the items still
waiting for their separate check (`proposed`). Every figure is a display string made by code (N3); this module only
passes part a's display rows on, with every JSON number turned into a string.
"""

from __future__ import annotations

import importlib
import uuid
from decimal import Decimal
from typing import Any, TypedDict

from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from services.mcp.caller import current_caller, require_client
from services.mcp.server import mcp
from services.mcp.submit import SubmitContext

OWNER_MODULE = "pg.prescribe.radar"

# Plain words for each status a person may see (05 §6.4.9 card 3; 11-PROACTIVE §6).
STATUS_TEXT = {
    "shown": "Shown to the client",
    "proposed": "Waiting for its separate check; not shown to the client yet",
    "held_back": "Held back; not shown to the client",
    "stale": "Out of date after new numbers came in",
    "withdrawn": "Taken back",
}


def owner_module():
    """Part a's pg.prescribe.radar, or None while it is not built (a failure inside it is not hidden)."""
    try:
        return importlib.import_module(OWNER_MODULE)
    except ImportError as exc:
        if getattr(exc, "name", None) in (OWNER_MODULE, "pg.prescribe", None):
            return None
        raise


def submit_handler(conn, ctx: SubmitContext) -> dict | None:
    """The owner hook of pg_submit_radar (03 #119): the code checks of 11-PROACTIVE §4 (C-R checks) live in
    part a's handle_radar. Until it exists, the submission is stored and flagged, never passed on."""
    module = owner_module()
    handler = getattr(module, "handle_radar", None) if module is not None else None
    if handler is None:
        ctx.flags.append("owner_checks_not_built")
        return None
    return handler(conn, ctx.task, ctx.payload)


def as_strings(node: Any) -> Any:
    """N3: every number in an answer is a string (booleans and None stay as they are)."""
    if isinstance(node, bool) or node is None:
        return node
    if isinstance(node, (int, Decimal)):
        return str(node)
    if isinstance(node, float):                         # never expected: part a hands over display strings
        raise TivorError("server", "INTERNAL", "A figure was not ready to show.", "Try again in a minute.",
                         retryable=True)
    if isinstance(node, dict):
        return {k: as_strings(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [as_strings(v) for v in node]
    return node


def load_job(conn, job_id: str) -> tuple[str, str, str]:
    """(job id, client id, owner id), or NOT_FOUND."""
    try:
        key = str(uuid.UUID(str(job_id)))
    except ValueError:
        raise not_found("job") from None
    row = conn.execute("SELECT id::text, client_id::text, owner_id::text FROM jobs WHERE id = %s AND status <> 'purged'",
                       (key,)).fetchone()
    if row is None:
        raise not_found("job")
    return row


class RadarList(TypedDict):
    job_id: str
    include: str            # shown | all
    ready: bool             # False while part a's list is not built yet
    items: list[dict]
    note: str


@mcp.catalog_tool
def pg_radar_list(job_id: str) -> RadarList:
    me = current_caller()
    with connect() as conn:
        job_id, client_id, owner_id = load_job(conn, job_id)
        require_client(conn, me, client_id)
        include_proposed = owner_id == me.user_id or me.has_role("admin")
        module = owner_module()
        if module is None or not hasattr(module, "list_items"):
            return {"job_id": job_id, "include": "all" if include_proposed else "shown", "ready": False, "items": [],
                    "note": "Nothing to show yet: this part of Tivor is still being built."}
        rows = module.list_items(conn, job_id, include_proposed=include_proposed)
    items = []
    for row in rows:
        item = as_strings(dict(row))
        item.setdefault("status_text", STATUS_TEXT.get(item.get("status"), ""))
        items.append(item)
    note = ("Things the client did not ask about. Read each figure as given; call a forecast a forecast."
            if items else "Nothing the client did not ask about for this job yet.")
    return {"job_id": job_id, "include": "all" if include_proposed else "shown", "ready": True, "items": items,
            "note": note}


__all__ = ["pg_radar_list", "submit_handler", "owner_module", "as_strings", "STATUS_TEXT"]
