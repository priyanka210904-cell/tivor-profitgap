"""Pipeline decisions and step-5 views from chat (03 §8.6, §8.8, §8.9b, change C and D additions):

    #32 pg_compare_readers      R  reading 1 vs reading 2 differences of a file (layer b of the step-5 gate)
    #33 pg_compare_twins        R  differences between the two versions of the same records (layer c)
    #34 pg_tester_findings      R  the step-5 tester's findings: blocking or cosmetic, confirmed by code or not,
                                   where in the file, how it was checked (the routes the server served)
    #35 pg_resolve_disagreement_prepare -> pg_resolve_disagreement   queues a third reading (resolve_third)
    #36 pg_gate_decision_prepare -> pg_gate_decision                   send_back | exclude_file | mark_unproven
    #37 pg_retry_prepare -> pg_retry                                   = escalation send_back on a step
    #46 pg_issue_judge_prepare -> pg_issue_judge                       a step-11 judgement issue
    #60 pg_task_reassign_prepare -> pg_task_reassign                   admin: hold broken, work re-queued
    #83 pg_job_ai_switch_prepare -> pg_job_ai_switch                   the one rule (07 §9.1)
    #102 pg_recommendation_get  R  the recommendation block, only when code confirmed it (status shown)
    #104 pg_verification_coverage R per file: the three ways, counts per group and the plain sentence
    #105 pg_job_check_every_number_prepare -> pg_job_check_every_number

(#93 pg_submit_diagnosis is a submit tool: services/mcp/tools/partner_submit.py.)

What these read: the step-5 gate's own records (gate_results, and the readings, the tester plan and the gate report
that step 5 stores per file), the escalations, issues, tasks and recommendations tables. What they change goes
through the existing code: services.orchestrator.engine.decide_escalation (the web's escalation.decide),
pg.prescribe.recommend.record_choice, services.orchestrator.queue.post_task. Nobody picks a reading's side (N10):
differences are labelled "Reading 1" / "Reading 2" and only the source settles them. A person decides every
escalation; a model call of a commit tool is refused (NONCE_MISSING).
"""

from __future__ import annotations

import json
import re
import random
import uuid
from decimal import Decimal
from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.audit import append
from pg.checks import layer_d
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.db import questions as Q
from pg.db.connect import connect
from pg.recipes.reader_interpret import DATE_FIELDS, MONEY_FIELDS
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared

FILE_DECISIONS = ("send_back", "exclude_file", "mark_unproven")          # 04 §3.18 step 5; no accept-anyway
ISSUE_OPTIONS = ("uphold", "uphold_with_caveat", "withdraw")              # 04 §13.4 (analyst_respond judgment)
AI_SCOPES = ("cross_check_tasks", "unclaimed_tasks", "whole_job")
VENDORS = ("claude", "chatgpt")
DONE_FILE = ("passed", "excluded", "excluded_unproven", "skipped")


def _schema(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _role() -> TivorError:
    return TivorError("refused", "REFUSED_ROLE", "Only the person running the job can decide this.",
                      "Ask the job owner.")


def _count(n: int, currency: str | None = None) -> str:
    return fmt(Decimal(n), "count", currency=currency)


# ==== pure rules (no database) =====================================================================================

def diff_id(file_id: str, attempt: int, layer: str, n: int) -> str:
    """A difference's id: the file, the gate try it was found on, the layer (b readers, c twins) and its place in
    that try's record. Fits resolution.v1's diff_id (at most 40 characters)."""
    return f"{uuid.UUID(str(file_id)).hex}:{attempt}:{layer}{n}"


_DIFF = re.compile(r"^([0-9a-f]{32}):(\d{1,3}):([bc])(\d{1,4})$")


def parse_diff_id(text: Any) -> tuple[str, int, str, int] | None:
    m = _DIFF.match(text) if isinstance(text, str) else None
    if m is None:
        return None
    return str(uuid.UUID(m.group(1))), int(m.group(2)), m.group(3), int(m.group(4))


_KIND_WORDS = {"value": "the two readings have different values", "text": "the two readings have different wording",
               "missing_in_b": "only reading 1 has this record", "missing_in_a": "only reading 2 has this record",
               "control": "the two readings have a different total or balance"}


def _place(src: dict | None) -> dict | None:
    if not src:
        return None
    return {"locator": src.get("locator"), "printed": src.get("printed"), "column": src.get("column")}


def reading_difference(d: dict, did: str) -> dict:
    """One layer-(b) difference in plain words. Labels are Reading 1 / Reading 2, never reader A / B (04 §4.7).
    The third reading, when code could read the spot, says what the source shows; it settles nothing by itself:
    the reading that misread gets its plan fixed and the gate runs again."""
    kind = d.get("kind")
    if kind == "possibly_copied":
        what = ("the second reading was not independent: it used the same reading engine as the first"
                if "engine" in str(d.get("detail", "")) else
                "the second reading was not independent: it used the same reading plan as the first")
        return {"diff_id": did, "what": what, "field": None, "reading_1": None, "reading_2": None,
                "records": None, "where": None, "third_reading": None, "settled": False}
    src = d.get("source") or {}
    third = d.get("third_method")
    return {"diff_id": did, "what": _KIND_WORDS.get(kind, "the two readings differ"), "field": d.get("field"),
            "reading_1": d.get("a"), "reading_2": d.get("b"),
            "records": {"reading_1": d.get("record_a"), "reading_2": d.get("record_b")},
            "where": {"reading_1": _place(src.get("a")), "reading_2": _place(src.get("b"))},
            "third_reading": None if not third else {"method": third.get("method"), "source_shows": third.get("read"),
                                                      "fits": third.get("agrees_with")},
            "settled": False}


_TWIN_WORDS = {"value": "the two versions have different values", "text": "the two versions have different wording",
               "missing_in_twin": "only this file has this record (not in the other version)",
               "missing_in_this_file": "only the other version has this record",
               "control": "the two versions have a different total or balance"}


def twin_difference(d: dict, did: str) -> dict:
    src = d.get("source") or {}
    return {"diff_id": did, "what": _TWIN_WORDS.get(d.get("kind"), "the two versions differ"), "field": d.get("field"),
            "this_file": d.get("a"), "other_version": d.get("b"),
            "records": {"this_file": d.get("record_a"), "other_version": d.get("record_b")},
            "where": {"this_file": _place(src.get("a")), "other_version": _place(src.get("b"))}, "settled": False}


def strata(ext: dict, seed: str, every: bool = False) -> dict[str, list[str]]:
    """The step-5 coverage set (pg.checks.layer_d.coverage_set, plus every value when "Check every number" is on,
    as services/orchestrator/gate_step.py serves it) split into the groups of 04 §4.5a, each value in the first
    group that took it: controls (V1), flagged (V2), all (V3, small files), money_top (V4), boundary (V5),
    sample (V6), every_number (the switch)."""
    recs, controls = ext["records"], ext["controls"]

    def values(r: dict) -> list[str]:
        return [f"{r['record_id']}.{f}" for f in r if f in MONEY_FIELDS | DATE_FIELDS and r[f] is not None
                and not isinstance(r[f], list)]

    groups: dict[str, list[str]] = {k: [] for k in ("controls", "flagged", "all", "money_top", "boundary", "sample",
                                                    "every_number")}
    seen: set[str] = set()

    def take(group: str, ids: list[str]) -> None:
        for v in ids:
            if v not in seen:
                seen.add(v)
                groups[group].append(v)

    take("controls", [f"controls.{k}" for k in controls.get("_cells", {})])
    take("controls", [f"controls.{k}" for k in ("opening_balance", "closing_balance", "previous_balance",
                                                 "new_balance") if controls.get(k) is not None])
    take("controls", [f"controls.total{i + 1}.{f}" for i, t in enumerate(controls.get("printed_totals", []))
                      for f in t["fields"] if not isinstance(t["fields"][f], list)])
    take("flagged", [v for r in recs if r["flags"] for v in values(r)])
    if len(recs) <= layer_d.FULL_LIMIT:
        take("all", [v for r in recs for v in values(r)])
    else:
        by_size = sorted((r for r in recs if r.get("amount")), key=lambda r: -abs(Decimal(r["amount"])))
        total, running = sum(abs(Decimal(r["amount"])) for r in by_size), Decimal(0)
        for r in by_size:
            if running >= total * Decimal("0.95"):
                break
            take("money_top", values(r))
            running += abs(Decimal(r["amount"]))
        pages: dict = {}
        for r in recs:
            pages.setdefault(r["locator"].get("page"), []).append(r)
        take("boundary", [v for page in pages.values() for r in (page[0], page[-1]) for v in values(r)])
        take("sample", [v for r in random.Random(seed).sample(recs, min(layer_d.SAMPLE, len(recs)))
                        for v in values(r)])
    if every:
        take("every_number", [v for r in recs for v in values(r)])
    return groups


def coverage_sentence(*, checked: int, total: int, reason: str, mismatches: int, currency: str | None,
                      sample: int, done: bool) -> str:
    """The plain line of 04 §4.5a, written by code (counts through pg.core.format)."""
    if not done and checked == 0:
        return "Not checked against the original pages yet: the separate check runs after both readings agree."
    line = f"AI checked {_count(checked, currency)} of {_count(total, currency)} numbers"
    if reason == "risk_based":
        line += (f" (all totals, 95% of the money, boundaries and a {_count(sample, currency)}-row random sample)")
    else:
        line += " against the original pages"
    if not done:
        return line + " so far."
    if mismatches == 0:
        return line + ". No differences."
    return line + f". {_count(mismatches, currency)} difference{'s' if mismatches != 1 else ''} found and sent back " \
                  "to be fixed at the source."


def gate_decision_rule(*, caller: str, roles: tuple[str, ...], owner: str, decision: str, choices: list[str],
                       recommended: str | None, reason: str) -> None:
    """#36 (03 §8.6; CLAUDE.md §9.2 item 55): one of the three file choices, offered by the card; the job owner
    decides, an admin may only grant one more try; a choice against our recommendation needs a reason."""
    if decision not in FILE_DECISIONS:
        raise _schema("That is not one of the choices for a file whose checks ran out of tries.",
                      "Choose send_back, exclude_file or mark_unproven. Money that does not tie is never accepted.")
    if caller != owner and not ("admin" in roles and decision == "send_back"):
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job can decide this; an admin "
                         "can only grant one more try.", "Ask the job owner.")
    if decision not in choices:
        raise _schema("That choice is not offered for this file.", f"Choose one of: {', '.join(choices)}.")
    if recommended and decision != recommended and not (reason or "").strip():
        raise _schema("Tell us why you chose differently from our recommendation.",
                      "Add a short reason, or choose our recommendation.")


