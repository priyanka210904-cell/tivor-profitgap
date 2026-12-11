"""Step 2 Scope as a StepDef (04 §3 step 2, gate G2).

Worker `scope` and tester `scope_blind` (separate fresh sessions, another person first) get the same blind inputs:
the problem, the client's industry, the file list and the fixed area list (prompts/scope@v1.md [3]). The tester
never sees the worker's answer (route `blind`). The gate: the problem sentence holds no desired conclusion; every
area the two lists disagree on carries a one-line reason (the proposing session's own `can_answer` line: scoping.v1
has no separate reason field); code compares the two lists into `job_areas`; then the job owner confirms with one
click per difference (web `scope.confirm` or chat `pg_scope_confirm`). Output: jobs/<job_id>/scope.json.

The confirm logic below (`scope_view`, `confirm_check`, `confirm_apply`) is the one copy both doors use: the MCP
tools (services/mcp/tools/scope.py) and the web routes (services/api/routes/steps.py).
"""

from __future__ import annotations

import json

from pg.core.errors import TivorError
from pg.scope import compare, confirmed_areas, leading_phrases, weak_agreed
from pg.storage import put_bytes
from pg.crypto.files import file_name
from services.orchestrator.areas import AREAS, area_list_text
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.routes import tester_routes

COMMON = dict(prompt_version="v1", schema_id="scoping", schema_version="v1", priority=200)


def file_list_text(conn, job_id: str) -> str:
    rows = conn.execute(
        """SELECT id::text, kind_detected, format::text, period_from, period_to, status FROM files
           WHERE job_id = %s AND status <> 'excluded' ORDER BY uploaded_at""", (job_id,)).fetchall()
    if not rows:
        return "Files received: none yet."
    lines = ["Files received (name | kind | format | period | status):"]
    for fid, kind, fmt, start, end, status in rows:
        period = f"{start} to {end}" if start and end else "period not known yet"
        lines.append(f"{file_name(conn, fid)} | {kind or 'not known yet'} | {fmt or '-'} | "
                     f"{period} | {status}")
    return "\n".join(lines)


def problem_text(conn, job_id: str) -> str:
    row = conn.execute("SELECT problem_enc FROM jobs WHERE id = %s", (job_id,)).fetchone()
    return bytes(row[0]).decode("utf-8", "replace") if row and row[0] else ""


def industry_text(conn, job_id: str) -> str:
    """The client's industry in plain words (asked once per client, R-008). `registry/industries.yaml` (02 §4) does
    not exist yet, so the stored group key is served as it is, with the client's own one-line description."""
    group, note = conn.execute("""SELECT c.industry_group, c.industry_note FROM jobs j JOIN clients c ON c.id = j.client_id
                                  WHERE j.id = %s""", (job_id,)).fetchone()
    text = f"The client's industry: {str(group).replace('_', ' ')}."
    return text + (f" What they do: {note}" if note else "")


def difference_reasons(worker: list[dict], blind: list[dict]) -> dict[str, str | None]:
    """For each area only one list has: the one-line reason its proposing session gave (its `can_answer` line)."""
    diff = compare(worker, blind)
    by_id = {a["area_id"]: a for a in worker} | {a["area_id"]: a for a in blind if a["area_id"] in diff["blind_only"]}
    out = {}
    for area in diff["worker_only"] + diff["blind_only"]:
        line = (by_id[area].get("can_answer") or "").strip()
        out[area] = line if line and "\n" not in line and "\r" not in line else None
    return out


def files_ready(conn, job_id: str) -> bool:
    """Every file received so far (not left out) is identified by intake (its step-1 row is done): scope can be
    proposed from them without waiting for "all the files are in" (owner, 2026-12-09)."""
    from services.orchestrator.engine import FILE_DONE

    rows = conn.execute(
        """SELECT s.status::text FROM files f LEFT JOIN job_steps s ON s.file_id = f.id AND s.step_no = 1
             AND s.sub_step IS NULL WHERE f.job_id = %s AND f.status <> 'excluded'""", (job_id,)).fetchall()
    return bool(rows) and all(r[0] in FILE_DONE for r in rows)


