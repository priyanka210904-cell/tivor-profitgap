"""Step 9 and 11 reading tools and the answer commit (03 §8.5): #42 pg_questions (R), #43 pg_answer_prepare ->
pg_answer (P -> H), #44 pg_verify (R), #45 pg_issues (R).

Questions are shown only once tested (status open, answered or assumed): options neutrally first with their
code-computed effects, then the whole recommendation (only when code confirmed it: status shown). A choice that
differs from the recommended option needs the person's reason. No tool here closes a red-team issue.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.core.errors import TivorError
from pg.db import questions as Q
from pg.db.connect import connect
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.orchestrator import hooks

SHOWN = Q.SHOWN
_text = Q._text


def _job(conn, me, job_id: str) -> tuple[str, str, str]:
    row = Q.job_row(conn, job_id)
    require_client(conn, me, row[0])
    return row


def _recommendation(conn, subject_type: str, subject_id: str) -> dict | None:
    rec = Q.recommendation(conn, subject_type, subject_id)
    if rec is None:
        return None
    return {"option_key": rec["option_key"], "strength": rec["strength"], "why": rec["why"],
            "proof": [{k: p[k] for k in ("kind", "ref", "confirmed", "printed_value")} for p in rec["proof"]],
            "counter_evidence": rec["counter_evidence"], "would_change_if": rec["would_change_if"]}


class QuestionList(TypedDict):
    job_id: str
    questions: list[dict]


@mcp.catalog_tool
def pg_questions(job_id: str, filter: str = "open") -> QuestionList:
    me = current_caller()
    statuses = ("open",) if filter == "open" else SHOWN
    with connect() as conn:
        client_id = _job(conn, me, job_id)[0]
        # step 7's account-class questions also carry the account and the classes: the option marked
        # needs "class" is answered with account_class, one of those keys (pg_answer_prepare)
        out = [{"q_id": q["q_id"], "kind": q["kind"], "status": q["status"], "answer": q["answer"], "text": q["text"],
                "options": [{"option_key": o["option_key"], "label": o["label"],
                             "effect": o["effect_ref"] if o["effect_ref"] else
                             ("no figure yet" if o["effect_none_reason"] == "no_figure_yet" else "not a number"),
                             **({"needs": o["needs"]} if o.get("needs") else {})}
                            for o in q["options"]],
                **({"account": q["account"], "classes": q["classes"]} if "classes" in q else {}),
                "recommendation": _recommendation(conn, "question", q["q_id"])}
               for q in Q.rows(conn, client_id, job_id, statuses)]
    return {"job_id": job_id, "questions": out}


# --- #43 save answers --------------------------------------------------------------------------------------

def _answer_check(conn, me, args: dict) -> dict:
    require_client(conn, me, Q.job_row(conn, args.get("job_id", ""))[0])
    return Q.answer_check(conn, me, args["job_id"], args.get("answers") or [], bool(args.get("finish")))


def _answer_apply(conn, me, args: dict, via: str) -> dict:
    require_client(conn, me, Q.job_row(conn, args["job_id"])[0])
    return Q.answer_apply(conn, me, args["job_id"], args.get("answers") or [], bool(args.get("finish")), via)


intents.register(Action("pg_answer_prepare", "pg_answer", _answer_check, _answer_apply))


def _ask_answer(ctx: Context, job_id: str, answers: list[dict] | None = None, finish: bool = False):
    return intents.ask(ctx, "pg_answer_prepare", {"job_id": job_id, "answers": answers or [], "finish": finish})


@mcp.catalog_tool
async def pg_answer_prepare(job_id: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_answer)],
                            answers: list[dict] | None = None, finish: bool = False) -> Prepared:
    return await intents.finish("pg_answer_prepare", {"job_id": job_id, "answers": answers or [], "finish": finish},
                                answer)


@mcp.catalog_tool
def pg_answer(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_answer", intent_id, nonce, via="panel")


# --- #44 look up a figure ----------------------------------------------------------------------------------

class VerifyResult(TypedDict):
    query_id: str
    rows: list[dict]
    truncated: bool
    next_cursor: str | None      # 04 §13.3: pass back as query.args.cursor for the next 20 rows


@mcp.catalog_tool
def pg_verify(job_id: str, query: dict[str, Any], session_id: str | None = None,
              task_id: str | None = None) -> VerifyResult:
    me = current_caller()
    run = hooks.get("verify_query")
    with connect() as conn:
        _job(conn, me, job_id)
        if run is None:
            raise TivorError("invalid", "INPUTS_NOT_READY", "Looking up locked figures is not available yet.",
                             f"Nothing to retry now: {hooks.missing('verify_query')}.")
        blind = False
        if task_id:
            kind = conn.execute("SELECT kind FROM tasks WHERE id::text = %s AND job_id::text = %s",
                                (task_id, job_id)).fetchone()
            blind = bool(kind) and kind[0] == "compute_test"       # step-8 checker: no locked-model values
        out = run(conn, job_id, query, blind=blind, task_id=task_id)
    rows = out["rows"][:20]
    return {"query_id": out["query_id"], "rows": rows, "truncated": bool(out.get("truncated")) or len(out["rows"]) > 20,
            "next_cursor": out.get("next_cursor")}


# --- #45 the red-team issues ---------------------------------------------------------------------------------

class IssueList(TypedDict):
    job_id: str
    issues: list[dict]


@mcp.catalog_tool
def pg_issues(job_id: str) -> IssueList:
    me = current_caller()
    with connect() as conn:
        _job(conn, me, job_id)
        rows = conn.execute(
            """SELECT id::text, severity, kind, finding_kind, text_enc, figure_refs, round, status FROM issues
               WHERE job_id = %s ORDER BY round, severity, id""", (job_id,)).fetchall()
        issues = [{"issue_id": i, "severity": sev, "kind": kind, "finding_kind": fk, "text": _text(t),
                   "figure_refs": refs, "round": rnd, "status": st,
                   "needs_person": kind == "judgment" and st in ("open", "replied"),
                   "recommendation": _recommendation(conn, "issue", i)}
                  for i, sev, kind, fk, t, refs, rnd, st in rows]
    return {"job_id": job_id, "issues": issues}
