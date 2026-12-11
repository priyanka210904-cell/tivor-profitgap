"""Settings → My AI helper (05 §6.7.1; 02 §19.5; 03 §4.5, §7.2, §8.2).

    GET  /api/ai                          ai.status        my AI connections and what the server sees
    POST /api/ai/test                     ai.test          what the server sees now (honest when nothing is connected)
    GET  /api/ai/instructions?app=…       ai.instructions  the steps and the command for one AI app
    POST /api/ai/disconnect               ai.disconnect    revoke my refresh tokens and sessions for one AI; my AI
                                                           work goes back to the waiting list
    GET  /api/ai-work                     aiWork.mine      my live holds on AI work
    POST /api/ai-work/{task_id}/release   aiWork.release   hand one back

The plan tag is worked out exactly as the MCP server does (services/mcp/caller.py, 03 §4.5): an org connector is
`business_verified`; otherwise the `ai_connections` row decides: a business plan verified by an admin is
`business_verified`, a business plan only declared is `business_declared`, anything else `unverified`.
No token or vendor credential is ever read or returned (S5): `refresh_tokens` is touched only to revoke.

`record_connection(conn, …)` is for the MCP server: it creates or refreshes the person's `ai_connections` row on
their first (and every) MCP connection.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from pg.core.errors import not_found
from services.api.auth import require_csrf
from services.api.deps import WebUser, audit, current_user, user_conn
from services.api.idempotency import Ctx, Done, idempotency_key, run_action

router = APIRouter(tags=["ai"], dependencies=[Depends(require_csrf)])   # CSRF on every write (GETs pass)

VENDORS = ("claude", "chatgpt")
BUSINESS_PLANS = ("claude_team", "claude_enterprise", "chatgpt_business", "chatgpt_enterprise")
ORG_PLAN = {"claude": "claude_team", "chatgpt": "chatgpt_business"}
RECENT_MINUTES = 15                     # "reached Tivor just now" = seen within the presence window (03 §7.2)
PRESENCE_WINDOW_MINUTES = 15
TAG_RANK = {"business_verified": 3, "business_declared": 2, "unverified": 1}
WORK_WORDS = {
    "scope": "Choosing the areas to look at",
    "scope_blind": "Choosing the areas, done a different way",
    "recipe": "Working out how to read a file",
    "recipe_test": "Checking how a file is read",
    "read_b": "Reading a file a second time",
    "extraction_test": "Checking the numbers against the original pages",
}

App = Literal["claude", "chatgpt"]


def plan_tag(plan_declared: str | None, verified_by: Any, org_connector: bool) -> str:
    """03 §4.5 (same rule as services/mcp/caller.py `_plan_tag`)."""
    if org_connector:
        return "business_verified"
    if plan_declared not in BUSINESS_PLANS:
        return "unverified"
    return "business_verified" if verified_by is not None else "business_declared"


def _is_uuid(v: str) -> bool:
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def mcp_url() -> str:
    from services.mcp.settings import public_url

    return public_url()


# ------------------------------------------------------------------------------------------------ record_connection

def record_connection(conn, user_id: str, oauth_client_id: str, vendor: str | None, plan_tag: str) -> str | None:
    """Create (first MCP connection) or refresh (every later one) this person's `ai_connections` row for one AI app.

    Call it from the MCP server once per call or per session start, with the caller's own connection.
    - The plan is never taken from the model. A new row from an org connector (plan tag `business_verified`) is
      declared as that AI's business plan; any other new row starts as `personal_test_only` until the person or an
      admin declares a business plan and an admin verifies it (02 §7.3). An existing row keeps its plan.
    - A row that was disconnected or revoked becomes `connected` again (the person signed in again).
    Returns the row id, or None for an app with no vendor yet (a pending registration).
    """
    if vendor not in VENDORS:
        return None
    first_plan = ORG_PLAN[vendor] if plan_tag == "business_verified" else "personal_test_only"
    row = conn.execute(
        """INSERT INTO ai_connections (user_id, vendor, oauth_client_id, plan_declared, status, last_seen_at)
           VALUES (%s, %s, %s, %s, 'connected', now())
           ON CONFLICT (user_id, vendor, oauth_client_id)
           DO UPDATE SET status = 'connected', last_seen_at = now()
           RETURNING id""", (user_id, vendor, oauth_client_id, first_plan)).fetchone()
    return str(row[0])


# -------------------------------------------------------------------------------------------------------- reads

def connections(conn, user_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT a.id::text, a.vendor::text, a.oauth_client_id, coalesce(o.display_name, a.oauth_client_id),
                  coalesce(o.org_connector, false), a.plan_declared::text, a.plan_verified_by,
                  v.display_name, a.plan_verified_at, a.attested_at, a.status, a.first_seen_at, a.last_seen_at
           FROM ai_connections a
           LEFT JOIN oauth_clients o ON o.client_id = a.oauth_client_id
           LEFT JOIN users v ON v.id = a.plan_verified_by
           WHERE a.user_id = %s ORDER BY a.vendor, a.first_seen_at""", (user_id,)).fetchall()
    out = []
    for (cid, vendor, client_id, app, org, plan, verified_by, verifier, verified_at, attested, status, first,
         last) in rows:
        out.append({"id": cid, "vendor": vendor, "app": app, "orgConnector": org, "planDeclared": plan,
                    "planTag": plan_tag(plan, verified_by, org), "verified": org or verified_by is not None,
                    "verifiedBy": verifier, "verifiedAt": _iso(verified_at), "attested": attested is not None,
                    "status": status, "firstSeen": _iso(first), "lastSeen": _iso(last)})
    return out


