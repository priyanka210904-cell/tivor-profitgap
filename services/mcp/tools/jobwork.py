"""Jobs, clients, files and step status from chat (03 §8.2-§8.4): #9 pg_jobs_list, #11 pg_step_get,
#12 pg_gate_status, #13 pg_clients_list, #14 pg_client_get, #20 pg_reviewer_candidates,
#21 pg_job_create_prepare -> pg_job_create, #22 pg_upload_link_create, #23 pg_files_list,
#87 pg_job_files_complete_prepare -> pg_job_files_complete.

Everything is filtered by client visibility (can_see_client). Starting a job and saying "all files are in" are a
person's actions (prepare -> confirm). Files never come through chat: the upload link opens Tivor's upload page.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import secrets
from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.core.errors import TivorError
from pg.crypto.files import file_name
from pg.db.connect import connect
from services.mcp import intents
from services.mcp.caller import current_caller, require_client, visible_clients
from services.mcp.intents import Action, ConfirmForm, app_url
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.orchestrator import engine

STAGES = ["Intake and scope", "Read, verify and lock", "Build financial model", "Diagnose and produce", "Review and publish"]   # the 5 stages (owner, 2026-12-09)
TRUST = {"full": "Fully checked: two sources agree", "single": "Checked: one source", "look": "Needs a look",
         "unverified": "Couldn't verify", "not_supported": "Can't read scans yet", "not_started": "Not checked yet"}
ONE_VERSION = "One version only: send the same records as Excel too (or PDF) so we can double-check every line."
UPLOAD_MINUTES = 30


def _job(conn, me, job_id: str) -> dict:
    try:
        row = conn.execute("""SELECT id::text, client_id::text, owner_id::text, reviewer_id::text, code, status::text,
                                     stage, trust::text, clock_started_at, files_complete_at
                              FROM jobs WHERE id = %s::uuid""", (job_id,)).fetchone()
    except Exception:
        row = None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_jobs_list.")
    job = dict(zip(("id", "client_id", "owner_id", "reviewer_id", "code", "status", "stage", "trust", "clock",
                    "files_complete"), row))
    require_client(conn, me, job["client_id"])
    return job


# --- #9 jobs ---------------------------------------------------------------------------------------------------

class JobCards(TypedDict):
    jobs: list[dict]
    page: int
    next_page: int | None


@mcp.catalog_tool
def pg_jobs_list(filter: str = "mine", page: int = 1) -> JobCards:
    me = current_caller()
    size = 20
    with connect() as conn:
        clients = list(visible_clients(conn, me.user_id))
        where = ["j.client_id::text = ANY(%s)", "j.status NOT IN ('cancelled', 'purged')"]
        args: list[Any] = [clients]
        if filter == "mine":
            where.append("(j.owner_id = %s OR j.reviewer_id = %s)")
            args += [me.user_id, me.user_id]
        rows = conn.execute(
            f"""SELECT j.id::text, j.code, c.name, j.status::text, j.stage, j.trust::text, j.created_at
                FROM jobs j JOIN clients c ON c.id = j.client_id WHERE {' AND '.join(where)}
                ORDER BY j.created_at DESC LIMIT %s OFFSET %s""", (*args, size + 1, (max(page, 1) - 1) * size)).fetchall()
    cards = [{"job_id": r[0], "code": r[1], "client": r[2], "stage": STAGES[r[4]], "status": r[3],
              "trust": TRUST[r[5]]} for r in rows[:size]]
    return {"jobs": cards, "page": page, "next_page": page + 1 if len(rows) > size else None}


# --- #11 / #12 step and gate status --------------------------------------------------------------------------

def _key(step_no: int, sub: str | None) -> str:
    return f"{step_no}{sub or ''}"


class StepView(TypedDict):
    job_id: str
    step: str
    rows: list[dict]


@mcp.catalog_tool
def pg_step_get(job_id: str, step: str) -> StepView:
    me = current_caller()
    with connect() as conn:
        _job(conn, me, job_id)
        step_no, sub = engine.split_key(step)
        rows = conn.execute(
            """SELECT id::text, file_id::text, area_key, status::text, attempt, max_attempts, started_at, finished_at,
                      escalation_note, skip_reason FROM job_steps
               WHERE job_id = %s AND step_no = %s AND sub_step IS NOT DISTINCT FROM %s ORDER BY file_id NULLS FIRST, id""",
            (job_id, step_no, sub)).fetchall()
        out = []
        for sid, file_id, area, status, attempt, max_attempts, started, finished, note, skip in rows:
            tasks = [{"task_id": t, "kind": k, "role": rc, "status": st, "same_person": sp,
                      "route_required": rq, "route_forbidden": rf}
                     for t, k, rc, st, sp, rq, rf in conn.execute(
                         """SELECT id::text, kind, role_class, status::text, same_person, route_required::text[],
                                   route_forbidden::text[] FROM tasks WHERE job_step_id = %s ORDER BY created_at""", (sid,))]
            gates = [{"try": a, "passed": p, "checks": c} for a, p, c in conn.execute(
                "SELECT attempt, passed, checks FROM gate_results WHERE job_step_id = %s ORDER BY attempt", (sid,))]
            minutes = round((finished - started).total_seconds() / 60, 1) if started and finished else None
            out.append({"file_id": file_id, "area": area, "status": status, "try": attempt, "max_tries": max_attempts,
                        "waiting_for": note[len("blocked: "):] if note and note.startswith("blocked: ") else None,
                        "skip_reason": skip, "minutes": minutes, "tasks": tasks, "gate_results": gates})
    return {"job_id": job_id, "step": step, "rows": out}


class GateStatus(TypedDict):
    job_id: str
    steps: list[dict]


@mcp.catalog_tool
def pg_gate_status(job_id: str, step: str | None = None) -> GateStatus:
    me = current_caller()
    with connect() as conn:
        _job(conn, me, job_id)
        report = engine.status(conn, job_id)
        latest = {}
        for key, file_id, attempt, passed, checks in conn.execute(
                """SELECT s.step_no::text || coalesce(s.sub_step, ''), s.file_id::text, g.attempt, g.passed, g.checks
                   FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id WHERE s.job_id = %s
                   ORDER BY g.decided_at""", (job_id,)).fetchall():
            latest[(key, file_id)] = {"try": attempt, "passed": passed,
                                      "failed_checks": [c for c in checks if not c.get("pass")]}
    steps = []
    for s in report["steps"]:
        if step and s["step"] != step:
            continue
        gate = latest.get((s["step"], None))
        steps.append({**s, "last_gate": gate,
                      "waiting_for": [b["why"] for b in report["blocked"] if b["step"] == s["step"]]})
    return {"job_id": job_id, "steps": steps}


# --- #13 / #14 / #20 clients and reviewers --------------------------------------------------------------------

# 03 §4.8: an answer stays well under ~20k tokens. These lists have no page argument in the catalogue, so they
# show the first rows (the person's own clients first) and say how many there are and how to narrow them.
MAX_LIST_ROWS = 100
MAX_REVIEWERS = 50


class ClientList(TypedDict):
    clients: list[dict]
    total: int
    more: str | None


@mcp.catalog_tool
def pg_clients_list(filter: str = "") -> ClientList:
    me = current_caller()
    with connect() as conn:
        rows = conn.execute(
            """SELECT c.id::text, c.code, c.name, c.country::text, c.industry_group, c.is_synthetic FROM clients c
               WHERE c.id::text = ANY(%s) AND c.status = 'active' AND (%s = '' OR c.name ILIKE %s)
               ORDER BY EXISTS (SELECT 1 FROM client_members m WHERE m.client_id = c.id AND m.user_id = %s) DESC,
                        c.name, c.code""",
            (list(visible_clients(conn, me.user_id)), filter, f"%{filter}%", me.user_id)).fetchall()
    shown = rows[:MAX_LIST_ROWS]
    more = (f"Showing {len(shown)} of {len(rows)} clients. Narrow the list with filter (part of the client's name)."
            if len(rows) > len(shown) else None)
    return {"clients": [{"client_id": r[0], "code": r[1], "name": r[2], "country": r[3], "industry": r[4],
                         "synthetic": r[5]} for r in shown], "total": len(rows), "more": more}


class ClientView(TypedDict):
    client: dict
    jobs: list[dict]


@mcp.catalog_tool
def pg_client_get(client_id: str) -> ClientView:
    me = current_caller()
    with connect() as conn:
        require_client(conn, me, client_id)
        c = conn.execute("""SELECT id::text, code, name, country::text, industry_group, currency, fy_start_month, locale,
                                   is_synthetic FROM clients WHERE id = %s::uuid""", (client_id,)).fetchone()
        jobs = conn.execute("""SELECT id::text, code, status::text, stage FROM jobs WHERE client_id = %s::uuid
                                 AND status NOT IN ('cancelled', 'purged') ORDER BY created_at DESC""", (client_id,)).fetchall()
    keys = ("client_id", "code", "name", "country", "industry", "currency", "fy_start_month", "locale", "synthetic")
    return {"client": dict(zip(keys, c)),
            "jobs": [{"job_id": j[0], "code": j[1], "status": j[2], "stage": STAGES[j[3]]} for j in jobs]}


def reviewer_candidates(conn, me, client_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT u.id::text, u.display_name, u.roles::text[] FROM users u WHERE u.status = 'active' AND u.id <> %s
             AND u.roles && ARRAY['reviewer', 'admin']::role_t[]
           ORDER BY EXISTS (SELECT 1 FROM client_members m WHERE m.client_id = %s::uuid AND m.user_id = u.id) DESC,
                    u.display_name, u.id""", (me.user_id, client_id)).fetchall()
    out = []
    for uid, name, roles in rows:                       # the database's own visibility rule, per candidate
        conn.execute("SELECT set_config('app.user_id', %s, true)", (uid,))
        if conn.execute("SELECT can_see_client(%s::uuid)", (client_id,)).fetchone()[0]:
            out.append({"user_id": uid, "name": name, "roles": roles})
    conn.execute("SELECT set_config('app.user_id', %s, true)", (me.user_id,))
    return out


