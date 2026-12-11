"""Team and admin tools (03 §8.8, §8.9, §8.9a and the round-2 additions; 02 §19.5 web twins):

    #75  pg_asks_list                                         asks.list          (web box not built: honest empty)
    #76  pg_team_list                                         team.list
    #77  pg_team_change_prepare -> pg_team_change             team.invite / team.change
    #78  pg_settings_get                                      rules.get
         pg_settings_change_prepare -> pg_settings_change     rules.update
    #79  pg_audit_query                                       audit.query
         pg_audit_export_link                                 audit.exportLink   (file not built: web link)
    #84  pg_signoff_remind                                    signoff.remind     (in-app only; never email)
    #94  pg_viewers_list                                      viewers.list
    #95  pg_viewer_change_prepare -> pg_viewer_change         viewers.invite / viewers.suspend
    #101 pg_notification_prefs_prepare -> pg_notification_prefs  notifications.prefs

Where the web code exists the tools call it (services/api/routes/team.py, settings.py, activity.py); the rest lives in
shared modules (pg.db.viewers, pg.db.notify) the web routes can call. A P tool's check runs the same code as its commit
inside a savepoint that is always rolled back, so a request is refused at prepare time for exactly the reasons the
commit would refuse it (last admin, suspending yourself, out-of-range setting, ...). The server wrapper audits every
call; commits are audited again by `intents.commit`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve
from pydantic import BaseModel, ConfigDict

from pg.core.errors import TivorError
from pg.db import notify, viewers
from pg.db.connect import connect
from pg.db.questions import is_uuid
from services.mcp import intents
from services.mcp.caller import Caller, current_caller, require_client
from services.mcp.intents import Action, ConfirmForm, app_url
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared

MAX_PEOPLE = 50
MAX_ROWS = 50
ROLES = ("admin", "analyst", "reviewer", "builder")


def _refused_role(message: str = "Only an admin can do this.", fix: str = "Ask an admin.") -> TivorError:
    return TivorError("refused", "REFUSED_ROLE", message, fix)


def _require_admin(me: Caller) -> None:
    if "admin" not in me.roles:
        raise _refused_role()


def _schema(field: str, message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix, details={"field_errors": [{"field": field, "problem": message}]})


class _Undo(Exception):
    pass


def _dry_run(conn, fn) -> Any:
    """Run fn inside a savepoint and always roll it back: the same checks as the real change, nothing kept."""
    out = None
    try:
        with conn.transaction():
            out = fn()
            raise _Undo
    except _Undo:
        pass
    return out


def _commit(commit_tool: str, intent_id: str, nonce: str) -> dict:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, commit_tool, intent_id, nonce, via="panel")


def _person(conn, who: str) -> tuple[str, str, str]:
    """A team member by id or email -> (id, display name, email)."""
    who = (who or "").strip()
    row = conn.execute("SELECT id::text, display_name, email::text FROM users WHERE "
                       + ("id = %s::uuid" if is_uuid(who) else "email = %s"), (who,)).fetchone() if who else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That person is not on the team.",
                         "Check the email address, or list the team with pg_team_list.")
    return row


# ======================================================================== #75 asks

class AsksList(TypedDict):
    items: list[dict]
    built: bool
    note: str


@mcp.catalog_tool
def pg_asks_list() -> AsksList:
    current_caller()
    return {"items": [], "built": False,
            "note": "The web 'Ask my AI' box is not built yet, so there are no questions from the web to answer. "
                    "Ask the person what they need instead."}


# ======================================================================== #76 team list

class TeamList(TypedDict):
    people: list[dict]
    more: bool


@mcp.catalog_tool
def pg_team_list() -> TeamList:
    from services.api.routes.team import people

    me = current_caller()
    _require_admin(me)
    with connect() as conn:
        items, last = people(conn, MAX_PEOPLE)
    return {"people": [{"id": p["id"], "name": p["name"], "email": p["email"], "roles": p["roles"],
                        "status": p["status"], "budget_hours": p["budgetHours"], "used_hours": p["usedHours"],
                        "jobs_this_month": p["jobsThisMonth"], "active_jobs": p["activeJobs"],
                        "last_active": p["lastActive"],
                        "connections": [{"vendor": c["vendor"], "app": c["app"], "plan_tag": c["planTag"],
                                         "status": c["status"], "last_seen": c["lastSeen"]}
                                        for c in p["connections"]]} for p in items],
            "more": last is not None}


# ======================================================================== #77 team change

TeamAction = Literal["invite", "change_role", "suspend", "reset_code_device", "set_budget", "confirm_seat"]
_ACTION_WORDS = {"change_role": "change the roles of", "suspend": "suspend", "set_budget": "set the AI work budget of",
                 "confirm_seat": "confirm the company seat of"}


def _roles(text: str) -> list[str]:
    roles = sorted({r.strip().lower() for r in (text or "").split(",") if r.strip()})
    if not roles or any(r not in ROLES for r in roles):
        raise _schema("role", "Give one or more roles, separated by commas: admin, analyst, reviewer, builder.",
                      "For example role: \"analyst\" or \"analyst,reviewer\".")
    return roles


def _seat(conn, user_id: str, value: str) -> str:
    """confirm_seat: `value` is the connection id, or the AI (claude / chatgpt) when the person has one such seat."""
    value = (value or "").strip()
    if is_uuid(value):
        return value
    rows = conn.execute("""SELECT id::text FROM ai_connections WHERE user_id = %s AND vendor::text = %s
                           AND status = 'connected'""", (user_id, value.lower())).fetchall()
    if len(rows) != 1:
        raise _schema("value", "Say which AI seat to confirm: claude or chatgpt (or the connection id).",
                      "List the person's connections with pg_team_list.")
    return rows[0][0]


def _team_run(conn, me: Caller, args: dict) -> dict:
    from services.api.routes import team

    action, who = args.get("action"), args.get("user", "")
    if action == "invite":
        email = (who or "").strip()
        name = (args.get("value") or "").strip() or email.split("@")[0]
        out = team.invite_person(conn, me.user_id, name, email, (args.get("role") or "").strip().lower(), [])
        return {"person": out["person"], "email_sent": False,
                "note": "Added to the team. Invite emails are not built yet, so nothing was sent; tell the person "
                        "yourself."}
    uid = _person(conn, who)[0]
    if action == "change_role":
        change = team.Change(action="change_role", roles=_roles(args.get("role", "")))
    elif action == "suspend":
        change = team.Change(action="suspend")
    elif action == "set_budget":
        change = team.Change(action="set_budget", value=(args.get("value") or "").strip()[:16] or None)
    elif action == "confirm_seat":
        change = team.Change(action="confirm_seat", connection_id=_seat(conn, uid, args.get("value", "")))
    else:
        raise _schema("action", "That team change is not known.",
                      "Use invite, change_role, suspend, reset_code_device, set_budget or confirm_seat.")
    return team.change_person(conn, me.user_id, uid, change)


def _team_check(conn, me: Caller, args: dict) -> dict:
    _require_admin(me)
    action = args.get("action")
    if action == "reset_code_device":
        raise TivorError("refused", "REFUSED_FLAG", "Resetting someone's code device is not built in Tivor yet.",
                         "For now the person's sign-in codes must be reset outside Tivor by the owner.")
    _dry_run(conn, lambda: _team_run(conn, me, args))
    if action == "invite":
        return {"summary": f"Invite {args.get('user')} to the team as {args.get('role')}."}
    _, name, email = _person(conn, args.get("user", ""))
    extra = (f" to {', '.join(_roles(args.get('role', '')))}" if action == "change_role"   # only this action's
             else f" to {args.get('value')} hours a month" if action == "set_budget" else "")    # words: a budget has no role
    return {"summary": f"{_ACTION_WORDS[action].capitalize()} {name} ({email}){extra}."}


def _team_apply(conn, me: Caller, args: dict, via: str) -> dict:
    return _team_run(conn, me, args)


intents.register(Action("pg_team_change_prepare", "pg_team_change", _team_check, _team_apply))


def _team_args(action, user, role, value) -> dict:
    return {"action": action, "user": user, "role": role, "value": value}


def _ask_team(ctx: Context, action: TeamAction, user: str, role: str = "", value: str = ""):
    return intents.ask(ctx, "pg_team_change_prepare", _team_args(action, user, role, value))


@mcp.catalog_tool
async def pg_team_change_prepare(action: TeamAction, user: str,
                                 answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_team)],
                                 role: str = "", value: str = "") -> Prepared:
    return await intents.finish("pg_team_change_prepare", _team_args(action, user, role, value), answer)


@mcp.catalog_tool
def pg_team_change(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_team_change", intent_id, nonce)


# ======================================================================== #78 settings

class SettingsView(TypedDict):
    rules: list[dict]
    can_edit: bool


@mcp.catalog_tool
def pg_settings_get() -> SettingsView:
    from services.api.routes.settings import _view, rows, stored_values

    me = current_caller()
    can_edit = "admin" in me.roles
    with connect() as conn:
        values = stored_values(conn)
    return {"rules": [_view(r, values[r["key"]], can_edit) for r in rows()], "can_edit": can_edit}


def _settings_check(conn, me: Caller, args: dict) -> dict:
    from services.api.routes.settings import checked_changes, row, to_json_strings

    _require_admin(me)
    new = checked_changes(conn, args.get("changes") or {})
    parts = [f"{row(k)['title']}: {to_json_strings(v)}" for k, v in sorted(new.items())]
    return {"summary": "Change the rules. " + "; ".join(parts) + "."}


def _settings_apply(conn, me: Caller, args: dict, via: str) -> dict:
    from services.api.routes.settings import save_changes

    return save_changes(conn, me.user_id, args["changes"])


intents.register(Action("pg_settings_change_prepare", "pg_settings_change", _settings_check, _settings_apply))


def _ask_settings(ctx: Context, changes: dict[str, Any]):
    return intents.ask(ctx, "pg_settings_change_prepare", {"changes": changes})


@mcp.catalog_tool
async def pg_settings_change_prepare(changes: dict[str, Any],
                                     answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_settings)]
                                     ) -> Prepared:
    return await intents.finish("pg_settings_change_prepare", {"changes": changes}, answer)


@mcp.catalog_tool
def pg_settings_change(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_settings_change", intent_id, nonce)


# ======================================================================== #79 activity log

class AuditFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str | None = None             # a person's id or email
    job: str | None = None              # a job id or job code
    tool: str | None = None             # a Tivor tool name, e.g. pg_team_list
    outcome: Literal["ok", "refused", "error"] | None = None


class AuditRows(TypedDict):
    items: list[dict]
    more: bool


def _job_id(conn, job: str | None) -> str | None:
    if not job:
        return None
    row = conn.execute("SELECT id::text FROM jobs WHERE " + ("id = %s::uuid" if is_uuid(job) else "code = %s"),
                       (job,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
    return row[0]


@mcp.catalog_tool
def pg_audit_query(filter: AuditFilter | None = None) -> AuditRows:
    from services.api.routes.activity import activity_rows, item

    me = current_caller()
    f = filter or AuditFilter()
    with connect() as conn:
        person = _person(conn, f.user)[0] if f.user else None
        if person is not None and person != me.user_id and "admin" not in me.roles:
            raise _refused_role("Only an admin can see other people's activity.", "Leave out the person filter to "
                                "see your own activity.")
        job = _job_id(conn, f.job)
        conn.execute("SELECT set_config('app.user_id', %s, true)", (me.user_id,))   # audit_activity's who-sees rule
        action = f"tool.{f.tool}" if f.tool else None
        found: list[dict] = []
        before, more = None, False
        for _ in range(10):                            # at most 10 database pages of 50 when filtering by tool
            page = activity_rows(conn, person, job, f.outcome, before, MAX_ROWS + 1)
            for r in page[:MAX_ROWS]:
                if action is None or r["action"] == action:
                    found.append(r)
            if len(page) <= MAX_ROWS or len(found) > MAX_ROWS:
                more = len(found) > MAX_ROWS or (len(page) > MAX_ROWS and action is None)
                break
            before = page[MAX_ROWS - 1]["seq"]
        else:
            more = True
    return {"items": [item(r) for r in found[:MAX_ROWS]], "more": more}


class ExportLink(TypedDict):
    link: str
    file_ready: bool
    expires_at: str | None
    note: str


@mcp.catalog_tool
def pg_audit_export_link(filter: AuditFilter | None = None) -> ExportLink:
    me = current_caller()
    _require_admin(me)
    return {"link": f"{app_url()}/settings#activity", "file_ready": False, "expires_at": None,
            "note": "The activity log file download is not built yet. The link opens the activity log in the Tivor "
                    "web app; use pg_audit_query to read rows here."}


# ======================================================================== #84 sign-off reminder

class Reminded(TypedDict):
    job_id: str
    reminded: bool
    email_sent: bool
    next_allowed_at: str
    message: str


@mcp.catalog_tool
def pg_signoff_remind(job_id: str) -> Reminded:
    me = current_caller()
    with connect() as conn:
        row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s::uuid",
                           (job_id,)).fetchone() if is_uuid(job_id) else None
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
        require_client(conn, me, row[0])
        return notify.remind_signoff(conn, job_id, me.user_id, channel="mcp")


# ======================================================================== #94, #95 client viewers

class ViewerList(TypedDict):
    client_id: str
    viewers: list[dict]


def _client(conn, me: Caller, client_id: str) -> str:
    if not is_uuid(client_id) or not conn.execute("SELECT 1 FROM clients WHERE id = %s", (client_id,)).fetchone():
        raise TivorError("not_found", "NOT_FOUND", "That client was not found.", "Check the client with pg_clients_list.")
    require_client(conn, me, client_id)
    return client_id


@mcp.catalog_tool
def pg_viewers_list(client_id: str) -> ViewerList:
    me = current_caller()
    if not {"analyst", "admin"} & set(me.roles):
        raise _refused_role("Only analysts and admins see a client's dashboard viewers.", "Ask an analyst or admin.")
    with connect() as conn:
        return {"client_id": _client(conn, me, client_id), "viewers": viewers.list_viewers(conn, client_id)}


def _viewer_check(conn, me: Caller, args: dict) -> dict:
    client_id = _client(conn, me, args.get("client_id", ""))
    action = args.get("action")
    if action == "invite":
        if not {"analyst", "admin"} & set(me.roles):
            raise _refused_role("Only analysts and admins invite client viewers.", "Ask an analyst or admin.")
        email = viewers.check_invite(conn, client_id, args.get("email", ""))
        return {"client_id": client_id, "summary": f"Let {email} see this client's dashboard."}
    if action == "suspend":
        if "admin" not in me.roles:
            raise _refused_role("Only an admin can stop a viewer's access.", "Ask an admin.")
        email, _ = viewers.check_suspend(conn, client_id, args.get("viewer_id", ""))
        return {"client_id": client_id, "summary": f"Stop {email} from seeing this client's dashboard."}
    raise _schema("action", "That viewer change is not known.", "Use invite or suspend.")


def _viewer_apply(conn, me: Caller, args: dict, via: str) -> dict:
    if args["action"] == "invite":
        return viewers.invite(conn, args["client_id"], args["email"], me.user_id)
    return viewers.suspend(conn, args["client_id"], args["viewer_id"])


intents.register(Action("pg_viewer_change_prepare", "pg_viewer_change", _viewer_check, _viewer_apply))


def _viewer_args(client_id, action, email, viewer_id) -> dict:
    return {"client_id": client_id, "action": action, "email": email, "viewer_id": viewer_id}


def _ask_viewer(ctx: Context, client_id: str, action: Literal["invite", "suspend"], email: str = "",
                viewer_id: str = ""):
    return intents.ask(ctx, "pg_viewer_change_prepare", _viewer_args(client_id, action, email, viewer_id))


@mcp.catalog_tool
async def pg_viewer_change_prepare(client_id: str, action: Literal["invite", "suspend"],
                                   answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_viewer)],
                                   email: str = "", viewer_id: str = "") -> Prepared:
    return await intents.finish("pg_viewer_change_prepare", _viewer_args(client_id, action, email, viewer_id), answer)


@mcp.catalog_tool
def pg_viewer_change(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_viewer_change", intent_id, nonce)


# ======================================================================== #101 notification settings

def _prefs_check(conn, me: Caller, args: dict) -> dict:
    changes = notify.check_prefs(args.get("changes"))
    words = "; ".join(f"{k.replace('_', ' ')}: email {'on' if v else 'off'}" for k, v in sorted(changes.items()))
    return {"summary": f"Change your notifications. {words}. In-app notices stay on."}


def _prefs_apply(conn, me: Caller, args: dict, via: str) -> dict:
    return notify.save_prefs(conn, me.user_id, args["changes"])


intents.register(Action("pg_notification_prefs_prepare", "pg_notification_prefs", _prefs_check, _prefs_apply))


def _ask_prefs(ctx: Context, changes: dict[str, bool]):
    return intents.ask(ctx, "pg_notification_prefs_prepare", {"changes": changes})


@mcp.catalog_tool
async def pg_notification_prefs_prepare(changes: dict[str, bool],
                                        answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_prefs)]
                                        ) -> Prepared:
    return await intents.finish("pg_notification_prefs_prepare", {"changes": changes}, answer)


@mcp.catalog_tool
def pg_notification_prefs(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_notification_prefs", intent_id, nonce)
