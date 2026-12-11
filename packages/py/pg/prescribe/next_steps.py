"""My next steps (11-PROACTIVE §6; 03 §8.9c #106; action `nextSteps.get`). Code ranks every item; no AI takes
part, and the same state gives the same order (test PR-26).

    next_steps(conn, user, scope="mine", job_id=None, page=1)

Score = kind weight + due points + waiting-others points (registry/followup_rules.yaml `next_step_ranking`); ties by
earlier due date, then job code. "Why first" is the largest part other than the kind weight, in words.

Item kinds made now, from real rows: `answer_questions`, `decide_escalation`, `review_signoff`, `remind_reviewer`,
the follow-up kinds (`checkin`, `action_due`, `forecast_near`, `recheck_data`, `radar_recheck`) and
`build_check_waiting`. The other kinds of 11 §6.2 (`confirm_scope`, `send_records`, `send_second_version`,
`connect_ai`, `open_ai_helper`, `send_client_email`, `forecast_impact`, `opportunity_nudge`, `team_heads_up`,
`statutory_deadline`) and the heads-up radar items are not built yet; the answer lists them as such and never
fills them in. A builder-only person sees build checks only.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

from pg.core.errors import TivorError

PAGE = 10                                  # 11 §2.3: pg_next_steps 10 per call
REVIEW_REMIND_HOURS = 24
NOT_BUILT = ("confirm_scope", "send_records", "send_second_version", "connect_ai", "open_ai_helper",
             "send_client_email", "forecast_impact", "opportunity_nudge", "team_heads_up", "statutory_deadline",
             "heads_up_radar")
WHY = {"holding_up_job": "It's holding up the job", "overdue": "It's overdue", "due_today": "It's due today",
       "due_this_week": "It's due this week", "money_at_stake": "A lot of money depends on it",
       "someone_waiting": "Someone is waiting on you", "waiting_on_you": "It's yours to do"}
HOLDS_JOB = {"answer_questions", "decide_escalation"}


def ranking() -> dict:
    from pg.prescribe.followups import rules
    return (rules()[0].get("next_step_ranking") or {})


def score(kind: str, due: date | None, today: date, waiting: bool, weights: dict) -> tuple[int, str]:
    w = int((weights.get("kind_weight") or {}).get(kind, 0))
    dp = weights.get("due_points") or {"overdue": 20, "due_today": 15, "due_within_7_days": 5}
    parts: list[tuple[int, str]] = []
    if due is not None:
        if due < today:
            parts.append((int(dp["overdue"]), "overdue"))
        elif due == today:
            parts.append((int(dp["due_today"]), "due_today"))
        elif due <= today + timedelta(days=7):
            parts.append((int(dp["due_within_7_days"]), "due_this_week"))
    if waiting:
        parts.append((int(weights.get("someone_waiting_points", 10)), "someone_waiting"))
    total = w + sum(p for p, _ in parts)
    if kind in HOLDS_JOB:
        return total, "holding_up_job"
    best = max(parts, default=(0, "waiting_on_you"))
    return total, best[1] if best[0] > 0 else "waiting_on_you"


def _item(kind: str, job: tuple | None, text: str, open_: dict, due: date | None, waiting: bool, today: date,
          weights: dict) -> dict:
    s, why = score(kind, due, today, waiting, weights)
    return {"kind": kind, "job_id": job[0] if job else None, "job_code": job[1] if job else None, "text": text,
            "why_first": WHY[why], "open": open_, "due_on": due.isoformat() if due else None, "_score": s,
            "_due": due or date.max}


def next_steps(conn, user, *, scope: str = "mine", job_id: str | None = None, page: int = 1,
               visible_clients: Iterable[str] = ()) -> dict:
    from pg.outputs import jobs as J

    if scope not in ("mine", "job"):
        raise TivorError("invalid", "SCHEMA", "That scope is not offered.", "Use mine or job.")
    if not isinstance(page, int) or page < 1:
        raise TivorError("invalid", "SCHEMA", "Pages start at 1.", "Ask for page 1 or later.")
    only_job = None
    if scope == "job":
        if not job_id:
            raise TivorError("invalid", "SCHEMA", "Name the job.", "Pass job_id with scope job.")
        job = J.load_job(conn, job_id)
        if job["client_id"] not in set(visible_clients):
            raise TivorError("refused", "NOT_MEMBER", "You are not on this client's team.", "Pick one of your jobs.")
        only_job = job["id"]
    weights = ranking()
    today = conn.execute("SELECT current_date").fetchone()[0]
    roles = set(user.roles)
    items: list[dict] = []
    builder_only = roles == {"builder"}

    if roles & {"builder", "admin"} and only_job is None:
        n, oldest = conn.execute("""SELECT count(*), min(opened_at) FROM build_checks WHERE status = 'waiting'""").fetchone()
        if n:
            items.append(_item("build_check_waiting", None, f"{n} build question(s) are waiting for an answer.",
                               {"tool": "pg_build_checks_list", "args": {"filter": "waiting"}}, None, True, today,
                               weights))
    if not builder_only:
        jfilter, jparams = ("AND j.id = %s", [only_job]) if only_job else ("", [])
        for jid, code, n in conn.execute(
                f"""SELECT j.id::text, j.code, count(q.id) FROM jobs j JOIN questions q ON q.job_id = j.id
                    WHERE j.owner_id = %s AND q.status = 'open' {jfilter} GROUP BY j.id, j.code ORDER BY j.code""",
                [user.user_id, *jparams]).fetchall():
            items.append(_item("answer_questions", (jid, code), f"Answer {n} question(s) for job {code}.",
                               {"tool": "pg_questions", "args": {"job_id": jid}}, None, False, today, weights))
        own = "" if "admin" in roles else "AND j.owner_id = %s"
        for jid, code, eid, step in conn.execute(
                f"""SELECT j.id::text, j.code, e.id::text, s.step_no::text || coalesce(s.sub_step, '')
                    FROM escalations e JOIN jobs j ON j.id = e.job_id JOIN job_steps s ON s.id = e.job_step_id
                    WHERE e.closed_at IS NULL {own} {jfilter} ORDER BY e.opened_at""",
                ([] if "admin" in roles else [user.user_id]) + jparams).fetchall():
            items.append(_item("decide_escalation", (jid, code), f"Decide what happens next at step {step} of job "
                               f"{code}.", {"tool": "pg_escalation_decide_prepare", "args": {"escalation_id": eid}},
                               None, False, today, weights))
        if roles & {"reviewer", "admin"}:
            from services.mcp.tools.signoff import check_eligible
            for row in conn.execute(
                    f"""SELECT j.id::text, j.code, j.client_id::text, j.owner_id::text, j.reviewer_id::text,
                               j.status::text FROM jobs j WHERE j.status = 'in_review' {jfilter} ORDER BY j.code""",
                    jparams).fetchall():
                job = dict(zip(("id", "code", "client_id", "owner_id", "reviewer_id", "status"), row))
                if job["client_id"] not in set(visible_clients):
                    continue
                try:
                    check_eligible(conn, user, job)
                except TivorError:
                    continue
                items.append(_item("review_signoff", (job["id"], job["code"]), f"Job {job['code']} is waiting for "
                                   "your sign-off.", {"tool": "pg_signoff_start", "args": {"job_id": job["id"]}},
                                   None, True, today, weights))
        for jid, code, since in conn.execute(
                f"""SELECT j.id::text, j.code, s.started_at FROM jobs j JOIN job_steps s ON s.job_id = j.id
                    AND s.step_no = 14 AND s.file_id IS NULL AND s.area_key IS NULL
                    WHERE j.owner_id = %s AND j.status = 'in_review' {jfilter}
                      AND s.started_at < now() - make_interval(hours => %s) ORDER BY j.code""",
                [user.user_id, *jparams, REVIEW_REMIND_HOURS]).fetchall():
            items.append(_item("remind_reviewer", (jid, code), f"Job {code} has waited more than a day for sign-off. "
                               "You can remind the reviewer.", {"tool": "pg_signoff_remind", "args": {"job_id": jid}},
                               None, False, today, weights))
        mine = "(f.owner_role = 'owner' AND j.owner_id = %s)" + (" OR f.owner_role = 'admin'" if "admin" in roles else "")
        for fid, jid, code, kind, due in conn.execute(
                f"""SELECT f.id::text, j.id::text, j.code, f.kind, coalesce(f.snoozed_until, f.due_on)
                    FROM followups f JOIN jobs j ON j.id = f.job_id
                    WHERE f.status IN ('open', 'snoozed') AND ({mine}) {jfilter}
                      AND coalesce(f.snoozed_until, f.due_on) <= current_date + 7
                    ORDER BY 5, j.code""", [user.user_id, *jparams]).fetchall():
            from pg.prescribe.followups import KIND_WORDS
            items.append(_item(kind, (jid, code), f"{KIND_WORDS.get(kind, kind)} for job {code}.",
                               {"tool": "pg_followups_list", "args": {"filter": "job", "job_id": jid}}, due, False,
                               today, weights))
    items.sort(key=lambda i: (-i["_score"], i["_due"], i["job_code"] or ""))
    start = (page - 1) * PAGE
    shown = [{k: v for k, v in i.items() if not k.startswith("_")} for i in items[start:start + PAGE]]
    return {"scope": scope, "page": str(page), "has_more": start + PAGE < len(items), "total": str(len(items)),
            "items": shown, "not_built_yet": list(NOT_BUILT),
            "note": "These are all the items Tivor shows now." if not shown else
                    "Read back at most three, exactly as written; each opens with the tool named."}
