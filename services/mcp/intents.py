"""Prepare -> human commit (03 §8.1 classes P and H; 02 §10; CLAUDE.md W4).

A P tool checks the request, asks the person to confirm in the app's form (MCP elicitation through the SDK's
resolver: a mid-call form on protocol <= 2025-11-25, an input-required round on >= 2026-07-28), records the
`intents` row (10 minutes) and commits only when the person ticked Confirm. When the app has no forms it returns
a confirm link to the Tivor web page instead. Only the person's answer commits. An H tool commits from the panel with the intent id and the
one-time nonce; the nonce is never placed in any tool result, so a model call is refused with NONCE_MISSING.

    register(Action(prepare_tool="pg_checkin_prepare", commit_tool="pg_checkin", check=..., apply=...))
    def _ask(ctx: Context): return ask(ctx, "pg_checkin_prepare", {})            # the P tool's resolver
    async def pg_checkin_prepare(answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask)]):
        return await finish("pg_checkin_prepare", {}, answer)
    commit(conn, caller, "pg_checkin", intent_id, nonce, via="panel")   # inside the H tool

Every commit is also a human presence signal (CLAUDE.md §9.2 item 11) and is audited.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import uuid
from dataclasses import dataclass
from typing import Any, Callable

import anyio
from pydantic import BaseModel, Field

from mcp.server.elicitation import AcceptedElicitation
from mcp.server.mcpserver import Elicit

from pg.audit import append
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.mcp.caller import Caller, current_caller

INTENT_MINUTES = 10


@dataclass(frozen=True)
class Action:
    prepare_tool: str
    commit_tool: str
    check: Callable[[Any, Caller, dict], dict]        # refuses bad requests; returns {"summary", "client_id"?}
    apply: Callable[[Any, Caller, dict, str], dict]   # the change itself (via = panel | web | elicitation)


ACTIONS: dict[str, Action] = {}
BY_COMMIT: dict[str, Action] = {}


def register(action: Action) -> Action:
    ACTIONS[action.prepare_tool] = action
    BY_COMMIT[action.commit_tool] = action
    return action


class ConfirmForm(BaseModel):
    confirm: bool = Field(title="Confirm", description="Tick to confirm. Nothing changes unless you tick this.")


def app_url() -> str:
    return os.environ.get("APP_URL", "http://localhost:5173").rstrip("/")


def _hash(nonce: str) -> bytes:
    return hashlib.sha256(nonce.encode()).digest()


def _nonce_missing() -> TivorError:
    return TivorError("refused", "NONCE_MISSING", "Only the person can confirm this, by pressing Confirm.",
                      "Ask the person to confirm in the Tivor card, the app's form or the Tivor confirm page.")


def create(conn, caller: Caller, prepare_tool: str, args: dict, client_id: str | None = None) -> tuple[str, str]:
    """Record a pending intent. Returns (intent_id, nonce); the nonce goes only to the panel, never to the model."""
    body = json.dumps(args, sort_keys=True).encode()
    nonce = secrets.token_urlsafe(32)
    intent_id = conn.execute(
        """INSERT INTO intents (user_id, client_id, tool, args_enc, args_sha256, nonce_hash, expires_at)
           VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s)) RETURNING id""",
        (caller.user_id, client_id, prepare_tool, body, hashlib.sha256(body).digest(), _hash(nonce),
         INTENT_MINUTES)).fetchone()[0]
    append(conn, actor_kind="ai_session", channel="mcp", action="intent.prepare", outcome="ok",
           user_id=caller.user_id, client_id=client_id, reason=prepare_tool)
    return str(intent_id), nonce


def _load(conn, intent_id: str) -> tuple | None:
    try:
        uuid.UUID(str(intent_id))
    except ValueError:
        return None
    return conn.execute(
        """SELECT user_id::text, client_id::text, tool, args_enc, nonce_hash, expires_at < now(), committed_at
           FROM intents WHERE id = %s FOR UPDATE""", (intent_id,)).fetchone()


def commit(conn, caller: Caller, commit_tool: str, intent_id: str, nonce: str | None, via: str) -> dict:
    """Commit a pending intent. via = panel (needs the nonce) | web | elicitation (the server asked the person)."""
    action = BY_COMMIT[commit_tool]
    if via == "panel" and not nonce:
        raise _nonce_missing()
    row = _load(conn, intent_id)
    if row is None:
        raise _nonce_missing()
    user_id, client_id, tool, args_enc, nonce_hash, expired, committed_at = row
    if user_id != caller.user_id or tool != action.prepare_tool:
        raise TivorError("not_found", "NOT_FOUND", "That request was not found.", "Prepare it again.")
    if via == "panel" and not hmac.compare_digest(bytes(nonce_hash), _hash(nonce)):
        raise _nonce_missing()
    if committed_at is not None:
        return {"status": "already_confirmed", "intent_id": intent_id}
    if expired:
        raise TivorError("refused", "INTENT_EXPIRED", "This request ran out after 10 minutes. Nothing was changed.",
                         "Prepare it again and confirm within 10 minutes.")
    args = json.loads(bytes(args_enc))
    action.check(conn, caller, args)                         # the state may have moved since it was prepared
    conn.execute(
        """INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind) VALUES (%s, now(), %s)
           ON CONFLICT (user_id) DO UPDATE SET last_human_signal_at = now(),
                                               last_signal_kind = EXCLUDED.last_signal_kind""",
        (caller.user_id, "elicitation" if via == "elicitation" else "human_commit"))
    result = action.apply(conn, caller, args, via)
    conn.execute("UPDATE intents SET committed_at = now(), committed_via = %s WHERE id = %s", (via, intent_id))
    append(conn, actor_kind="person", channel="mcp" if via != "web" else "web", action="intent.commit",
           outcome="ok", user_id=caller.user_id, client_id=client_id, reason=f"{commit_tool} via {via}")
    return {"status": "confirmed", "intent_id": intent_id, "result": result}


def ask(ctx, prepare_tool: str, args: dict):
    """Resolver body of every P tool (runs before the tool, on every protocol round). Checks the request and asks
    the person with the confirm form, only when the app declared form support; otherwise returns None."""
    caps = ctx.client_capabilities
    if caps is None or caps.elicitation is None:
        return None
    action = ACTIONS[prepare_tool]
    with connect() as conn:
        info = action.check(conn, current_caller(), args)
    return Elicit(info["summary"] + " Nothing changes unless you tick Confirm.", ConfirmForm)


async def finish(prepare_tool: str, args: dict, answer) -> dict:
    """Tool body of every P tool: record the intent once, then commit only if the person ticked Confirm."""
    me = current_caller()
    action = ACTIONS[prepare_tool]
    confirmed = isinstance(answer, AcceptedElicitation) and answer.data is not None and answer.data.confirm
    no_form = isinstance(answer, AcceptedElicitation) and answer.data is None

    def _run():
        with connect() as conn:
            info = action.check(conn, me, args)
            intent_id, _nonce = create(conn, me, prepare_tool, args, info.get("client_id"))
            expires = conn.execute("SELECT expires_at FROM intents WHERE id = %s", (intent_id,)).fetchone()[0]
            if confirmed:
                return commit(conn, me, action.commit_tool, intent_id, None, via="elicitation")
            return {"intent_id": intent_id, "expires_at": expires.isoformat()}

    out = await anyio.to_thread.run_sync(_run)
    if confirmed:
        return out
    if no_form:
        return {"status": "pending", **out, "confirm_url": f"{app_url()}/confirm/{out['intent_id']}",
                "message": "Nothing has changed yet. Ask the person to open the link and press Confirm within "
                           "10 minutes."}
    return {"status": "not_confirmed", **out, "message": "The person did not confirm. Nothing was changed."}
