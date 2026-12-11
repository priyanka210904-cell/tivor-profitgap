"""Prescribe P5: the one hand-off the writer, the dashboard and delivery read (stages 9-12 -> steps 12, 12b, 14, 15).

    writer_data(conn, job_id)            what the playbook writer (step 12) and the dashboard build (12b) may print
    delivery_readiness(conn, job_id)     whether approval / delivery may go ahead (the build-check wait)
    leave_out_unanswered(conn, job_id)   `buildcheck.expire` (02 §services): leaves out solutions past their wait

Spec: CLAUDE.md §9.2 items 114 (block 1, no selling, no projection), 118 + 121 (block 7 / section 12: client-visible
solutions only; delivery waits for open build checks up to `build_check_wait_hours`, default 24, then delivers
without them and lists them), 120 (no payback, curve or build price for clients, C7 #2), 122 (block 6: shown radar
items only), 132 (block 5b / section 2a: shown impacts only, the data-notes line); 04 §17.1a (s12_none), 10 §3.3
(copy keys), §6.7 (per status), §10 (pipeline placement); 02 §9 sub-steps (A-36).

writer_data only reads, and it filters on its own against the stored statuses (a shown radar row, a shown impact,
a builder's yes), so a part that returns too much never reaches a client output. Nothing here writes text or
figures: every figure arrives as a display string made by code in the part that owns it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from pg.audit import append
from pg.core.errors import TivorError
from pg.core.registry import load_yaml

CLIENT_ROLES = ("viewer",)                     # the client view of tool #112 (anything that is not team or builder)
# Fixed client texts, from registry/copy.yaml (10 §3.3 keys; 05 owns the wording), never coded here.
_COPY = load_yaml("copy.yaml")
BLOCK7_NONE = _COPY["block7_none"]
S12_NONE = _COPY["s12_none"]
QUIET_LINK = _COPY["solutions_quiet_link"]
# Fields a client output never carries (C7 #2; 10 §6.8): the build price, payback, the curve, the builder's card.
CLIENT_FORBIDDEN = frozenset({"payback", "payback_from_curve", "payback_months", "curve", "build", "build_price",
                              "cost_low", "cost_high", "running_monthly", "band", "typical_band", "suggested_weeks",
                              "risks", "team", "estimate", "build_check", "status_label", "left_out_reason",
                              "left_out_label", "created_by_task", "tester_task"})


def client_safe(node: Any) -> Any:
    """Removes every client-forbidden field and every output marked internal, at any depth."""
    if isinstance(node, Mapping):
        return {k: client_safe(v) for k, v in node.items() if k not in CLIENT_FORBIDDEN}
    if isinstance(node, (list, tuple)):
        return [client_safe(v) for v in node if not (isinstance(v, Mapping) and v.get("internal"))]
    return node


# --- block 1: the plan actions (item 114, 107) ------------------------------------------------------------------

def actions(conn, job_id: str, subject_type: str = "solution_action") -> list[dict]:
    """The shown recommendations of one action kind, strongest first (rank 1 first, then strength), each in the
    04 §6.8 order from recommend.view. A blocked, pending or superseded one is never returned."""
    from pg.prescribe.recommend import view

    out = []
    for (rec_id,) in conn.execute(
            """SELECT id::text FROM recommendations WHERE job_id = %s AND subject_type = %s AND status = 'shown'
               ORDER BY rank NULLS LAST, CASE strength WHEN 'strong' THEN 0 WHEN 'moderate' THEN 1 ELSE 2 END,
                        created_at, id""", (job_id, subject_type)).fetchall():
        try:
            block = view(conn, rec_id, options=[])
        except TivorError:                        # moved since it was listed: not shown
            continue
        if block.get("status") == "shown":
            out.append(block)
    return out


# --- block 7 / section 12: confirmed solutions only (items 118, 121) -------------------------------------------

def visible_solutions(conn, job_id: str) -> list[str]:
    """The job's current solutions a builder said yes to, in tab order."""
    from pg.prescribe import solutions as sol
    return [sid for sid in sol._rows(conn, job_id) if sol.solution_client_visible(conn, sid)]


def _solution_views(conn, job_id: str) -> list[dict]:
    from pg.prescribe import solutions as sol
    out = []
    for sid in visible_solutions(conn, job_id):
        view = sol.get_solution(conn, sid, viewer_roles=CLIENT_ROLES)
        if view.get("client_visible") is not True:
            continue
        out.append(client_safe(view))
    return out