def issue_judge_rule(*, kind: str, status: str, decision: str, recommended: str | None, reason: str) -> None:
    """#46 (04 §13.4, CLAUDE.md §9.2 item 62): only judgement-type issues are decided by a person; the others close
    only when code re-checks them."""
    if kind != "judgment":
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This issue is closed by a code check, not by a person.",
                         "Only judgement-type issues are decided here.")
    if status not in ("open", "replied"):
        raise TivorError("changed", "VERSION_MOVED", "This issue is already closed.", "Read the issues again.")
    if decision not in ISSUE_OPTIONS:
        raise _schema("That is not one of the choices for a judgement issue.",
                      f"Choose one of: {', '.join(ISSUE_OPTIONS)}.")
    if recommended and decision != recommended and not (reason or "").strip():
        raise _schema("Tell us why you chose differently from our recommendation.",
                      "Add a short reason, or choose our recommendation.")


def ai_switch_plan(*, scope: str, to_vendor: str, job_ai: str | None, ai_mode: str, tasks: list[dict],
                   ever_claimed: bool) -> dict:
    """#83, the one rule (03 §8.6 #83, 07 §9.1): only unclaimed work moves; the whole job moves only while none of
    its work was ever claimed; cross-check work moves back to the job's own AI. Never automatic: a person confirms.
    Returns {"tasks": {task_id: new vendor}, "job_ai": new job AI or None}."""
    if scope not in AI_SCOPES:
        raise _schema("That is not a switch Tivor knows.", f"Choose one of: {', '.join(AI_SCOPES)}.")
    if to_vendor not in VENDORS:
        raise _schema("Tivor works with Claude or ChatGPT only.", "Choose claude or chatgpt.")
    other = {"claude": "chatgpt", "chatgpt": "claude"}
    queued = [t for t in tasks if t["status"] == "queued"]
    new_job_ai = None
    if scope == "unclaimed_tasks":
        moves = {t["id"]: to_vendor for t in queued if t["vendor"] != to_vendor}
    elif scope == "cross_check_tasks":
        if ai_mode != "cross_vendor":
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This job has no cross-check work on the other AI.",
                             "Use unclaimed_tasks to move waiting work.")
        if to_vendor != job_ai:
            raise _schema("Cross-check work can only move back to the job's own AI.", f"Choose {job_ai}.")
        moves = {t["id"]: to_vendor for t in queued if t["vendor"] != job_ai}
    else:
        if ever_claimed:
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", "Some of this job's AI work was already picked up, so "
                             "the whole job can't switch.", "Move only the waiting work (unclaimed_tasks).")
        if to_vendor == job_ai:
            raise _schema("The job already runs on that AI.", "Choose the other AI.")
        moves = {t["id"]: (to_vendor if t["vendor"] == job_ai else other[to_vendor]) for t in queued}
        moves = {k: v for k, v in moves.items() if v != next(t["vendor"] for t in queued if t["id"] == k)}
        new_job_ai = to_vendor
    if not moves and new_job_ai is None:
        raise TivorError("changed", "VERSION_MOVED", "There is no waiting AI work to move.",
                         "Nothing to do: work already picked up never switches.")
    return {"tasks": moves, "job_ai": new_job_ai}


def subject_options(subject_type: str, choices: list[str] | None, option_id: str | None) -> list[dict]:
    """The options of a decision, in their fixed order, for the recommendation block. Option effects are not
    computed by code for these subjects yet: each says "no figure yet" (questions keep their own effects)."""
    from pg.prescribe.recommend import FIXED_OPTION_KEYS, NO_OPTION_SUBJECTS
    if subject_type in NO_OPTION_SUBJECTS:
        return []
    if subject_type == "issue":
        keys = list(ISSUE_OPTIONS)
    elif subject_type == "escalation":
        keys = list(choices or [])
    elif subject_type in FIXED_OPTION_KEYS:
        keys = list(FIXED_OPTION_KEYS[subject_type])
    else:
        keys = [option_id] if option_id else []
    return [{"key": k, "label": k.replace("_", " "), "effect_none_reason": "no_figure_yet"} for k in keys]


# ==== the step-5 record of a file =====================================================================================

def _job(conn, me, job_id: str) -> tuple[str, str, str]:
    row = Q.job_row(conn, job_id)
    require_client(conn, me, row[0])
    return row


def _file_step(conn, job_id: str, file_id: str) -> dict | None:
    if not Q.is_uuid(file_id) or conn.execute("SELECT 1 FROM files WHERE id = %s::uuid AND job_id = %s::uuid",
                                              (file_id, job_id)).fetchone() is None:
        raise TivorError("not_found", "NOT_FOUND", "That file is not in this job.", "Check the file with pg_files_list.")
    row = conn.execute(
        """SELECT id::text, status::text, attempt, started_at FROM job_steps
           WHERE job_id = %s AND step_no = 5 AND file_id = %s AND sub_step IS NULL AND area_key IS NULL""",
        (job_id, file_id)).fetchone()
    return None if row is None else dict(zip(("id", "status", "attempt", "started_at"), row))


def _latest_gate(conn, step_id: str) -> dict | None:
    row = conn.execute(
        """SELECT attempt, passed, checks FROM gate_results WHERE job_step_id = %s AND gate_key IS NULL
           ORDER BY run DESC, attempt DESC, decided_at DESC LIMIT 1""", (step_id,)).fetchone()
    return None if row is None else {"attempt": row[0], "passed": row[1], "checks": row[2] or []}


