"""Clients, sources, files and paperwork from chat (03 §8.4, §8.5, §8.9, round-2 additions; 02 §19.5 twins):

    #15  pg_client_create_prepare -> pg_client_create        clients.create (same code as POST /api/clients)
    #16  pg_checklist_draft (D)                                checklist.draft (step 0 code: pg.checklist)
    #17  pg_sources_catalog (R)                                sources.catalog (same table as GET /api/sources)
    #18  pg_connector_status (R)                               connectors.status
    #19  pg_connector_link_prepare -> pg_connector_link_create connectLinks.create (refused unless `live`)
    #24  pg_file_remove_prepare -> pg_file_remove              uploads.remove (marks the file removed; no delete)
    #25  pg_intake_confirm_prepare -> pg_intake_confirm        intake.confirm (the owner's label and twin)
    #85  pg_fact_add_prepare -> pg_fact_add                    facts.add (append-only; a clash raises a question)
    #88  pg_client_update_prepare -> pg_client_update          clients.update / clients.sources / clients.legalHold
    #89  pg_connector_revoke_prepare -> pg_connector_revoke    connectors.revoke (30-day delete timer, D-57)
    #96  pg_client_delete_prepare (P, web link only)           clients.delete completes on the web with a step-up
    #99  pg_paperwork_record_prepare -> pg_paperwork_record    paperwork.record
    #100 pg_org_connector_prepare (P, web link only)           orgConnector.credentials (the secret only on the web)

#71 pg_submit_email_draft and #91 pg_submit_intake_check are in services/mcp/tools/submit.py.

Honest state (said in the results, never hidden):
- There is no `registry/connectors.yaml` yet (02 §6.2) and no connector is built, so every connector reads
  "not built yet" and a connect link is refused (REFUSED_PREFLIGHT). The code path for a `live` entry exists.
- There is no `registry/data_types.yaml`; the catalogue is the web twin's table (services/api/routes/jobs.py
  SOURCES), the same five types in the order of CLAUDE.md §9.2 item 103.
- Removing a file marks it `excluded` (it leaves the job's reading); the stored bytes stay (W11: no tool deletes).
- A fact contradiction is raised as a question on the client's newest open job; with no open job the fact file
  shows both facts as disputed and the reply says the question waits for the next job. Answering that question does
  not yet append the correcting fact by itself.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import secrets
import uuid
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve
from pydantic import Field, ValidationError

from pg.audit import append
from pg.core.errors import TivorError
from pg.core.periods import Calendar, resolve
from pg.db.connect import connect
from services.mcp import intents
from services.mcp.caller import Caller, current_caller, require_client
from services.mcp.intents import Action, ConfirmForm, app_url
from services.mcp.ratelimit import SlidingWindowLimiter, rate_limited
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared, _commit

FORMATS = ("csv", "tsv", "txt", "xlsx", "xlsm", "xls", "xlsb", "docx", "doc", "pdf", "xml_tally", "ofx", "xbrl",
           "ixbrl", "connector_json", "image")                                  # format_t (02 §5.4)
UNITS = ("units", "thousands", "millions", "lakhs", "crores")                    # files.scale_note
CONNECT_DAYS = 7                                                                  # client connect link (item 29)
DELETE_AFTER_DAYS = 30                                                            # D-57


def _schema(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _refused(reason: str, message: str, fix: str) -> TivorError:
    return TivorError("refused", reason, message, fix)


def _not_found(what: str) -> TivorError:
    return TivorError("not_found", "NOT_FOUND", f"That {what} was not found.", "Check the id and try again.")


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError):
        return False


def _roles(me: Caller, *allowed: str, message: str) -> None:
    if not set(allowed) & set(me.roles):
        raise _refused("REFUSED_ROLE", message, "Ask an admin, or do it in the Tivor web app.")


def _client(conn, me: Caller, client_id: str) -> dict:
    if not _is_uuid(client_id):
        raise _not_found("client")
    require_client(conn, me, client_id)
    row = conn.execute("""SELECT id::text, code, name, country::text, fy_start_month, legal_hold, status
                          FROM clients WHERE id = %s""", (client_id,)).fetchone()
    if row is None:
        raise _not_found("client")
    return dict(zip(("id", "code", "name", "country", "fy_start_month", "legal_hold", "status"), row))


def _audit(conn, me: Caller, action: str, client_id: str | None, reason: str, job_id: str | None = None) -> None:
    append(conn, actor_kind="person", channel="mcp", action=action, outcome="ok", user_id=me.user_id,
           client_id=client_id, job_id=job_id, reason=reason)


# ==== #17 the data types (no database needed) ======================================================================

def data_types() -> tuple[list[dict], str]:
    """The canonical data-type table (CLAUDE.md §9.2 item 103): `registry/data_types.yaml` when it exists, else the
    web twin's table (sources.catalog), which holds the same five types in the same order."""
    from pg.core.registry import load_yaml
    from services.api.routes.jobs import TWO_VERSIONS, sources_catalog

    try:
        loaded = load_yaml("data_types.yaml")
    except FileNotFoundError:
        loaded = None
    rows = loaded.get("types") if isinstance(loaded, dict) else loaded
    if rows:
        out = [dict(r, readable=str(r.get("readable")).lower() == "true") for r in rows]
        return out, (loaded.get("two_versions") if isinstance(loaded, dict) else None) or TWO_VERSIONS
    return sources_catalog(), TWO_VERSIONS


class SourcesCatalog(TypedDict):
    types: list[dict]
    two_versions: str
    note: str


@mcp.catalog_tool
def pg_sources_catalog() -> SourcesCatalog:
    types_, two = data_types()
    return {"types": types_, "two_versions": two,
            "note": "Read each statement as written; never promise more. Scans and photos are accepted and stored "
                    "but not read yet."}


# ==== #18 / #19 / #89 connectors ===================================================================================

# 02 §6.2, in its order. Used only when registry/connectors.yaml does not exist; then nothing is built.
CONNECTOR_KEYS = (("invite_readonly", "invite", "Invite us as a read-only user"),
                  ("qbo", "direct", "QuickBooks Online"), ("tally_agent", "direct", "Tally Prime (Tally connector)"),
                  ("xero", "direct", "Xero"), ("zoho_books", "direct", "Zoho Books"),
                  ("netsuite", "direct", "NetSuite"),
                  ("sage_intacct", "direct", "Sage Intacct"), ("freshbooks", "direct", "FreshBooks"),
                  ("plaid", "bankfeed", "Plaid (US bank feed)"), ("mx", "bankfeed", "MX / Finicity (US bank feed)"),
                  ("aa_partner", "bankfeed", "India Account Aggregator (through a partner)"))
NAMES = {k: name for k, _, name in CONNECTOR_KEYS}


