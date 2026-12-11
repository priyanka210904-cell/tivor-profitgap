"""Sub-step 8a's tools (03 §8; spec C7 #29 §8.2; approved 2026-10-22): #136 pg_submit_match_proposals (W),
#137 pg_matching_get (R), #138 pg_match_reject_prepare -> pg_match_reject (P -> H).

The submit tool runs the shared pipeline (services/mcp/submit.py; 8a's prose is numeral-scanned by task kind) and
then step 8a's owner checks (pg.compute.match_submit). The read tool and the reject pair use the same code as the
web routes (pg.compute.match_db), so web and chat give the same answers (U7). No tool here accepts a match on the
AI's behalf, closes a question, or sends anything to the client.
"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.compute import match_db
from pg.db.connect import connect
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.submit import SubmitSpec, submit
from services.mcp.tools.confirm import Committed, Prepared
from services.mcp.tools.submit import Submitted, _input_schema, _payload

# --- #136 pg_submit_match_proposals ------------------------------------------------------------------------

MATCHES = SubmitSpec(tool="pg_submit_match_proposals", schema="ai/match_proposals.v1",
                     handler_hook=("pg.compute.match_submit", "handle_match_proposals"))


@mcp.catalog_tool
def pg_submit_match_proposals(task_id: str, session_id: str, items: Any = None, basis: Any = None,
                              model_self_report: Any = None, canaries_seen: Any = None, notes: Any = None) -> Submitted:
    payload = _payload(items=items, basis=basis, model_self_report=model_self_report, canaries_seen=canaries_seen,
                       notes=notes)
    return submit(task_id, session_id, payload, MATCHES)


mcp.advertise_input("pg_submit_match_proposals", _input_schema("ai/match_proposals.v1"))


# --- #137 pg_matching_get ----------------------------------------------------------------------------------

class Matching(TypedDict):
    job_id: str
    payments: list[dict]


@mcp.catalog_tool
def pg_matching_get(job_id: str, filter: str = "all") -> Matching:
    me = current_caller()
    with connect() as conn:
        out = match_db.view(conn, job_id, filter)
        require_client(conn, me, out["client_id"])
    return {"job_id": out["job_id"], "payments": out["payments"]}


# --- #138 pg_match_reject_prepare -> pg_match_reject ---------------------------------------------------------

def _reject_check(conn, me, args: dict) -> dict:
    info = match_db.reject_check(conn, me, args.get("job_id", ""), args.get("receipt_id", ""), args.get("reason", ""))
    require_client(conn, me, info["client_id"])
    return {"client_id": info["client_id"], "summary": info["summary"]}


def _reject_apply(conn, me, args: dict, via: str) -> dict:
    require_client(conn, me, _reject_check(conn, me, args)["client_id"])
    return match_db.reject_apply(conn, me, args["job_id"], args["receipt_id"], args["reason"], via)


intents.register(Action("pg_match_reject_prepare", "pg_match_reject", _reject_check, _reject_apply))


def _ask_reject(ctx: Context, job_id: str, receipt_id: str, reason: str = ""):
    return intents.ask(ctx, "pg_match_reject_prepare", {"job_id": job_id, "receipt_id": receipt_id, "reason": reason})


@mcp.catalog_tool
async def pg_match_reject_prepare(job_id: str, receipt_id: str,
                                  answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_reject)],
                                  reason: str = "") -> Prepared:
    return await intents.finish("pg_match_reject_prepare",
                                {"job_id": job_id, "receipt_id": receipt_id, "reason": reason}, answer)


@mcp.catalog_tool
def pg_match_reject(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_match_reject", intent_id, nonce, via="panel")
