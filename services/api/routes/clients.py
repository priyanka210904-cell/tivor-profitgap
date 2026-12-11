"""Clients (02 §19.5): `clients.list` GET /api/clients, `clients.create` POST /api/clients, `clients.get`
GET /api/clients/{client_id}, `reviewers.candidates` GET /api/clients/{client_id}/reviewers.

Who sees a client is the database's rule `can_see_client()` (02 §5.3, setting `client_visibility`); part A's
row-level security applies the same rule to every query. A client the person may not see is "not found" (never tell
which). Industry is asked once, at create (R-008). Outside production every new client is a test client (07 §2.4
synthetic-data guard); in production only admins may mark a client as a test client (05 §6.3).
"""

from __future__ import annotations

import base64
import json
import re
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from pg.core.env import setting
from pg.core.errors import TivorError
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.api.routes.settings import live_value

router = APIRouter(tags=["clients"], dependencies=[Depends(require_csrf)])   # CSRF on every write (GETs pass)

UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
LOCALES = {"IN": {"decimal": ".", "grouping": "2-2-3", "date_order": "DMY"},
           "US": {"decimal": ".", "grouping": "3-3", "date_order": "MDY"}}
CURRENCY = {"IN": "INR", "US": "USD"}
FY_START = {"IN": 4, "US": 1}
_COLS = """c.id::text, c.code, c.name, c.country::text, c.industry_group, c.industry_note, c.currency,
           c.fy_start_month, c.locale, c.is_synthetic, c.legal_hold, c.created_at, c.dashboard_pack"""


def is_production() -> bool:
    return setting("PG_ENV", "local").strip().lower() == "production"


def not_found(what: str) -> TivorError:
    return TivorError("not_found", "NOT_FOUND", f"That {what} was not found.", "Check the link or go back to Home.")


def client_view(r) -> dict:
    return {"id": r[0], "code": r[1], "name": r[2], "country": r[3], "industryGroup": r[4], "whatTheyDo": r[5] or "",
            "currency": r[6], "yearStartsMonth": str(r[7]),
            "locale": {"decimal": r[8].get("decimal"), "grouping": r[8].get("grouping"),
                       "dateOrder": r[8].get("date_order")},
            "isSynthetic": r[9], "legalHold": r[10], "dashboardStyle": r[12]}


def can_see(conn, client_id: str) -> bool:
    if not UUID.match(client_id or ""):
        return False
    return bool(conn.execute("SELECT can_see_client(%s::uuid)", (client_id,)).fetchone()[0])


def load_client(conn, client_id: str, *, refuse_reason: str = "NOT_FOUND"):
    """The client row, if this person may see it. Otherwise 404 (or 403 NOT_MEMBER when the person named the
    client in a request body, e.g. starting a job; 03 §5.4 rule 2)."""
    r = None
    if UUID.match(client_id or ""):
        r = conn.execute(f"SELECT {_COLS} FROM clients c WHERE c.id = %s AND c.status = 'active'",
                         (client_id,)).fetchone()
    if r is None or not can_see(conn, client_id):
        if refuse_reason == "NOT_MEMBER" and r is not None:
            raise TivorError("refused", "NOT_MEMBER", "You are not on this client's team.",
                             "Ask an admin to add you to the client.")
        raise not_found("client")
    return r


def encode_cursor(*parts: str) -> str:
    return base64.urlsafe_b64encode(json.dumps(parts).encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None, n: int) -> list[str] | None:
    if not cursor:
        return None
    try:
        parts = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if isinstance(parts, list) and len(parts) == n and all(isinstance(p, str) for p in parts):
            return parts
    except ValueError:
        pass
    raise TivorError("invalid", "SCHEMA", "That page link is not valid.", "Reload the list.")


# ---- clients.list ------------------------------------------------------------------------------------------------