def _load_connectors() -> list[dict] | None:
    from pg.core.registry import load_yaml

    try:
        loaded = load_yaml("connectors.yaml")
    except FileNotFoundError:
        return None
    return loaded.get("connectors") if isinstance(loaded, dict) else loaded


def connector_catalogue() -> list[dict]:
    """One row per connector: key, kind, name, status (`planned` | `building` | `live`, or `not_built` when the
    catalogue file does not exist yet)."""
    loaded = _load_connectors()
    if not loaded:
        return [{"key": k, "kind": kind, "name": name, "status": "not_built"} for k, kind, name in CONNECTOR_KEYS]
    return [{"key": r["key"], "kind": r.get("kind"), "name": r.get("name") or NAMES.get(r["key"], r["key"]),
             "status": r.get("status") or "planned"} for r in loaded]


def require_live(connector: str) -> dict:
    if connector not in NAMES:
        raise _schema(f"'{connector}' is not a connection Tivor knows.",
                      "Use one of: " + ", ".join(NAMES) + ". Or ask for an export file instead.")
    entry = next((c for c in connector_catalogue() if c["key"] == connector), None)
    if entry is None or entry["status"] != "live":
        raise _refused("REFUSED_PREFLIGHT", f"{NAMES[connector]} is not built yet, so Tivor cannot connect to it.",
                       "Ask the client for an export file of the same records instead (pg_sources_catalog).")
    return entry


class ConnectorStatus(TypedDict):
    client_id: str
    connectors: list[dict]
    note: str | None


@mcp.catalog_tool
def pg_connector_status(client_id: str) -> ConnectorStatus:
    me = current_caller()
    with connect() as conn:
        _client(conn, me, client_id)
        grants = {k: (s, g) for k, s, g in conn.execute(
            """SELECT DISTINCT ON (connector) connector, status, granted_at FROM connector_grants
               WHERE client_id = %s ORDER BY connector, granted_at DESC""", (client_id,)).fetchall()}
        asked = {r[0] for r in conn.execute(
            """SELECT connector FROM connect_requests WHERE client_id = %s AND used_at IS NULL
                 AND expires_at > now()""", (client_id,)).fetchall()}
        pulls = dict(conn.execute(
            """SELECT g.connector, max(p.pulled_at) FROM pulls p JOIN connector_grants g ON g.id = p.grant_id
               WHERE p.client_id = %s GROUP BY g.connector""", (client_id,)).fetchall())
    out = []
    for c in connector_catalogue():
        grant = grants.get(c["key"])
        if grant and grant[0] == "active":
            state = "connected"
        elif c["status"] != "live":
            state = "not built yet"
        elif c["key"] in asked:
            state = "requested"
        else:
            state = "not connected"
        last = pulls.get(c["key"])
        out.append({"connector": c["key"], "name": c["name"], "state": state,
                    "last_pull": last.isoformat() if last else None})
    note = None if _load_connectors() else ("No connection is built yet. Ask the client for export files of the same "
                                            "records (two versions where they can).")
    return {"client_id": client_id, "connectors": out, "note": note}


INVITE_STEPS = ["In your accounting system, open the users or team settings.",
                "Invite Tivor's team address as a new user with read-only (view) access.",
                "Tell us when it is done; our team exports the reports, which arrive as normal uploads."]


def _link_check(conn, me: Caller, args: dict) -> dict:
    _roles(me, "analyst", "admin", message="Only analysts and admins send connect links.")
    client = _client(conn, me, args.get("client_id", ""))
    entry = require_live(args.get("connector") or "")
    return {"client_id": client["id"],
            "summary": f"Make a connect link for {client['name']}: {entry['name']}. You send it yourself; Tivor "
                       f"sends nothing. The link works once, for {CONNECT_DAYS} days."}


def _email_draft(name: str, link: str | None) -> dict:
    body = ("Hello,\n\nTo save you sending some files, you can give us read-only access to "
            f"{name}. " + (f"Open this link to connect: {link}\n" if link else "The steps are below.\n")
            + "\nWe never change anything in your system. You can stop the connection at any time.\n")
    return {"subject": f"Read-only access to {name}", "body": body}


def _link_apply(conn, me: Caller, args: dict, via: str) -> dict:
    _link_check(conn, me, args)
    key, client_id = args["connector"], args["client_id"]
    if key == "invite_readonly":
        _audit(conn, me, "connectLinks.create", client_id, key)
        return {"connector": key, "steps": INVITE_STEPS, "email_draft": _email_draft(NAMES[key], None),
                "note": "This is a draft. You send it; Tivor sends nothing."}
    token = secrets.token_urlsafe(32)
    expires = conn.execute(
        """INSERT INTO connect_requests (client_id, connector, token_hash, created_by, expires_at)
           VALUES (%s, %s, %s, %s, now() + make_interval(days => %s)) RETURNING expires_at""",
        (client_id, key, hashlib.sha256(token.encode()).digest(), me.user_id, CONNECT_DAYS)).fetchone()[0]
    link = f"{app_url()}/connect/{token}"
    _audit(conn, me, "connectLinks.create", client_id, key)
    return {"connector": key, "link": link, "expires_at": expires.isoformat(),
            "email_draft": _email_draft(NAMES[key], link), "note": "This is a draft. You send it; Tivor sends nothing."}


intents.register(Action("pg_connector_link_prepare", "pg_connector_link_create", _link_check, _link_apply))


def _ask_link(ctx: Context, client_id: str, connector: str):
    return intents.ask(ctx, "pg_connector_link_prepare", {"client_id": client_id, "connector": connector})


@mcp.catalog_tool
async def pg_connector_link_prepare(client_id: str, connector: str,
                                    answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_link)]) -> Prepared:
    return await intents.finish("pg_connector_link_prepare", {"client_id": client_id, "connector": connector}, answer)