# --- block 6 / block 5b / section 2a: shown items only ----------------------------------------------------------

def _radar_block(conn, job_id: str) -> dict:
    from pg.prescribe import radar
    step = conn.execute(
        """SELECT status::text, skip_reason FROM job_steps WHERE job_id = %s AND step_no = 10 AND sub_step = 'a'
             AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    if step and step[0] == "skipped":
        return {"include": False, "reason": step[1] or "radar_off", "items": []}
    shown = {r[0] for r in conn.execute(
        "SELECT candidate_id FROM radar_items WHERE job_id = %s AND status = 'shown'", (job_id,)).fetchall()}
    items = [client_safe(i) for i in radar.list_items(conn, job_id, include_proposed=False)
             if i.get("candidate_id") in shown]
    return {"include": bool(items), "reason": None if items else "no_items", "items": items}


def _shown_impacts(conn, job_id: str) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT id::text FROM forecast_impacts WHERE job_id = %s AND status = 'shown'", (job_id,)).fetchall()}


def _only_shown(block: dict, shown: set[str]) -> dict:
    out = dict(block)
    out["impacts"] = [i for i in block.get("impacts") or [] if i.get("impact_id") in shown]
    return client_safe(out)


# --- the hand-off ---------------------------------------------------------------------------------------------

def writer_data(conn, job_id: str, *, turnaround: Mapping[str, Any] | None = None) -> dict:
    """Everything Prescribe gives the writer (step 12) and the dashboard build (12b), shown / confirmed items only:

    block1_actions    the Solution panel's plan: shown `solution_action` recommendations, strongest first, plus the
                      quiet link (code's text; no selling, no projection in block 1)
    playbook_actions  the same for `playbook_action` (playbook section 1's plan)
    block5b, section2a  What's coming, shown impacts only (or left out with the data-notes line)
    block6_radar      the shown radar items (left out when 10a was skipped)
    block7_solutions  client-visible solutions in the client view (no build price, payback or curve)
    section12         the same solutions for the playbook, or the `s12_none` line
    data_notes        lines for block 8
    placeholders      when `turnaround` = {inputs, is_synthetic, main_finding, solutions?, levers?, benchmarks?,
                      main_metric_ref?} is passed: impact.placeholders(...) with cost-of-waiting for client-visible
                      solutions only; else None (the writer passes its own inputs)."""
    from pg.prescribe import impact, whats_coming_view as wcv

    shown_impacts = _shown_impacts(conn, job_id)
    sols = _solution_views(conn, job_id)
    notes = [n for n in [wcv.data_note(conn, job_id)] if n]
    placeholders = None
    if turnaround is not None:
        visible = set(visible_solutions(conn, job_id))
        args = dict(turnaround)
        args["solutions"] = [s for s in args.get("solutions") or () if s.get("solution_id") in visible]
        inputs = args.pop("inputs")
        placeholders = impact.placeholders(inputs, **args)
    return {
        "job_id": job_id,
        "block1_actions": actions(conn, job_id, "solution_action"),
        "block1_quiet_link": QUIET_LINK if sols else None,
        "playbook_actions": actions(conn, job_id, "playbook_action"),
        "block5b": _only_shown(wcv.block_5b(conn, job_id), shown_impacts),
        "section2a": _only_shown(wcv.section_2a(conn, job_id), shown_impacts),
        "block6_radar": _radar_block(conn, job_id),
        "block7_solutions": {"include": bool(sols), "solutions": sols, "none_line": None if sols else BLOCK7_NONE},
        "section12": {"include": bool(sols), "solutions": sols, "none_line": None if sols else S12_NONE},
        "data_notes": notes,
        "placeholders": placeholders,
    }


# --- delivery: the build-check wait (item 121; A-36) ------------------------------------------------------------

def _plain_time(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).strftime("%d %b %Y %H:%M UTC")


def _checks(conn, job_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT b.id::text, b.solution_id::text, b.status, b.opened_at, b.wait_until, s.name_enc, s.left_out_reason
           FROM build_checks b JOIN solutions s ON s.id = b.solution_id
           WHERE b.job_id = %s AND s.status <> 'superseded'
             AND (b.status IN ('waiting', 'expired') OR s.left_out_reason = 'no_answer_in_time')
           ORDER BY s.ordinal, b.opened_at, b.id""", (job_id,)).fetchall()
    return [{"build_check_id": r[0], "solution_id": r[1], "status": r[2], "opened_at": r[3], "wait_until": r[4],
             "name": bytes(r[5]).decode("utf-8", "replace") if r[5] is not None else None, "left_out": r[6]}
            for r in rows]


def _now(conn, now: datetime | None) -> datetime:
    return now if now is not None else conn.execute("SELECT now()").fetchone()[0]


def _item(c: dict) -> dict:
    return {"build_check_id": c["build_check_id"], "solution_id": c["solution_id"], "name": c["name"],
            "opened_at": c["opened_at"].isoformat(),
            "wait_until": c["wait_until"].isoformat() if c["wait_until"] else None}


def delivery_readiness(conn, job_id: str, *, now: datetime | None = None) -> dict:
    """{ready, waiting_for, deliver_without, reason}. A build check still waiting and younger than its
    `wait_until` (opened + build_check_wait_hours from the job's snapshot; NULL = the "wait" setting, no limit)
    holds approval and delivery; one past its wait, or already left out, is delivered without and listed. Answered
    checks hold nothing. Read-only: `leave_out_unanswered` records the leaving out."""
    at = _now(conn, now)
    waiting, without = [], []
    for c in _checks(conn, job_id):
        if c["status"] == "waiting" and (c["wait_until"] is None or at < c["wait_until"]):
            waiting.append(c)
        else:
            without.append(c)
    if waiting:
        n = len(waiting)
        limits = [c["wait_until"] for c in waiting]
        up_to = "no time limit" if any(t is None for t in limits) else _plain_time(max(limits))
        reason = f"Waiting for Tivor engineering on {n} solution{'s' if n != 1 else ''} (up to {up_to})."
    elif without:
        n = len(without)
        reason = (f"Ready. {n} solution{'s' if n != 1 else ''} left out: no answer from Tivor engineering in time "
                  "(listed on the sign-off list).")
    else:
        reason = "Ready. No build check is waiting."
    return {"ready": not waiting, "waiting_for": [_item(c) for c in waiting],
            "deliver_without": [_item(c) for c in without], "reason": reason}


def leave_out_unanswered(conn, job_id: str, *, now: datetime | None = None) -> list[str]:
    """`buildcheck.expire`: each check still waiting past its wait_until becomes `expired` and its solution gets
    left_out_reason `no_answer_in_time` (it stays not client-visible; a later answer is recorded and reaches the
    board, but changes this job only after a send-back to step 12). Returns the solution ids left out; audited."""
    at = _now(conn, now)
    gone = []
    for c in _checks(conn, job_id):
        if c["status"] != "waiting" or c["wait_until"] is None or at < c["wait_until"]:
            continue
        conn.execute("UPDATE build_checks SET status = 'expired' WHERE id = %s AND status = 'waiting'",
                     (c["build_check_id"],))
        conn.execute("""UPDATE solutions SET left_out_reason = 'no_answer_in_time'
                        WHERE id = %s AND client_visible = false""", (c["solution_id"],))
        gone.append(c["solution_id"])
    if gone:
        client = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        append(conn, actor_kind="code", channel="code", action="buildcheck.expire", outcome="ok", job_id=job_id,
               client_id=client, reason=f"{len(gone)} solution(s) left out: no build-check answer in time")
    return gone


# --- sign-off list groups (04 §16 groups 12, 15, 16) ------------------------------------------------------------

_STATUS_TEXT = {"draft": "Being checked", "tested": "Being checked", "confirmed": "Shown", "shown": "Shown"}


def signoff_group12(conn, job_id: str) -> list[dict]:
    """Group 12 "Tivor solutions shown and not shown" (10 §6.7, §10): every current solution with its status and,
    when not shown, the reason; the time a waiting one will be left out; a builder answer after the wait ended.
    (A builder answer against the AI's recommendation is in the decisions-against-recommendation lines.)"""
    from pg.prescribe import solutions as sol

    out = []
    for sid in sol._rows(conn, job_id):
        row = conn.execute(
            """SELECT s.name_enc, s.status, s.left_out_reason, s.pattern_id, b.status, b.answer, b.wait_until,
                      b.answered_at, b.reason_enc, b.opened_at
               FROM solutions s LEFT JOIN build_checks b ON b.solution_id = s.id WHERE s.id = %s""",
            (sid,)).fetchone()
        name_b, status, left, pattern, b_status, answer, until, answered_at, why, opened = row
        name = bytes(name_b).decode("utf-8", "replace") if name_b is not None else "The plan without software"
        reason_txt = bytes(why).decode("utf-8", "replace") if why is not None else ""
        if left == "no_answer_in_time":
            hours = round((until - opened).total_seconds() / 3600) if until and opened else None
            text = "Not shown: no answer in time." if hours is None else \
                f"Not shown: no answer within {hours} hours."
            if answer is not None and answered_at is not None and until is not None and answered_at > until:
                text += f" A builder answer arrived after the wait ended ({_plain_time(answered_at)})."
        elif status == "not_now" or answer == "not_now":
            text = "Not shown: Tivor engineering said not now." + (f" Reason: {reason_txt}" if reason_txt else "")
        elif left == "manual_only" or pattern is None:
            text = "No software suggested for this problem."
        elif left == "not_tested":
            text = "Not shown: it did not pass its check."
        elif status == "waiting_build_check" or b_status == "waiting":
            text = "Waiting for Tivor engineering, " + (f"up to {_plain_time(until)}; then it is left out."
                                                        if until else "with no time limit.")
        else:
            text = _STATUS_TEXT.get(status, status) + "."
        out.append({"group": "solutions", "text": f"{name}: {text}",
                    "detail": {"solution_id": sid, "status": status, "left_out_reason": left,
                               "answer": answer, "wait_until": until.isoformat() if until else None}})
    return out


def signoff_group15(conn, job_id: str) -> list[dict]:
    """Group 15 "Radar items": the shown items with their number and proof, the candidates left out, or the radar
    switched off / left out by a person."""
    from pg.prescribe import radar

    step = conn.execute(
        """SELECT status::text, skip_reason FROM job_steps WHERE job_id = %s AND step_no = 10 AND sub_step = 'a'
             AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    if step and step[0] == "skipped":
        word = "Radar left out by a person." if step[1] == "skip_radar" else "Radar switched off."
        return [{"group": "radar", "text": word}]
    out = []
    for i in radar.list_items(conn, job_id, include_proposed=False):
        proof = ", ".join(p.get("display") or "" for p in i.get("proof") or [] if p.get("display"))
        out.append({"group": "radar", "text": f"Also worth your attention {i.get('order')}: {i.get('headline')}"
                                              + (f" (proof: {proof})." if proof else ".")})
    (left,) = conn.execute("""SELECT count(*) FROM radar_items WHERE job_id = %s AND status <> 'shown'""",
                           (job_id,)).fetchone()
    if left:
        out.append({"group": "radar", "text": f"{left} radar candidate(s) were left out."})
    return out


def signoff_group16_items(conn, job_id: str) -> list[dict]:
    """Group 16 "What's coming" as list lines, from whats_coming_view.signoff_group16."""
    from pg.prescribe import whats_coming_view as wcv

    g = wcv.signoff_group16(conn, job_id)
    lines = []
    if g.get("mode") == "off":
        lines.append("What's coming was switched off for this job.")
    for i in g.get("shown") or []:
        lines.append(f"What's coming shows \"{i.get('title')}\" ({i.get('how_likely')}).")
    for i in g.get("held_back") or []:
        lines.append(f"What's coming held back \"{i.get('title')}\": {i.get('reason_text')}")
    for c in g.get("cant_forecast") or []:
        lines.append(f"Can't forecast {c.get('label')}: {c.get('reason_text')}")
    for e in g.get("stated_events_kept_out") or []:
        lines.append(f"A stated event was kept out of the forecast: {e.get('label')} ({e.get('date')}).")
    for e in g.get("known_events_added") or []:
        if e.get("in_main_forecast"):
            lines.append(f"Known event added: {e.get('label')} ({e.get('date')}), by {e.get('who')} "
                         f"on {e.get('when')}.")
    for d in g.get("decisions") or []:
        lines.append(f"A person chose to {str(d.get('kind')).replace('_', ' ')} ({d.get('who')}, {d.get('when')}).")
    return [{"group": "whats_coming", "text": t} for t in lines]
