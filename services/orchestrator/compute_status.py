"""`compute.status` (02 §19; 03 tool #41 pg_compute_status): step 8's checks, the owner-approved headline figures with
their trust labels, matching and the questions it raised. One implementation for both callers (U7): the web route
GET /api/jobs/{job_id}/compute (the console's file job) and the MCP tool pg_compute_status (a database job, whose
step-8 outputs are still the job's files, pg.efm.verify.job_dir_of).

    view(job_dir, status, stand_ins=None)   # status = step 8's row status (passed, escalated, stale, ...)
    for_job(conn, job_id)                   # the database job: its step-8 row and its files

Read-only: it never runs or changes a step. Figures are code's display strings (pg.core.format); a figure from before
the latest answer is never shown as current (item 93: `stale`).
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from pg.core.format import fmt
from pg.core.registry import settings

SHOWN = {"passed", "passed_marked", "escalated"}        # a step-8 row whose files are its latest try's outcome


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


STALE_TEXT = "Out of date: an answer changed the sorting, so run the steps again to work the figures out again."
WORKING_TEXT = "Being worked out now: the figures show here once both calculations agree and the check is done."
STEP8_TEXT = {
    "passed": "Every figure was worked out twice, separately, and the two results agree to the cent.",
    "escalated": "Stopped: the two results do not agree, or a check failed. A person must look at it.",
    "locked": "Waits for every bank line to be sorted.",
}
CHECK8_TEXT = {
    "inputs_unchanged": "The locked numbers and the sorting are exactly the ones checked before.",
    "engines_byte_equal": "Both separate calculations give exactly the same result.",
    "x01_categories_equal_money_out": "Money out, added up by category, equals the total money out.",
    "x04_sources_equal_uses": "Where the money came from equals where it went.",
    "x05_closing_equals_next_opening": "Each year's closing cash equals the next year's opening cash.",
    "all_blocking_xtests_pass": "Every check that must pass did pass.",
    "tester_submission_accepted": "A separate check, done a different way, was complete and valid.",
    "tester_recomputations_match": "That separate check worked out the headline figures again and got the same.",
    "efm_hash_written": "The numbers are locked and fingerprinted, so any later change would show.",
}
TRUST = {  # U5: trust in words, never percentages
    "verified": "✓ Fully checked: two sources agree",
    "single_source": "✓ Checked: one source",
    "derived": "✓ Worked out from checked figures",
    "assumption": "! Assumption: needs a look",
}
XTEST_TEXT = {  # what each check that can raise a question looks at (04 §10.5), in plain words
    "X-06": "Interest paid compared with what the borrowing would cost: a person should confirm the borrowing.",
    "X-07": "Interest paid dropped sharply: a person should confirm why.",
    "X-08": "Two related figures moved apart by more than the allowed share.",
    "X-09": "Fewer customer receipts matched to invoices than expected.",
    "X-11": "The figures could not be compared with the profit and loss or trial balance.",
    "X-17": "A receipt, payment or invoice mentions a warning word and needs a person's answer.",
}


def view(jd: Path, status: str, stand_ins: str | None = None) -> dict:
    """`compute.status` (02 §19): step 8's checks, the owner-approved headline figures, matching, questions."""
    from pg.compute.registry import load_metrics
    out = jd / "step8"
    if status == "stale":       # item 93: never show figures worked out before the latest answer as current
        return {"ran": False, "status": "stale", "status_text": STALE_TEXT}
    if status not in SHOWN or not (out / "gate.json").exists():
        text = WORKING_TEXT if status in ("ready", "retrying", "working", "waiting_ai", "testing", "gating")             else STEP8_TEXT["locked"]
        return {"ran": False, "status": status, "status_text": text}
    gate = _read(out / "gate.json")
    if gate["status"] != "passed":
        return {"ran": True, "status": gate["status"], "status_text": STEP8_TEXT.get(gate["status"], gate["status"]),
                "checks": [{"id": k, "ok": ok, "text": CHECK8_TEXT.get(k, k)} for k, ok in gate.get("checks", {}).items()],
                "problems": gate.get("problems", [])}
    efm = _read(out / "efm" / f"v{gate['efm_version']}" / "efm.json")
    reg = load_metrics()
    figs = {(m["id"], m["period"]): m for m in efm["metrics"]}
    periods = [p for p in efm["periods"] if "Q" not in p and not p.startswith("M")] + ["ALL"]  # years and ALL;
    # quarters and months (M<yyyy>-<mm>, §9.3) stay in the model
    currency = efm["currency"]

    def cell(mid: str, period: str) -> dict:
        m, md = figs[(mid, period)], reg.metrics[mid].raw
        if m["status"] == "not_measurable":
            return {"display": "Not measurable", "trust": f"Not measurable: {md.get('if_missing') or m['reason']}"}
        kw = {}
        if md["display"] == "pct":
            kw = {"precision": int(md.get("display_precision", 1)), "sign": bool(md.get("display_sign", False))}
        return {"display": fmt(Decimal(m["value"]), md["display"], currency=currency, **kw),
                "trust": TRUST.get(m["status"], m["status"])}

    headline = [{"id": mid, "name": reg.metrics[mid].raw["display_name"], "cells": {p: cell(mid, p) for p in periods}}
                for mid in settings()["compute_test"]["headline_metrics"]]
    m = efm["tables"]["matching"]
    questions = [{"text": XTEST_TEXT.get(x["id"], "A check needs a person's answer."), "period": x["period"]}
                 for x in _read(out / "xtest_questions.json")]
    questions += [{"text": q["text_tpl"], "period": "ALL"} for q in _read(out / "matching_questions.json")]
    return {
        "ran": True, "status": "passed", "status_text": STEP8_TEXT["passed"],
        "checks": [{"id": k, "ok": ok, "text": CHECK8_TEXT.get(k, k)} for k, ok in gate["checks"].items()],
        "both_agree": _read(out / "compare.json")["engines_equal"],
        "version": str(gate["efm_version"]), "fingerprint": efm["efm_sha256"][:12],
        "periods": periods, "headline": headline,
        "matching": {"matched": str(m["matches"]), "exact": str(m["by_pass"]["exact"]),
                     "within_tolerance": str(m["by_pass"]["tolerance"]), "part_payments": str(m["by_pass"]["partial"]),
                     "receipts_not_matched": str(len(m["unmatched_receipts"])), "invoices_open": str(m["open_invoices"]),
                     "cut_off_by_the_limit": str(len(m.get("capped_receipts", [])))},
        "questions": questions,
        **({"stand_ins": stand_ins} if stand_ins else {}),
    }


def for_job(conn, job_id: str) -> dict:
    """The database job's step-8 status (pg_compute_status): its row, then the same view as the web route."""
    from pg.efm.verify import job_dir_of
    row = conn.execute("""SELECT status::text, rerun_reason FROM job_steps WHERE job_id = %s AND step_no = 8
                          AND sub_step IS NULL AND file_id IS NULL""", (job_id,)).fetchone()
    status = row[0] if row else "locked"
    out = view(job_dir_of(conn, job_id), status)
    if row and row[1] and status not in SHOWN:
        out["runs_again_because"] = row[1].replace("_", " ")
    return out