@mcp.catalog_tool
def pg_connector_link_create(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_connector_link_create", intent_id, nonce)


def _revoke_check(conn, me: Caller, args: dict) -> dict:
    _roles(me, "analyst", "admin", message="Only analysts and admins stop a connection.")
    client = _client(conn, me, args.get("client_id", ""))
    key = args.get("connector") or ""
    if key not in NAMES:
        raise _schema(f"'{key}' is not a connection Tivor knows.", "Use pg_connector_status to see the names.")
    if conn.execute("SELECT 1 FROM connector_grants WHERE client_id = %s AND connector = %s AND status = 'active'",
                    (client["id"], key)).fetchone() is None:
        raise TivorError("not_found", "NOT_FOUND", f"{client['name']} has no live {NAMES[key]} connection.",
                         "Check pg_connector_status.")
    return {"client_id": client["id"],
            "summary": f"Stop Tivor's {NAMES[key]} connection for {client['name']}. What we pulled is deleted in "
                       f"{DELETE_AFTER_DAYS} days."}


def _revoke_apply(conn, me: Caller, args: dict, via: str) -> dict:
    _revoke_check(conn, me, args)
    after = conn.execute(
        """UPDATE connector_grants SET status = 'revoked', revoked_at = now(),
                  delete_data_after = now() + make_interval(days => %s)
           WHERE client_id = %s AND connector = %s AND status = 'active' RETURNING delete_data_after""",
        (DELETE_AFTER_DAYS, args["client_id"], args["connector"])).fetchone()[0]
    _audit(conn, me, "connectors.revoke", args["client_id"], args["connector"])
    return {"connector": args["connector"], "state": "revoked", "data_deleted_after": after.isoformat()}


intents.register(Action("pg_connector_revoke_prepare", "pg_connector_revoke", _revoke_check, _revoke_apply))


def _ask_revoke(ctx: Context, client_id: str, connector: str):
    return intents.ask(ctx, "pg_connector_revoke_prepare", {"client_id": client_id, "connector": connector})


@mcp.catalog_tool
async def pg_connector_revoke_prepare(client_id: str, connector: str,
                                      answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_revoke)]
                                      ) -> Prepared:
    return await intents.finish("pg_connector_revoke_prepare", {"client_id": client_id, "connector": connector},
                                answer)


@mcp.catalog_tool
def pg_connector_revoke(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_connector_revoke", intent_id, nonce)


# ==== #15 add a client (the web's own clients.create) ==============================================================

def _client_body(args: dict):
    from services.api.routes.clients import ClientCreate, SourceIn

    class SourceWithFormats(SourceIn):                 # chat may also say which formats the client can produce
        formats: list[str] = Field(default_factory=list, max_length=8)

    class ChatClientCreate(ClientCreate):
        sources: list[SourceWithFormats] = Field(default_factory=list, max_length=40)

    fy = args.get("fy_start_month")
    body = {"name": args.get("name"), "country": args.get("country"), "industry_group": args.get("industry"),
            "what_they_do": args.get("what_they_do"), "fy_start_month": None if fy in (None, "") else str(fy),
            "currency": args.get("currency"), "locale": args.get("locale"), "is_synthetic": args.get("is_synthetic"),
            "sources": args.get("sources") or [], "dashboard_pack": args.get("dashboard_pack")}
    try:
        parsed = ChatClientCreate.model_validate({k: v for k, v in body.items() if v is not None})
    except ValidationError as err:
        first = err.errors()[0]
        where = ".".join(str(p) for p in first["loc"]).replace("industry_group", "industry")
        raise _schema(f"{where}: {first['msg']}", "Fix that field and prepare again.") from None
    bad = sorted({f for s in parsed.sources for f in s.formats if f not in FORMATS})
    if bad:
        raise _schema(f"sources.formats: not a file format Tivor knows: {', '.join(bad)}",
                      "Use names such as xlsx, csv, pdf, xml_tally, ofx.")
    return parsed


def _create_check(conn, me: Caller, args: dict) -> dict:
    _roles(me, "analyst", "admin", message="Only analysts and admins add clients.")
    body = _client_body(args)
    if body.is_synthetic and "admin" not in me.roles:
        raise _refused("REFUSED_ROLE", "Only an admin can mark a client as a test client.",
                       "Leave is_synthetic out, or ask an admin.")
    from pg.prescribe.dashboard_spec import check_pack, load_pack, suggest_pack

    pack = check_pack(body.dashboard_pack) if body.dashboard_pack else suggest_pack(body.industry_group,
                                                                                   body.what_they_do)
    style = load_pack(pack)[0].get("label") or pack
    how = "chosen" if body.dashboard_pack else "suggested from the industry; pass dashboard_pack to change it"
    return {"summary": f"Add the client {body.name} ({body.country}), industry {body.industry_group}, with "
                       f"{len(body.sources)} source(s), dashboard style {style} ({how}). Industry and country "
                       f"can't be changed later."}


def _create_apply(conn, me: Caller, args: dict, via: str) -> dict:
    from services.api.routes.clients import create_client

    _create_check(conn, me, args)
    conn.execute("SELECT set_config('app.user_id', %s, true)", (me.user_id,))
    client_id = create_client(conn, me.user_id, me.roles, _client_body(args))
    code = conn.execute("SELECT code FROM clients WHERE id = %s", (client_id,)).fetchone()[0]
    _audit(conn, me, "clients.create", client_id, "created")
    return {"client_id": client_id, "code": code,
            "next": "Start a job for this client with pg_job_create_prepare."}


intents.register(Action("pg_client_create_prepare", "pg_client_create", _create_check, _create_apply))

CLIENT_ARGS = ("name", "country", "industry", "what_they_do", "fy_start_month", "currency", "locale", "sources",
               "is_synthetic", "dashboard_pack")


def _client_args(**kw: Any) -> dict:
    return {k: v for k, v in kw.items() if k in CLIENT_ARGS and v is not None}


def _ask_create(ctx: Context, name: str, country: str, industry: str, what_they_do: str | None = None,
                fy_start_month: int | None = None, currency: str | None = None, locale: dict | None = None,
                sources: list[dict] | None = None, is_synthetic: bool | None = None,
                dashboard_pack: str | None = None):
    return intents.ask(ctx, "pg_client_create_prepare", _client_args(
        name=name, country=country, industry=industry, what_they_do=what_they_do, fy_start_month=fy_start_month,
        currency=currency, locale=locale, sources=sources, is_synthetic=is_synthetic, dashboard_pack=dashboard_pack))


@mcp.catalog_tool
async def pg_client_create_prepare(name: str, country: str, industry: str,
                                   answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_create)],
                                   what_they_do: str | None = None, fy_start_month: int | None = None,
                                   currency: str | None = None, locale: dict | None = None,
                                   sources: list[dict] | None = None, is_synthetic: bool | None = None,
                                   dashboard_pack: str | None = None) -> Prepared:
    args = _client_args(name=name, country=country, industry=industry, what_they_do=what_they_do,
                        fy_start_month=fy_start_month, currency=currency, locale=locale, sources=sources,
                        is_synthetic=is_synthetic, dashboard_pack=dashboard_pack)
    return await intents.finish("pg_client_create_prepare", args, answer)


