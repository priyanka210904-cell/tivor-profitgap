"""Settings → Team, admins only (05 §6.7.2; 02 §7.3, §19.5; 03 §4.5, §8.9).

    GET  /api/team                              team.list          people, roles, AI line (declared / verified),
                                                                   this month's AI-work hours, last active
    POST /api/team/invites                      team.invite        add a person (role, clients they can see)
    POST /api/team/{user_id}                    team.change        change_role | suspend | set_budget |
                                                                   declare_plan | confirm_seat | approve_ai_app
    POST /api/team/{user_id}/ai-work/release    aiWork.releaseFor  hand back their unfinished AI work

`confirm_seat` is the admin's plan verification (02 §7.3 "Verify business seat"): it writes
`ai_connections.plan_verified_by / plan_verified_at` for one connection of that person. Declaring is never verifying,
and a personal plan can never be verified as a business seat (REFUSED_PLAN). Every change is one audit row whose
reason names the change; every refusal is logged too (run_action).

Invites: the person is added at once (status active, no password yet). Invite emails are not built: the response
says `emailSent: false` instead of pretending.
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from pg.core.errors import TivorError, not_found
from services.api.auth import require_csrf
from services.api.deps import WebUser, audit, current_user, require_roles, user_conn
from services.api.idempotency import Ctx, Done, audit_refusal, idempotency_key, run_action
from services.api.routes.ai import BUSINESS_PLANS, _iso, _is_uuid, connections, release_holds

router = APIRouter(tags=["team"], dependencies=[Depends(require_csrf)])   # CSRF on every write (GETs pass)

ROLES = ("admin", "analyst", "reviewer", "builder")
PLANS = BUSINESS_PLANS + ("personal_test_only",)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HOURS = re.compile(r"^\d{1,4}(\.\d)?$")
DEFAULT_HOURS = {"start": "07:00", "end": "21:00"}      # 03 §7.2, in the person's own time zone


def _admin(user: WebUser, action: str) -> None:
    try:
        require_roles(user, "admin")
    except TivorError as err:
        raise audit_refusal(user, action, err) from None


def _bad(field: str, message: str, problem: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, "Check the highlighted field and try again.",
                      details={"field_errors": [{"field": field, "problem": problem}]})


# ------------------------------------------------------------------------------------------------------ team.list

def _cursor(raw: str | None) -> tuple[str, str] | None:
    if not raw:
        return None
    try:
        at, uid = base64.urlsafe_b64decode(raw.encode()).decode().split("|")
        uuid.UUID(uid)
        return at, uid
    except Exception:
        raise _bad("cursor", "That page link is not valid.", "bad cursor") from None


def people(conn, limit: int, after: tuple[str, str] | None = None) -> tuple[list[dict], tuple | None]:
    """`team.list` (web) and `pg_team_list` (MCP #76): the people, newest first, and the cursor key of the last row
    when there are more. Admins only (the callers check)."""
    rows = conn.execute(
        """SELECT u.id::text, u.display_name, u.email::text, u.roles::text[], u.status,
                  u.monthly_ai_hours_budget, u.max_leases,
                  round(coalesce((SELECT sum(extract(epoch FROM least(coalesce(l.ended_at, now()), l.expires_at)
                                                                - l.claimed_at))
                                  FROM leases l WHERE l.user_id = u.id
                                    AND l.claimed_at >= date_trunc('month', now())), 0) / 3600, 1),
                  (SELECT count(*) FROM jobs j WHERE j.owner_id = u.id
                     AND j.created_at >= date_trunc('month', now())),
                  greatest(u.last_web_seen_at, p.last_human_signal_at)
                  , u.created_at,
                  (SELECT count(*) FROM jobs j WHERE j.owner_id = u.id
                     AND j.status NOT IN ('draft', 'delivered', 'recalled', 'cancelled', 'archived', 'purged'))
           FROM users u LEFT JOIN presence p ON p.user_id = u.id
           WHERE %s::timestamptz IS NULL OR (u.created_at, u.id) < (%s::timestamptz, %s::uuid)
           ORDER BY u.created_at DESC, u.id DESC LIMIT %s""",
        (after and after[0], after and after[0], after and after[1], limit + 1)).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    items = []
    for uid, name, email, roles, status, budget, max_leases, used, jobs, last, _created, active in rows:
        items.append({"id": uid, "name": name, "email": email, "roles": roles, "status": status,
                      "budgetHours": str(budget), "usedHours": str(Decimal(used)), "jobsThisMonth": str(jobs),
                      "activeJobs": str(active), "maxLiveAiWork": str(max_leases), "lastActive": _iso(last),
                      "connections": connections(conn, uid)})
    return items, ((rows[-1][10].isoformat(), rows[-1][0]) if more else None)


@router.get("/api/team")
def team_list(limit: int = Query(20, ge=1, le=50), cursor: str | None = Query(None, max_length=200),
              user: WebUser = Depends(current_user)):
    _admin(user, "team.list")
    after = _cursor(cursor)
    with user_conn(user) as conn:
        items, last = people(conn, limit, after)
        pending = conn.execute("""SELECT client_id, display_name, registration, created_at FROM oauth_clients
                                  WHERE status = 'pending' ORDER BY created_at""").fetchall()
        audit(conn, user, "team.list", "ok")
    nxt = base64.urlsafe_b64encode(f"{last[0]}|{last[1]}".encode()).decode() if last else None
    return {"items": items, "next_cursor": nxt,
            "pendingApps": [{"id": cid, "name": n, "registration": reg, "createdAt": _iso(at)}
                            for cid, n, reg, at in pending]}


# ---------------------------------------------------------------------------------------------------- team.invite

class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    role: Literal["admin", "analyst", "reviewer", "builder"]
    client_ids: list[str] = Field(default_factory=list, max_length=500)
    tz: str | None = Field(default=None, max_length=64)


def invite_person(conn, actor_id: str, name: str, email: str, role: str, client_ids: list[str],
                  tz: str | None = None) -> dict:
    """`team.invite` (web) and `pg_team_change` action `invite` (MCP #77). Invite emails are not built."""
    email = email.strip()
    if not EMAIL.match(email):
        raise _bad("email", "That email address does not look right.", "not an email address")
    if role not in ROLES:
        raise _bad("role", "Pick one of the roles: admin, analyst, reviewer, builder.", "unknown role")
    if conn.execute("SELECT 1 FROM users WHERE email = %s", (email,)).fetchone():
        raise _bad("email", "Someone with this email is already on the team.", "already on the team")
    tz = tz or "UTC"
    if not conn.execute("SELECT 1 FROM pg_timezone_names WHERE name = %s", (tz,)).fetchone():
        raise _bad("tz", "That time zone is not known.", "unknown time zone")
    clients = [c for c in client_ids if _is_uuid(c)]
    if len(clients) != len(client_ids):
        raise _bad("client_ids", "One of the clients was not found.", "unknown client")
    pid = str(uuid.uuid4())
    conn.execute("""INSERT INTO users (id, workos_user_id, email, display_name, roles, working_hours)
                    VALUES (%s, %s, %s, %s, %s::role_t[], %s::jsonb)""",
                 (pid, f"invite:{pid}", email, name.strip(), [role], json.dumps({"tz": tz} | DEFAULT_HOURS)))
    for cid in clients:
        if not conn.execute("SELECT 1 FROM clients WHERE id = %s", (cid,)).fetchone():
            raise _bad("client_ids", "One of the clients was not found.", "unknown client")
        conn.execute("""INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)
                        ON CONFLICT DO NOTHING""", (cid, pid, actor_id))
    return {"person": {"id": pid, "name": name.strip(), "email": email, "roles": [role], "clientIds": clients},
            "emailSent": False}


@router.post("/api/team/invites", status_code=201)
def team_invite(body: Invite, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        require_roles(user, "admin")
        return Done(invite_person(conn, user.user_id, body.name, body.email, body.role, body.client_ids, body.tz),
                    status=201, audit_reason=body.role)
    return run_action(user, "team.invite", work, key=key, body=body.model_dump(), path="/api/team/invites")


# ---------------------------------------------------------------------------------------------------- team.change

class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["change_role", "suspend", "unsuspend", "set_budget", "declare_plan", "confirm_seat",
                    "approve_ai_app"]
    roles: list[Literal["admin", "analyst", "reviewer", "builder"]] | None = Field(default=None, max_length=4)
    value: str | None = Field(default=None, max_length=16)
    connection_id: str | None = None
    plan: Literal["claude_team", "claude_enterprise", "chatgpt_business", "chatgpt_enterprise",
                  "personal_test_only"] | None = None
    oauth_client_id: str | None = Field(default=None, max_length=2048)
    vendor: Literal["claude", "chatgpt"] | None = None


def _other_admins(conn, user_id: str) -> int:
    return conn.execute("""SELECT count(*) FROM users WHERE status = 'active' AND 'admin' = ANY(roles)
                           AND id <> %s""", (user_id,)).fetchone()[0]


def _connection(conn, user_id: str, connection_id: str | None) -> tuple[str, str]:
    row = conn.execute("""SELECT id::text, plan_declared::text FROM ai_connections WHERE id = %s AND user_id = %s""",
                       (connection_id, user_id)).fetchone() if connection_id and _is_uuid(connection_id) else None
    if row is None:
        raise not_found("AI connection")
    return row


def change_person(conn, actor_id: str, user_id: str, change: Change) -> dict:
    """`team.change` (web) and `pg_team_change` (MCP #77). Refused: removing the last admin, suspending yourself, a
    personal plan verified as a business seat."""
    person = conn.execute("SELECT roles::text[], status FROM users WHERE id = %s",
                          (user_id,)).fetchone() if _is_uuid(user_id) else None
    if person is None:
        raise not_found("person")
    roles, status = person
    a = change.action
    if a == "change_role":
        if not change.roles:
            raise _bad("roles", "Pick at least one role.", "at least one role")
        if "admin" in roles and "admin" not in change.roles and status == "active" and not _other_admins(conn, user_id):
            raise TivorError("refused", "REFUSED_ROLE", "You can't remove the last admin.",
                             "Make someone else an admin first.")
        conn.execute("UPDATE users SET roles = %s::role_t[] WHERE id = %s", (sorted(set(change.roles)), user_id))
    elif a in ("suspend", "unsuspend"):
        if a == "suspend":
            if user_id == actor_id:
                raise TivorError("refused", "REFUSED_ROLE", "You can't pause yourself.",
                                 "Ask another admin to do it.")
            if "admin" in roles and not _other_admins(conn, user_id):
                raise TivorError("refused", "REFUSED_ROLE", "You can't remove the last admin.",
                                 "Make someone else an admin first.")
        conn.execute("UPDATE users SET status = %s WHERE id = %s",
                     ("suspended" if a == "suspend" else "active", user_id))
    elif a == "set_budget":
        if not change.value or not HOURS.match(change.value):
            raise _bad("value", "The budget must be a number of hours, like 40 or 12.5.", "hours, e.g. 40")
        conn.execute("UPDATE users SET monthly_ai_hours_budget = %s WHERE id = %s",
                     (Decimal(change.value), user_id))
    elif a == "declare_plan":
        if change.plan is None:
            raise _bad("plan", "Pick the AI plan.", "required")
        cid, _ = _connection(conn, user_id, change.connection_id)
        conn.execute("""UPDATE ai_connections SET plan_declared = %s,
                               plan_verified_by = CASE WHEN plan_declared = %s::plan_t THEN plan_verified_by END,
                               plan_verified_at = CASE WHEN plan_declared = %s::plan_t THEN plan_verified_at END
                        WHERE id = %s""", (change.plan, change.plan, change.plan, cid))
    elif a == "confirm_seat":
        cid, plan = _connection(conn, user_id, change.connection_id)
        if plan not in BUSINESS_PLANS:
            raise TivorError("refused", "REFUSED_PLAN", "A personal plan can't be verified as a business seat.",
                             "Check the AI company's admin console first; if it is a business seat, declare "
                             "the business plan, then verify it.")
        conn.execute("""UPDATE ai_connections SET plan_verified_by = %s, plan_verified_at = now()
                        WHERE id = %s""", (actor_id, cid))
    elif a == "approve_ai_app":
        if not change.oauth_client_id or change.vendor is None:
            raise _bad("oauth_client_id", "Pick the AI app and say whether it is Claude or ChatGPT.",
                       "oauth_client_id and vendor are required")
        done = conn.execute("""UPDATE oauth_clients SET status = 'approved', vendor = %s, approved_by = %s,
                                      approved_at = now()
                               WHERE client_id = %s AND status = 'pending' RETURNING client_id""",
                            (change.vendor, actor_id, change.oauth_client_id)).fetchone()
        if done is None:
            raise not_found("waiting AI app")
    return {"ok": True, "action": a, "user_id": user_id}


@router.post("/api/team/{user_id}")
def team_change(user_id: str, body: Change, user: WebUser = Depends(current_user),
                key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        require_roles(user, "admin")
        return Done(change_person(conn, user.user_id, user_id, body), audit_reason=body.action)
    return run_action(user, "team.change", work, key=key, body=body.model_dump(), path=f"/api/team/{user_id}")


# ---------------------------------------------------------------------------------------------- aiWork.releaseFor

@router.post("/api/team/{user_id}/ai-work/release")
def ai_work_release_for(user_id: str, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        require_roles(user, "admin")
        if not _is_uuid(user_id) or not conn.execute("SELECT 1 FROM users WHERE id = %s", (user_id,)).fetchone():
            raise not_found("person")
        done = release_holds(conn, user_id)
        return Done({"released": str(len(done)), "user_id": user_id})
    return run_action(user, "aiWork.releaseFor", work, key=key, body={},
                      path=f"/api/team/{user_id}/ai-work/release")
