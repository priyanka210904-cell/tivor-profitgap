"""The one submit pipeline every pg_submit_* tool goes through (03 §5.5, §6.2–6.4, §8.7).

    submit(task_id, session_id, payload, spec)   # spec = SubmitSpec(tool, schema, checks, prose_fields, handler)

In order:
1. the work session is yours and live; the lease sweep runs first (its own transaction);
2. replay: a submission already recorded from this session for this task returns the first result, unchanged
   (idempotent on (task_id, attempt));
3. a live hold on the task, from this session (else LEASE_EXPIRED);
4. shape: the JSON Schema of 04 §6.7 plus the tool's own shape checks. The first bad shape under a hold is a
   free re-ask (SCHEMA, retryable, nothing recorded); the second is a rejected submission;
5. canaries: a canary word of a session that worked on a `differ_session_from` task → REFUSED_CANARY;
6. the one route rule: S = routes served to the task; S ∩ required ≠ ∅ and S ∩ forbidden = ∅ → else
   REFUSED_SAME_ROUTE;
7. the model deny list (DENIED_MODELS below; ledger X-23) → REFUSED_MODEL;
8. the numeral scan on the prose fields of steps 0 and 9–15 (04 §14.3) → NUMERAL_SCAN;
9. the step owner's handler (it may raise a TivorError, which rejects the submission). A handler refusal marked
   `reaskable` (shape problems only, e.g. an inexact quote) gets the one free re-ask of item 4 first.

Every accepted or rejected submission is stored (payload under c/<client>/submissions/<sha256>, encrypted with the
client's key: pg.crypto.sealed) with its reasons; the hold
ends ('submitted'). An accepted one leaves the task 'submitted' for its gate; a rejected one leaves it 'rejected'
for the orchestrator's retry rules (04 §2.4, KM-09). Nothing is ever deleted.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.schemas import validate
from pg.crypto import sealed
from services.mcp.caller import Caller, current_caller
from services.mcp.sessions import require_session
from services.orchestrator.queue.leases import expire_leases, lease_expired
from services.orchestrator.queue.slices import served_routes

DENIED_MODELS = ("fable51", "haiku45")            # ledger X-23; compared after removing everything but a-z0-9
NUMERAL_SCAN_STEPS = {0, 9, 10, 11, 12, 13, 14, 15}
# sub-step 8a (spec C7 #29 §3.3 item 1, approved 2026-10-22): its tasks are step 8 but their prose is scanned too
NUMERAL_SCAN_KINDS = {"match_propose", "match_test"}
NEXT = "Submitted. Stop now; do not claim another task in this chat if the next one needs a fresh chat."

Handler = Callable[[Any, "SubmitContext"], dict | None]


@dataclass(frozen=True)
class SubmitSpec:
    tool: str
    schema: str | None                                  # e.g. "ai/scoping.v1"; None = the task's own schema_id
    schemas: frozenset = frozenset()                    # with schema None: the schema ids this tool accepts
    checks: Callable[[dict, dict], list[str]] = lambda payload, task: []   # shape rules a schema cannot say
    prose_fields: tuple[str, ...] = ("*",)              # "*": every *_tpl and prose key, at any depth (steps 0, 9-15)
    handler: Handler | None = None
    handler_hook: tuple[str, str] | None = None         # (module, function) the step owner provides; loaded lazily


@dataclass
class SubmitContext:
    caller: Caller
    task: dict
    lease_id: str
    session_uuid: Any
    payload: dict
    flags: list[str] = field(default_factory=list)


# --- the numeral scan hook (04 §14.3) ------------------------------------------------------------------------

PLACEHOLDER = re.compile(r"\{\{[^{}]*\}\}")


def numeral_scan(text: str, quote_corpus: tuple[str, ...] | list[str] = (),
                 fixed_texts: tuple[str, ...] | list[str] = ()) -> list[str]:
    """Typed numbers left in AI prose: the one numeral scan of 04 §14.3 (pg.render.numeral_scan: digits after the
    allow-list, and the number words of step 4 with their exceptions). The submit path has no served inputs or quote
    corpus here, so allow-list tokens that must also appear in the inputs are refused (stricter, never looser).
    Task E1b: replaced the interim digits-only fallback (PROGRESS.md D21), which ran because this hook imported a
    function name the module never had.
    Task C: step-12 writer tasks pass the job's quote corpus (04 §14.3 step 1; pg.render.load.quote_corpus), so a
    span copied from a frozen record passes here as it does in the step-12 gate.
    fixed_texts: code's fixed text (step-12 writers: the registry display names the label lint requires), removed
    before the scan as in pg.render.check_submission; J-2026-41D95A lost writing tries because the label lint asked
    for "Money possibly paid twice" while this scan refused "twice"."""
    from pg.render.numeral_scan import scan, tokens

    return tokens(scan(text, quote_corpus=quote_corpus, fixed_texts=fixed_texts))


PROSE_KEYS = {"text", "markdown_with_placeholders", "body", "line", "explanation", "basis_tpl"}   # never ids or refs


def _prose(node: Any, key: str = ""):
    """Strings the AI wrote as prose: every *_tpl field and the named prose keys, at any depth (ids, refs and
    placeholders' arguments are not prose)."""
    if isinstance(node, str):
        if key.endswith("_tpl") or key in PROSE_KEYS:
            yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from _prose(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from _prose(v, key)


def scan_prose(step_no: int, payload: dict, prose_fields: tuple[str, ...] | list[str],
               kind: str | None = None, quote_corpus: tuple[str, ...] | list[str] = (),
               fixed_texts: tuple[str, ...] | list[str] = ()) -> list[str]:
    if step_no not in NUMERAL_SCAN_STEPS and kind not in NUMERAL_SCAN_KINDS:
        return []
    hits: list[str] = []
    if "*" in prose_fields:
        for text in _prose(payload):
            hits.extend(numeral_scan(text, quote_corpus, fixed_texts))
        return hits
    for name in prose_fields:
        for text in _strings(payload.get(name)):
            hits.extend(numeral_scan(text, quote_corpus, fixed_texts))
    return hits


WRITER_KINDS = {"write_playbook", "write_panel"}


def writer_quote_corpus(conn, task: dict) -> tuple[str, ...]:
    """The job's quote corpus for a step-12 writer task (Task C); () for every other task."""
    if task.get("step_no") != 12 or task.get("kind") not in WRITER_KINDS or not task.get("job_id"):
        return ()
    from pg.render.load import quote_corpus

    return quote_corpus(conn, str(task["job_id"]))


def writer_fixed_texts(task: dict) -> tuple[str, ...]:
    """Registry display names for a step-12 writer task (the names the label lint requires; code's fixed text, the
    same list pg.render.check_submission removes before its numeral scan); () for every other task."""
    if task.get("step_no") != 12 or task.get("kind") not in WRITER_KINDS:
        return ()
    from pg.render.placeholders import registry_metric_defs

    names = {str(d["display_name"]) for d in registry_metric_defs().values() if d.get("display_name")}
    return tuple(sorted({v for n in names for v in (n, n.replace("'", "’"))}, key=len, reverse=True))


def _strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def model_denied(model_self_report: str) -> bool:
    flat = re.sub(r"[^a-z0-9]", "", (model_self_report or "").lower())
    return any(bad in flat for bad in DENIED_MODELS)


# --- refusals ---------------------------------------------------------------------------------------------

def _schema_error(problems: list[str], retryable: bool) -> TivorError:
    fix = ("Fix the listed fields to match the exact output contract in the brief, then submit once more."
           if retryable else "This try is used up. Stop now; the person will see why.")
    return TivorError("invalid", "SCHEMA", "The submission does not match the output contract.", fix,
                      retryable=retryable, details={"problems": problems})


REFUSALS = {
    "REFUSED_CANARY": ("refused", "This chat has seen another session's work it must stay independent from.",
                       "Stop now. The work needs a fresh chat started with pg_session_start."),
    "REFUSED_SAME_ROUTE": ("refused", "This work did not use the checking route its step requires.",
                           "Stop now. The person will see why; the work goes back for another try."),
    "REFUSED_MODEL": ("refused", "Tivor does not accept work from that model.",
                      "Stop now. Switch to an allowed model and start a fresh chat."),
    "NUMERAL_SCAN": ("invalid", "The text has typed numbers; numbers come only from code placeholders.",
                     "Stop now. The work goes back for another try."),
}


def _refusal(reason: str, details: dict | None = None) -> TivorError:
    code, message, fix = REFUSALS[reason]
    return TivorError(code, reason, message, fix, details=details or {})


def _from_reasons(reasons: list[dict]) -> TivorError:
    first = reasons[0]
    return TivorError(first["code"], first["reason"], first["message"], first["fix"],
                      details=first.get("details") or {})


# --- the pipeline -----------------------------------------------------------------------------------------

def _sweep() -> None:
    with connect() as conn:
        expire_leases(conn)


def _task(conn, task_id: str) -> dict | None:
    row = conn.execute(
        """SELECT id::text, job_id::text, client_id::text, step_no, kind, attempt, status::text, model_tier::text,
                  differ_session_from::text[], route_required::text[], route_forbidden::text[], schema_id,
                  schema_version, prompt_version, (SELECT file_id::text FROM job_steps WHERE id = tasks.job_step_id)
           FROM tasks WHERE id = %s::uuid""", (task_id,)).fetchone()
    if row is None:
        return None
    keys = ("id", "job_id", "client_id", "step_no", "kind", "attempt", "status", "model_tier",
            "differ_session_from", "route_required", "route_forbidden", "schema_id", "schema_version",
            "prompt_version", "file_id")
    return dict(zip(keys, row))


def _response(row) -> dict:
    submission_id, task_id, attempt, verdict, reasons = row
    if verdict == "rejected":
        raise _from_reasons(reasons)
    return {"submission_id": str(submission_id), "task_id": str(task_id), "attempt": attempt, "verdict": verdict,
            "flags": [r["flag"] for r in reasons if "flag" in r], "next": NEXT}


def _replay(conn, task_id: str, me: Caller, session_uuid) -> dict | None:
    row = conn.execute(
        """SELECT s.id, s.task_id, s.attempt, s.verdict, s.reasons FROM submissions s
           JOIN leases l ON l.id = s.lease_id
           WHERE s.task_id = %s::uuid AND l.user_id = %s AND l.work_session_id = %s
           ORDER BY s.attempt DESC LIMIT 1""", (task_id, me.user_id, session_uuid)).fetchone()
    return None if row is None else _response(row)


def _live_lease(conn, task_id: str, me: Caller, session_uuid) -> tuple[str, Any]:
    row = conn.execute(
        """SELECT id, claimed_at FROM leases WHERE task_id = %s::uuid AND user_id = %s AND work_session_id = %s
             AND ended_at IS NULL FOR UPDATE""", (task_id, me.user_id, session_uuid)).fetchone()
    if row is None:
        raise lease_expired()
    return row[0], row[1]


def _reasks_used(conn, tool: str, task_id: str, me: Caller, since) -> int:
    """Refused submits already made under this hold (the call audit carries the task id). Any refusal counts, so the
    one free re-ask is one, whatever check gave it (2026-12-09: the re-ask now covers more checks than shape)."""
    return conn.execute(
        """SELECT count(*) FROM audit_events WHERE action = %s AND task_id = %s::uuid AND user_id = %s
             AND outcome = 'error' AND at >= %s""", (f"tool.{tool}", task_id, me.user_id, since)).fetchone()[0]


def _related_canaries(conn, task_ids: list[str]) -> set[str]:
    if not task_ids:
        return set()
    rows = conn.execute(
        """SELECT DISTINCT w.canary FROM leases l JOIN work_sessions w ON w.id = l.work_session_id
           WHERE l.task_id = ANY(%s::uuid[])""", (task_ids,)).fetchall()
    return {r[0].lower() for r in rows}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# PROGRESS D4 / step12-gap-audit O-5: _record stores every payload sealed with the client's key (pg.crypto.sealed),
# and step 12 stores its accepted sections the same way (pg.render.submit.store_section). The launch gate
# (pg.core.launch_gate, registry/launch_gates.yaml) still stays open until the owner closes it with its evidence.
STORED_PAYLOADS_ENCRYPTED = True


def _record(conn, ctx: SubmitContext, verdict: str, reasons: list[dict]) -> tuple:
    body = _canonical(ctx.payload).encode("utf-8")
    sha = hashlib.sha256(body).digest()
    key = sealed.client_key(ctx.task["client_id"], "submissions", sha.hex())
    sealed.put(conn, key, body)
    row = conn.execute(
        """INSERT INTO submissions (task_id, lease_id, attempt, user_id, vendor, self_reported_model,
                                    payload_r2_key, payload_sha256, verdict, reasons)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
           RETURNING id, task_id, attempt, verdict, reasons""",
        (ctx.task["id"], ctx.lease_id, ctx.task["attempt"], ctx.caller.user_id, ctx.caller.vendor,
         str(ctx.payload.get("model_self_report") or "")[:200] or None, key, sha, verdict,
         _canonical(reasons)),
    ).fetchone()
    conn.execute("UPDATE leases SET ended_at = now(), end_reason = 'submitted' WHERE id = %s", (ctx.lease_id,))
    conn.execute("UPDATE tasks SET status = %s WHERE id = %s",
                 ("submitted" if verdict == "accepted" else "rejected", ctx.task["id"]))
    return row


def _reject(conn, ctx: SubmitContext, err: TivorError) -> None:
    reasons = [{"code": err.code, "reason": err.reason, "message": err.message, "fix": err.fix,
                "details": err.details}]
    _record(conn, ctx, "rejected", reasons)


def submit(task_id: str, session_id: str, payload: dict, spec: SubmitSpec) -> dict:
    me = current_caller()
    _sweep()
    with connect() as conn:
        session_uuid = require_session(conn, me, session_id)
        task = _task(conn, task_id)
        if task is None:
            raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.",
                             "List your work with pg_tasks_list.")
        replay = _replay(conn, task_id, me, session_uuid)
        if replay is not None:
            return replay
        lease_id, claimed_at = _live_lease(conn, task_id, me, session_uuid)
        ctx = SubmitContext(me, task, lease_id, session_uuid, payload)

        schema = spec.schema or f"ai/{task['schema_id']}.{task['schema_version']}"
        if spec.schema is None and f"{task['schema_id']}.{task['schema_version']}" not in spec.schemas:
            raise TivorError("invalid", "SCHEMA", "This piece of AI work is not submitted with this tool.",
                             "Use the submit tool the brief names (Submit with).")
        problems = validate(schema, payload) or spec.checks(payload, task)
        if problems:
            if _reasks_used(conn, spec.tool, task_id, me, claimed_at) == 0:
                raise _schema_error(problems, retryable=True)          # free re-ask: nothing recorded
            err = _schema_error(problems, retryable=False)
            _reject(conn, ctx, err)
            conn.commit()
            raise err

        err, extra = _independence_and_rules(conn, ctx, spec), {}
        handler = spec.handler or _owner_handler(spec)
        if err is None and handler is not None:
            try:
                extra = handler(conn, ctx) or {}
            except TivorError as handler_err:
                err = handler_err
        elif err is None and spec.handler_hook is not None:
            ctx.flags.append("owner_checks_not_built")       # stored for the step's gate; nothing is passed on it
        if err is not None and err.details.pop("reaskable", False):
            # a handler's shape-only refusal (e.g. an inexact quote) gets the same one free re-ask as step 4
            if _reasks_used(conn, spec.tool, task_id, me, claimed_at) == 0:
                raise TivorError(err.code, err.reason, err.message,
                                 "Fix every problem listed in details, then submit once more.",
                                 retryable=True, details=err.details)
            err.fix = "This try is used up. Stop now; the person will see why."
        if err is not None:
            _reject(conn, ctx, err)
            conn.commit()
            raise err
        flags = [{"flag": f} for f in ctx.flags]
        return _response(_record(conn, ctx, "accepted", flags)) | extra


def _owner_handler(spec: SubmitSpec) -> Handler | None:
    if spec.handler_hook is None:
        return None
    import importlib

    from services.orchestrator import hooks

    if f"handler:{spec.tool}" in hooks.OVERRIDES:                # tests only
        return hooks.OVERRIDES[f"handler:{spec.tool}"]

    module, attr = spec.handler_hook
    try:
        return getattr(importlib.import_module(module), attr, None)
    except ImportError:
        return None


def _independence_and_rules(conn, ctx: SubmitContext, spec: SubmitSpec) -> TivorError | None:
    seen = {str(c).lower() for c in ctx.payload.get("canaries_seen", [])}
    if seen & _related_canaries(conn, ctx.task["differ_session_from"]):
        return _refusal("REFUSED_CANARY")

    required, forbidden = set(ctx.task["route_required"]), set(ctx.task["route_forbidden"])
    if required or forbidden:
        served = served_routes(conn, ctx.task["id"])
        if (required and not served & required) or served & forbidden:
            return _refusal("REFUSED_SAME_ROUTE", {"served": sorted(served)})

    if model_denied(ctx.payload.get("model_self_report", "")):
        return _refusal("REFUSED_MODEL")

    hits = scan_prose(ctx.task["step_no"], ctx.payload, spec.prose_fields, ctx.task.get("kind"),
                      writer_quote_corpus(conn, ctx.task), writer_fixed_texts(ctx.task))
    if hits:
        # the typed words themselves, so the next try fixes them (J-2026-41D95A lost tries to "two", "twice", and
        # one refusal said only {"count": 1}); they are the AI's own words, never client data
        # one free re-ask, as for a bad shape (04 §2.4): the words are listed, so the session can fix them; a second
        # hit under the same hold is a rejected submission. J-2026-41D95A (2026-12-03): single words ("twelve",
        # "twice") cost whole writing tries, which cannot be fixed by retrying in a new session any better.
        return _refusal("NUMERAL_SCAN", {"count": len(hits), "found": sorted(set(hits))[:20], "reaskable": True})
    return None