@mcp.catalog_tool
def pg_client_create(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_client_create", intent_id, nonce)


# ==== #88 change a client ==========================================================================================

ONCE_ONLY = ("industry", "industry_group", "country")
CHANGE_KEYS = ("name", "what_they_do", "fy_start_month", "sources", "legal_hold", "dashboard_pack")


def check_changes(changes: Any, roles) -> dict:
    """The catalogue's rules for clients.update: industry and country stay once-only; analysts change only the
    sources; legal hold is an admin's."""
    if not isinstance(changes, dict) or not changes:
        raise _schema("changes: say what to change.", "Give at least one of: " + ", ".join(CHANGE_KEYS) + ".")
    fixed = [k for k in changes if k in ONCE_ONLY]
    if fixed:
        raise _schema("Industry and country are set once per client and never change.",
                      "Leave industry and country out. For a different business, add a new client.")
    unknown = [k for k in changes if k not in CHANGE_KEYS]
    if unknown:
        raise _schema(f"changes: not something that can be changed here: {', '.join(unknown)}",
                      "Use: " + ", ".join(CHANGE_KEYS) + ".")
    if "admin" not in roles and set(changes) - {"sources", "dashboard_pack"}:
        raise _refused("REFUSED_ROLE", "Analysts may change only a client's sources and dashboard style.",
                       "Ask an admin to change the name, the year start or the legal hold.")
    if "dashboard_pack" in changes:
        from pg.prescribe.dashboard_spec import pack_ids
        if changes["dashboard_pack"] not in pack_ids():
            raise _schema("changes.dashboard_pack: not a known dashboard style.", "Use one of: "
                          + ", ".join(pack_ids()) + ".")
    if "name" in changes and not (isinstance(changes["name"], str) and 1 <= len(changes["name"].strip()) <= 200):
        raise _schema("changes.name: 1 to 200 characters.", "Give the client's name.")
    note = changes.get("what_they_do")
    if "what_they_do" in changes and not (note is None or isinstance(note, str) and len(note) <= 200):
        raise _schema("changes.what_they_do: at most 200 characters.", "Shorten it.")
    if "fy_start_month" in changes:
        m = changes["fy_start_month"]
        if isinstance(m, bool) or str(m) not in {str(i) for i in range(1, 13)}:
            raise _schema("changes.fy_start_month: a month number from 1 to 12.", "For example 4 for April.")
    if "legal_hold" in changes:
        hold = changes["legal_hold"]
        if not (isinstance(hold, dict) and isinstance(hold.get("on"), bool)
                and isinstance(hold.get("reason"), str) and hold["reason"].strip()):
            raise _schema("changes.legal_hold: {on: true or false, reason: why}.", "Give both.")
    if "sources" in changes and not isinstance(changes["sources"], list):
        raise _schema("changes.sources: the client's full list of sources.",
                      "Keep a source with {id}; add one with {kind, system, label}.")
    return changes


def _sources_plan(conn, client_id: str, sources: list) -> tuple[list[str], list]:
    """sources[] is the client's full current list: rows named by id stay, new rows are added, every other active
    row is retired (retired_at; never deleted). The one rule shared with the web route (clients.plan_sources)."""
    from services.api.routes.clients import plan_sources

    try:
        return plan_sources(conn, client_id, sources)
    except ValueError as err:
        raise _schema(f"changes.sources: {err}", "Keep a source with {id}; add one with {kind, system, label}.") \
            from None


def _update_check(conn, me: Caller, args: dict) -> dict:
    _roles(me, "analyst", "admin", message="Only analysts and admins change clients.")
    client = _client(conn, me, args.get("client_id", ""))
    changes = check_changes(args.get("changes"), me.roles)
    parts = []
    if "sources" in changes:
        retire, new = _sources_plan(conn, client["id"], changes["sources"])
        parts.append(f"sources: add {len(new)}, retire {len(retire)}")
    for key in ("name", "what_they_do", "fy_start_month"):
        if key in changes:
            parts.append(f"{key.replace('_', ' ')} → {changes[key]}")
    if "legal_hold" in changes:
        parts.append("legal hold " + ("on" if changes["legal_hold"]["on"] else "off"))
    return {"client_id": client["id"], "summary": f"Change {client['name']}: " + "; ".join(parts) + "."}


def _update_apply(conn, me: Caller, args: dict, via: str) -> dict:
    from services.api.routes.clients import replace_sources

    _update_check(conn, me, args)
    cid, changes = args["client_id"], args["changes"]
    sets, values = [], []
    if "name" in changes:
        sets.append("name = %s")
        values.append(changes["name"].strip())
    if "what_they_do" in changes:
        sets.append("industry_note = %s")
        values.append(changes["what_they_do"])
    if "fy_start_month" in changes:
        sets.append("fy_start_month = %s")
        values.append(int(changes["fy_start_month"]))
    if "dashboard_pack" in changes:          # a job uses it only if its step 12b has not passed (09 §4.5 step 4)
        sets.append("dashboard_pack = %s")
        values.append(changes["dashboard_pack"])
    if "legal_hold" in changes:
        sets.append("legal_hold = %s")
        values.append(changes["legal_hold"]["on"])
    if sets:
        conn.execute(f"UPDATE clients SET {', '.join(sets)} WHERE id = %s", (*values, cid))   # noqa: S608 (fixed cols)
    done = {k: True for k in changes if k != "sources"}
    if "sources" in changes:
        _sources_plan(conn, cid, changes["sources"])          # refuses a bad list with the chat wording
        done["sources"] = replace_sources(conn, cid, changes["sources"], me.user_id)
        _audit(conn, me, "clients.sources", cid,
               f"added {done['sources']['added']}, retired {done['sources']['retired']}")
    if "legal_hold" in changes:
        _audit(conn, me, "clients.legalHold", cid, "on" if changes["legal_hold"]["on"] else "off")
    if set(changes) - {"sources", "legal_hold"}:
        _audit(conn, me, "clients.update", cid, ",".join(sorted(set(changes) - {"sources", "legal_hold"})))
    return {"client_id": cid, "changed": done}


intents.register(Action("pg_client_update_prepare", "pg_client_update", _update_check, _update_apply))


def _ask_update(ctx: Context, client_id: str, changes: dict):
    return intents.ask(ctx, "pg_client_update_prepare", {"client_id": client_id, "changes": changes})


@mcp.catalog_tool
async def pg_client_update_prepare(client_id: str, changes: dict,
                                   answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_update)]) -> Prepared:
    return await intents.finish("pg_client_update_prepare", {"client_id": client_id, "changes": changes}, answer)