@router.get("/api/clients")
def clients_list(user: WebUser = Depends(current_user), limit: int = Query(20, ge=1, le=50),
                 cursor: str | None = None):
    def work(conn, ctx: Ctx) -> Done:
        if not {"analyst", "reviewer", "admin"} & set(user.roles):
            raise TivorError("refused", "REFUSED_ROLE", "Your role in Tivor cannot see the client list.",
                             "Ask an admin if you need this.")
        after = decode_cursor(cursor, 2)
        rows = conn.execute(
            f"""SELECT {_COLS} FROM clients c WHERE c.status = 'active' AND can_see_client(c.id)
                  AND (%(after)s::text IS NULL OR (c.name, c.id::text) > (%(after)s, %(after_id)s))
                ORDER BY c.name, c.id LIMIT %(n)s""",
            {"after": after[0] if after else None, "after_id": after[1] if after else None, "n": limit + 1}).fetchall()
        items = [client_view(r) for r in rows[:limit]]
        nxt = encode_cursor(rows[limit - 1][2], rows[limit - 1][0]) if len(rows) > limit else None
        return Done({"items": items, "next_cursor": nxt})

    return run_action(user, "clients.list", work)


# ---- clients.create ----------------------------------------------------------------------------------------------

class LocaleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decimal: Literal[".", ","]
    grouping: Literal["2-2-3", "3-3"]
    date_order: Literal["DMY", "MDY"]


