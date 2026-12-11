"""Why is a job not moving? One plain answer per job, from the database (no guessing).

    python app.py why                 every active job
    python app.py why <job id or code>

For each job: the first step that is not done, what it is waiting for, and what a person can do about it:
- AI work on the queue: which task, for which AI, how long it has waited, who could take it, and the last reasons
  the server refused a claim for it (from the audit log), with the fix in plain words;
- a person's decision: what is asked and where to answer it;
- a part that is not built yet, or a step that stopped (escalated) with its note.
It also says when nothing is running that would move the job: no orchestrator ticking, no MCP connection used.
"""

from __future__ import annotations

import sys

from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.queue.claim import presence_rule, working_hours_enforced

FIX = {
    "REFUSED_PRESENCE": "the person must be present (PRESENCE_RULE=human_signal) or inside working hours "
                        "(WORKING_HOURS). Open Tivor or press 'I'm here', or set PRESENCE_RULE=session in .env.",
    "REFUSED_PREFER_OTHER_PERSON": "a colleague gets the first chance at a check. It opens to the same person when "
                                   "the window ends, or at once when no colleague is online.",
    "REFUSED_SAME_SESSION": "a check must run in a fresh chat: start a new chat (or sub-agent) and claim it there.",
    "REFUSED_WRONG_AI": "the job runs on another AI than the one that tried.",
    "NOT_MEMBER": "the person is not on this client's team: an admin adds them (Settings > Team).",
    "REFUSED_MAKER_CHECKER": "the job's reviewer cannot do its own work; an analyst takes it.",
    "REFUSED_PLAN": "a real client needs a verified business seat; synthetic clients work on any plan.",
    "REFUSED_LEASE_CAP": "the person holds too much work at once: finish or release some.",
    "REFUSED_BUDGET": "the person's monthly AI hours are used: an admin raises the budget.",
    "REFUSED_SAME_ROUTE": "the check was offered the same view the work used; a person looks.",
    "REFUSED_STAGE_LOCKED": "the analysis input gate does not pass this model version yet (see step 10's note).",
    "JOB_BUSY": "the job already has its maximum AI work running.",
}
PERSON_WORDS = {
    "2": "Confirm what we'll look at (scope), which also says all the files are in: web Job page, or "
         "pg_scope_confirm_prepare in Claude.",
    "5": "Confirm a new file layout (reading plan) once it is read and checked: web Job page, or "
         "pg_recipe_confirm_prepare in Claude; or decide a file that failed its checks (send back, leave out, or mark "
         "it couldn't verify).",
    "7": "Answer the label questions (pg_questions / pg_answer_prepare in Claude, or the Questions page).",
    "10": "A Reviewer who is not the job owner releases the locked numbers for analysis "
          "(python app.py release <job>), and confirms anything the analysis gate lists.",
}


def _job_id(conn, ref: str) -> str | None:
    row = conn.execute("SELECT id::text FROM jobs WHERE id::text = %s OR code = %s", (ref, ref)).fetchone()
    return row[0] if row else None