def file_set(conn, job_id: str) -> str:
    """The files the scope is proposed from (ids, not their changing status): a new or left-out file changes it."""
    return "\n".join(r[0] for r in conn.execute(
        "SELECT id::text FROM files WHERE job_id = %s AND status <> 'excluded' ORDER BY id", (job_id,)).fetchall())


def _files_key(job_id: str) -> str:
    return f"jobs/{job_id}/scope_files.txt"


def _files_seen(job_id: str) -> str | None:
    from pg.storage import get_bytes
    try:
        return get_bytes(_files_key(job_id)).decode("utf-8")
    except (FileNotFoundError, OSError):
        return None


def mark_files_complete(conn, job_id: str) -> None:
    """The scope confirm also says all the files are in (one click, 2026-12-09): the same row update as the web's
    jobs.filesComplete and chat's pg_job_files_complete, only when nobody said it yet."""
    conn.execute("""UPDATE jobs SET files_complete_at = now(), clock_started_at = coalesce(clock_started_at, now()),
                           status = CASE WHEN status = 'waiting_files' THEN 'running'::job_status_t ELSE status END
                    WHERE id = %s AND files_complete_at IS NULL""", (job_id,))


class ScopeStep:
    key = "2"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        conn, job_id = ctx.conn, ctx.job["id"]
        if not files_ready(conn, job_id):
            return []                    # the gate waits "blocked" and posts once every file received is identified
        put_bytes(_files_key(job_id), file_set(conn, job_id).encode("utf-8"))
        inputs = [add_slice(conn, job_id=job_id, kind="problem", route="blind", content=problem_text(conn, job_id)),
                  # 03 §6.4 has no slice kind for the industry; it is part of the problem context (kind `problem`,
                  # route `blind`), so the blind check stays blind.
                  add_slice(conn, job_id=job_id, kind="problem", route="blind", content=industry_text(conn, job_id)),
                  add_slice(conn, job_id=job_id, kind="file_list", route="blind", content=file_list_text(conn, job_id)),
                  add_slice(conn, job_id=job_id, kind="area_list", route="blind", content=area_list_text())]
        group = f"{job_id}/scope"
        return [
            dict(kind="scope", role_class="worker", input_slice_ids=inputs, prompt_id="scope",
                 independence_group=group, **COMMON),
            dict(kind="scope_blind", role_class="tester", input_slice_ids=inputs, prompt_id="scope_blind", prompt_version="v2",
                 independence_group=group, differ_session_from=["@0"], prefer_other_person_from=["@0"],
                 **tester_routes("2"), **{k: v for k, v in COMMON.items() if k != "prompt_version"}),
        ]

    @staticmethod
    def _confirmed(ctx: StepCtx) -> bool:
        return _confirmed_row(ctx.conn, ctx.step["id"], ctx.step["started_at"])

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        if not files_ready(conn, job_id):
            return GateResult.blocked("waiting for the files received so far to be identified")
        by_kind = {t["kind"]: t for t in ctx.tasks}
        if not by_kind:
            return GateResult.blocked("waiting for the files received so far to be identified")
        seen = _files_seen(job_id)
        if seen is not None and seen != file_set(conn, job_id) and not self._confirmed(ctx):
            from services.orchestrator.rerun import mark_stale           # a file came in before the confirm: the
            mark_stale(conn, job_id, from_step="2", through_step="2", reason="late_file")   # scope is proposed again
            return GateResult.sent_back([{"check_id": "files_changed", "pass": False,
                                          "note": "a file arrived before the scope was confirmed"}],
                                        "proposed again on the files received so far")
        worker = accepted_payload(conn, by_kind["scope"]["id"])
        blind = accepted_payload(conn, by_kind["scope_blind"]["id"])
        hits = leading_phrases(worker["problem_sentence"])
        if hits:
            return GateResult.failed([{"check_id": "leading_problem_sentence", "pass": False,
                                       "note": f"the problem sentence carries a desired answer ({', '.join(hits)})"}])
        unreasoned = [a for a, why in difference_reasons(worker["areas"], blind["areas"]).items() if why is None]
        if unreasoned:
            return GateResult.failed([{"check_id": "difference_reason", "pass": False,
                                       "note": f"no one-line reason for {', '.join(unreasoned)}"}])
        diff = compare(worker["areas"], blind["areas"])
        conn.execute("DELETE FROM job_areas WHERE job_id = %s AND confirmed_at IS NULL", (job_id,))
        for area in dict.fromkeys(diff["agreed"] + diff["worker_only"] + diff["blind_only"]):
            conn.execute(
                """INSERT INTO job_areas (job_id, area_key, proposed, tester_agreed) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (job_id, area_key) DO NOTHING""",
                (job_id, area, area in diff["agreed"] + diff["worker_only"], area in diff["agreed"] + diff["blind_only"]))
        if not self._confirmed(ctx):
            return GateResult.waiting_person("the job owner confirms the scope, and that all the files are in")
        return GateResult.passed([
            {"check_id": "neutral_problem_sentence", "pass": True, "note": "no desired conclusion"},
            {"check_id": "lists_compared", "pass": True,
             "note": f"{len(diff['agreed'])} agreed, {len(diff['worker_only']) + len(diff['blind_only'])} different, "
                     "each with a one-line reason"},
            {"check_id": "person_confirmed", "pass": True, "evidence_key": f"jobs/{job_id}/scope.json",
             "note": "confirmed by the job owner"},
        ])