class Reviewers(TypedDict):
    reviewers: list[dict]
    total: int
    more: str | None


@mcp.catalog_tool
def pg_reviewer_candidates(client_id: str) -> Reviewers:
    me = current_caller()
    with connect() as conn:
        require_client(conn, me, client_id)
        everyone = reviewer_candidates(conn, me, client_id)
    shown = everyone[:MAX_REVIEWERS]          # the client's own team first
    more = (f"Showing {len(shown)} of {len(everyone)} people who may review. Pick from these, or ask an admin."
            if len(everyone) > len(shown) else None)
    return {"reviewers": shown, "total": len(everyone), "more": more}


# --- #21 start a job -----------------------------------------------------------------------------------------

def _create_check(conn, me, args: dict) -> dict:
    if not {"analyst", "admin"} & set(me.roles):
        raise TivorError("refused", "REFUSED_ROLE", "Only analysts and admins start jobs.", "Ask an analyst or admin.")
    require_client(conn, me, args.get("client_id", ""))
    problem = (args.get("problem") or "").strip()
    if not 10 <= len(problem) <= 600:
        raise TivorError("invalid", "SCHEMA", "The problem needs 2 to 3 lines in the client's words.",
                         "Ask the person for the problem as the client put it.")
    if args.get("reviewer_id") not in [r["user_id"] for r in reviewer_candidates(conn, me, args["client_id"])]:
        raise TivorError("refused", "REFUSED_MAKER_CHECKER", "That person cannot be this job's reviewer.",
                         "Pick one from pg_reviewer_candidates (never yourself).")
    vendor = args.get("ai_vendor") or me.vendor
    if vendor not in ("claude", "chatgpt"):
        raise TivorError("refused", "REFUSED_WRONG_AI", "Connect your AI first.", "Settings → My AI helper.")
    name, synthetic = conn.execute("SELECT name, is_synthetic FROM clients WHERE id = %s::uuid",
                                   (args["client_id"],)).fetchone()
    from pg.rediagnosis.actions import recheck_target   # the one rule web and chat share
    recheck_of = recheck_target(conn, args["client_id"], args.get("recheck_of_job_id"))   # 11 §7.8
    if not synthetic:
        from services.api.routes import jobs as web_jobs
        from services.api.routes.clients import is_production
        # The same real-client checks as the web's jobs.create, in its order (chat ran none of them before):
        # 07 §2.4 rule 1 (local and staging hold sample data only); W9 / R-065; in production 07 §2.4 rule 2
        # (paperwork, draft rule files, launch gates: owner, 2026-11-23).
        if not is_production():
            raise web_jobs.preflight("This is a test system: jobs can only be started for test clients (sample "
                                     "data).", "Pick a client marked \"Test (sample data)\".", "synthetic_guard")
        if me.plan_tag != "business_verified":
            raise TivorError("refused", "REFUSED_PLAN", "Real client files need a business AI plan that an admin "
                             "has verified. Your AI can run test jobs with sample data only.",
                             "Ask an admin to verify your business seat in Settings → Team.")
        web_jobs.check_paperwork(conn, args["client_id"], vendor)
    return {"client_id": args["client_id"], "vendor": vendor, "recheck_of": recheck_of,
            "summary": f"Start a {'re-check ' if recheck_of else ''}job for {name}. Problem: \"{problem[:200]}\". "
                       f"Reviewer chosen. AI: {vendor}."}