def vendor_summary(conns: list[dict], vendor: str) -> dict[str, Any]:
    mine = [c for c in conns if c["vendor"] == vendor]
    live = [c for c in mine if c["status"] == "connected"]
    if live:
        best = max(live, key=lambda c: (TAG_RANK[c["planTag"]], c["lastSeen"] or ""))
        last = max((c["lastSeen"] for c in live if c["lastSeen"]), default=None)
        return {"status": "connected", "plan": best["planTag"], "planDeclared": best["planDeclared"],
                "verified": best["verified"], "personal": best["planDeclared"] == "personal_test_only",
                "attested": best["attested"], "lastSeen": last}
    status = "needs_reconnect" if any(c["status"] == "revoked" for c in mine) else "not_connected"
    return {"status": status, "plan": None, "planDeclared": None, "verified": False, "personal": False,
            "attested": False, "lastSeen": None}


def _presence(conn, user_id: str) -> dict[str, Any]:
    row = conn.execute(
        """SELECT p.last_human_signal_at, p.last_signal_kind,
                  p.last_human_signal_at > now() - make_interval(mins => %s),
                  CASE WHEN (u.working_hours->>'start')::time <= (u.working_hours->>'end')::time
                       THEN (now() AT TIME ZONE (u.working_hours->>'tz'))::time
                            BETWEEN (u.working_hours->>'start')::time AND (u.working_hours->>'end')::time
                       ELSE (now() AT TIME ZONE (u.working_hours->>'tz'))::time >= (u.working_hours->>'start')::time
                            OR (now() AT TIME ZONE (u.working_hours->>'tz'))::time <= (u.working_hours->>'end')::time
                  END
           FROM users u LEFT JOIN presence p ON p.user_id = u.id WHERE u.id = %s""",
        (PRESENCE_WINDOW_MINUTES, user_id)).fetchone()
    at, kind, recent, hours = row if row else (None, None, False, False)
    return {"present": bool(recent), "lastSignalAt": _iso(at), "lastSignalKind": kind,
            "insideWorkingHours": bool(hours), "windowMinutes": str(PRESENCE_WINDOW_MINUTES)}


