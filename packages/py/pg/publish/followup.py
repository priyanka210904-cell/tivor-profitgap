"""After delivery: the `followup_plan` AI task (04 step 15 "Follow-up plan"; §6.7a.5; 11-PROACTIVE §7).

    inputs_text(conn, job)          what the planner is served: the follow-up rules served (cadence from the job's
                                    settings), the dated playbook actions, the radar items shown, the forecast
                                    thresholds served (none yet), and the delivery facts. No dates, no figures.
    post_plan(conn, job_id)         one `followup_plan` task (standard, followup_plan.v1, pg_submit_followup_plan #123)
    followup_pass(conn)             for every delivered job: post the plan if there is none, again after a refused
                                    plan (3 tries), then tell the job owner what is missing. Never holds delivery.

Code computes every due date and checks coverage when the plan is submitted (pg.prescribe.followups
.handle_followup_plan); no AI types a date. There is no separate AI tester (default, owner can change): every
follow-up goes to a person (owner or admin), who marks it done or snoozes it.
"""

from __future__ import annotations

import json

from pg.audit import append

PLAN = dict(kind="followup_plan", role_class="worker", prompt_id="followup_plan", prompt_version="v1",
            schema_id="followup_plan", schema_version="v1", priority=400)
TRIES = 3                      # followup_rules.yaml plan_task.tries


def inputs_text(conn, job: dict) -> str:
    from pg.prescribe import followups as F

    doc, where = F.rules()
    cadence = F._cadence(conn, job["id"])
    served = []
    for r in doc.get("rules") or []:
        if r.get("made_by") != "plan" or not r.get("enabled", True):
            continue
        if r.get("kind") == "checkin" and int((r.get("due") or {}).get("plus_days", -1)) not in cadence:
            continue
        served.append({"rule_id": r["id"], "kind": r["kind"], "source": r.get("source"),
                       "owner_role": r.get("owner_role"), "default_text": r.get("default_text")})
    efm = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job["id"],)).fetchone()
    actions = F._dated_actions(conn, job["id"], efm[0] if efm else None)
    radar = [r[0] for r in conn.execute("SELECT id::text FROM radar_items WHERE job_id = %s AND status = 'shown'",
                                        (job["id"],)).fetchall()]
    body = {
        "rules_served": served, "rules_source": where,
        "dated_playbook_actions": [{"action_id": a, "by": f"{{{{tg:{a}.by}}}}"} for a in sorted(actions)],
        "radar_items_shown": radar,
        "forecast_thresholds_served": [],
        "delivery": {"job": job["code"], "note": "Delivered. Code sets every due date; you never type one."},
    }
    return json.dumps(body, sort_keys=True, ensure_ascii=False, indent=1)


def post_plan(conn, job_id: str) -> str:
    from services.orchestrator.models import tier_for
    from services.orchestrator.queue import post_task
    from services.orchestrator.queue.slices import add_slice

    job = dict(zip(("id", "code", "client_id"), conn.execute(
        "SELECT id::text, code, client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()))
    sid = add_slice(conn, job_id=job_id, kind="fact_sheet", route="rendered_text",
                    content=inputs_text(conn, job))
    tid = post_task(conn, job_id=job_id, step_no=15, input_slice_ids=[sid], model_tier=tier_for("followup_plan"),
                    independence_group=f"{job_id}/followup_plan", **PLAN)
    append(conn, actor_kind="code", channel="code", action="followup.plan_posted", outcome="ok", job_id=job_id,
           client_id=job["client_id"], reason=f"task {tid}")
    return tid


def followup_pass(conn) -> list[dict]:
    """One pass over delivered jobs (the orchestrator loop calls it outside any job's tick)."""
    out = []
    jobs = conn.execute("""SELECT j.id::text, j.code, j.owner_id::text, j.client_id::text FROM jobs j
                           JOIN job_steps s ON s.job_id = j.id AND s.step_no = 15 AND s.sub_step IS NULL
                             AND s.file_id IS NULL AND s.area_key IS NULL
                           WHERE j.status = 'delivered' AND s.status = 'passed'""").fetchall()
    for job_id, code, owner, client_id in jobs:
        tasks = conn.execute("""SELECT status::text FROM tasks WHERE job_id = %s AND kind = 'followup_plan'""",
                             (job_id,)).fetchall()
        states = [t[0] for t in tasks]
        if any(s in ("queued", "claimed", "submitted", "accepted") for s in states):
            continue
        if len(states) < TRIES:
            out.append({"job_id": job_id, "posted": post_plan(conn, job_id)})
            continue
        if conn.execute("""SELECT 1 FROM notifications WHERE job_id = %s AND kind = 'heads_up'
                           AND text LIKE 'The follow-up plan%%'""", (job_id,)).fetchone():
            continue
        reasons = conn.execute("""SELECT s.reasons FROM submissions s JOIN tasks t ON t.id = s.task_id
                                  WHERE t.job_id = %s AND t.kind = 'followup_plan' AND s.verdict = 'rejected'
                                  ORDER BY s.received_at DESC LIMIT 1""", (job_id,)).fetchone()
        missing = "; ".join(str(r.get("message") or r.get("problem") or r) if isinstance(r, dict) else str(r)
                            for r in (reasons[0] if reasons else [])[:5]) or "no plan passed code's checks"
        conn.execute("INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, %s, 'heads_up', %s)",
                     (owner, job_id, f"The follow-up plan for job {code} was refused {TRIES} times, so no follow-ups "
                                     f"were made. What is missing: {missing[:400]}"))
        append(conn, actor_kind="code", channel="code", action="followup.plan_stopped", outcome="ok", job_id=job_id,
               client_id=client_id, reason=f"{TRIES} tries refused")
        out.append({"job_id": job_id, "told_owner": True})
    return out
