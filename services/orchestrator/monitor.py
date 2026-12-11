"""The lane monitor (08 Phase 3 "Lane monitor"; 07 §6.3 M4, M5; 02 §10.5; runbook RB-04).

    snap = monitor.snapshot(conn)                  # sessions online per AI, queued work per job, jobs waiting for AI
    fired = monitor.check_alerts(conn, snap)       # M4 / M5 as in-app notifications (never email), each sent once
    monitor.ai_wait_minutes(conn, job_id)          # the job clock's AI-wait total, the open wait included

Definitions (all code, no opinion):
- A session is **online** for an AI when its work session (03 §6.2) was used within `presence_window_minutes` and
  has not expired, and its person shows a presence signal in that window and is inside their working hours: the
  same conditions a claim needs (03 §7.2).
- **Queued** work is tasks with status `queued`; the **oldest wait** is measured from the task's `created_at`.
- **M4**: oldest queued piece of a job waiting more than 30 minutes → the job's owner and reviewer and every admin;
  more than 2 hours → every admin. **M5**: an AI with queued work and nobody online on it, while at least one active
  team member is inside their working hours → every admin.

Every number in the snapshot is a string (CLAUDE.md N3). Notification texts are plain words (05 §3.2).
`job_ids` scopes the job rows and queue counts (tests, or one job); sessions online are always team-wide.
"""

from __future__ import annotations

from typing import Any

from pg.audit import append

AIS = ("claude", "chatgpt")
AI_NAME = {"claude": "Claude", "chatgpt": "ChatGPT"}
M4_MEMBERS_MIN = 30              # 07 §6.3 M4 (default, owner can change)
M4_ADMIN_MIN = 120
WINDOW_DEFAULT = 15              # settings `presence_window_minutes`
ACTIVE = ("waiting_files", "running", "waiting_ai", "waiting_human", "escalated", "in_review", "approved", "shipping")

_IN_HOURS = """CASE WHEN (u.working_hours->>'start')::time <= (u.working_hours->>'end')::time
                    THEN (now() AT TIME ZONE (u.working_hours->>'tz'))::time
                         BETWEEN (u.working_hours->>'start')::time AND (u.working_hours->>'end')::time
                    ELSE (now() AT TIME ZONE (u.working_hours->>'tz'))::time >= (u.working_hours->>'start')::time
                         OR (now() AT TIME ZONE (u.working_hours->>'tz'))::time <= (u.working_hours->>'end')::time END"""


def _window(conn) -> int:
    row = conn.execute("SELECT value FROM settings WHERE key = 'presence_window_minutes'").fetchone()
    try:
        return int(row[0]) if row is not None else WINDOW_DEFAULT
    except (TypeError, ValueError):
        return WINDOW_DEFAULT


def ai_wait_seconds(conn, job_id: str) -> int:
    row = conn.execute(
        """SELECT ai_wait_seconds + CASE WHEN status = 'waiting_ai' AND waiting_ai_since IS NOT NULL
                       THEN greatest(0, floor(extract(epoch FROM now() - waiting_ai_since)))::int ELSE 0 END
           FROM jobs WHERE id = %s""", (job_id,)).fetchone()
    return int(row[0]) if row else 0


def ai_wait_minutes(conn, job_id: str) -> int:
    return ai_wait_seconds(conn, job_id) // 60