def server_sees(conn, user: WebUser, conns: list[dict], vendor: str | None = None) -> dict[str, Any]:
    """What Tivor's server sees for this person (03 §8.2 pg_connection_status / pg_connection_test)."""
    live = [c for c in conns if c["status"] == "connected" and (vendor is None or c["vendor"] == vendor)]
    best = max(live, key=lambda c: (TAG_RANK[c["planTag"]], c["lastSeen"] or "")) if live else None
    sessions = conn.execute("""SELECT count(*) FROM work_sessions WHERE user_id = %s AND expires_at > now()
                                 AND (%s::text IS NULL OR vendor::text = %s)""",
                            (user.user_id, vendor, vendor)).fetchone()[0]
    holds = conn.execute("""SELECT count(*) FROM leases WHERE user_id = %s AND ended_at IS NULL
                              AND (%s::text IS NULL OR vendor::text = %s)""",
                         (user.user_id, vendor, vendor)).fetchone()[0]
    return {"who": {"id": user.user_id, "name": user.display_name, "email": user.email, "roles": list(user.roles)},
            "vendor": best["vendor"] if best else None, "app": best["app"] if best else None,
            "planTag": best["planTag"] if best else None,
            "canWorkOnRealClients": bool(best and best["planTag"] == "business_verified"),
            "lastSeen": best["lastSeen"] if best else None,
            "openSessions": str(sessions), "liveAiWork": str(holds),
            "presence": _presence(conn, user.user_id)}


@router.get("/api/ai")
def ai_status(user: WebUser = Depends(current_user)):
    with user_conn(user) as conn:
        conns = connections(conn, user.user_id)
        body = {v: vendor_summary(conns, v) for v in VENDORS}
        body |= {"connections": conns, "serverSees": server_sees(conn, user, conns), "mcpUrl": mcp_url()}
        audit(conn, user, "ai.status", "ok")
    return body


INSTRUCTIONS = {
    "claude_web": ["In Claude, open Settings → Connectors and find Tivor.",
                   "Click Connect, then sign in to Tivor with your email, password and code.",
                   "Click Allow, then come back here and press Test connection."],
    "chatgpt_web": ["In ChatGPT, open Apps and find Tivor.",
                    "Click Connect, then sign in to Tivor with your email, password and code.",
                    "Click Allow, then come back here and press Test connection."],
    "claude_code": ["Run the command below in a terminal.",
                    "In Claude Code type /mcp, choose tivor, then Authenticate and sign in to Tivor.",
                    "Keep a Tivor tab open while you work, then press Test connection here."],
    "codex": ["Run the two commands below in a terminal.",
              "Sign in to Tivor in the browser window that opens.",
              "Keep a Tivor tab open while you work, then press Test connection here."],
}


def commands(url: str) -> dict[str, list[str]]:
    return {"claude_code": [f"claude mcp add --transport http tivor {url}"],
            "codex": [f"codex mcp add tivor --url {url}", "codex mcp login tivor"]}


@router.get("/api/ai/instructions")
def ai_instructions(app: Literal["claude_web", "claude_code", "chatgpt_web", "codex"] = Query(...),
                    user: WebUser = Depends(current_user)):
    url = mcp_url()
    with user_conn(user) as conn:
        audit(conn, user, "ai.instructions", "ok")
    return {"app": app, "steps": INSTRUCTIONS[app], "mcpUrl": url, "commands": commands(url).get(app, [])}


class AppBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app: App | None = None