def _check(gate: dict | None, check_id: str) -> dict | None:
    return next((c for c in (gate or {}).get("checks", []) if c.get("check_id") == check_id), None)


def _total_from_note(note: str | None, shown: int) -> int:
    m = re.match(r"(\d+) difference", note or "")
    return int(m.group(1)) if m else shown


def _layer_view(conn, me, job_id: str, file_id: str, check_id: str, layer: str) -> dict:
    _job(conn, me, job_id)
    step = _file_step(conn, job_id, file_id)
    gate = _latest_gate(conn, step["id"]) if step else None
    check = _check(gate, check_id)
    head = {"job_id": job_id, "file_id": file_id, "step_status": step["status"] if step else "not_started",
            "attempt": str(gate["attempt"]) if gate else None}
    if check is None:
        return head | {"status": "not_compared_yet", "differences": [], "differences_total": "0",
                       "message": "Not compared yet: the comparison runs at the checking step, after both readings."}
    raw = check.get("evidence") if isinstance(check.get("evidence"), list) else []
    shown = [(n, d) for n, d in enumerate(raw) if isinstance(d, dict)]
    return head | {"check": check, "raw": shown, "gate_attempt": gate["attempt"],
                   "total": _total_from_note(check.get("note"), len(shown))}


class Comparison(TypedDict, total=False):
    job_id: str
    file_id: str
    step_status: str
    attempt: str | None
    status: str
    differences: list[dict]
    differences_total: str
    other_version_file_id: str | None
    message: str


@mcp.catalog_tool
def pg_compare_readers(job_id: str, file_id: str) -> Comparison:
    me = current_caller()
    with connect() as conn:
        view = _layer_view(conn, me, job_id, file_id, "b:readers_agree", "b")
    if "check" not in view:
        return view
    check, rows, total = view.pop("check"), view.pop("raw"), view.pop("total")
    attempt = view.pop("gate_attempt")
    if check.get("pass"):
        return view | {"status": "agree", "differences": [], "differences_total": "0",
                       "message": "The two readings agree on every record, amount, date and total."}
    diffs = [reading_difference(d, diff_id(file_id, attempt, "b", n)) for n, d in rows]
    if not diffs:
        return view | {"status": "not_run", "differences": [], "differences_total": "0",
                       "message": f"Not compared: {check.get('note') or 'both readings must read the file first'}."}
    more = total - len(diffs)
    return view | {"status": "differ", "differences": diffs, "differences_total": str(total),
                   "message": f"{_count(total)} difference{'s' if total != 1 else ''} between the two readings. Each is "
                              "settled only by reading that spot of the original a third way; nobody picks a side."
                              + (f" The first {_count(len(diffs))} are shown." if more > 0 else "")}


@mcp.catalog_tool
def pg_compare_twins(job_id: str, file_id: str) -> Comparison:
    from services.api.routes.jobs import TWO_VERSIONS
    me = current_caller()
    with connect() as conn:
        view = _layer_view(conn, me, job_id, file_id, "c:twins", "c")
        twin = conn.execute(
            """SELECT t.id::text FROM files f JOIN files t ON t.twin_group_id = f.twin_group_id AND t.id <> f.id
               WHERE f.id = %s::uuid AND f.twin_group_id IS NOT NULL ORDER BY t.uploaded_at LIMIT 1""",
            (file_id,)).fetchone()
    twin_id = twin[0] if twin else None
    if twin_id is None:
        return {k: v for k, v in view.items() if k not in ("check", "raw", "total", "gate_attempt")} | {
            "status": "one_version_only", "differences": [], "differences_total": "0", "other_version_file_id": None,
            "message": "Only one version of these records was sent, so there is nothing to compare. " + TWO_VERSIONS}
    view["other_version_file_id"] = twin_id
    if "check" not in view:
        return view
    check, rows, total = view.pop("check"), view.pop("raw"), view.pop("total")
    attempt = view.pop("gate_attempt")
    if check.get("pass"):
        waiting = "not been read yet" in (check.get("note") or "")
        return view | {"status": "waiting" if waiting else "agree", "differences": [], "differences_total": "0",
                       "message": "The other version has not been read yet." if waiting else
                       "Both versions agree for the dates they both cover."}
    diffs = [twin_difference(d, diff_id(file_id, attempt, "c", n)) for n, d in rows]
    return view | {"status": "differ", "differences": diffs, "differences_total": str(total),
                   "message": f"{_count(total)} difference{'s' if total != 1 else ''} between the two versions. Each "
                              "one is checked against the original at the place shown."}


# --- #34 the tester's findings ---------------------------------------------------------------------------------------

def _tester(conn, job_id: str, file_id: str, step: dict) -> dict:
    """The step-5 tester's submissions for this try, judged by code exactly as the gate does (layer_d)."""
    from services.orchestrator.gate_step import _submission
    from services.orchestrator.queue.results import accepted_payload
    from services.orchestrator.queue.slices import served_routes
    from services.orchestrator.reading import load

    tasks = [r[0] for r in conn.execute(
        """SELECT id::text FROM tasks WHERE job_step_id = %s AND kind = 'extraction_test'
             AND (%s::timestamptz IS NULL OR created_at >= %s::timestamptz) ORDER BY created_at, id""",
        (step["id"], step["started_at"], step["started_at"])).fetchall()]
    payloads = [p for p in (accepted_payload(conn, t) for t in tasks) if p is not None]
    routes = sorted(set().union(*[served_routes(conn, t) for t in tasks])) if tasks else []
    out = {"tasks": len(tasks), "accepted": len(payloads), "routes": routes, "findings": [], "agreed": 0}
    if not payloads:
        return out
    ext, inv = load(job_id, file_id, "extraction_a"), load(job_id, file_id, "inventory_a")
    out["agreed"] = sum(1 for p in payloads for v in p.get("verifications") or [] if v.get("agrees") == "yes")
    if ext is None or inv is None:
        return out
    plan = load(job_id, file_id, f"verify_task_try{step['attempt']}") or {
        "served_routes": routes or ["page_image"], "reader_routes": [], "verify": []}
    submission, cannot_see = _submission(payloads, ext, inv)
    judged = layer_d.run(plan, submission, ext, inv)
    for f in judged.get("findings", []):
        out["findings"].append(_finding_view(f, ext, inv))
    for vid in cannot_see:
        out["findings"].append({"severity": "blocking", "kind": "cannot_see", "value": vid,
                                "confirmed": "unconfirmed", "status": "a person reads this spot",
                                "why": "the tester could not see this value on the page", "where": _where(ext, inv, vid)})
    for p in payloads:
        for f in p.get("findings") or []:
            if f.get("severity") == "cosmetic":
                out["findings"].append({"severity": "cosmetic", "kind": f.get("kind"), "value": None,
                                        "confirmed": "not_checked", "status": "cosmetic: not checked by code",
                                        "why": f.get("text"), "where": f.get("locator")})
    return out


def _where(ext: dict, inv: dict, value_id: str | None) -> dict | None:
    if not value_id:
        return None
    try:
        _, cid, _, _ = layer_d._value(ext, inv, value_id)
    except (KeyError, IndexError, ValueError):
        return None
    return inv["cells"][cid]["locator"] if cid and cid in inv.get("cells", {}) else None


_STATUS = {"confirmed": "confirmed by code at the spot", "rejected": "not confirmed: the file does not support it",
           "unconfirmed": "code could not check it: a person looks at the page"}


def _finding_view(f: dict, ext: dict, inv: dict) -> dict:
    status = f.get("status")
    where = f.get("locator") or _where(ext, inv, f.get("value_id"))
    if where is None and f.get("record_id"):
        rec = next((r for r in ext["records"] if r["record_id"] == f["record_id"]), None)
        where = rec.get("locator") if rec else None
    return {"severity": f.get("severity", "blocking"), "kind": f.get("kind"),
            "value": f.get("value_id") or f.get("record_id"), "page_shows": f.get("page_shows"),
            "expected": f.get("expected"), "from_rule": f.get("from_rule"),
            "confirmed": {"confirmed": "confirmed", "rejected": "not_confirmed"}.get(status, "unconfirmed"),
            "status": _STATUS.get(status, _STATUS["unconfirmed"]), "why": f.get("why") or f.get("text"),
            "where": where}