def explain(conn, job_id: str) -> list[str]:
    job = conn.execute("SELECT code, status::text, ai_vendor::text, clock_started_at, files_complete_at FROM jobs "
                       "WHERE id = %s", (job_id,)).fetchone()
    code, status, vendor, clock, files_in = job
    out = [f"Job {code} ({job_id}): {status}, AI {vendor or 'not chosen'}"]
    if files_in is None:
        out.append("  Waiting for the job owner to say all the files are in (\"That's all the files\").")
    st = engine.status(conn, job_id)
    steps = {s["step"]: s for s in st["steps"]}
    open_step = next((s for s in st["steps"] if s["status"] not in ("passed", "passed_marked", "skipped")), None)
    if open_step is None:
        out.append("  Every step is done.")
        return out
    key = open_step["step"]
    row = conn.execute("""SELECT escalation_note FROM job_steps WHERE job_id = %s AND step_no = %s
                            AND sub_step IS NOT DISTINCT FROM %s AND file_id IS NULL AND area_key IS NULL""",
                       (job_id, *engine.split_key(key))).fetchone()
    note = (row[0] if row else None) or ""
    out.append(f"  First open step: {key} ({open_step['status']}, try {open_step['attempt']} of "
               f"{open_step['max_attempts']}){': ' + note if note else ''}")
    for b in st["blocked"]:
        out.append(f"  Blocked at {b['step']}{' (file ' + b['file_id'][:8] + ')' if b.get('file_id') else ''}: "
                   f"{b['why']}")
    for f in conn.execute("""SELECT step_no, file_id::text, status::text, escalation_note FROM job_steps
                             WHERE job_id = %s AND file_id IS NOT NULL AND status::text NOT IN
                               ('passed','passed_marked','skipped','excluded','excluded_unproven','locked')
                             ORDER BY step_no, file_id""", (job_id,)):
        out.append(f"  Step {f[0]} file {f[1][:8]}: {f[2]}{' - ' + f[3] if f[3] else ''}")

    tasks = conn.execute(
        """SELECT t.id::text, t.kind, t.step_no, t.vendor_required::text, t.role_class,
                  floor(extract(epoch FROM now() - t.created_at) / 60)::int,
                  t.person_exclusive_until > now() AND t.person_exclusive_until <> 'infinity'
           FROM tasks t WHERE t.job_id = %s AND t.status = 'queued' ORDER BY t.priority DESC, t.created_at""",
        (job_id,)).fetchall()
    for tid, kind, step_no, ai, role, age, window in tasks:
        out.append(f"  AI work waiting: {kind} (step {step_no}, {role}, for {ai}), {age} min on the queue"
                   + (", a colleague's first-chance window is open" if window else ""))
        for reason, n in conn.execute(
                """SELECT reason, count(*) FROM audit_events WHERE task_id = %s AND action = 'tool.pg_task_claim'
                     AND outcome = 'refused' GROUP BY reason ORDER BY count(*) DESC""", (tid,)):
            out.append(f"    refused {n} time(s): {reason} - {FIX.get(reason, 'see the audit log')}")
    held = conn.execute("""SELECT t.kind, u.email, floor(extract(epoch FROM now() - l.claimed_at) / 60)::int
                           FROM leases l JOIN tasks t ON t.id = l.task_id JOIN users u ON u.id = l.user_id
                           WHERE t.job_id = %s AND l.ended_at IS NULL""", (job_id,)).fetchall()
    for kind, email, age in held:
        out.append(f"  AI work in progress: {kind}, claimed by {email} {age} min ago (not submitted yet)")
    needs_person = open_step["status"] in ("waiting_person", "escalated") or "released" in note \
        or "person" in note.lower()
    if needs_person and not tasks and not held:
        out.append(f"  A person is needed: {PERSON_WORDS.get(key, 'see the Job page, What we need from you')}")
    if open_step["status"] == "ready" and not tasks and not held and any(b["why"] == "not built yet" and
                                                                          b["step"] == key for b in st["blocked"]):
        out.append("  This step is not built yet, so the job cannot go past it.")
    if tasks:
        online = conn.execute("""SELECT count(*) FROM work_sessions WHERE vendor = %s::vendor_t
                                   AND expires_at > now() AND last_used_at > now() - interval '15 minutes'""",
                              (tasks[0][3],)).fetchone()[0]
        if not online:
            out.append(f"  Nobody's {tasks[0][3]} is connected and working right now: open Claude Code where "
                       "Tivor is added and say 'pick up my Tivor work'.")
    return out


def environment(conn) -> list[str]:
    tick = conn.execute("SELECT max(at) FROM audit_events WHERE actor_kind = 'code'").fetchone()[0]
    sessions = conn.execute("SELECT max(last_used_at) FROM work_sessions").fetchone()[0]
    return [f"Rules: PRESENCE_RULE={presence_rule()}, WORKING_HOURS={'on' if working_hours_enforced() else 'off'}",
            f"Last engine action: {tick or 'never'} (the orchestrator must run: python app.py orchestrator, "
            "or python app.py live)",
            f"Last AI session used: {sessions or 'never'} (MCP server: python app.py mcp)"]


def main(argv: list[str]) -> int:
    with connect() as conn:
        for line in environment(conn):
            print(line)
        if argv:
            job = _job_id(conn, argv[0])
            if job is None:
                print(f"No job {argv[0]!r}.")
                return 1
            jobs = [job]
        else:
            jobs = [r[0] for r in conn.execute("SELECT id::text FROM jobs WHERE status = ANY(%s::job_status_t[]) "
                                               "ORDER BY created_at", (list(engine.ACTIVE_JOB),))]
        if not jobs:
            print("No active jobs.")
        for job in jobs:
            print()
            for line in explain(conn, job):
                print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
