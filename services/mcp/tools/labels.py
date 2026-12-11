"""Step 7's label tools (03 §8 #39, #40; 02 §19 `labels.queue`, `labels.decide`; U7 parity, deviation D16):
#39 pg_label_queue (R), #40 pg_label_decide_prepare -> pg_label_decide (P -> H).

The queue lists the payments step 7's sorting passes did not agree on, largest money first, each with its options and
the recommendation exactly as pg_questions shows it (only when code confirmed its proof). The decide pair records the
person's categories through the human commit; the model can prepare but never commit. Both use pg.labels.decide.
"""

from __future__ import annotations

from typing import Annotated, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.db.connect import connect
from pg.labels import decide
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.mcp.tools.questions import _recommendation

# --- #39 pg_label_queue -------------------------------------------------------------------------------------


class LabelQueue(TypedDict):
    job_id: str
    items: list[dict]


@mcp.catalog_tool
def pg_label_queue(job_id: str) -> LabelQueue:
    me = current_caller()
    with connect() as conn:
        out = decide.queue(conn, job_id)
        require_client(conn, me, out["client_id"])
        items = [dict(i, recommendation=_recommendation(conn, "question", i["q_id"])) for i in out["items"]]
    return {"job_id": out["job_id"], "items": items}


# --- #40 pg_label_decide_prepare -> pg_label_decide ---------------------------------------------------------

def _decide_check(conn, me, args: dict) -> dict:
    info = decide.decide_check(conn, me, args.get("job_id", ""), args.get("items") or [])
    require_client(conn, me, info["client_id"])
    return {"client_id": info["client_id"], "summary": info["summary"]}


def _decide_apply(conn, me, args: dict, via: str) -> dict:
    require_client(conn, me, _decide_check(conn, me, args)["client_id"])
    return decide.decide_apply(conn, me, args["job_id"], args.get("items") or [], via)


intents.register(Action("pg_label_decide_prepare", "pg_label_decide", _decide_check, _decide_apply))


def _ask_decide(ctx: Context, job_id: str, items: list[dict] | None = None):
    return intents.ask(ctx, "pg_label_decide_prepare", {"job_id": job_id, "items": items or []})


@mcp.catalog_tool
async def pg_label_decide_prepare(job_id: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_decide)],
                                  items: list[dict] | None = None) -> Prepared:
    return await intents.finish("pg_label_decide_prepare", {"job_id": job_id, "items": items or []}, answer)


@mcp.catalog_tool
def pg_label_decide(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_label_decide", intent_id, nonce, via="panel")
