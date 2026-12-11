"""Session, identity and AI connection tools (03 §8.2): #1 pg_whoami, #2 pg_connection_status, #3 pg_connection_test,
#4 pg_connect_instructions, #5 pg_disconnect_prepare -> pg_disconnect, #6 pg_account_link, #7 pg_open_in_web.

#2, #4 and #5 reuse the web twins' code (services/api/routes/ai.py: ai.status, ai.instructions, ai.disconnect).
"""

from __future__ import annotations

from typing import Annotated, Literal, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.db.questions import is_uuid
from services.mcp import intents
from services.mcp.caller import current_caller
from services.mcp.intents import Action, ConfirmForm, app_url
from services.mcp.pack import PACK
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared


MAX_CLIENTS = 50      # pg_clients_list (with filter) lists the rest


class ClientRef(TypedDict):
    id: str
    code: str
    name: str


class WhoAmI(TypedDict):
    user_id: str
    email: str
    display_name: str
    roles: list[str]
    vendor: str | None
    plan_tag: str
    clients: list[ClientRef]
    clients_total: int
    active_leases: int
    presence_last_signal: str | None
    server_tools_version: str


@mcp.catalog_tool
def pg_whoami() -> WhoAmI:
    me = current_caller()
    with connect() as conn:
        clients = conn.execute(          # the person's own clients first; at most MAX_CLIENTS (03 §4.8 size cap)
            """SELECT c.id::text, c.code, c.name FROM clients c WHERE c.id = ANY(%s::uuid[])
               ORDER BY EXISTS (SELECT 1 FROM client_members m WHERE m.client_id = c.id AND m.user_id = %s) DESC,
                        c.code""",
            (list(me.client_ids), me.user_id),
        ).fetchall()
        leases = conn.execute(
            "SELECT count(*) FROM leases WHERE user_id = %s AND ended_at IS NULL", (me.user_id,)
        ).fetchone()[0]
        presence = conn.execute(
            "SELECT last_human_signal_at FROM presence WHERE user_id = %s", (me.user_id,)
        ).fetchone()
    return {
        "user_id": me.user_id, "email": me.email, "display_name": me.display_name, "roles": list(me.roles),
        "vendor": me.vendor, "plan_tag": me.plan_tag,
        "clients": [{"id": c[0], "code": c[1], "name": c[2]} for c in clients[:MAX_CLIENTS]],
        "clients_total": len(clients),
        "active_leases": leases,
        "presence_last_signal": presence[0].isoformat() if presence else None,
        "server_tools_version": PACK.descriptions_version,
    }


class ConnectionTest(TypedDict):
    ok: bool
    oauth_client_id: str
    vendor: str | None
    plan_tag: str
    company_seat: bool
    note: str


@mcp.catalog_tool
def pg_connection_test() -> ConnectionTest:
    me = current_caller()
    company = me.plan_tag == "business_verified"
    note = ("This connection counts as a company seat: real client work is allowed." if company else
            "This connection is not a verified company seat yet: you can work only on test clients.")
    return {"ok": True, "oauth_client_id": me.oauth_client_id, "vendor": me.vendor,
            "plan_tag": me.plan_tag, "company_seat": company, "note": note}


# --- #2 pg_connection_status (web twin ai.status) ------------------------------------------------------------

PRESENT_MINUTES = 15            # the presence window (03 §7.2)


def _web_user(me):
    from services.api.deps import WebUser

    return WebUser(user_id=me.user_id, email=me.email, display_name=me.display_name, roles=me.roles)


class ConnectionStatus(TypedDict):
    mine: dict
    connections: list[dict]
    team: dict


@mcp.catalog_tool
def pg_connection_status() -> ConnectionStatus:
    from services.api.routes.ai import connections, server_sees

    me = current_caller()
    with connect() as conn:
        conns = connections(conn, me.user_id)
        sees = server_sees(conn, _web_user(me), conns, me.vendor)
        present, sessions, waiting, mine = conn.execute(
            """SELECT (SELECT count(*) FROM presence
                        WHERE last_human_signal_at > now() - make_interval(mins => %s)),
                      (SELECT count(*) FROM work_sessions WHERE expires_at > now()),
                      (SELECT count(*) FROM tasks WHERE status = 'queued'),
                      (SELECT count(*) FROM tasks WHERE status = 'queued' AND vendor_required::text = %s)""",
            (PRESENT_MINUTES, me.vendor or "")).fetchone()
    return {"mine": {"vendor": me.vendor, "plan_tag": me.plan_tag,
                     "company_seat": me.plan_tag == "business_verified",
                     "open_sessions": sees["openSessions"], "live_ai_work": sees["liveAiWork"],
                     "last_seen": sees["lastSeen"], "present": sees["presence"]["present"],
                     "inside_working_hours": sees["presence"]["insideWorkingHours"]},
            "connections": [{"vendor": c["vendor"], "app": c["app"], "plan_tag": c["planTag"],
                             "status": c["status"], "last_seen": c["lastSeen"]} for c in conns],
            "team": {"people_present": str(present), "open_sessions": str(sessions),
                     "ai_work_waiting": str(waiting), "ai_work_waiting_for_my_ai": str(mine)}}