class TesterFindings(TypedDict, total=False):
    job_id: str
    file_id: str
    step_status: str
    route: list[str]
    findings: list[dict]
    message: str


@mcp.catalog_tool
def pg_tester_findings(job_id: str, file_id: str) -> TesterFindings:
    me = current_caller()
    with connect() as conn:
        _job(conn, me, job_id)
        step = _file_step(conn, job_id, file_id)
        if step is None:
            return {"job_id": job_id, "file_id": file_id, "step_status": "not_started", "route": [], "findings": [],
                    "message": "The separate check has not run on this file yet."}
        t = _tester(conn, job_id, file_id, step)
    if not t["tasks"]:
        msg = "The separate check has not run on this file yet."
    elif not t["accepted"]:
        msg = "The separate check is waiting for its AI work to be done."
    else:
        n = sum(1 for f in t["findings"] if f["severity"] == "blocking" and f["confirmed"] == "confirmed")
        msg = (f"The separate check looked at the page images. {_count(n)} problem{'s' if n != 1 else ''} confirmed by "
               "code. A finding code has not confirmed is not yet a fact.")
    return {"job_id": job_id, "file_id": file_id, "step_status": step["status"], "route": t["routes"],
            "findings": t["findings"], "message": msg}


# --- #104 verification coverage --------------------------------------------------------------------------------------

def _coverage(conn, job_id: str, file_id: str, every_job: bool, currency: str | None) -> dict:
    from services.orchestrator.reading import load

    step = _file_step(conn, job_id, file_id)
    empty = {"file_id": file_id, "step_status": step["status"] if step else "not_started", "total_values": "0",
             "code_reread": "0", "reader_b_compared": "0", "ai_checked": "0",
             "strata": {}, "coverage_reason": None, "check_every_number": every_job, "mismatches": "0",
             "expanded_rules": [],
             "sentence": coverage_sentence(checked=0, total=0, reason="", mismatches=0, currency=currency, sample=0,
                                           done=False)}
    ext = load(job_id, file_id, "extraction_a") if step else None
    if step is None or ext is None or not step["attempt"]:
        return empty
    attempt = step["attempt"]
    plan = load(job_id, file_id, f"verify_task_try{attempt}")
    every = bool(plan.get("every_number")) if plan else every_job
    groups = strata(ext, seed=f"{job_id}/{file_id}/{attempt}", every=every)
    values = {f"{r['record_id']}.{f}" for r in ext["records"] for f in r
              if f in MONEY_FIELDS | DATE_FIELDS and r[f] is not None and not isinstance(r[f], list)}
    total = len(values | set(groups["controls"]))
    gate = _latest_gate(conn, step["id"])
    ran = lambda cid: bool(gate) and gate["attempt"] == attempt and _check(gate, cid) is not None  # noqa: E731
    report = load(job_id, file_id, "gate_report")
    done = step["status"] == "passed" and bool(report) and report.get("attempt") == attempt
    tester = _tester(conn, job_id, file_id, step)
    checked = int(report["ai_verification"]["values_checked"]) if done else tester["agreed"]
    mismatches = sum(1 for f in tester["findings"] if f["kind"] == "wrong_value" and f["confirmed"] == "confirmed")
    reason = ("check_every_number" if every else
              "all_values_small_file" if len(ext["records"]) <= layer_d.FULL_LIMIT else "risk_based")
    sample_rows = len({v.rsplit(".", 1)[0] for v in groups["sample"]})
    return empty | {
        "total_values": str(total), "code_reread": str(total) if ran("a:reader_a") else "0",
        "reader_b_compared": str(total) if ran("b:readers_agree") else "0", "ai_checked": str(checked),
        "strata": {k: str(len(v)) for k, v in groups.items()}, "coverage_reason": reason,
        "check_every_number": every, "mismatches": str(mismatches),
        "expanded_rules": [],     # expanding a column to a full check after a sample failure is not built yet
        "sentence": coverage_sentence(checked=checked, total=total, reason=reason, mismatches=mismatches,
                                      currency=currency, sample=sample_rows, done=done)}


class Coverage(TypedDict):
    job_id: str
    check_every_number: bool
    files: list[dict]
    note: str


@mcp.catalog_tool
def pg_verification_coverage(job_id: str, file_id: str | None = None) -> Coverage:
    from services.orchestrator.engine import default_files
    me = current_caller()
    with connect() as conn:
        client_id = _job(conn, me, job_id)[0]
        every, currency = conn.execute(
            "SELECT j.check_every_number, c.currency FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s",
            (job_id,)).fetchone()
        files = [file_id] if file_id else default_files(conn, job_id)
        out = [_coverage(conn, job_id, f, bool(every), currency) for f in files]
    return {"job_id": job_id, "check_every_number": bool(every), "files": out,
            "note": "Every number is checked three ways: code re-reads it at its place in the original, a second "
                    "reading compares it, and a separate AI check compares it with the original pages. Expanding a "
                    "column to a full check after a sample difference is not built yet."}


# --- #102 the recommendation block -----------------------------------------------------------------------------------

class RecommendationBlock(TypedDict, total=False):
    rec_id: str | None
    subject_type: str | None
    subject_id: str | None
    options: list[dict]
    recommendation: dict | None
    why: str | None
    proof: list[dict]
    what_would_change_our_mind: dict
    confirmed_by_code: bool
    decision: dict | None
    message: str


_NOTHING = "There is no recommendation to show for this one. The person decides from the options and the evidence."


def _options_for(conn, subject_type: str, subject_id: str, option_id: str | None) -> list[dict] | None:
    if subject_type == "question":
        return None
    if subject_type == "solution":
        from pg.prescribe import solutions as sol
        try:
            row = sol._solution_row(conn, subject_id)
        except TivorError:
            return []
        return [{"key": o["option_key"], "effect_none_reason": "no_figure_yet",
                 "label": sol.MANUAL_LABEL if o["pattern_id"] == sol.MANUAL
                 else (sol._patterns().get(o["pattern_id"]) or {}).get("name")} for o in row["options"]]
    choices = None
    if subject_type == "escalation":
        row = conn.execute("SELECT choices FROM escalations WHERE id = %s::uuid", (subject_id,)).fetchone()
        choices = list(row[0]) if row else []
    return subject_options(subject_type, choices, option_id)


@mcp.catalog_tool
def pg_recommendation_get(rec_id: str | None = None, subject_type: str | None = None,
                          subject_id: str | None = None) -> RecommendationBlock:
    from pg.prescribe.recommend import SUBJECT_TYPES, view
    me = current_caller()
    if rec_id is None and not (subject_type and subject_id):
        raise _schema("Say which recommendation: its rec_id, or the subject_type and subject_id.",
                      "Pass rec_id, or subject_type and subject_id.")
    if subject_type is not None and subject_type not in SUBJECT_TYPES | {"radar_item"}:
        raise _schema("That is not a kind of decision Tivor makes recommendations for.",
                      "Use question, escalation, issue, signoff_item, disagreement, playbook_action, solution_action, "
                      "solution, build_check, radar_item, forecast_impact or forecast_action.")
    with connect() as conn:
        if rec_id is not None:
            row = conn.execute(
                """SELECT id::text, client_id::text, subject_type, subject_id::text, status, option_id
                   FROM recommendations WHERE id = %s::uuid""", (rec_id,)).fetchone() if Q.is_uuid(rec_id) else None
            if row is None:
                raise TivorError("not_found", "NOT_FOUND", "That recommendation was not found.", "Check its id.")
        else:
            if not Q.is_uuid(subject_id):
                raise _schema("subject_id must be the id of the decision.", "Pass the id shown with the decision.")
            row = conn.execute(
                """SELECT id::text, client_id::text, subject_type, subject_id::text, status, option_id
                   FROM recommendations WHERE subject_type = %s AND subject_id = %s::uuid
                   ORDER BY (status = 'shown') DESC, created_at DESC LIMIT 1""", (subject_type, subject_id)).fetchone()
            if row is None:
                return {"rec_id": None, "subject_type": subject_type, "subject_id": subject_id, "recommendation": None,
                        "message": _NOTHING}
        rid, client_id, stype, sid, status, option_id = row
        require_client(conn, me, client_id)
        head = {"rec_id": rid, "subject_type": stype, "subject_id": sid}
        if status != "shown":                    # blocked, pending or superseded: never shown (CLAUDE.md §5, AI-36)
            return head | {"recommendation": None, "message": _NOTHING}
        try:
            block = view(conn, rid, options=_options_for(conn, stype, sid, option_id))
        except TivorError:
            return head | {"recommendation": None, "message": _NOTHING}
        ordinals = [r[0] for r in conn.execute(
            "SELECT ordinal FROM recommendation_evidence WHERE rec_id = %s ORDER BY ordinal", (rid,)).fetchall()]
    if block.get("status") != "shown":
        return head | {"recommendation": None, "message": _NOTHING}
    proof = [{"display": p["printed_value"], "source": p["source"], "kind": p["kind"], "evidence_ordinal": n}
             for p, n in zip(block["proof"], ordinals)]
    return head | {"options": block["options"], "recommendation": block["recommendation"], "why": block["why"],
                   "proof": proof, "what_would_change_our_mind": block["what_would_change_our_mind"],
                   "confirmed_by_code": True, "decision": block["decision"],
                   "message": "Options first, then our recommendation and its proof. The person decides."}