def snapshot(conn, job_ids: list[str] | None = None) -> dict:
    window = _window(conn)
    scoped = job_ids is not None
    ids = list(job_ids or [])
    from services.orchestrator.queue.claim import presence_rule, working_hours_enforced

    # "Online" = what a claim needs right now (queue/claim.py check_person): a live work session, plus the human
    # signal only under PRESENCE_RULE=human_signal, plus working hours only when WORKING_HOURS is on.
    signal = ("AND p.last_human_signal_at > now() - make_interval(mins => %s)"
              if presence_rule() == "human_signal" else "AND %s::int IS NOT NULL")
    hours = f"AND {_IN_HOURS}" if working_hours_enforced() else ""
    online = dict(conn.execute(
        f"""SELECT ws.vendor::text, count(*) FROM work_sessions ws
              JOIN users u ON u.id = ws.user_id
              LEFT JOIN presence p ON p.user_id = ws.user_id
             WHERE ws.last_used_at > now() - make_interval(mins => %s) AND ws.expires_at > now()
               {signal} AND u.status = 'active' {hours}
             GROUP BY ws.vendor""", (window, window)).fetchall())
    job_filter = "j.id = ANY(%(ids)s::uuid[])" if scoped else "j.status = ANY(%(active)s::job_status_t[])"
    rows = conn.execute(
        f"""SELECT j.id::text, j.code, j.status::text, j.ai_vendor::text,
                   count(t.id) FILTER (WHERE t.status = 'queued'),
                   floor(extract(epoch FROM now() - min(t.created_at) FILTER (WHERE t.status = 'queued')) / 60)::int,
                   (array_agg(t.id::text ORDER BY t.created_at, t.id) FILTER (WHERE t.status = 'queued'))[1],
                   CASE WHEN j.status = 'waiting_ai' AND j.waiting_ai_since IS NOT NULL
                        THEN floor(extract(epoch FROM now() - j.waiting_ai_since) / 60)::int END,
                   (j.ai_wait_seconds + CASE WHEN j.status = 'waiting_ai' AND j.waiting_ai_since IS NOT NULL
                        THEN greatest(0, floor(extract(epoch FROM now() - j.waiting_ai_since)))::int ELSE 0 END) / 60
              FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
             WHERE {job_filter} AND j.status = ANY(%(active)s::job_status_t[])
             GROUP BY j.id ORDER BY j.created_at, j.id""",
        {"ids": ids, "active": list(ACTIVE)}).fetchall()
    jobs, waiting = [], []
    per_ai: dict[str, dict[str, Any]] = {ai: {"queued": 0, "oldest": None, "oldest_task": None} for ai in AIS}
    for jid, code, status, ai, queued, oldest, _first, waiting_min, total_min in rows:
        if not scoped and not queued and status != "waiting_ai":
            continue
        jobs.append({"jobId": jid, "code": code, "status": status, "ai": ai, "queued": str(queued),
                     "oldestWaitMin": str(oldest) if oldest is not None else None,
                     "waitingForAi": status == "waiting_ai", "aiWaitMin": str(total_min)})
        if status == "waiting_ai":
            waiting.append({"jobId": jid, "code": code, "ai": ai,
                            "waitingMin": str(waiting_min) if waiting_min is not None else "0",
                            "aiWaitMin": str(total_min)})
    # Queue per AI: by the AI the work needs (tasks.vendor_required), over the same jobs.
    for ai, queued, oldest, oldest_task in conn.execute(
            f"""SELECT t.vendor_required::text, count(*),
                       floor(extract(epoch FROM now() - min(t.created_at)) / 60)::int,
                       (array_agg(t.id::text ORDER BY t.created_at, t.id))[1]
                  FROM tasks t JOIN jobs j ON j.id = t.job_id
                 WHERE t.status = 'queued' AND {job_filter} AND j.status = ANY(%(active)s::job_status_t[])
                 GROUP BY t.vendor_required""", {"ids": ids, "active": list(ACTIVE)}).fetchall():
        per_ai[ai] = {"queued": queued, "oldest": oldest, "oldest_task": oldest_task}
    ais = [{"ai": ai, "name": AI_NAME[ai], "sessionsOnline": str(online.get(ai, 0)),
            "queued": str(per_ai[ai]["queued"]),
            "oldestWaitMin": str(per_ai[ai]["oldest"]) if per_ai[ai]["oldest"] is not None else None,
            "oldestTaskId": per_ai[ai]["oldest_task"]} for ai in AIS]
    return {"windowMin": str(window), "ais": ais, "jobs": jobs, "waitingForAi": waiting}


# --- alerts ---------------------------------------------------------------------------------------------

def team_in_working_hours(conn) -> bool:
    return bool(conn.execute(
        f"""SELECT EXISTS (SELECT 1 FROM users u WHERE u.status = 'active' AND cardinality(u.roles) > 0
                             AND {_IN_HOURS})""").fetchone()[0])


def m4_levels(job: dict) -> list[int]:
    """The M4 levels a job's oldest queued piece has passed ("more than 30 min", "more than 2 h")."""
    if job.get("oldestWaitMin") is None or job["queued"] == "0":
        return []
    age = int(job["oldestWaitMin"])
    return [lvl for lvl in (M4_MEMBERS_MIN, M4_ADMIN_MIN) if age >= lvl]


def m5_due(snap: dict, *, in_hours: bool) -> list[dict]:
    """The AIs with queued work and nobody online on them, during working hours."""
    if not in_hours:
        return []
    return [lane for lane in snap["ais"] if int(lane["queued"]) > 0 and int(lane["sessionsOnline"]) == 0]