# --- #4 pg_connect_instructions (web twin ai.instructions) ---------------------------------------------------

class ConnectInstructions(TypedDict):
    app: str
    steps: list[str]
    mcp_url: str
    commands: list[str]


@mcp.catalog_tool
def pg_connect_instructions(app: Literal["claude_web", "claude_code", "chatgpt_web", "codex"]) -> ConnectInstructions:
    from services.api.routes.ai import INSTRUCTIONS, commands
    from services.mcp.settings import public_url

    current_caller()
    url = public_url()
    return {"app": app, "steps": INSTRUCTIONS[app], "mcp_url": url, "commands": commands(url).get(app, [])}


# --- #5 pg_disconnect_prepare -> pg_disconnect (web twin ai.disconnect) --------------------------------------

def _disconnect_check(conn, me, args: dict) -> dict:
    if me.vendor is None:
        raise TivorError("refused", "REFUSED_WRONG_AI", "This AI app is not set up for Tivor, so there is nothing "
                         "to disconnect.", "Ask an admin to check the app in Settings > Team.")
    if not conn.execute("""SELECT 1 FROM ai_connections WHERE user_id = %s AND vendor::text = %s
                           AND status = 'connected'""", (me.user_id, me.vendor)).fetchone():
        raise TivorError("not_found", "NOT_FOUND", "This AI helper is not connected.", "Nothing to do.")
    name = {"claude": "Claude", "chatgpt": "ChatGPT"}[me.vendor]
    return {"summary": f"Disconnect {name} from Tivor: its Tivor sign-in ends and any AI work you hold goes back "
                       "to the waiting list."}


def _disconnect_apply(conn, me, args: dict, via: str) -> dict:
    from services.api.routes.ai import disconnect

    return disconnect(conn, me.user_id, (me.vendor,))


intents.register(Action("pg_disconnect_prepare", "pg_disconnect", _disconnect_check, _disconnect_apply))


def _ask_disconnect(ctx: Context):
    return intents.ask(ctx, "pg_disconnect_prepare", {})


@mcp.catalog_tool
async def pg_disconnect_prepare(answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_disconnect)]) -> Prepared:
    return await intents.finish("pg_disconnect_prepare", {}, answer)


@mcp.catalog_tool
def pg_disconnect(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_disconnect", intent_id, nonce, via="panel")


# --- #6 pg_account_link ---------------------------------------------------------------------------------------

class AccountLink(TypedDict):
    kind: str
    link: str
    expires_at: str | None
    recovery_page_built: bool
    note: str


@mcp.catalog_tool
def pg_account_link(kind: Literal["forgot_password", "lost_device"]) -> AccountLink:
    """Honest state: Tivor has no self-service recovery page (the sign-in page says resets are done by a person).
    The link opens Tivor's sign-in page; an admin resets the password or the code device."""
    current_caller()
    what = "password" if kind == "forgot_password" else "code device"
    return {"kind": kind, "link": f"{app_url()}/login", "expires_at": None, "recovery_page_built": False,
            "note": f"Tivor has no self-service recovery page yet. An admin resets your {what}: ask them in person. "
                    "Never type a password or code in this chat; type them only on Tivor's own page."}


# --- #7 pg_open_in_web (web.deepLink) -------------------------------------------------------------------------

# screen -> (path template, the ids it needs); the web app's own routes (apps/web/src/app.ts).
SCREENS: dict[str, tuple[str, tuple[str, ...]]] = {
    "home": ("/", ()), "new_job": ("/new", ()),
    "job": ("/jobs/{job_id}", ("job_id",)), "questions": ("/jobs/{job_id}/questions", ("job_id",)),
    "signoff": ("/jobs/{job_id}/signoff", ("job_id",)),
    "settings": ("/settings", ()), "my_ai": ("/settings#helpers", ()), "team": ("/settings#team", ()),
    "clients": ("/settings#clients", ()), "rules": ("/settings#rules", ()), "activity": ("/settings#activity", ()),
    "build_checks": ("/build-checks", ()), "build_check": ("/build-checks/{build_check_id}", ("build_check_id",)),
    "solution": ("/solutions/{solution_id}", ("solution_id",)), "opportunities": ("/opportunities", ()),
}
Screen = Literal["home", "new_job", "job", "questions", "signoff", "settings", "my_ai", "team", "clients", "rules",
                 "activity", "build_checks", "build_check", "solution", "opportunities"]


class WebLink(TypedDict):
    screen: str
    link: str


@mcp.catalog_tool
def pg_open_in_web(screen: Screen, ids: dict[str, str] | None = None) -> WebLink:
    current_caller()
    path, needs = SCREENS[screen]
    ids = ids or {}
    values = {}
    for key in needs:
        if not is_uuid(str(ids.get(key, ""))):
            raise TivorError("invalid", "SCHEMA", f"This screen needs {key}.",
                             f"Pass ids as {{\"{key}\": \"<id>\"}}, using the id from an earlier Tivor result.")
        values[key] = str(ids[key])
    return {"screen": screen, "link": app_url() + path.format(**values)}