def _confirmed_row(conn, step_id: str, started_at) -> bool:
    return conn.execute(
        """SELECT 1 FROM human_decisions WHERE job_step_id = %s AND kind = 'confirm_scope'
             AND decided_at >= %s ORDER BY decided_at DESC LIMIT 1""", (step_id, started_at)).fetchone() is not None


def write_scope_json(conn, job_id: str, worker: dict, area_ids: list[str], confirmed_by: str) -> str:
    detail = {a["area_id"]: a for a in worker["areas"]}
    doc = {"job_id": job_id, "problem_sentence": worker["problem_sentence"],
           "areas": [{"area_id": a, "can_answer": detail.get(a, {}).get("can_answer"),
                      "cannot_answer": detail.get(a, {}).get("cannot_answer")} for a in area_ids],
           "documents_that_would_help": worker.get("documents_that_would_help", []), "confirmed_by": confirmed_by}
    key = f"jobs/{job_id}/scope.json"
    put_bytes(key, json.dumps(doc, sort_keys=True, indent=1).encode())
    return key


# --- the person's confirm (one copy for both doors: MCP #27-#28 and web scope.get / scope.confirm) ----------------

NAMES = {a[0]: a[1] for a in AREAS}


def scope_state(conn, me, job_id: str) -> dict:
    """Where step 2 stands for this job. `me` is the caller (MCP Caller or web WebUser: `user_id` is read)."""
    from services.mcp.caller import require_client

    try:
        job = conn.execute("SELECT client_id::text, owner_id::text, code FROM jobs WHERE id = %s::uuid",
                           (job_id,)).fetchone()
    except Exception:
        job = None
    if job is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
    require_client(conn, me, job[0])
    step = conn.execute(
        """SELECT id::text, status::text, started_at FROM job_steps WHERE job_id = %s AND step_no = 2
             AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    worker = blind = None
    if step is not None and step[2] is not None:
        for task_id, kind in conn.execute(
                """SELECT id::text, kind FROM tasks WHERE job_step_id = %s AND created_at >= %s
                     AND kind IN ('scope', 'scope_blind')""", (step[0], step[2])).fetchall():
            if kind == "scope":
                worker = accepted_payload(conn, task_id)
            else:
                blind = accepted_payload(conn, task_id)
    confirmed = [r[0] for r in conn.execute(
        "SELECT area_key FROM job_areas WHERE job_id = %s AND confirmed_at IS NOT NULL ORDER BY area_key",
        (job_id,)).fetchall()]
    return {"client_id": job[0], "owner_id": job[1], "code": job[2], "step_id": step[0] if step else None,
            "status": step[1] if step else "not_started", "worker": worker, "blind": blind, "confirmed": confirmed}


def scope_view(conn, me, job_id: str) -> dict:
    s = scope_state(conn, me, job_id)
    worker, blind = s["worker"], s["blind"]
    ready = worker is not None and blind is not None
    diff = compare(worker["areas"], blind["areas"]) if ready else {"agreed": [], "worker_only": [], "blind_only": []}
    why = difference_reasons(worker["areas"], blind["areas"]) if ready else {}
    differences = ([{"area_id": a, "name": NAMES[a], "proposed_by": "first reading", "reason": why.get(a)}
                    for a in diff["worker_only"]]
                   + [{"area_id": a, "name": NAMES[a], "proposed_by": "blind check", "reason": why.get(a)}
                      for a in diff["blind_only"]])
    if s["status"] == "passed":
        nxt = "The scope is confirmed."
    elif s["status"] == "waiting_person" and ready:
        nxt = ("Show the person the areas, then for each difference ask: include or leave out. Then call "
               "pg_scope_confirm_prepare with their choices.")
    else:
        nxt = "The scope is not ready to confirm yet: the two readings are still being done."
    return {"job_id": job_id, "status": s["status"], "owner_id": s["owner_id"],
            "problem_sentence": worker["problem_sentence"] if worker else None,
            "proposed": worker["areas"] if worker else [], "blind_list": blind["areas"] if blind else [],
            "agreed": diff["agreed"], "differences": differences,
            "weak_unticked": weak_agreed(worker["areas"], blind["areas"]) if ready else [],
            "confirmed": s["confirmed"], "next": nxt,
            "also_files_complete": True}            # confirming also says all the files are in (2026-12-09)


def confirm_check(conn, me, args: dict) -> dict:
    s = scope_state(conn, me, args.get("job_id", ""))
    if me.user_id != s["owner_id"]:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner confirms the scope.",
                         "Ask the job owner to confirm it.")
    if s["status"] != "waiting_person" or s["worker"] is None or s["blind"] is None:
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The scope is not ready to confirm yet.",
                         "Wait until both readings of the scope are in; pg_scope_get shows where it stands.")
    try:
        areas = confirmed_areas(s["worker"]["areas"], s["blind"]["areas"], args.get("choices") or {},
                                args.get("add") or [])
    except ValueError as err:
        raise TivorError("invalid", "SCHEMA", str(err), "Ask the person, then prepare again with every choice.")
    names = ", ".join(f"{a} {NAMES[a]}" for a in areas)
    return {"client_id": s["client_id"], "areas": areas, "state": s,
            "summary": f"Job {s['code']}: we will look at {names}."}


def confirm_apply(conn, me, args: dict, via: str) -> dict:
    info = confirm_check(conn, me, args)
    s, areas = info["state"], info["areas"]
    conn.execute(
        """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
           VALUES (%s, %s, 'confirm_scope', %s, %s, %s)""",
        (args["job_id"], s["step_id"], json.dumps({"areas": areas, "choices": args.get("choices") or {},
                                                    "add": args.get("add") or []}, sort_keys=True).encode(),
         me.user_id, via))
    for area in areas:
        conn.execute(
            """INSERT INTO job_areas (job_id, area_key, proposed, tester_agreed, confirmed_by, confirmed_at)
               VALUES (%s, %s, false, false, %s, now())
               ON CONFLICT (job_id, area_key) DO UPDATE SET confirmed_by = EXCLUDED.confirmed_by, confirmed_at = now()""",
            (args["job_id"], area, me.user_id))
    key = write_scope_json(conn, args["job_id"], s["worker"], areas, me.user_id)
    mark_files_complete(conn, args["job_id"])              # one click: scope confirmed and all the files are in
    conn.execute("SELECT pg_notify('job_changed', %s)", (args["job_id"],))
    return {"areas": areas, "scope_file": key}