def _admins(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT id::text FROM users WHERE status = 'active' AND 'admin' = ANY(roles::text[]) ORDER BY id").fetchall()]


def _first_time(conn, key: str, rule: str) -> bool:
    return conn.execute("""INSERT INTO monitor_alerts (alert_key, rule) VALUES (%s, %s)
                           ON CONFLICT (alert_key) DO NOTHING RETURNING alert_key""", (key, rule)).fetchone() is not None


def _notify(conn, users: list[str], job_id: str | None, text: str) -> None:
    for uid in dict.fromkeys(users):
        conn.execute("INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, %s, 'waiting_ai', %s)",
                     (uid, job_id, text))


def check_alerts(conn, snap: dict, *, in_hours: bool | None = None) -> list[dict]:
    """Evaluate M4 and M5 on a snapshot; write each new alert once (notifications + an audit row)."""
    fired: list[dict] = []
    admins = _admins(conn)
    for job in snap["jobs"]:
        levels = m4_levels(job)
        if not levels:
            continue
        oldest = conn.execute(
            """SELECT id::text, client_id::text FROM tasks WHERE job_id = %s AND status = 'queued'
               ORDER BY created_at, id LIMIT 1""", (job["jobId"],)).fetchone()
        if oldest is None:
            continue
        owner, reviewer = conn.execute("SELECT owner_id::text, reviewer_id::text FROM jobs WHERE id = %s",
                                       (job["jobId"],)).fetchone()
        name = AI_NAME.get(job["ai"] or "", "your AI")
        for lvl in levels:
            if not _first_time(conn, f"M4:{lvl}:{job['jobId']}:{oldest[0]}", "M4"):
                continue
            if lvl == M4_MEMBERS_MIN:
                _notify(conn, [u for u in (owner, reviewer) if u],
                        job["jobId"], f"AI work for this job is waiting. Open {name} and say: pick up my next Tivor work.")
                _notify(conn, admins, job["jobId"],
                        f"AI work for job {job['code']} has been waiting {job['oldestWaitMin']} min. "
                        f"Ask someone to open {name}.")
            else:
                _notify(conn, admins, job["jobId"],
                        f"AI work for job {job['code']} has been waiting more than 2 hours. Ask someone to open "
                        f"{name}, add a seat, or hand the job to someone else.")
            append(conn, actor_kind="code", channel="code", action="alert.m4", outcome="ok", job_id=job["jobId"],
                   client_id=oldest[1], reason=f"oldest waiting {job['oldestWaitMin']} min; level {lvl} min")
            fired.append({"rule": "M4", "level": str(lvl), "jobId": job["jobId"]})
    hours = team_in_working_hours(conn) if in_hours is None else in_hours
    for lane in m5_due(snap, in_hours=hours):
        if not lane.get("oldestTaskId") or not _first_time(conn, f"M5:{lane['ai']}:{lane['oldestTaskId']}", "M5"):
            continue
        name = AI_NAME[lane["ai"]]
        _notify(conn, admins, None, f"Nobody has {name} open and AI work is waiting. Ask someone to open {name} "
                                    f"and say: pick up my next Tivor work.")
        append(conn, actor_kind="code", channel="code", action="alert.m5", outcome="ok",
               reason=f"{lane['ai']}: {lane['queued']} queued, 0 online")
        fired.append({"rule": "M5", "level": "0", "ai": lane["ai"]})
    return fired


STALL_MIN = 60                   # M6: a step with no progress this long is reported once per try


def check_stalls(conn) -> list[dict]:
    """M6: steps of active jobs stuck in working / waiting_person / retrying for STALL_MIN minutes. The owner and
    every admin are told once per step and try, with the step and its status, so nobody waits hours unaware."""
    fired: list[dict] = []
    rows = conn.execute(
        """SELECT s.id::text, s.step_no::text || coalesce(s.sub_step, ''), s.status::text, s.attempt, j.id::text, j.code, j.owner_id::text,
                  floor(extract(epoch FROM now() - s.started_at) / 60)::int
             FROM job_steps s JOIN jobs j ON j.id = s.job_id
            WHERE s.status::text IN ('working', 'waiting_person', 'retrying')
              AND s.started_at < now() - make_interval(mins => %s)""", (STALL_MIN,)).fetchall()
    admins = _admins(conn) if rows else []
    for step_id, key, status, attempt, job_id, code, owner, mins in rows:
        if not _first_time(conn, f"M6:{step_id}:{attempt}", "M6"):
            continue
        what = "is waiting for a person" if status == "waiting_person" else f"has made no progress ({status})"
        _notify(conn, [u for u in (owner, *admins) if u], job_id,
                f"Job {code}: step {key} {what} for {mins} min. Open the job to see what it needs.")
        fired.append({"rule": "M6", "jobId": job_id, "step": key, "status": status})
    return fired


def run_once(conn) -> list[dict]:
    """One monitor pass over the whole team (call from the orchestrator loop)."""
    fired = check_alerts(conn, snapshot(conn))
    try:
        with conn.transaction():
            fired += check_stalls(conn)
    except Exception:                                      # noqa: BLE001 - e.g. migration 0029 not applied yet
        import logging
        logging.getLogger(__name__).exception("stall check skipped")
    return fired


def table(snap: dict) -> str:
    """The lane table for `python app.py monitor` (team view; technical words are fine here)."""
    lines = [f"AI sessions online (last {snap['windowMin']} min):"]
    for a in snap["ais"]:
        oldest = f", oldest waiting {a['oldestWaitMin']} min" if a["oldestWaitMin"] is not None else ""
        lines.append(f"  {a['name']:<8} online {a['sessionsOnline']:>3}   queued {a['queued']:>4}{oldest}")
    lines.append("Jobs with AI work:")
    if not snap["jobs"]:
        lines.append("  (none)")
    for j in snap["jobs"]:
        oldest = j["oldestWaitMin"] if j["oldestWaitMin"] is not None else "-"
        lines.append(f"  {j['code']:<16} {j['status']:<14} {AI_NAME.get(j['ai'] or '', '-'):<8} queued {j['queued']:>3}"
                     f"   oldest {oldest:>4} min   AI-wait total {j['aiWaitMin']} min")
    return "\n".join(lines)