# ==== prepare -> human commit ========================================================================================

def _commit(commit_tool: str, intent_id: str, nonce: str) -> dict:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, commit_tool, intent_id, nonce, via="panel")


def _channel(via: str) -> str:
    return "web" if via == "web" else "mcp"


def _open_escalations(conn, job_id: str, step_no: int, sub: str | None, file_id: str | None = None) -> list[tuple]:
    return conn.execute(
        """SELECT e.id::text, e.choices, s.file_id::text FROM escalations e JOIN job_steps s ON s.id = e.job_step_id
           WHERE e.job_id = %s::uuid AND e.closed_at IS NULL AND s.step_no = %s
             AND s.sub_step IS NOT DISTINCT FROM %s AND (%s::uuid IS NULL OR s.file_id = %s::uuid)
           ORDER BY e.opened_at DESC""", (job_id, step_no, sub, file_id, file_id)).fetchall()


def _rec_option(conn, subject_type: str, subject_id: str) -> tuple[str | None, str | None]:
    rec = Q.recommendation(conn, subject_type, subject_id)
    return (rec["id"], rec["option_key"]) if rec else (None, None)


def _decide(conn, me, esc_id: str, kind: str, reason: str, via: str) -> str:
    """The person's escalation decision through the one engine (web escalation.decide is the same code)."""
    from pg.prescribe.recommend import record_choice
    from services.orchestrator import engine
    rec_id, recommended = _rec_option(conn, "escalation", esc_id)
    if rec_id:
        record_choice(conn, rec_id, me.user_id, kind, reason or None, via=_channel(via))
    return engine.decide_escalation(
        conn, esc_id, decided_by=me.user_id, kind=kind, via=via, note=reason,
        extra=None if not recommended else {"recommended": recommended, "followed": kind == recommended})


# --- #36 gate decision -----------------------------------------------------------------------------------------------

def _gate_check(conn, me, args: dict) -> dict:
    client_id, owner_id, code = _job(conn, me, args.get("job_id", ""))
    file_id = args.get("file_id", "")
    if _file_step(conn, args["job_id"], file_id) is None:
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This file has not reached its checks yet.",
                         "These choices are offered only after the tries ran out.")
    open_ = _open_escalations(conn, args["job_id"], 5, None, file_id)
    decision, reason = args.get("decision"), (args.get("reason") or "").strip()
    if not open_:
        if decision not in FILE_DECISIONS or (me.user_id != owner_id and "admin" not in me.roles):
            gate_decision_rule(caller=me.user_id, roles=me.roles, owner=owner_id, decision=decision,
                               choices=list(FILE_DECISIONS), recommended=None, reason=reason)
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "Nothing to decide for this file: its checks have not "
                         "run out of tries.", "These choices are offered only after an escalation.")
    esc_id, choices, _ = open_[0]
    _, recommended = _rec_option(conn, "escalation", esc_id)
    gate_decision_rule(caller=me.user_id, roles=me.roles, owner=owner_id, decision=decision, choices=list(choices),
                       recommended=recommended, reason=reason)
    effect = {"send_back": "one more try for this file (listed on the sign-off list)",
              "exclude_file": "the file is left out of the job",
              "mark_unproven": "the file is marked \"Couldn't verify\": its records stay out, and every area that "
                               "needs it is shown as \"Couldn't verify\" and listed for sign-off"}[decision]
    return {"client_id": client_id, "summary": f"Job {code}: {effect}." + (f" Your reason: {reason}" if reason else "")
            + ("" if not recommended or recommended == decision else
               f" This differs from our recommendation ({recommended.replace('_', ' ')}).")}


def _gate_apply(conn, me, args: dict, via: str) -> dict:
    esc_id = _open_escalations(conn, args["job_id"], 5, None, args["file_id"])[0][0]
    decision = _decide(conn, me, esc_id, args["decision"], (args.get("reason") or "").strip(), via)
    return {"decision_id": decision, "decision": args["decision"], "file_id": args["file_id"]}


intents.register(Action("pg_gate_decision_prepare", "pg_gate_decision", _gate_check, _gate_apply))


def _ask_gate(ctx: Context, job_id: str, file_id: str, decision: str, reason: str = ""):
    return intents.ask(ctx, "pg_gate_decision_prepare",
                       {"job_id": job_id, "file_id": file_id, "decision": decision, "reason": reason})


@mcp.catalog_tool
async def pg_gate_decision_prepare(job_id: str, file_id: str, decision: str,
                                   answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_gate)],
                                   reason: str = "") -> Prepared:
    return await intents.finish("pg_gate_decision_prepare",
                                {"job_id": job_id, "file_id": file_id, "decision": decision, "reason": reason}, answer)


@mcp.catalog_tool
def pg_gate_decision(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_gate_decision", intent_id, nonce)


# --- #37 one more try --------------------------------------------------------------------------------------------------

def _retry_target(conn, me, args: dict) -> tuple[str, str, str, str | None]:
    from services.orchestrator.engine import ORDER, split_key
    client_id, owner_id, code = _job(conn, me, args.get("job_id", ""))
    step = str(args.get("step", ""))
    if step not in ORDER:
        raise _schema("That is not a step of the workflow.", "Use the step number, for example 5 or 10a.")
    if me.user_id != owner_id and "admin" not in me.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin can grant one more try.",
                         "Ask the job owner or an admin.")
    step_no, sub = split_key(step)
    open_ = [e for e in _open_escalations(conn, args["job_id"], step_no, sub)]
    if not open_:
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", f"Step {step} is not waiting for a person.",
                         "One more try is offered only after a step ran out of tries.")
    if len(open_) > 1:
        raise _schema(f"{_count(len(open_))} files are waiting at step {step}.",
                      "Choose the file with pg_gate_decision_prepare (decision send_back).")
    esc_id, choices, _ = open_[0]
    if "send_back" not in choices:
        raise _schema(f"Step {step} does not offer one more try.", f"Its choices are: {', '.join(choices)}.")
    return client_id, code, esc_id, step


def _retry_check(conn, me, args: dict) -> dict:
    client_id, code, esc_id, step = _retry_target(conn, me, args)
    _, recommended = _rec_option(conn, "escalation", esc_id)
    reason = (args.get("reason") or "").strip()
    if recommended and recommended != "send_back" and not reason:
        raise _schema("Tell us why you chose differently from our recommendation.",
                      "Add a short reason, or choose our recommendation.")
    return {"client_id": client_id, "summary": f"Job {code}, step {step}: one more try. It is listed on the sign-off "
                                               "list." + (f" Your reason: {reason}" if reason else "")}


