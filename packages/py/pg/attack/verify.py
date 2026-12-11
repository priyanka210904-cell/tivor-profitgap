"""pg_verify for step-11 tasks (04 §13.3): typed, read-only queries over the job's records and locked model.

`recompute` answers from the DuckDB SQL engine run over the records, never from the Python engine that wrote the
locked model, so a claim is checked by an independent path (K-1 #2). Mode is set from the task kind, never by the
caller: attackers and the analyst reply get `normal` (sql_value, efm_value, equal).

Limits: 20 rows per call, 200 calls per task and round. Every call is stored in attack/verify_queries.jsonl with a
`VQ-…` id and the sha256 of its rows, so a submission's `query_ids[]` can be re-run by code (`replay`).
The dashboard is never an input.
"""
import json

from ..diagnose import registry
from ..diagnose import verify as DV
from ..diagnose.jobstore import canon_json, sha
from ..diagnose.scope import GateError
from .package import current_model

MAX_ROWS = 20
MAX_CALLS = 200
TASK_KINDS = ("attack_story", "attack_claims", "analyst_reply")
FNS = ("recompute", "explain", "records", "controls", "open_locator", "sources_uses", "change_breakdown")
LOG = "attack/verify_queries.jsonl"


def _log_path(job):
    return job.path(LOG)


def log_rows(job):
    try:
        with open(_log_path(job), encoding="utf-8") as f:
            return [json.loads(line) for line in f]
    except FileNotFoundError:
        return []


def sql_values(job, model):
    """The SQL engine's values for the current locked model: step 8's two-engine record, {"metric@period": value}."""
    return job.sql_values(model)


def _metric_args(model, args):
    mid, pid = args.get("metric_id"), args.get("period_id")
    if registry.metric_def(mid or "") is None:
        raise GateError([f"unknown metric {mid}"], "BAD_QUERY")
    if pid not in model.periods:
        raise GateError([f"unknown period {pid}"], "BAD_QUERY")
    return mid, pid


def _run(job, model, fn, args, who):
    if fn == "recompute":
        mid, pid = _metric_args(model, args)
        sql_v = sql_values(job, model).get(f"{mid}@{pid}")
        m = model.get(mid, pid)
        efm_v = None if m is None or m["value"] is None else str(m["value"])
        shown = DV.render_metric(m, with_period=False, currency=model.efm.get("currency") or "USD") if m else ""
        return [{"metric_id": mid, "period_id": pid, "sql_value": sql_v, "efm_value": efm_v, "display": shown,
                 "tag": m["tag"] if m else None, "equal": sql_v == efm_v}], False
    if fn == "explain":
        mid, _ = _metric_args(model, args)
        d = registry.metric_def(mid)
        return [{k: d.get(k) for k in ("id", "display_name", "definition", "type", "base", "formula", "caveat_tpl",
                                       "sources_required", "sources_any", "includes", "excludes")}], False
    if fn == "records":
        filt = dict(args.get("filter") or {})
        period = filt.pop("period_id", None)
        limit = min(int(args.get("limit") or MAX_ROWS), MAX_ROWS)
        res = DV.records(job, model, who=who, period=period, limit=limit, **filt)
        if "error" in res:
            raise GateError([res["error"]], "BAD_QUERY")
        return res["rows"], res["total_matches"] > res["returned"]
    if fn == "sources_uses":
        pid = args.get("period_id")
        k, rows = model.resolve(f"t:sources_uses@{pid}")
        if k is None:
            raise GateError([rows], "BAD_QUERY")
        return DV.figure(job, model, f"t:sources_uses@{pid}", who=who)["rows"][:MAX_ROWS], len(rows) > MAX_ROWS
    if fn == "change_breakdown":
        pid = args.get("period_id")
        k, rows = model.resolve(f"t:change_breakdown@{pid}")
        if k is None:
            raise GateError([rows], "BAD_QUERY")
        return DV.figure(job, model, f"t:change_breakdown@{pid}", who=who)["rows"][:MAX_ROWS], len(rows) > MAX_ROWS
    raise GateError([f"{fn} is not available in the file store: no printed controls or source pages are kept"],
                    "NOT_AVAILABLE")


def run_query(job, task, round_no, fn, args):
    """Run one query for a task of this round. Returns {"query_id", "fn", "args", "rows", "truncated", "efm_sha256"}."""
    if task not in TASK_KINDS:
        raise GateError([f"{task} may not use pg_verify"], "NOT_ALLOWED")
    if fn not in FNS:
        raise GateError([f"unknown fn {fn}; allowed: {', '.join(FNS)}"], "BAD_QUERY")
    model = current_model(job)
    log = log_rows(job)
    used = sum(1 for q in log if q["task"] == task and q["round"] == round_no)
    if used >= MAX_CALLS:
        raise GateError([f"{task} has used its {MAX_CALLS} pg_verify calls for round {round_no}"],
                        "VERIFY_BUDGET_EXHAUSTED")
    rows, truncated = _run(job, model, fn, args or {}, who=task)
    q = {"query_id": f"VQ-{len(log) + 1:05d}", "task": task, "round": round_no, "mode": "normal", "fn": fn,
         "args": args or {}, "rows_sha256": sha(rows), "efm_sha256": model.efm["efm_sha256"]}
    with open(_log_path(job), "a", encoding="utf-8", newline="\n") as f:
        f.write(canon_json(q) + "\n")
    job.audit("pg_verify", who=task, fn=fn, query_id=q["query_id"])
    return {"query_id": q["query_id"], "fn": fn, "args": q["args"], "rows": rows, "truncated": truncated,
            "efm_sha256": q["efm_sha256"]}


def known(job, task, round_no):
    """Query ids this task ran in this round."""
    if hasattr(job, "verify_known"):                 # the Postgres world: verify_queries rows of the round's task
        return job.verify_known(task, round_no)
    return {q["query_id"] for q in log_rows(job) if q["task"] == task and q["round"] == round_no}


def replay(job, query_id):
    """Re-run a stored query; True when the rows are byte-for-byte the same on the current locked model."""
    if hasattr(job, "verify_replay"):                # the Postgres world: pg.efm.verify re-runs it
        return job.verify_replay(query_id)
    q = next((x for x in log_rows(job) if x["query_id"] == query_id), None)
    if q is None:
        return False
    model = current_model(job)
    if q["efm_sha256"] != model.efm["efm_sha256"]:
        return False
    rows, _ = _run(job, model, q["fn"], q["args"], who="code_recheck")
    return sha(rows) == q["rows_sha256"]