@mcp.catalog_tool
def pg_client_update(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_client_update", intent_id, nonce)


# ==== #96 delete a client: a web link only; #100 org connector: a web link only ====================================

class WebLink(TypedDict):
    status: str
    link: str
    message: str


@mcp.catalog_tool
def pg_client_delete_prepare(client_id: str) -> WebLink:
    me = current_caller()
    with connect() as conn:
        _roles(me, "admin", message="Only an admin can delete a client.")
        client = _client(conn, me, client_id)
        if client["legal_hold"]:
            raise _refused("REFUSED_LEGAL_HOLD", f"{client['name']} is on legal hold, so it cannot be deleted.",
                           "An admin must turn the legal hold off first, with a reason.")
    return {"status": "pending", "link": f"{app_url()}/settings?client={client['id']}#clients",
            "message": "Nothing is deleted from the chat. The admin opens this page, signs in again with password and "
                       "code, and confirms there. Do not say the client is deleted until a later result shows it."}


@mcp.catalog_tool
def pg_org_connector_prepare() -> WebLink:
    me = current_caller()
    _roles(me, "admin", message="Only an admin sets up the company connector.")
    return {"status": "pending", "link": f"{app_url()}/settings#paperwork",
            "message": "Open this page to see the server address and Tivor's sign-in ID for the Claude Team or "
                       "ChatGPT Business connector; the secret is shown only there, never in the chat. "
                       "It is Tivor's own sign-in detail, not an AI key."}


# ==== #24 remove a file (marks it removed; never deletes) =========================================================

def _file(conn, me: Caller, file_id: str) -> dict:
    row = conn.execute(
        """SELECT f.id::text, f.job_id::text, f.client_id::text, f.status, j.owner_id::text, j.code,
                  j.clock_started_at, j.status::text, f.twin_group_id::text
           FROM files f JOIN jobs j ON j.id = f.job_id WHERE f.id = %s""", (file_id,)).fetchone() \
        if _is_uuid(file_id) else None
    if row is None:
        raise _not_found("file")
    require_client(conn, me, row[2])
    return dict(zip(("id", "job_id", "client_id", "status", "owner_id", "code", "clock", "job_status", "twin"), row))


def _owner(me: Caller, f: dict, what: str) -> None:
    if me.user_id != f["owner_id"]:
        raise _refused("REFUSED_ROLE", f"Only the job owner can {what}.", "Ask the job owner.")


def _remove_check(conn, me: Caller, args: dict) -> dict:
    f = _file(conn, me, args.get("file_id", ""))
    _owner(me, f, "remove a file")
    if f["status"] == "excluded":
        raise TivorError("changed", "VERSION_MOVED", "This file is already removed from the job.", "Nothing to do.")
    if f["clock"] is not None:
        raise _refused("REFUSED_STAGE_LOCKED", "The job clock has started, so files can no longer be removed.",
                       "If a file is wrong, leave it out on its decision card (exclude the file) instead.")
    return {"client_id": f["client_id"],
            "summary": f"Remove one file from job {f['code']}. It is left out of the reading; the stored copy is "
                       "kept with the job."}


def _remove_apply(conn, me: Caller, args: dict, via: str) -> dict:
    f = _file(conn, me, args["file_id"])
    _remove_check(conn, me, args)
    conn.execute("UPDATE files SET status = 'excluded', twin_group_id = NULL WHERE id = %s", (f["id"],))
    if f["twin"]:                                           # its twin is now a one-version file
        conn.execute("UPDATE files SET twin_group_id = NULL WHERE twin_group_id = %s", (f["twin"],))
    conn.execute(
        """INSERT INTO human_decisions (job_id, kind, payload_enc, decided_by, via)
           VALUES (%s, 'exclude_file', %s, %s, %s)""",
        (f["job_id"], json.dumps({"file_id": f["id"], "why": "removed by the job owner before the clock"}).encode(),
         me.user_id, "elicitation" if via == "elicitation" else "panel" if via == "panel" else "web"))
    _audit(conn, me, "uploads.remove", f["client_id"], f["id"], job_id=f["job_id"])
    conn.execute("SELECT pg_notify('job_changed', %s)", (f["job_id"],))
    return {"file_id": f["id"], "state": "removed", "note": "Left out of the job; the stored copy is kept."}


intents.register(Action("pg_file_remove_prepare", "pg_file_remove", _remove_check, _remove_apply))


def _ask_remove(ctx: Context, file_id: str):
    return intents.ask(ctx, "pg_file_remove_prepare", {"file_id": file_id})


@mcp.catalog_tool
async def pg_file_remove_prepare(file_id: str,
                                 answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_remove)]) -> Prepared:
    return await intents.finish("pg_file_remove_prepare", {"file_id": file_id}, answer)