def _retry_apply(conn, me, args: dict, via: str) -> dict:
    _, _, esc_id, step = _retry_target(conn, me, args)
    decision = _decide(conn, me, esc_id, "send_back", (args.get("reason") or "").strip(), via)
    return {"decision_id": decision, "choice": "send_back", "step": step}


intents.register(Action("pg_retry_prepare", "pg_retry", _retry_check, _retry_apply))


def _ask_retry(ctx: Context, job_id: str, step: str, reason: str = ""):
    return intents.ask(ctx, "pg_retry_prepare", {"job_id": job_id, "step": step, "reason": reason})


@mcp.catalog_tool
async def pg_retry_prepare(job_id: str, step: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_retry)],
                           reason: str = "") -> Prepared:
    return await intents.finish("pg_retry_prepare", {"job_id": job_id, "step": step, "reason": reason}, answer)


@mcp.catalog_tool
def pg_retry(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_retry", intent_id, nonce)


# --- #35 third reading ---------------------------------------------------------------------------------------------------

def _resolve_targets(conn, me, args: dict) -> tuple[str, str, dict[str, dict]]:
    """{file_id: {"step": row, "attempt": n, "items": [(diff_id, layer, diff)]}} for the listed differences."""
    client_id, owner_id, code = _job(conn, me, args.get("job_id", ""))
    if me.user_id != owner_id:
        raise _role()
    ids = args.get("diff_ids")
    if not isinstance(ids, list) or not ids or len(ids) > 200:
        raise _schema("List the differences to settle (between one and two hundred).",
                      "Pass diff_ids from pg_compare_readers or pg_compare_twins.")
    by_file: dict[str, dict] = {}
    for did in ids:
        parsed = parse_diff_id(did)
        if parsed is None:
            raise _schema(f"{did!r} is not a difference id.", "Use the diff_id values pg_compare_readers returns.")
        file_id, attempt, layer, n = parsed
        entry = by_file.get(file_id)
        if entry is None:
            step = _file_step(conn, args["job_id"], file_id)
            gate = _latest_gate(conn, step["id"]) if step else None
            if gate is None:
                raise TivorError("not_found", "NOT_FOUND", "That difference was not found.", "Read the comparison again.")
            if step["status"] in DONE_FILE:
                raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This file's checks are finished.",
                                 "Nothing to settle now.")
            entry = by_file[file_id] = {"step": step, "gate": gate, "items": []}
        if attempt != entry["gate"]["attempt"]:
            raise TivorError("changed", "VERSION_MOVED", "The comparison has run again since that list.",
                             "Read the comparison again and use the new ids.")
        check = _check(entry["gate"], "b:readers_agree" if layer == "b" else "c:twins")
        raw = check.get("evidence") if check and isinstance(check.get("evidence"), list) else []
        if check is None or check.get("pass") or n >= len(raw) or not isinstance(raw[n], dict):
            raise TivorError("not_found", "NOT_FOUND", "That difference was not found.", "Read the comparison again.")
        entry["items"].append((did, layer, raw[n]))
    for file_id, entry in by_file.items():
        busy = conn.execute(
            """SELECT 1 FROM tasks WHERE job_step_id = %s AND kind = 'resolve_third' AND status IN ('queued', 'claimed')
               LIMIT 1""", (entry["step"]["id"],)).fetchone()
        if busy:
            raise TivorError("changed", "VERSION_MOVED", "A third reading is already waiting for this file.",
                             "Wait for it to be done.")
    return client_id, code, by_file


def _resolve_check(conn, me, args: dict) -> dict:
    client_id, code, by_file = _resolve_targets(conn, me, args)
    n = sum(len(e["items"]) for e in by_file.values())
    return {"client_id": client_id,
            "summary": f"Job {code}: read the exact spot of {_count(n)} difference{'s' if n != 1 else ''} on the "
                       "original page a third way. This never picks a side: what the page shows decides."}


def _evidence_text(items: list[tuple]) -> str:
    lines = ["Disagreements to read at the source. For each, copy what is printed at the place, character for "
             "character (CANNOT_DETERMINE when not clear). Do not choose between the readings.",
             "diff_id | field | where (Reading 1) | where (Reading 2) | Reading 1 | Reading 2"]
    for did, layer, d in items:
        view = reading_difference(d, did) if layer == "b" else twin_difference(d, did)
        where = view.get("where") or {}
        places = [json.dumps((p or {}).get("locator"), sort_keys=True) for p in where.values()] or ["-", "-"]
        values = [json.dumps(v, sort_keys=True) for k, v in view.items()
                  if k in ("reading_1", "reading_2", "this_file", "other_version")]
        lines.append(" | ".join([did, str(view.get("field") or "-"), *places, *values]))
    return "\n".join(lines)


def _resolve_apply(conn, me, args: dict, via: str) -> dict:
    from services.orchestrator.gate_step import _Tasks, plans_tasks
    from services.orchestrator.models import tier_for
    from services.orchestrator.queue import post_task
    from services.orchestrator.queue.slices import add_slice, served_routes
    from services.orchestrator.read_step import reader_b_task
    from services.orchestrator.routes import ROUTES
    from services.orchestrator.views import page_image_slices

    _, _, by_file = _resolve_targets(conn, me, args)
    job_id, queued = args["job_id"], []
    for file_id, entry in by_file.items():
        pages = page_image_slices(conn, job_id, file_id)
        if not pages:
            raise TivorError("invalid", "INPUTS_NOT_READY", "Page pictures of this file are not available, so a third "
                             "reading can't be served.", "A person compares the page with both readings instead.")
        evidence = add_slice(conn, job_id=job_id, kind="gate_evidence", route="records_of", file_id=file_id,
                             content=_evidence_text(entry["items"]))
        reader = reader_b_task(_Tasks(conn, job_id, file_id))
        reader_routes = (served_routes(conn, reader["id"]) - {"fact_sheet"}) if reader else set()
        independent = ([reader["id"]] if reader else []) + plans_tasks(conn, job_id, file_id)
        task_id = post_task(conn, job_id=job_id, step_no=5, file_id=file_id, kind="resolve_third",
                            role_class="resolver", input_slice_ids=[*pages, evidence], prompt_id="resolve_third",
                            prompt_version="v1", schema_id="resolution", schema_version="v1",
                            model_tier=tier_for("resolve_third"), priority=170,
                            independence_group=f"{job_id}/{file_id}/read", differ_session_from=independent,
                            prefer_other_person_from=independent, route_required=["page_image"],
                            route_forbidden=sorted(set(ROUTES["5"].forbidden) | reader_routes))
        queued.append({"file_id": file_id, "task_id": task_id, "diff_ids": [i[0] for i in entry["items"]]})
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    append(conn, actor_kind="person", channel=_channel(via), action="disagreements.resolve", outcome="ok",
           user_id=me.user_id, job_id=job_id, client_id=Q.job_row(conn, job_id)[0],
           reason=f"third reading queued for {sum(len(q['diff_ids']) for q in queued)} difference(s)")
    return {"queued": queued,
            "note": "The third reading is queued. Applying what it reads as a fix to the reading plan is not built "
                    "yet: its answer is stored and flagged for the checking step, which still needs both readings to "
                    "agree before the file passes."}


intents.register(Action("pg_resolve_disagreement_prepare", "pg_resolve_disagreement", _resolve_check, _resolve_apply))


def _ask_resolve(ctx: Context, job_id: str, diff_ids: list[str]):
    return intents.ask(ctx, "pg_resolve_disagreement_prepare", {"job_id": job_id, "diff_ids": diff_ids})


@mcp.catalog_tool
async def pg_resolve_disagreement_prepare(
        job_id: str, diff_ids: list[str],
        answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_resolve)]) -> Prepared:
    return await intents.finish("pg_resolve_disagreement_prepare", {"job_id": job_id, "diff_ids": diff_ids}, answer)