@router.post("/api/ai/test")
def ai_test(body: AppBody, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        conns = connections(conn, user.user_id)
        sees = server_sees(conn, user, conns, body.app)
        connected = sees["vendor"] is not None
        recent = False
        if sees["lastSeen"]:
            recent = datetime.fromisoformat(sees["lastSeen"]) > datetime.now(timezone.utc) - timedelta(
                minutes=RECENT_MINUTES)
        return Done({"ok": connected and recent, "connected": connected, "reachedRecently": recent,
                     "app": body.app, "serverSees": sees})
    return run_action(user, "ai.test", work, key=key, body=body.model_dump(), path="/api/ai/test")


def disconnect(conn, user_id: str, apps) -> dict[str, Any]:
    """`ai.disconnect` (web) and `pg_disconnect` (MCP #5): revoke this person's refresh tokens and work sessions for
    these AI apps and put their held AI work back on the waiting list. NOT_FOUND when nothing was connected."""
    rows = conn.execute("""UPDATE ai_connections SET status = 'disconnected'
                           WHERE user_id = %s AND vendor::text = ANY(%s) AND status = 'connected'
                           RETURNING oauth_client_id""", (user_id, list(apps))).fetchall()
    if not rows:
        raise not_found("AI connection")
    tokens = conn.execute(
        """UPDATE refresh_tokens SET revoked_at = now()
           WHERE user_id = %s AND revoked_at IS NULL
             AND client_id IN (SELECT client_id FROM oauth_clients WHERE vendor::text = ANY(%s))
           RETURNING user_id""", (user_id, list(apps))).fetchall()
    sessions = conn.execute("""UPDATE work_sessions SET expires_at = now()
                               WHERE user_id = %s AND vendor::text = ANY(%s) AND expires_at > now()
                               RETURNING id""", (user_id, list(apps))).fetchall()
    returned = release_holds(conn, user_id, vendors=apps)
    return {"disconnected": list(apps), "connections": str(len(rows)), "tokensRevoked": str(len(tokens)),
            "sessionsEnded": str(len(sessions)), "workReturned": str(len(returned))}


@router.post("/api/ai/disconnect")
def ai_disconnect(body: AppBody, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        apps = (body.app,) if body.app else VENDORS
        return Done(disconnect(conn, user.user_id, apps), audit_reason=",".join(apps))
    return run_action(user, "ai.disconnect", work, key=key, body=body.model_dump(), path="/api/ai/disconnect")


# ------------------------------------------------------------------------------------------------------- aiWork

def release_holds(conn, user_id: str, *, vendors=VENDORS, task_id: str | None = None) -> list[tuple[str, str, str]]:
    """End this person's live holds (all, or one task) and put the work back on the waiting list.
    Returns (task_id, job_id, client_id) per released hold. Row-level security limits it to visible clients."""
    rows = conn.execute(
        """UPDATE leases SET ended_at = now(), end_reason = 'released_other'
           WHERE user_id = %s AND ended_at IS NULL AND vendor::text = ANY(%s)
             AND (%s::uuid IS NULL OR task_id = %s::uuid)
           RETURNING task_id""", (user_id, list(vendors), task_id, task_id)).fetchall()
    ids = [r[0] for r in rows]
    if not ids:
        return []
    back = conn.execute("""UPDATE tasks SET status = 'queued' WHERE id = ANY(%s) AND status = 'claimed'
                           RETURNING id::text, job_id::text, client_id::text""", (ids,)).fetchall()
    found = {r[0]: r for r in back}
    return [found.get(str(i), (str(i), None, None)) for i in ids]


@router.get("/api/ai-work")
def ai_work_mine(user: WebUser = Depends(current_user)):
    with user_conn(user) as conn:
        rows = conn.execute(
            """SELECT t.id::text, t.kind, j.code, c.name, l.claimed_at, l.expires_at, l.vendor::text
               FROM leases l JOIN tasks t ON t.id = l.task_id JOIN jobs j ON j.id = t.job_id
               JOIN clients c ON c.id = t.client_id
               WHERE l.user_id = %s AND l.ended_at IS NULL ORDER BY l.claimed_at""", (user.user_id,)).fetchall()
        audit(conn, user, "aiWork.mine", "ok")
    return {"items": [{"id": tid, "text": f"{WORK_WORDS.get(kind, 'AI work')}: {code} ({client})", "jobCode": code,
                       "client": client, "app": vendor, "startedAt": _iso(start), "holdUntil": _iso(until)}
                      for tid, kind, code, client, start, until, vendor in rows],
            "next_cursor": None}


@router.post("/api/ai-work/{task_id}/release")
def ai_work_release(task_id: str, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        done = release_holds(conn, user.user_id, task_id=task_id) if _is_uuid(task_id) else []
        if not done:
            raise not_found("piece of AI work")
        _, ctx.job_id, ctx.client_id = done[0]
        return Done({"released": task_id})
    return run_action(user, "aiWork.release", work, key=key, body={}, path=f"/api/ai-work/{task_id}/release")
