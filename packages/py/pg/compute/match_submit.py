"""Sub-step 8a's owner checks on `pg_submit_match_proposals` (tool #136; 8a.6; spec C7 #29 §3, §5).

Called by the submit pipeline (services/mcp/submit.py) after its own checks (schema, session, lease, canaries, the
route served, the model deny list, the numeral scan on 8a's prose). This adds what only step 8a knows:

- every item names a payment this task was served, once; ids it cites must be ids it was served (`SCHEMA`);
- code's tie check of every item (pg.compute.match_check) against the locked step-8 output;
- every item is stored (match_proposals), refused ones included, and audited (S4).

One refused proposal refuses the whole submission (owner decision D2 (a)): the feedback names only each refused
proposal's id and reason code, never the right amount or the right invoices (W7).
"""

from __future__ import annotations

import json
from typing import Any

from pg.compute.match_check import check, load_book
from pg.compute.match_db import record_submission
from pg.core.errors import TivorError


def _served(conn, task_id: str) -> tuple[list[str], set[str]]:
    """The payments and every record id this task was served (its match_candidates slices)."""
    from services.orchestrator.queue.slices import read_slice
    ids = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (task_id,)).fetchone()[0]
    payments: list[str] = []
    served: set[str] = set()
    for sid in ids:
        meta, content = read_slice(conn, sid)
        if meta["kind"] != "match_candidates" or meta["image"]:
            continue
        body = json.loads(content)
        payments += [p["record_id"] for p in body["payments"]]
        served |= {x["record_id"] for k in ("payments", "invoices", "deductions") for x in body[k]}
    return payments, served


def _efm_version(job_dir) -> int:
    versions = sorted(int(p.name[1:]) for p in (job_dir / "step8" / "efm").glob("v*") if p.name[1:].isdigit())
    if not versions:
        raise TivorError("invalid", "INPUTS_NOT_READY", "Step 8 has built no model version yet.",
                         "Nothing to retry now: this task should not exist yet.")
    return versions[-1]


def handle_match_proposals(conn, ctx) -> dict[str, Any] | None:
    from pg.efm.verify import job_dir_of
    task, payload = ctx.task, ctx.payload
    if task["kind"] != "match_propose":
        raise TivorError("invalid", "SCHEMA", "Only match_propose work is submitted with this tool.",
                         "Use the submit tool your brief names.")
    payments, served = _served(conn, task["id"])
    if not payments:
        raise TivorError("invalid", "INPUTS_NOT_READY", "This task served no payments.",
                         "Tell an admin: the task has no inputs.")
    named = [it["receipt_id"] for it in payload["items"]]
    problems = []
    if sorted(set(named)) != sorted(set(payments)) or len(named) != len(set(named)):
        missing = sorted(set(payments) - set(named))
        extra = sorted(set(named) - set(payments))
        twice = sorted({r for r in named if named.count(r) > 1})
        problems = ([f"items: no item for {', '.join(missing)}"] if missing else []) + \
                   ([f"items: not served to this task: {', '.join(extra)}"] if extra else []) + \
                   ([f"items: more than one item for {', '.join(twice)}"] if twice else [])
        raise TivorError("invalid", "SCHEMA", "Give exactly one item for every payment served, and no other.",
                         "Fix the items and submit again.", details={"problems": problems})
    job_dir = job_dir_of(conn, str(task["job_id"]))
    out = check(load_book(job_dir), payload["items"], served=served)
    rows = record_submission(conn, task, payload, out, _efm_version(job_dir), user_id=ctx.caller.user_id)
    if not out["passed"]:
        refused = [{"proposal_id": r["proposal_id"], "receipt_id": r["receipt_id"], "reason": r["reason"]}
                   for r in out["refused"]]
        # one free re-ask in the same session (owner, 2026-12-09), as steps 2-4 have: the proposals that did not tie
        # are fixed there, instead of a whole new try; a second refusal stands (the reason is in details)
        raise TivorError("invalid", "SCHEMA",
                         f"{len(refused)} proposal(s) were refused, so the whole submission is refused.",
                         "Look at each refused proposal again against the records served; code reads every amount.",
                         details={"refused": refused, "reason": refused[0]["reason"], "reaskable": True})
    return {"proposals": [{"proposal_id": r["proposal_id"], "receipt_id": r["receipt_id"], "status": r["status"]}
                          for r in rows]}