@mcp.catalog_tool
def pg_resolve_disagreement(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_resolve_disagreement", intent_id, nonce)


# --- #46 judgement issue -------------------------------------------------------------------------------------------------

def _issue(conn, me, args: dict) -> tuple:
    client_id, owner_id, code = _job(conn, me, args.get("job_id", ""))
    if me.user_id != owner_id:
        raise _role()
    issue_id = args.get("issue_id", "")
    row = conn.execute("SELECT kind, status FROM issues WHERE id = %s::uuid AND job_id = %s::uuid",
                       (issue_id, args["job_id"])).fetchone() if Q.is_uuid(issue_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That issue was not found in this job.", "List them with pg_issues.")
    rec_id, recommended = _rec_option(conn, "issue", issue_id)
    issue_judge_rule(kind=row[0], status=row[1], decision=args.get("decision"), recommended=recommended,
                     reason=args.get("reason") or "")
    return client_id, code, rec_id, recommended


def _issue_check(conn, me, args: dict) -> dict:
    client_id, code, _, recommended = _issue(conn, me, args)
    reason = (args.get("reason") or "").strip()
    return {"client_id": client_id,
            "summary": f"Job {code}: judgement call on an issue: {args['decision'].replace('_', ' ')}."
                       + (f" Your reason: {reason}" if reason else "")
                       + ("" if not recommended or recommended == args["decision"] else
                          f" This differs from our recommendation ({recommended.replace('_', ' ')}).")}


def _issue_apply(conn, me, args: dict, via: str) -> dict:
    from pg.prescribe.recommend import record_choice
    client_id, _, rec_id, recommended = _issue(conn, me, args)
    decision, reason = args["decision"], (args.get("reason") or "").strip()
    if rec_id:
        record_choice(conn, rec_id, me.user_id, decision, reason or None, via=_channel(via))
    followed = None if not recommended else decision == recommended
    payload = json.dumps({"issue_id": args["issue_id"], "decision": decision, "note": reason,
                          "recommended": recommended, "followed": followed}, sort_keys=True).encode()
    decision_id = conn.execute(
        """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
           VALUES (%s, NULL, 'judge_issue', %s, %s, %s) RETURNING id""",
        (args["job_id"], payload, me.user_id, via)).fetchone()[0]
    conn.execute("""UPDATE issues SET status = 'judged', closed_by_user = %s, closed_at = now() WHERE id = %s""",
                 (me.user_id, args["issue_id"]))
    append(conn, actor_kind="person", channel=_channel(via), action="issues.judge", outcome="ok", user_id=me.user_id,
           job_id=args["job_id"], client_id=client_id, reason=decision)
    conn.execute("SELECT pg_notify('job_changed', %s)", (args["job_id"],))
    return {"decision_id": str(decision_id), "decision": decision, "followed": followed,
            "note": "Recorded. What the decision changes in the findings is applied by the attack step's checks, "
                    "which are not built yet."}


intents.register(Action("pg_issue_judge_prepare", "pg_issue_judge", _issue_check, _issue_apply))


def _ask_issue(ctx: Context, job_id: str, issue_id: str, decision: str, reason: str = ""):
    return intents.ask(ctx, "pg_issue_judge_prepare",
                       {"job_id": job_id, "issue_id": issue_id, "decision": decision, "reason": reason})


@mcp.catalog_tool
async def pg_issue_judge_prepare(job_id: str, issue_id: str, decision: str,
                                 answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_issue)],
                                 reason: str = "") -> Prepared:
    return await intents.finish("pg_issue_judge_prepare",
                                {"job_id": job_id, "issue_id": issue_id, "decision": decision, "reason": reason},
                                answer)


@mcp.catalog_tool
def pg_issue_judge(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_issue_judge", intent_id, nonce)


# --- #60 take a piece of work back -------------------------------------------------------------------------------------

def _reassign(conn, me, args: dict) -> dict:
    """An admin takes AI work back. Handing a writer's whole chain to a named person (`reassign_writer`, 04 step 12
    "Chain owner gone"; item 95) is also open to the job owner, and only after code found the chain owner gone
    (services.orchestrator.write_step.chain_owner_gone: a section waits and its owner released it or has no human
    signal for 2 hours); the reason is carried into the decision for the sign-off list."""
    task_id = args.get("task_id", "")
    row = conn.execute(
        """SELECT t.id::text, t.job_id::text, t.client_id::text, t.status::text, t.kind, t.chain_owner::text,
                  t.parent_task_id::text, t.job_step_id::text, j.code, j.owner_id::text, t.efm_version
           FROM tasks t JOIN jobs j ON j.id = t.job_id WHERE t.id = %s::uuid""",
        (task_id,)).fetchone() if Q.is_uuid(task_id) else None
    if row is None:
        if "admin" not in me.roles:
            raise TivorError("refused", "REFUSED_ROLE", "Only an admin can take AI work away from a person.",
                             "Ask an admin.")
        raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.", "Check the work id.")
    task = dict(zip(("id", "job_id", "client_id", "status", "kind", "chain_owner", "parent", "step_id", "code",
                     "job_owner", "efm_version"), row))
    handover = bool(args.get("to_user")) and task["kind"] in ("write_playbook", "write_panel")
    if "admin" not in me.roles and not (handover and me.user_id == task["job_owner"]):
        raise TivorError("refused", "REFUSED_ROLE", "Only an admin can take AI work away from a person (the job "
                         "owner may hand over a writer's chain).", "Ask an admin.")
    require_client(conn, me, task["client_id"])
    if task["status"] not in ("queued", "claimed"):
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This work is already done or closed.", "Nothing to move.")
    lease = conn.execute("SELECT id::text, user_id::text FROM leases WHERE task_id = %s AND ended_at IS NULL",
                         (task["id"],)).fetchone()
    task["lease"] = lease
    chain = task["kind"] in ("write_playbook", "write_panel") and (task["chain_owner"] or task["parent"])
    to_user = args.get("to_user")
    if to_user:
        user = conn.execute(
            """SELECT id::text, display_name FROM users WHERE status = 'active'
               AND (email = %s OR id::text = %s)""", (to_user, to_user)).fetchone()
        if user is None:
            raise TivorError("not_found", "NOT_FOUND", "That person was not found or is not active.",
                             "Check the person's email.")
        if not chain:
            raise TivorError("invalid", "INPUTS_NOT_READY", "Giving one piece of AI work to a named person is not "
                             "built yet (only a writer's whole chain can be handed over).",
                             "Prepare it again without a person: the work goes back to the queue for anyone eligible.")
        from services.orchestrator.write_step import AWAY_HOURS, chain_owner_gone

        gone = chain_owner_gone(conn, task["job_id"], task["efm_version"])
        if gone is None:
            raise TivorError("refused", "REFUSED_SECOND_WRITER", "The writer still holds this writing: they have not "
                             f"released it and were seen in the last {AWAY_HOURS} hours.",
                             "Ask the writer to release it, or wait until they have been away that long.")
        task["to_user"], task["to_name"] = user
        task["gone_note"] = gone["note"]
    elif lease is None:
        raise TivorError("changed", "VERSION_MOVED", "Nobody is holding this work; it is already waiting in the "
                         "queue.", "Nothing to do.")
    return task


def _reassign_check(conn, me, args: dict) -> dict:
    t = _reassign(conn, me, args)
    to = f" and hand the writing to {t['to_name']}" if t.get("to_name") else ""
    return {"client_id": t["client_id"],
            "summary": f"Job {t['code']}: take this {t['kind'].replace('_', ' ')} work back from the person holding it"
                       f"{to}. It goes back to the queue."}


def _reassign_apply(conn, me, args: dict, via: str) -> dict:
    t = _reassign(conn, me, args)
    if t["lease"]:
        conn.execute("UPDATE leases SET ended_at = now(), end_reason = 'reassigned' WHERE id = %s", (t["lease"][0],))
        conn.execute("UPDATE tasks SET status = 'queued' WHERE id = %s AND status = 'claimed'", (t["id"],))
    if t.get("to_user"):
        parent = t["parent"] or t["id"]
        conn.execute("UPDATE tasks SET chain_owner = %s WHERE id = %s OR parent_task_id = %s",
                     (t["to_user"], parent, parent))
        conn.execute(
            """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
               VALUES (%s, %s, 'reassign_writer', %s, %s, %s)""",
            (t["job_id"], t["step_id"], json.dumps({"task_id": t["id"], "to_user": t["to_user"],
                                                     "note": t["gone_note"]}, sort_keys=True).encode(),
             me.user_id, via))
    append(conn, actor_kind="person", channel=_channel(via), action="tasks.reassign", outcome="ok",
           user_id=me.user_id, job_id=t["job_id"], client_id=t["client_id"], task_id=t["id"],
           reason="hold broken, back in the queue" + (" and the writing handed over" if t.get("to_user") else ""))
    conn.execute("SELECT pg_notify('job_changed', %s)", (t["job_id"],))
    return {"task_id": t["id"], "status": "queued", "given_to": t.get("to_user")}


intents.register(Action("pg_task_reassign_prepare", "pg_task_reassign", _reassign_check, _reassign_apply))


def _ask_reassign(ctx: Context, task_id: str, to_user: str | None = None):
    return intents.ask(ctx, "pg_task_reassign_prepare", {"task_id": task_id, "to_user": to_user})


@mcp.catalog_tool
async def pg_task_reassign_prepare(task_id: str,
                                   answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_reassign)],
                                   to_user: str | None = None) -> Prepared:
    return await intents.finish("pg_task_reassign_prepare", {"task_id": task_id, "to_user": to_user}, answer)