def _create_apply(conn, me, args: dict, via: str) -> dict:
    info = _create_check(conn, me, args)
    code = f"J-{dt.date.today():%Y}-{secrets.token_hex(3).upper()}"
    job_id = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot,
                             recheck_of_job_id)
           VALUES (%s, %s, %s, %s, %s, %s, 'waiting_files', %s::jsonb, %s) RETURNING id""",
        (args["client_id"], code, me.user_id, args["reviewer_id"], args["problem"].strip().encode(), info["vendor"],
         json.dumps({"retry_limit": {"default": 3, "write": 2}}), info["recheck_of"])).fetchone()[0])
    engine.start_job(conn, job_id)
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    return {"job_id": job_id, "code": code, "next": "Send the files through an upload link (pg_upload_link_create)."}


intents.register(Action("pg_job_create_prepare", "pg_job_create", _create_check, _create_apply))


def _ask_create(ctx: Context, client_id: str, problem: str, reviewer_id: str, ai_vendor: str | None = None,
                recheck_of_job_id: str | None = None):
    return intents.ask(ctx, "pg_job_create_prepare", {"client_id": client_id, "problem": problem,
                                                      "reviewer_id": reviewer_id, "ai_vendor": ai_vendor,
                                                      "recheck_of_job_id": recheck_of_job_id})


@mcp.catalog_tool
async def pg_job_create_prepare(client_id: str, problem: str, reviewer_id: str,
                                answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_create)],
                                ai_vendor: str | None = None, recheck_of_job_id: str | None = None) -> Prepared:
    # recheck_of_job_id (additive, 2026-12-02; change request A-12): start the quarterly re-check of a delivered job
    return await intents.finish("pg_job_create_prepare", {"client_id": client_id, "problem": problem,
                                                          "reviewer_id": reviewer_id, "ai_vendor": ai_vendor,
                                                          "recheck_of_job_id": recheck_of_job_id}, answer)


@mcp.catalog_tool
def pg_job_create(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_job_create", intent_id, nonce, via="panel")


# --- #22 upload link -----------------------------------------------------------------------------------------

class UploadLink(TypedDict):
    link: str
    expires_at: str
    note: str


@mcp.catalog_tool
def pg_upload_link_create(job_id: str, note: str | None = None, expires_min: int = UPLOAD_MINUTES) -> UploadLink:
    me = current_caller()
    with connect() as conn:
        job = _job(conn, me, job_id)
        token = secrets.token_urlsafe(32)
        expires = conn.execute(
            """INSERT INTO upload_links (job_id, client_id, created_by, token_hash, expires_at)
               VALUES (%s, %s, %s, %s, now() + make_interval(mins => %s)) RETURNING expires_at""",
            (job_id, job["client_id"], me.user_id, hashlib.sha256(token.encode()).digest(),
             max(1, min(expires_min, UPLOAD_MINUTES)))).fetchone()[0]
    return {"link": f"{app_url()}/u/{token}", "expires_at": expires.isoformat(),
            "note": "Only you can open it, after your 6-digit code. Files go straight to Tivor; never paste client "
                    "files into this chat."}


# --- #23 files ------------------------------------------------------------------------------------------------

class FileList(TypedDict):
    job_id: str
    files: list[dict]


@mcp.catalog_tool
def pg_files_list(job_id: str) -> FileList:
    me = current_caller()
    with connect() as conn:
        _job(conn, me, job_id)
        rows = conn.execute(
            """SELECT f.id::text, f.original_name_enc, f.source_type::text, f.format::text, f.rows, f.pages,
                      f.period_from, f.period_to, f.scale_note, f.twin_group_id, f.status, f.trust::text,
                      s.status::text, s.escalation_note
               FROM files f LEFT JOIN job_steps s ON s.file_id = f.id AND s.step_no = 3
               WHERE f.job_id = %s ORDER BY f.uploaded_at""", (job_id,)).fetchall()
        names = {r[0]: file_name(conn, r[0]) for r in rows}      # stored encrypted (part C, S3)
    files = []
    for fid, name, source, fmt, nrows, pages, start, end, scale, twin, status, trust, s3, note in rows:
        files.append({"file_id": fid, "name": names[fid], "source": source,
                      "format": fmt, "rows": nrows, "pages": pages,
                      "period": f"{start} to {end}" if start and end else None, "units": scale,
                      "versions": "two versions" if twin else ONE_VERSION,
                      "reading": "Can't read scans yet: please also send a digital version"
                      if status == "accepted_not_read" else status,
                      "reading_plan": s3, "waiting_for": note[len("blocked: "):] if note and
                      note.startswith("blocked: ") else None, "trust": TRUST[trust]})
    return {"job_id": job_id, "files": files}


# --- #87 that's all the files ---------------------------------------------------------------------------------

def _complete_check(conn, me, args: dict) -> dict:
    job = _job(conn, me, args.get("job_id", ""))
    if me.user_id != job["owner_id"]:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner says all files are in.", "Ask the job owner.")
    if job["files_complete"] is not None:
        raise TivorError("changed", "VERSION_MOVED", "This job already has all its files.", "Nothing to do.")
    n = conn.execute("SELECT count(*) FROM files WHERE job_id = %s AND status <> 'excluded'", (job["id"],)).fetchone()[0]
    if n == 0:
        raise TivorError("refused", "INPUTS_NOT_READY", "No files are in this job yet.",
                         "Send the files first (pg_upload_link_create).")
    return {"client_id": job["client_id"],
            "summary": f"Job {job['code']}: all {n} file(s) are in. The clock starts and the checking begins."}


def _complete_apply(conn, me, args: dict, via: str) -> dict:
    _complete_check(conn, me, args)
    conn.execute("""UPDATE jobs SET files_complete_at = now(), clock_started_at = now(),
                           gaps_accepted_at = CASE WHEN %s THEN now() END,
                           status = 'running' WHERE id = %s""", (bool(args.get("accept_gaps")), args["job_id"]))
    conn.execute("SELECT pg_notify('job_changed', %s)", (args["job_id"],))
    return {"job_id": args["job_id"], "clock": "started"}


intents.register(Action("pg_job_files_complete_prepare", "pg_job_files_complete", _complete_check, _complete_apply))


def _ask_complete(ctx: Context, job_id: str, accept_gaps: bool = False):
    return intents.ask(ctx, "pg_job_files_complete_prepare", {"job_id": job_id, "accept_gaps": accept_gaps})


@mcp.catalog_tool
async def pg_job_files_complete_prepare(job_id: str,
                                        answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_complete)],
                                        accept_gaps: bool = False) -> Prepared:
    return await intents.finish("pg_job_files_complete_prepare", {"job_id": job_id, "accept_gaps": accept_gaps}, answer)


@mcp.catalog_tool
def pg_job_files_complete(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_job_files_complete", intent_id, nonce, via="panel")