@mcp.catalog_tool
def pg_file_remove(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_file_remove", intent_id, nonce)


# ==== #25 the owner labels an unknown file and pairs its twin: services/mcp/tools/confirm.py (testing-mvp's,
# the same rules as the web route); kept there when kamal/steps-9-15 was merged.


# ==== #85 add a fact (append-only) =================================================================================

FACT_KINDS = ("owner_fact", "classification", "alias", "rate", "unit", "formula", "routing", "exclusion",
              "related_party", "goal", "facility", "payment_terms")    # client_facts.kind a person adds (04 §8)
NUMBER_KINDS = {"rate", "unit", "formula", "routing", "classification", "exclusion", "related_party", "facility",
                "payment_terms"}
VALUE_TYPES = ("text", "enum", "money", "pct", "ratio", "count", "date", "ledger_ref", "formula_ast")
KIND_TYPES = {"rate": {"money"}, "unit": {"money"}, "formula": {"formula_ast"}, "owner_fact": {"text"},
              "goal": {"text"}, "payment_terms": {"count"}}   # days; subject all_customers (owner 2026-11-24)
DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")


def _no_json_numbers(node: Any, where: str) -> None:
    if isinstance(node, bool) or isinstance(node, (int, float)):
        raise _schema(f"{where}: numbers are written as text, for example \"11000.00\".",
                      "Put every number in quotes, exactly as the person said it.")
    if isinstance(node, dict):
        for k, v in node.items():
            _no_json_numbers(v, f"{where}.{k}")
    elif isinstance(node, list):
        for v in node:
            _no_json_numbers(v, where)


def _decimal(text: Any, where: str) -> str:
    if not (isinstance(text, str) and DECIMAL.match(text.strip())):
        raise _schema(f"{where}: an exact number as text, such as \"11000.00\".", "Digits and one point only.")
    try:
        Decimal(text.strip())
    except InvalidOperation:
        raise _schema(f"{where}: not a number.", "Digits and one point only.") from None
    return text.strip()


def check_fact_value(kind: str, value: Any) -> dict:
    """The typed value of a fact (04 §8): numbers only as exact decimal text, never a float (N3); free text is never
    turned into a number."""
    if not isinstance(value, dict) or set(value) != {"type", "v"}:
        raise _schema("value: {type, v}.", "Give the value's type and the value itself.")
    _no_json_numbers(value, "value")
    vtype, v = value["type"], value["v"]
    if vtype not in VALUE_TYPES:
        raise _schema(f"value.type: one of {', '.join(VALUE_TYPES)}.", "Pick the type that fits.")
    allowed = KIND_TYPES.get(kind)
    if allowed and vtype not in allowed:
        raise _schema(f"value.type: a {kind.replace('_', ' ')} fact takes {' or '.join(sorted(allowed))}.",
                      "Use the typed form for this kind of fact.")
    if vtype == "money":
        if not isinstance(v, dict) or set(v) - {"amount", "currency", "per"} or "amount" not in v:
            raise _schema("value.v: {amount, currency, per?}.", "For example {amount: \"11000.00\", currency: INR}.")
        if v.get("currency") not in ("INR", "USD"):
            raise _schema("value.v.currency: INR or USD.", "Use the client's currency.")
        v = {**v, "amount": _decimal(v["amount"], "value.v.amount")}
    elif vtype in ("pct", "ratio"):
        v = _decimal(v, "value.v")
    elif vtype == "count":
        if not (isinstance(v, str) and v.isdigit()):
            raise _schema("value.v: a whole number as text.", "For example \"12\".")
    elif vtype == "date":
        try:
            dt.date.fromisoformat(v)
        except (TypeError, ValueError):
            raise _schema("value.v: a date YYYY-MM-DD.", "For example \"2026-09-30\".") from None
    elif vtype == "formula_ast":
        if not isinstance(v, dict) or not v:
            raise _schema("value.v: the formula as picked from the lists.", "Use the typed formula form.")
    elif not (isinstance(v, str) and 1 <= len(v.strip()) <= 500):
        raise _schema("value.v: 1 to 500 characters.", "Shorten it.")
    return {"type": vtype, "v": v}


def _fact_input(args: dict) -> dict:
    kind = args.get("kind")
    if kind not in FACT_KINDS:
        raise _schema(f"kind: one of {', '.join(FACT_KINDS)}.",
                      "Known events for What's coming use pg_forecast_event_add_prepare.")
    subject = args.get("subject")
    if not (isinstance(subject, str) and re.fullmatch(r"[a-z0-9_:.-]{1,80}", subject)):
        raise _schema("subject: a short key such as barrel_cost.", "Lower-case letters, digits and _.")
    statement = args.get("statement")
    if not (isinstance(statement, str) and 1 <= len(statement.strip()) <= 1000):
        raise _schema("statement: the person's words, 1 to 1000 characters.", "Record what the person said.")
    if args.get("source") not in ("owner", "client", "worker"):
        raise _schema("source: owner, client or worker (who said it).", "Say who told you.")
    if args.get("channel") not in ("call", "email", "web", "chat", "document"):
        raise _schema("channel: call, email, web, chat or document.", "Say how it was told.")
    if args.get("confidence") not in ("owner_stated", "worker_assumed"):
        raise _schema("confidence: owner_stated or worker_assumed. A fact is 'document_verified' only after code "
                      "checked it at its place in a document, which chat cannot do.", "Use owner_stated.")
    scope = args.get("scope") or {}
    if not isinstance(scope, dict):
        raise _schema("scope: {periods: [...]}.", "Give the periods it applies to, or leave it out.")
    _no_json_numbers(scope, "scope")
    return {"kind": kind, "subject": subject, "statement": statement.strip(),
            "value": check_fact_value(kind, args.get("value")), "scope": scope, "source": args["source"],
            "channel": args["channel"], "confidence": args["confidence"], "supersedes": args.get("supersedes")}


def _active_facts(conn, client_id: str, kind: str, subject: str) -> list[tuple]:
    return conn.execute(
        """SELECT id, fact_code, body_enc FROM client_facts_current
           WHERE client_id = %s AND kind = %s AND subject = %s AND status = 'active' ORDER BY id""",
        (client_id, kind, subject)).fetchall()


def _body(blob) -> dict:
    try:
        return json.loads(bytes(blob))
    except (ValueError, TypeError):
        return {}


def _fact_check(conn, me: Caller, args: dict) -> dict:
    _roles(me, "analyst", "admin", message="Only analysts and admins add facts.")
    client = _client(conn, me, args.get("client_id", ""))
    fact = _fact_input(args)
    if fact["supersedes"]:
        old = conn.execute("""SELECT status FROM client_facts_current WHERE client_id = %s AND fact_code = %s
                              ORDER BY id DESC LIMIT 1""", (client["id"], fact["supersedes"])).fetchone()
        if old is None:
            raise _not_found("fact")
        if old[0] == "superseded":
            raise TivorError("changed", "VERSION_MOVED", "That fact was already corrected.",
                             "Correct the latest fact instead.")
    return {"client_id": client["id"],
            "summary": f"Remember for {client['name']} ({fact['kind'].replace('_', ' ')}, {fact['subject']}): "
                       f"\"{fact['statement'][:200]}\" (said by the {fact['source']}, by {fact['channel']})."
                       + (f" It corrects {fact['supersedes']}." if fact["supersedes"] else "")}


def _next_code(conn, client_id: str) -> str:
    n = conn.execute("SELECT count(DISTINCT fact_code) FROM client_facts WHERE client_id = %s",
                     (client_id,)).fetchone()[0]
    while True:
        n += 1
        code = f"F-{n:04d}"
        if not conn.execute("SELECT 1 FROM client_facts WHERE client_id = %s AND fact_code = %s",
                            (client_id, code)).fetchone():
            return code


def _raise_question(conn, client_id: str, old_code: str, new_code: str, subject: str) -> str | None:
    """A contradiction becomes a question (04 §8) on the client's newest open job; None when it has no open job."""
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    from services.orchestrator.engine import ACTIVE_JOB

    job = conn.execute("""SELECT id::text FROM jobs WHERE client_id = %s AND status::text = ANY(%s)
                          ORDER BY created_at DESC LIMIT 1""", (client_id, list(ACTIVE_JOB))).fetchone()
    if job is None:
        return None
    qid = str(uuid.uuid4())
    dek, _ = client_dek(conn, client_id)
    ordinal = conn.execute("SELECT coalesce(max(ordinal), 0) + 1 FROM questions WHERE job_id = %s",
                           (job[0],)).fetchone()[0]
    text = (f"Two facts about {subject.replace('_', ' ')} disagree ({old_code} and {new_code}). Which one is right? "
            "Until you answer, the earlier one stays in use.")
    conn.execute(
        """INSERT INTO questions (id, job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                  conservative_option, status)
           VALUES (%s, %s, %s, %s, 'fork', 9, %s, %s, 'A', 'open')""",
        (qid, job[0], client_id, f"fact:{new_code}", ordinal,
         encrypt_value(dek, text.encode(), table="questions", column="text_enc", row_id=qid)))
    for key, label in (("A", f"Keep the earlier fact ({old_code})"), ("B", f"Use the new fact ({new_code})")):
        conn.execute(
            """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                             effect_none_reason) VALUES (%s, %s, %s, %s, NULL, 'not_a_number')""",
            (qid, client_id, key, encrypt_value(dek, label.encode(), table="question_options", column="label_enc",
                                                row_id=f"{qid}:{key}")))
    return qid


def _fact_apply(conn, me: Caller, args: dict, via: str) -> dict:
    _fact_check(conn, me, args)
    cid, fact = args["client_id"], _fact_input(args)
    supersedes_id = disputes = None
    if fact["supersedes"]:
        supersedes_id = conn.execute("""SELECT max(id) FROM client_facts WHERE client_id = %s AND fact_code = %s""",
                                     (cid, fact["supersedes"])).fetchone()[0]
    else:
        clash = [r for r in _active_facts(conn, cid, fact["kind"], fact["subject"])
                 if _body(r[2]).get("value") != fact["value"]]
        disputes = clash[-1] if clash else None
    code = fact["supersedes"] or _next_code(conn, cid)       # a correction keeps the fact's code (stable, 02 §5.4)
    body = {"statement": fact["statement"], "value": fact["value"], "scope": fact["scope"],
            "source": {"who": fact["source"], "channel": fact["channel"], "date": dt.date.today().isoformat()}}
    conn.execute(
        """INSERT INTO client_facts (fact_code, client_id, kind, affects_numbers, subject, value_type, body_enc,
                                     confidence, source, channel, supersedes_id, disputes_id, recorded_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (code, cid, fact["kind"], fact["kind"] in NUMBER_KINDS, fact["subject"], fact["value"]["type"],
         json.dumps(body, sort_keys=True).encode(), fact["confidence"], fact["source"], fact["channel"],
         supersedes_id, disputes[0] if disputes else None, me.user_id))
    out: dict[str, Any] = {"fact_code": code, "kind": fact["kind"], "status": "active",
                           "supersedes": fact["supersedes"]}
    if disputes:
        out["status"] = "disputed"
        out["disputes"] = disputes[1]
        out["question_id"] = _raise_question(conn, cid, disputes[1], code, fact["subject"])
        out["message"] = ("This disagrees with an earlier fact; nothing was overwritten. "
                          + ("A question was added to the client's open job." if out["question_id"] else
                             "The client has no open job, so the question waits for the next job; the fact file "
                             "shows both as disputed."))
    _audit(conn, me, "facts.add", cid, f"{code} {out['status']}")
    return out


intents.register(Action("pg_fact_add_prepare", "pg_fact_add", _fact_check, _fact_apply))

FACT_ARGS = ("client_id", "kind", "subject", "statement", "value", "scope", "source", "channel", "confidence",
             "supersedes")


def _fact_args(**kw: Any) -> dict:
    return {k: v for k, v in kw.items() if k in FACT_ARGS and v is not None}


def _ask_fact(ctx: Context, client_id: str, kind: str, subject: str, statement: str, value: dict, source: str,
              channel: str, confidence: str, scope: dict | None = None, supersedes: str | None = None):
    return intents.ask(ctx, "pg_fact_add_prepare", _fact_args(
        client_id=client_id, kind=kind, subject=subject, statement=statement, value=value, scope=scope, source=source,
        channel=channel, confidence=confidence, supersedes=supersedes))


@mcp.catalog_tool
async def pg_fact_add_prepare(client_id: str, kind: str, subject: str, statement: str, value: dict, source: str,
                              channel: str, confidence: str,
                              answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_fact)],
                              scope: dict | None = None, supersedes: str | None = None) -> Prepared:
    args = _fact_args(client_id=client_id, kind=kind, subject=subject, statement=statement, value=value, scope=scope,
                      source=source, channel=channel, confidence=confidence, supersedes=supersedes)
    return await intents.finish("pg_fact_add_prepare", args, answer)


@mcp.catalog_tool
def pg_fact_add(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_fact_add", intent_id, nonce)


# ==== #99 paperwork ================================================================================================

SHA256 = re.compile(r"^[0-9a-f]{64}$")
TERMS = {"vendor_dpa": "dpa", "vendor_terms": "commercial_terms"}


def _date(value: Any, where: str) -> str:
    try:
        return dt.date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise _schema(f"{where}: a date YYYY-MM-DD.", "For example 2026-10-01.") from None


def check_paperwork(args: dict) -> dict:
    """paperwork.record (02 §19.5): an engagement letter (engagement_letters) or an AI company's terms
    (vendor_terms). The document stays on Tivor's site; chat carries only its fingerprint (S2)."""
    kind = args.get("kind")
    sha = (args.get("doc_sha256") or "").lower()
    if not SHA256.match(sha):
        raise _schema("doc_sha256: the document's fingerprint (64 letters and digits).",
                      "Copy it from the Paperwork page after the document is stored there.")
    if kind == "engagement_letter":
        if not _is_uuid(args.get("client_id")):
            raise _schema("client_id: the client the letter is with.", "Give the client id.")
        version = args.get("version")
        if not (isinstance(version, str) and 1 <= len(version) <= 40):
            raise _schema("version: the letter's version, such as v2.", "Give the version printed on the letter.")
        subs = args.get("subprocessors")
        if not (isinstance(subs, list) and subs and all(isinstance(s, str) and s.strip() for s in subs)):
            raise _schema("subprocessors: the sub-processors the letter lists (at least one).",
                          "List them as printed, for example Anthropic.")
        return {"kind": kind, "client_id": args["client_id"], "version": version,
                "subprocessors": [s.strip() for s in subs], "signed_on": _date(args.get("signed_on"), "signed_on"),
                "doc_sha256": sha}
    if kind in ("vendor_dpa", "vendor_terms"):
        if args.get("vendor") not in ("claude", "chatgpt"):
            raise _schema("vendor: claude or chatgpt.", "Name the AI company's product.")
        terms = TERMS[kind]
        if kind == "vendor_terms" and args.get("terms") is not None:
            if args["terms"] not in ("commercial_terms", "zero_retention"):
                raise _schema("terms: commercial_terms or zero_retention.", "Pick one.")
            terms = args["terms"]
        return {"kind": kind, "vendor": args["vendor"], "terms_kind": terms,
                "effective_from": _date(args.get("effective_from"), "effective_from"), "doc_sha256": sha}
    raise _schema("kind: engagement_letter, vendor_dpa or vendor_terms.", "Pick the kind of paperwork.")


def _paper_check(conn, me: Caller, args: dict) -> dict:
    _roles(me, "admin", message="Only an admin records paperwork.")
    p = check_paperwork(args)
    if p["kind"] == "engagement_letter":
        client = _client(conn, me, p["client_id"])
        if conn.execute("SELECT 1 FROM engagement_letters WHERE client_id = %s AND version = %s",
                        (p["client_id"], p["version"])).fetchone():
            raise TivorError("changed", "VERSION_MOVED", f"Letter {p['version']} is already recorded.",
                             "Record the new version under its own number.")
        return {"client_id": client["id"],
                "summary": f"Record {client['name']}'s signed engagement letter {p['version']} (signed "
                           f"{p['signed_on']}; sub-processors: {', '.join(p['subprocessors'])})."}
    return {"summary": f"Record the {p['vendor']} {p['terms_kind'].replace('_', ' ')} effective {p['effective_from']}."}


def _paper_apply(conn, me: Caller, args: dict, via: str) -> dict:
    _paper_check(conn, me, args)
    p = check_paperwork(args)
    if p["kind"] == "engagement_letter":
        rid = conn.execute(
            """INSERT INTO engagement_letters (client_id, version, subprocessors, doc_sha256, signed_on, recorded_by)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id::text""",
            (p["client_id"], p["version"], p["subprocessors"], bytes.fromhex(p["doc_sha256"]), p["signed_on"],
             me.user_id)).fetchone()[0]
        conn.execute("""UPDATE clients SET paperwork = paperwork || jsonb_build_object('engagement_letter_version', %s::text)
                        WHERE id = %s""", (p["version"], p["client_id"]))
        _audit(conn, me, "paperwork.record", p["client_id"], "engagement_letter")
        return {"recorded": "engagement_letter", "id": rid, "version": p["version"]}
    rid = conn.execute(
        """INSERT INTO vendor_terms (vendor, kind, doc_sha256, effective_from, checked_by)
           VALUES (%s, %s, %s, %s, %s) RETURNING id::text""",
        (p["vendor"], p["terms_kind"], bytes.fromhex(p["doc_sha256"]), p["effective_from"], me.user_id)).fetchone()[0]
    _audit(conn, me, "paperwork.record", None, p["terms_kind"])
    return {"recorded": p["kind"], "id": rid, "terms": p["terms_kind"]}


intents.register(Action("pg_paperwork_record_prepare", "pg_paperwork_record", _paper_check, _paper_apply))

PAPER_ARGS = ("kind", "doc_sha256", "client_id", "version", "subprocessors", "signed_on", "vendor", "terms",
              "effective_from")


def _paper_args(**kw: Any) -> dict:
    return {k: v for k, v in kw.items() if k in PAPER_ARGS and v is not None}


def _ask_paper(ctx: Context, kind: str, doc_sha256: str, client_id: str | None = None, version: str | None = None,
               subprocessors: list[str] | None = None, signed_on: str | None = None, vendor: str | None = None,
               terms: str | None = None, effective_from: str | None = None):
    return intents.ask(ctx, "pg_paperwork_record_prepare", _paper_args(
        kind=kind, doc_sha256=doc_sha256, client_id=client_id, version=version, subprocessors=subprocessors,
        signed_on=signed_on, vendor=vendor, terms=terms, effective_from=effective_from))


@mcp.catalog_tool
async def pg_paperwork_record_prepare(kind: str, doc_sha256: str,
                                      answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_paper)],
                                      client_id: str | None = None, version: str | None = None,
                                      subprocessors: list[str] | None = None, signed_on: str | None = None,
                                      vendor: str | None = None, terms: str | None = None,
                                      effective_from: str | None = None) -> Prepared:
    args = _paper_args(kind=kind, doc_sha256=doc_sha256, client_id=client_id, version=version,
                       subprocessors=subprocessors, signed_on=signed_on, vendor=vendor, terms=terms,
                       effective_from=effective_from)
    return await intents.finish("pg_paperwork_record_prepare", args, answer)