@mcp.catalog_tool
def pg_task_reassign(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_task_reassign", intent_id, nonce)


# --- #83 switch the AI -----------------------------------------------------------------------------------------------------

def _switch(conn, me, args: dict) -> tuple[str, str, dict]:
    client_id, owner_id, code = _job(conn, me, args.get("job_id", ""))
    if me.user_id != owner_id and "admin" not in me.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin can switch the job's AI.",
                         "Ask the job owner or an admin.")
    job_ai, mode, status = conn.execute("SELECT ai_vendor::text, ai_mode, status::text FROM jobs WHERE id = %s",
                                        (args["job_id"],)).fetchone()
    if status in ("delivered", "cancelled", "draft"):
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This job is not running.", "Nothing to switch.")
    tasks = [{"id": i, "status": s, "vendor": v} for i, s, v in conn.execute(
        """SELECT id::text, status::text, vendor_required::text FROM tasks WHERE job_id = %s
             AND status IN ('queued', 'claimed')""", (args["job_id"],)).fetchall()]
    ever = conn.execute("SELECT 1 FROM leases l JOIN tasks t ON t.id = l.task_id WHERE t.job_id = %s LIMIT 1",
                        (args["job_id"],)).fetchone() is not None
    plan = ai_switch_plan(scope=args.get("scope"), to_vendor=args.get("to_vendor"), job_ai=job_ai, ai_mode=mode,
                          tasks=tasks, ever_claimed=ever)
    seats = conn.execute("SELECT 1 FROM ai_connections WHERE vendor = %s AND status = 'connected' LIMIT 1",
                         (args["to_vendor"],)).fetchone()
    if seats is None:
        raise TivorError("refused", "REFUSED_WRONG_AI", "Nobody on the team has that AI connected, so the work would "
                         "wait for ever.", "Connect that AI in Settings first, or keep the job on its AI.")
    return client_id, code, plan


def _switch_check(conn, me, args: dict) -> dict:
    client_id, code, plan = _switch(conn, me, args)
    what = "the whole job" if plan["job_ai"] else f"{_count(len(plan['tasks']))} piece(s) of waiting AI work"
    return {"client_id": client_id, "summary": f"Job {code}: move {what} to {args['to_vendor']}. Work already picked up "
                                               "stays where it is. This is listed on the sign-off list."}


def _switch_apply(conn, me, args: dict, via: str) -> dict:
    client_id, _, plan = _switch(conn, me, args)
    for task_id, vendor in plan["tasks"].items():
        conn.execute("UPDATE tasks SET vendor_required = %s::vendor_t WHERE id = %s AND status = 'queued'",
                     (vendor, task_id))
    if plan["job_ai"]:
        conn.execute("UPDATE jobs SET ai_vendor = %s::vendor_t WHERE id = %s", (plan["job_ai"], args["job_id"]))
    append(conn, actor_kind="person", channel=_channel(via), action="jobs.aiSwitch", outcome="ok", user_id=me.user_id,
           job_id=args["job_id"], client_id=client_id,
           reason=f"{args['scope'].replace('_', ' ')} to {args['to_vendor']}, {len(plan['tasks'])} piece(s) of work")
    conn.execute("SELECT pg_notify('job_changed', %s)", (args["job_id"],))
    return {"moved": str(len(plan["tasks"])), "job_ai": plan["job_ai"], "to_vendor": args["to_vendor"]}


intents.register(Action("pg_job_ai_switch_prepare", "pg_job_ai_switch", _switch_check, _switch_apply))


def _ask_switch(ctx: Context, job_id: str, scope: str, to_vendor: str):
    return intents.ask(ctx, "pg_job_ai_switch_prepare", {"job_id": job_id, "scope": scope, "to_vendor": to_vendor})


@mcp.catalog_tool
async def pg_job_ai_switch_prepare(job_id: str, scope: str, to_vendor: str,
                                   answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_switch)]) -> Prepared:
    return await intents.finish("pg_job_ai_switch_prepare", {"job_id": job_id, "scope": scope, "to_vendor": to_vendor},
                                answer)


@mcp.catalog_tool
def pg_job_ai_switch(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_job_ai_switch", intent_id, nonce)


# --- #105 check every number -------------------------------------------------------------------------------------------------

def _every(conn, me, args: dict) -> tuple[str, str]:
    from services.api.routes.jobs import step5_done_for_every_file
    client_id, owner_id, code = _job(conn, me, args.get("job_id", ""))
    if not isinstance(args.get("on"), bool):
        raise _schema("Say on or off.", "Pass on: true or on: false.")
    if me.user_id != owner_id and "admin" not in me.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job or an admin can change this.",
                         "Ask the job owner or an admin.")
    status = conn.execute("SELECT status::text FROM jobs WHERE id = %s", (args["job_id"],)).fetchone()[0]
    if step5_done_for_every_file(conn, args["job_id"]) or status in ("delivered", "cancelled", "approved", "shipping",
                                                                      "in_review"):
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "Every file has already been checked, so this can't "
                         "change now.", "Nothing to do: the checks are done.")
    return client_id, code


def _every_check(conn, me, args: dict) -> dict:
    client_id, code = _every(conn, me, args)
    return {"client_id": client_id,
            "summary": (f"Job {code}: check every number in every file against the original pages (slower). Files "
                        "not yet checked are planned again." if args["on"] else
                        f"Job {code}: go back to checking totals, the biggest amounts, boundaries and a random sample.")
            + " This is listed on the sign-off list."}


def _every_apply(conn, me, args: dict, via: str) -> dict:
    client_id, _ = _every(conn, me, args)
    conn.execute("UPDATE jobs SET check_every_number = %s WHERE id = %s", (args["on"], args["job_id"]))
    # services.orchestrator.rerun reads this audit row ('on') and re-plans step 5 for the files not yet passed.
    append(conn, actor_kind="person", channel=_channel(via), action="pg_job_check_every_number", outcome="ok",
           user_id=me.user_id, job_id=args["job_id"], client_id=client_id, reason="on" if args["on"] else "off")
    conn.execute("SELECT pg_notify('job_changed', %s)", (args["job_id"],))
    return {"job_id": args["job_id"], "check_every_number": args["on"],
            "message": "We'll check every number against the original pages." if args["on"]
            else "We'll check totals, the biggest amounts, boundaries and a random sample."}


intents.register(Action("pg_job_check_every_number_prepare", "pg_job_check_every_number", _every_check, _every_apply))


def _ask_every(ctx: Context, job_id: str, on: bool):
    return intents.ask(ctx, "pg_job_check_every_number_prepare", {"job_id": job_id, "on": on})


@mcp.catalog_tool
async def pg_job_check_every_number_prepare(
        job_id: str, on: bool, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_every)]) -> Prepared:
    return await intents.finish("pg_job_check_every_number_prepare", {"job_id": job_id, "on": on}, answer)


@mcp.catalog_tool
def pg_job_check_every_number(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_job_check_every_number", intent_id, nonce)
