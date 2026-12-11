"""Steps 6 and 8 status and action tools (03 §8): #41 pg_compute_status (R), #38 pg_freeze_prepare -> pg_freeze
(P -> H). Same code as the web routes (U7):

    #41  GET  /api/jobs/{job_id}/compute    compute.status  services.orchestrator.compute_status (view / for_job)
    #38  POST /api/jobs/{job_id}/refreeze   freeze.redo     services.orchestrator.refreeze (check / apply)

pg_compute_status only reads. pg_freeze_prepare checks the request (refused unless a person's escalation decision at
step 6 allows it, CLAUDE.md §9.2 item 39) and records a pending request; only the person's Confirm commits it. The
model cannot call pg_freeze: without the panel's one-time nonce it is refused with NONCE_MISSING (W4).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.orchestrator import compute_status, refreeze

# --- #41 pg_compute_status -----------------------------------------------------------------------------------


class ComputeStatus(TypedDict):
    job_id: str
    status: dict[str, Any]


def _client_of(conn, job_id: str) -> str:
    try:
        uuid.UUID(str(job_id))
    except ValueError:
        row = None
    else:
        row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
    return row[0]


@mcp.catalog_tool
def pg_compute_status(job_id: str) -> ComputeStatus:
    me = current_caller()
    with connect() as conn:
        require_client(conn, me, _client_of(conn, job_id))
        return {"job_id": job_id, "status": compute_status.for_job(conn, job_id)}


# --- #38 pg_freeze_prepare -> pg_freeze -------------------------------------------------------------------------

def _freeze_check(conn, me, args: dict) -> dict:
    require_client(conn, me, _client_of(conn, args.get("job_id", "")))
    info = refreeze.check(conn, me.user_id, args.get("job_id", ""))
    return {"client_id": info["client_id"], "summary": info["summary"]}


def _freeze_apply(conn, me, args: dict, via: str) -> dict:
    _freeze_check(conn, me, args)
    return refreeze.apply(conn, me.user_id, args["job_id"], via)   # panel | elicitation | web, as the decision row


intents.register(Action("pg_freeze_prepare", "pg_freeze", _freeze_check, _freeze_apply))


def _ask_freeze(ctx: Context, job_id: str):
    return intents.ask(ctx, "pg_freeze_prepare", {"job_id": job_id})


@mcp.catalog_tool
async def pg_freeze_prepare(job_id: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_freeze)]) -> Prepared:
    return await intents.finish("pg_freeze_prepare", {"job_id": job_id}, answer)


@mcp.catalog_tool
def pg_freeze(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_freeze", intent_id, nonce, via="panel")