@mcp.catalog_tool
def pg_paperwork_record(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_paperwork_record", intent_id, nonce)


# ==== #16 the step-0 checklist draft (D: no hold, no confirm; never sends) ========================================

CHECKLIST_LIMIT = SlidingWindowLimiter(limit=10, window_ms=3_600_000)    # per person and job, an hour (D: rate-limited)


class ChecklistDraft(TypedDict):
    job_id: str
    checklist: list[dict]
    best_practice: str
    email_status: str
    email: dict | None
    note: str


@mcp.catalog_tool
def pg_checklist_draft(job_id: str) -> ChecklistDraft:
    from pg.checklist.build import checklist_rows, copy
    from pg.storage import get_bytes, put_bytes
    from services.mcp.tools.jobwork import _job
    from services.orchestrator.checklist_step import labels, sources

    me = current_caller()
    _roles(me, "analyst", "admin", message="Only analysts and admins draft the client checklist.")
    wait = CHECKLIST_LIMIT.hit(f"{me.user_id}:{job_id}")
    if wait is not None:
        raise rate_limited(wait)
    with connect() as conn:
        job = _job(conn, me, job_id)
        src = sources(conn, job["id"])
        if not src:
            raise TivorError("invalid", "INPUTS_NOT_READY", "This client has no systems or bank accounts listed yet, "
                             "so there is nothing to ask for.",
                             "Add the client's sources first (pg_client_update_prepare with changes.sources).")
        rows, names = checklist_rows(src), labels(conn, job["id"])
        checklist = [{"record": names.get(r["system_id"]) or r["record"], "kind": r["kind"], "version_1": r["say_1"],
                      "version_2": r["say_2"], "two_versions": r["two_versions"]} for r in rows]
        put_bytes(f"jobs/{job['id']}/checklist/checklist.draft.json", json.dumps(
            [{k: r[k] for k in ("system_id", "kind", "system", "record", "say_1", "say_2", "two_versions")}
             for r in rows], sort_keys=True, indent=1).encode())
        step0 = conn.execute("""SELECT status::text, skip_reason FROM job_steps WHERE job_id = %s AND step_no = 0
                                  AND file_id IS NULL""", (job["id"],)).fetchone()
        conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))      # the orchestrator queues step 0's tasks
        append(conn, actor_kind="ai_session", channel="mcp", action="checklist.draft", outcome="ok",
               user_id=me.user_id, client_id=job["client_id"], job_id=job["id"], reason=f"{len(rows)} line(s)")
    try:
        email = json.loads(get_bytes(f"jobs/{job['id']}/checklist/email.json"))
        status = "ready: checked by a separate check and ready for you to send"
    except (FileNotFoundError, OSError, ValueError):
        email = None
        if step0 and step0[0] == "skipped":
            status = "not written: files were already attached, so step 0 was skipped; use the list above"
        else:
            status = "being written and checked (step 0); ask again later for the email text"
    return {"job_id": job["id"], "checklist": checklist, "best_practice": copy("best_practice_two_versions"),
            "email_status": status, "email": email,
            "note": "This is a draft. Tivor never sends it; the person sends it from their own mail."}