class SourceIn(BaseModel):
    """One of the client's systems or accounts (02 §5.4 client_sources): what the step-0 checklist asks for."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["accounting", "bank", "card", "sales_register", "payroll", "annual_statements", "other"]
    system: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")   # e.g. tally, quickbooks, bank
    label: str | None = Field(default=None, max_length=120)                 # the client's own name for it


class ClientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    country: Literal["US", "IN"]
    industry_group: str = Field(min_length=1, max_length=80)
    what_they_do: str | None = Field(default=None, max_length=200)
    fy_start_month: str | None = Field(default=None, pattern=r"^(?:[1-9]|1[0-2])$")
    currency: Literal["USD", "INR"] | None = None
    locale: LocaleIn | None = None
    is_synthetic: bool | None = None
    sources: list[SourceIn] = Field(default_factory=list, max_length=40)
    dashboard_pack: str | None = Field(default=None, pattern=r"^[a-z_]{1,40}$")   # 09 §4.5; none = code's suggestion


def add_sources(conn, client_id: str, sources: list[SourceIn], added_by: str) -> None:
    """Store the client's sources; each label encrypted with the client's key (it names banks and accounts). A
    source may also say which formats the client can produce (`formats`, chat's pg_client_create)."""
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    if not sources:
        return
    dek, _ = client_dek(conn, client_id)
    for src in sources:
        sid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
        label = (encrypt_value(dek, src.label.strip().encode("utf-8"), table="client_sources", column="label_enc",
                               row_id=sid) if src.label and src.label.strip() else None)
        # clock_timestamp(): sources added in one request keep the order they were given in (now() is one value
        # for the whole transaction, so they would tie and list in id order)
        conn.execute("""INSERT INTO client_sources (id, client_id, kind, system, label_enc, formats, added_by, added_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, clock_timestamp())""",
                     (sid, client_id, src.kind, src.system, label, list(getattr(src, "formats", None) or []), added_by))



# ---- clients.sources: the client's systems and accounts (02 §19.5; 05 §6.7.3; 04 step 0) ------------------------
# One rule for both doors: the web route below and chat's pg_client_update (changes.sources) both call
# plan_sources / replace_sources. The list sent is the client's FULL list: a source named by {id} stays, a new
# {kind, system, label} is added, every other active source is retired (retired_at; never deleted, C7 #32).

class SourceRef(BaseModel):
    """A source the client already has, kept as it is."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=UUID.pattern)


class SourcesPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[SourceRef | SourceIn] = Field(max_length=40)


def plan_sources(conn, client_id: str, items: list) -> tuple[list[str], list[SourceIn]]:
    """(ids to retire, new sources to add) for a full list of {id} or {kind, system, label} items. Raises
    ValueError with a plain message for an id that is not one of this client's active sources or a bad new item."""
    from pydantic import ValidationError

    active = {r[0] for r in conn.execute(
        "SELECT id::text FROM client_sources WHERE client_id = %s AND retired_at IS NULL", (client_id,)).fetchall()}
    keep, new = set(), []
    for s in items:
        if isinstance(s, dict) and set(s) == {"id"}:
            if s["id"] not in active:
                raise ValueError(f"{s['id']} is not one of this client's sources.")
            keep.add(s["id"])
            continue
        try:
            new.append(s if isinstance(s, SourceIn) else SourceIn.model_validate(s))
        except ValidationError as err:
            raise ValueError(err.errors()[0]["msg"]) from None
    return sorted(active - keep), new


def replace_sources(conn, client_id: str, items: list, added_by: str) -> dict:
    """Apply a full source list (see plan_sources). Returns {"added": n, "retired": n}."""
    retire, new = plan_sources(conn, client_id, items)
    if retire:
        conn.execute("UPDATE client_sources SET retired_at = now() WHERE id = ANY(%s::uuid[])", (retire,))
    add_sources(conn, client_id, new, added_by)
    return {"added": len(new), "retired": len(retire)}


def active_sources(conn, client_id: str) -> list[dict]:
    """The client's active sources for the people who may see the client: kind, system and the client's own name
    for each (decrypted here; never served to an AI, 04 step 0)."""
    from pg.crypto.envelope import COLUMN_VERSION, decrypt_value
    from pg.crypto.keys import client_dek

    rows = conn.execute("""SELECT id::text, kind, system, label_enc FROM client_sources
                           WHERE client_id = %s AND retired_at IS NULL ORDER BY added_at, id""",
                        (client_id,)).fetchall()
    out, dek = [], None
    for sid, kind, system, blob in rows:
        label = None
        if blob is not None:
            blob = bytes(blob)
            if blob.startswith(COLUMN_VERSION):
                if dek is None:
                    dek, _ = client_dek(conn, client_id, create=False)
                label = decrypt_value(dek, blob, table="client_sources", column="label_enc", row_id=sid).decode("utf-8")
            else:
                label = blob.decode("utf-8", "replace")
        out.append({"id": sid, "kind": kind, "system": system, "label": label})
    return out

def create_client(conn, user_id: str, roles, body: ClientCreate) -> str:
    """`clients.create` itself, shared by the web route and the MCP commit pg_client_create (02 §19 one action, two
    doors). Returns the new client's id."""
    if not {"analyst", "admin"} & set(roles):
        raise TivorError("refused", "REFUSED_ROLE", "Only analysts and admins add clients.",
                         "Ask an analyst or an admin to add the client.")
    if is_production():
        if body.is_synthetic and "admin" not in roles:
            raise TivorError("refused", "REFUSED_ROLE", "Only an admin can mark a client as a test client.",
                             "Leave the test box unticked, or ask an admin.")
        synthetic = bool(body.is_synthetic)
    else:
        synthetic = True                          # 07 §2.4: local and staging hold synthetic data only
    from pg.prescribe.dashboard_spec import check_pack, suggest_pack

    pack = check_pack(body.dashboard_pack) if body.dashboard_pack else suggest_pack(body.industry_group,
                                                                                   body.what_they_do)
    locale = body.locale.model_dump() if body.locale else LOCALES[body.country]
    for _ in range(5):
        code = "C-" + "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(4))
        if not conn.execute("SELECT 1 FROM clients WHERE code = %s", (code,)).fetchone():
            break
    client_id = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
    # No RETURNING: under row-level security a non-admin with client_visibility = members_only may not read the
    # new row until its client_members row exists (insert, add the member, then read back).
    conn.execute(
        """INSERT INTO clients (id, code, name, country, industry_group, industry_note, currency, fy_start_month,
                                locale, is_synthetic, created_by, dashboard_pack)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)""",
        (client_id, code, body.name.strip(), body.country, body.industry_group.strip(), body.what_they_do,
         body.currency or CURRENCY[body.country],
         int(body.fy_start_month) if body.fy_start_month else FY_START[body.country],
         json.dumps(locale), synthetic, user_id, pack))
    add_sources(conn, client_id, body.sources, user_id)
    if live_value(conn, "client_visibility") == "members_only" and "admin" not in roles:
        conn.execute("""INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)
                        ON CONFLICT DO NOTHING""", (client_id, user_id, user_id))
    return client_id


@router.post("/api/clients", status_code=201)
def clients_create(body: ClientCreate, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        client_id = create_client(conn, user.user_id, user.roles, body)
        ctx.client_id = client_id
        r = conn.execute(f"SELECT {_COLS} FROM clients c WHERE c.id = %s", (client_id,)).fetchone()
        return Done({"client": client_view(r)}, status=201)

    return run_action(user, "clients.create", work, key=key, body=body.model_dump(), path="/api/clients")


# ---- clients.dashboardStyles: the 13 styles and the suggestion the add-client form preselects (09 §4.5) --------

@router.get("/api/clients/dashboard-styles")
def clients_dashboard_styles(user: WebUser = Depends(current_user), industry: str = Query("", max_length=80),
                             what_they_do: str = Query("", max_length=200)):
    def work(conn, ctx: Ctx) -> Done:
        from pg.prescribe.dashboard_spec import dashboard_styles, suggest_pack

        return Done({"styles": dashboard_styles(), "suggested": suggest_pack(industry, what_they_do)})

    return run_action(user, "clients.dashboardStyles", work)


def industry_records(pack_id: str | None) -> dict:
    """11 §5.5 New job: "For a <pack label> business we usually also need: ..." The pack's required and strongly
    recommended records, each with its two versions."""
    from pg.prescribe.dashboard_spec import load_pack, pack_ids

    pack = load_pack(pack_id if pack_id in pack_ids() else "generic")[0]
    return {"packLabel": pack.get("label"), "records": [
        {"label": r.get("label") or r["record_id"], "versions": list(r.get("two_versions") or []),
         "priority": r["priority"]}
        for r in pack.get("records_needed") or [] if r.get("priority") in ("required", "strongly_recommended")]}


# ---- clients.get -------------------------------------------------------------------------------------------------

STAGES = ["Intake and scope", "Read, verify and lock", "Build financial model", "Diagnose and produce", "Review and publish"]   # the 5 stages (owner, 2026-12-09)


@router.get("/api/clients/{client_id}")
def clients_get(client_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        if UUID.match(client_id):
            ctx.client_id = client_id
        r = load_client(conn, client_id)
        jobs = conn.execute(
            """SELECT id::text, code, status::text, stage FROM jobs WHERE client_id = %s
                 AND status NOT IN ('draft', 'cancelled', 'purged') ORDER BY created_at DESC LIMIT 50""",
            (client_id,)).fetchall()
        return Done({"client": client_view(r), "sources": active_sources(conn, client_id),
                     "industryRecords": industry_records(r[12]),
                     "jobs": [{"id": j[0], "code": j[1], "status": j[2], "stage": j[3], "stageName": STAGES[j[3]],
                               "href": f"/jobs/{j[0]}"} for j in jobs]})

    return run_action(user, "clients.get", work)



# ---- clients.dashboardStyle: change the client's dashboard style (09 §4.5 step 4) --------------------------------

class DashboardStylePut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dashboard_pack: str = Field(pattern=r"^[a-z_]{1,40}$")


@router.put("/api/clients/{client_id}/dashboard-style")
def clients_dashboard_style(client_id: str, body: DashboardStylePut, user: WebUser = Depends(current_user),
                            key: str = Depends(idempotency_key)):
    """A job uses the new style only if its dashboard step has not passed yet (pg.prescribe.dashboard_spec)."""
    def work(conn, ctx: Ctx) -> Done:
        from pg.prescribe.dashboard_spec import check_pack

        if not {"analyst", "admin"} & set(user.roles):
            raise TivorError("refused", "REFUSED_ROLE", "Only analysts and admins change a client's dashboard style.",
                             "Ask an analyst or an admin.")
        load_client(conn, client_id)
        ctx.client_id = client_id
        pack = check_pack(body.dashboard_pack)
        conn.execute("UPDATE clients SET dashboard_pack = %s WHERE id = %s", (pack, client_id))
        r = conn.execute(f"SELECT {_COLS} FROM clients c WHERE c.id = %s", (client_id,)).fetchone()
        return Done({"client": client_view(r)}, audit_reason=f"dashboard style {pack}")

    return run_action(user, "clients.dashboardStyle", work, key=key, body=body.model_dump(),
                      path=f"/api/clients/{client_id}/dashboard-style")


@router.put("/api/clients/{client_id}/sources")
def clients_sources(client_id: str, body: SourcesPut, user: WebUser = Depends(current_user),
                    key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        if not {"analyst", "admin"} & set(user.roles):
            raise TivorError("refused", "REFUSED_ROLE", "Only analysts and admins change a client's systems and accounts.",
                             "Ask an analyst or an admin.")
        load_client(conn, client_id)
        ctx.client_id = client_id
        items = [s.model_dump(exclude_none=True) if isinstance(s, SourceRef) else s for s in body.sources]
        try:
            done = replace_sources(conn, client_id, items, user.user_id)
        except ValueError as err:
            raise TivorError("invalid", "SCHEMA", str(err), "Use the client's current list and send it back whole.") \
                from None
        return Done({"sources": active_sources(conn, client_id), **done},
                    audit_reason=f"added {done['added']}, retired {done['retired']}")

    return run_action(user, "clients.sources", work, key=key, body=body.model_dump(mode="json"),
                      path=f"/api/clients/{client_id}/sources")

# ---- reviewers.candidates ----------------------------------------------------------------------------------------

def reviewer_candidates(conn, user_id: str, client_id: str) -> list[dict]:
    """People who may review a job this person starts (CLAUDE.md §9.2 item 22, AT-2.6): active, holding Reviewer or
    Admin (analysts and builders never approve), never the person starting the job, able to see the client, and
    admins only when `approver_rule = admins_only`."""
    admins_only = live_value(conn, "approver_rule") == "admins_only"
    rows = conn.execute(
        """SELECT id::text, display_name, roles::text[] FROM users
           WHERE status = 'active' AND id <> %s AND roles && %s::role_t[] ORDER BY display_name, id""",
        (user_id, ["admin"] if admins_only else ["reviewer", "admin"])).fetchall()
    out = []
    try:
        for uid, name, roles in rows:                  # the database's own visibility rule, per candidate
            conn.execute("SELECT set_config('app.user_id', %s, true)", (uid,))
            if conn.execute("SELECT can_see_client(%s::uuid)", (client_id,)).fetchone()[0]:
                out.append({"id": uid, "name": name, "roles": [r for r in roles if r in ("reviewer", "admin")]})
    finally:
        conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
    return out


@router.get("/api/clients/{client_id}/reviewers")
def reviewers_candidates(client_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        if UUID.match(client_id):
            ctx.client_id = client_id
        if not {"analyst", "admin"} & set(user.roles) and not (
                "reviewer" in user.roles and live_value(conn, "reviewers_can_start_jobs") is True):
            raise TivorError("refused", "REFUSED_ROLE", "Your role in Tivor cannot start jobs.",
                             "Ask an analyst or an admin to start the job.")
        load_client(conn, client_id)
        items = reviewer_candidates(conn, user.user_id, client_id)
        first = user.display_name.split()[0] if user.display_name else "You"
        return Done({"items": items, "rule": live_value(conn, "approver_rule"),
                     "note": f"You ({first}) can't review your own job, so you're not on this list."})

    return run_action(user, "reviewers.candidates", work)


# ---- facts.list / facts.add (02 §19; 04 §8; 05 §6.7.3 "Things the owner told us") -------------------------------

class FactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["owner_fact", "goal", "related_party", "lender", "alias", "classification"]
    text: str | None = Field(default=None, max_length=500)
    name: str | None = Field(default=None, max_length=120)
    other_name: str | None = Field(default=None, max_length=120)
    category: str | None = Field(default=None, max_length=40)


def _fact_row(f: dict) -> dict:
    return {"id": f["fact_id"], "kind": f["kind"], "statement": f["statement"], "status": f["status"],
            "addedBy": f["recorded_by"], "addedAt": f["recorded_at"]}


@router.get("/api/clients/{client_id}/facts")
def facts_list(client_id: str, user: WebUser = Depends(current_user)):
    from pg.db.connect import connect
    from pg.facts import categories, current

    def work(conn, ctx: Ctx) -> Done:
        if UUID.match(client_id):
            ctx.client_id = client_id
        load_client(conn, client_id)                    # row-level security: 404 for a client this person can't see
        with connect() as code:                          # the client's data key is read on the code side (S3)
            return Done({"items": [_fact_row(f) for f in current(code, client_id)], "categories": categories()})

    return run_action(user, "facts.list", work)


@router.post("/api/clients/{client_id}/facts", status_code=201)
def facts_add(client_id: str, body: FactIn, user: WebUser = Depends(current_user),
              key: str = Depends(idempotency_key)):
    from pg.db.connect import connect
    from pg.facts import add
    from services.api.deps import require_roles

    def work(conn, ctx: Ctx) -> Done:
        if UUID.match(client_id):
            ctx.client_id = client_id
        require_roles(user, "admin", "analyst")          # registry: facts.add is for analysts and admins
        load_client(conn, client_id)
        with connect() as code:
            saved = add(code, client_id, body.model_dump(exclude_none=True), user_id=user.user_id, via="web")
        return Done({"id": saved["fact_id"], "statement": saved["statement"],
                     "message": "Saved. It is used from the next try of each job for this client."},
                    status=201, audit_reason=saved["kind"])

    return run_action(user, "facts.add", work, key=key, body=body.model_dump(),
                      path=f"/api/clients/{client_id}/facts")


# ---- go ahead without a year's bank records (owner decision E; pg.facts.record_go_ahead) ---------------------------
# Step 8 blocks X-01, X-02, X-04 and the cash X-05 for a fiscal year no bank record covers; only a named person's
# recorded "go ahead" for that job and year settles them as not_measurable (pg.xtests, pg.efm.step8.gate8). Nothing
# called record_go_ahead (2026-11-19, job J-2026-F221E9): step 8 could never pass for a year without bank records,
# and its question is raised only in step 9, after step 8 has passed.

class GoAheadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(min_length=4, max_length=20)


@router.post("/api/jobs/{job_id}/go-ahead", status_code=201)
def go_ahead_without_bank_records(job_id: str, body: GoAheadIn, user: WebUser = Depends(current_user),
                                  key: str = Depends(idempotency_key)):
    from pg.core import canonical
    from pg.db.connect import connect
    from pg.efm.verify import job_dir_of
    from pg.facts import record_go_ahead

    def work(conn, ctx: Ctx) -> Done:
        row = conn.execute("SELECT client_id::text, owner_id::text FROM jobs WHERE id::text = %s",
                           (job_id,)).fetchone() if UUID.match(job_id) else None
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Open the job again.")
        ctx.client_id, ctx.job_id = row[0], job_id
        if user.user_id != row[1] and "admin" not in (getattr(user, "roles", None) or ()):
            raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin decides this.",
                             "Ask the job owner.")
        with connect() as code:
            path = job_dir_of(code, job_id) / "step8" / "xtest_questions.json"
            asked = {x.get("period") for x in (canonical.read(path) if path.exists() else [])
                     if ((x.get("question") or {}).get("subject") or "").startswith("xtest:no_bank_records@")}
            if body.period not in asked:
                raise TivorError("invalid", "SCHEMA", f"Step 8 did not report {body.period!r} as a year without "
                                 "bank records.", f"Choose one of: {', '.join(sorted(p for p in asked if p)) or 'none'}.")
            fact = record_go_ahead(code, row[0], job_id, body.period, user_id=user.user_id)
            code.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        return Done({"period": body.period, "fact": fact or "already saved",
                     "message": "Saved. Step 8 settles this year as not measurable on its next try."},
                    status=201, audit_reason=f"go ahead without bank records {body.period}")

    return run_action(user, "facts.add", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/go-ahead")


# ---- a sales register's conversion rate a person reads from the sheet (pg.facts.record_rate) ---------------------
# A register that prints converted totals but not the rate (the rate is only inside a formula, e.g.
# =E51*90) gets the rate a named person records for this job, file and currency (pg.compute.inputs.
# with_person_rates). Nothing called record_rate (2026-11-19, J-2026-F221E9): EUR and USD invoices could not be
# converted, revenue stayed empty and step 8's X-03 failed.

class SalesRateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: str = Field(min_length=36, max_length=36)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    rate: str = Field(min_length=1, max_length=20, pattern=r"^[0-9]+(\.[0-9]+)?$")


@router.post("/api/jobs/{job_id}/sales-rate", status_code=201)
def sales_rate(job_id: str, body: SalesRateIn, user: WebUser = Depends(current_user),
               key: str = Depends(idempotency_key)):
    from pg.db.connect import connect
    from pg.facts import record_rate

    def work(conn, ctx: Ctx) -> Done:
        row = conn.execute("SELECT client_id::text, owner_id::text FROM jobs WHERE id::text = %s",
                           (job_id,)).fetchone() if UUID.match(job_id) else None
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Open the job again.")
        ctx.client_id, ctx.job_id = row[0], job_id
        if user.user_id != row[1] and "admin" not in (getattr(user, "roles", None) or ()):
            raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin records a rate.",
                             "Ask the job owner.")
        f = conn.execute("""SELECT kind_detected FROM files WHERE id::text = %s AND job_id::text = %s
                              AND status <> 'excluded'""", (body.file_id, job_id)).fetchone()
        if f is None or f[0] != "sales_register":
            raise TivorError("invalid", "SCHEMA", "That file is not a sales register of this job.",
                             "Give the file id of one of the job's sales registers.")
        with connect() as code:
            fact = record_rate(code, row[0], job_id, body.file_id, body.currency, body.rate, user_id=user.user_id)
            code.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        return Done({"file_id": body.file_id, "currency": body.currency, "rate": body.rate,
                     "fact": fact or "already saved",
                     "message": "Saved. Step 8 converts this currency at this rate on its next try."},
                    status=201, audit_reason=f"sales rate {body.currency} {body.rate}")

    return run_action(user, "facts.add", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/sales-rate")


# ---- go ahead without a year's sales records (owner rule 2026-11-19; pg.facts.record_sales_go_ahead) -------------
# Step 10's gate (S09) needs sales in every full fiscal year of the model. A year the client sent no sales register
# for (J-2026-F221E9: FY23-24 has only its bank book) could never pass. A named person may go ahead without that
# year's sales: S09 waives the sales minimum for that year only and names it for sign-off.

class SalesGoAheadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(pattern=r"^FY[0-9]{2}-[0-9]{2}$")


@router.post("/api/jobs/{job_id}/sales-go-ahead", status_code=201)
def sales_go_ahead(job_id: str, body: SalesGoAheadIn, user: WebUser = Depends(current_user),
                   key: str = Depends(idempotency_key)):
    from datetime import date

    from pg.db.connect import connect
    from pg.facts import record_sales_go_ahead

    def work(conn, ctx: Ctx) -> Done:
        row = conn.execute("""SELECT j.client_id::text, j.owner_id::text, c.fy_start_month FROM jobs j
                              JOIN clients c ON c.id = j.client_id WHERE j.id::text = %s""",
                           (job_id,)).fetchone() if UUID.match(job_id) else None
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Open the job again.")
        ctx.client_id, ctx.job_id = row[0], job_id
        if user.user_id != row[1] and "admin" not in (getattr(user, "roles", None) or ()):
            raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin decides this.",
                             "Ask the job owner.")
        first, last = int(body.period[2:4]), int(body.period[5:7])
        if (first + 1) % 100 != last:
            raise TivorError("invalid", "SCHEMA", f"{body.period!r} is not one fiscal year.", "Use the form FY23-24.")
        month = int(row[2] or 4)
        start = date(2000 + first, month, 1)
        end = date(2000 + first + 1, month, 1)
        covered = conn.execute("""SELECT 1 FROM files WHERE job_id::text = %s AND kind_detected = 'sales_register'
                                    AND status <> 'excluded' AND period_from < %s AND period_to >= %s""",
                               (job_id, end, start)).fetchone()
        if covered:
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", f"A sales register of this job covers {body.period}.",
                             "Its sales are read from that file; nothing to waive.")
        with connect() as code:
            fact = record_sales_go_ahead(code, row[0], job_id, body.period, user_id=user.user_id)
            code.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
        return Done({"period": body.period, "fact": fact or "already saved",
                     "message": "Saved. Step 10's check S09 waives sales for this year only; it is listed for sign-off."},
                    status=201, audit_reason=f"go ahead without sales records {body.period}")

    return run_action(user, "facts.add", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/sales-go-ahead")
