"""Home (`home.get`, GET /api/home?filter=mine|all&limit=&cursor=; 02 §19.5, 05 §6.2).

Returns `{me, canStartJob, needs[], headsUp[], jobs: {items, next_cursor}, teamToday, opportunities}`:
- `needs`: "What we need from you" across my jobs, already filtered to me (05 §5.4).
- `jobs`: cards with the 5-stage bar and a plain status line; "mine" = jobs I run or review, "all" = every job of
  the clients I may see (admins: all), each card then naming who runs and reviews it. Drafts never show.
- `headsUp` and each card's `nextStep` come from nextSteps.get (owner's second request, Phase 9): empty / null now.
- `teamToday` (admins): people online and AI helpers open, from `presence` and `ai_connections`.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from pg.core.errors import TivorError
from pg.rediagnosis.plans import RESTART_ASK
from pg.core.log import get_logger
from pg.crypto.keys import KeyMismatchError, KeyShreddedError
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, run_action
from services.api.routes.clients import decode_cursor, encode_cursor
from services.api.routes.jobs import (STAGES, iso, load_files, needs_for, stage_bar, status_line, trust_view)
from services.api.routes.settings import live_value

router = APIRouter(tags=["home"], dependencies=[Depends(require_csrf)])   # CSRF on every write (GETs pass)
log = get_logger(__name__)
UNREADABLE = (KeyMismatchError, KeyShreddedError)   # a client whose data key this server cannot open
HIDDEN = ("draft", "cancelled", "purged", "archived")


def _card(job: dict, files: list[dict], user_id: str, show_people: bool) -> dict:
    card = {"id": job["id"], "code": job["code"], "clientId": job["client_id"], "clientName": job["client_name"],
            "problem": job["problem"], "stage": job["stage"], "stageName": STAGES[job["stage"]],
            "stages": stage_bar(job["stage"]), "statusLine": status_line(job, files, user_id),
            "myPart": "owner" if job["owner_id"] == user_id else "reviewer" if job["reviewer_id"] == user_id else None,
            "started": iso(job["created_at"]), "nextStep": None, "href": f"/jobs/{job['id']}",
            **trust_view(job["trust"])}
    if show_people:
        card["runBy"] = job["owner_name"]
        card["reviewedBy"] = job["reviewer_name"]
    return card


@router.get("/api/home")
def home_get(user: WebUser = Depends(current_user), filter: Literal["mine", "all"] = "mine",
             limit: int = Query(20, ge=1, le=50), cursor: str | None = None):
    def work(conn, ctx: Ctx) -> Done:
        after = decode_cursor(cursor, 2)
        where = ["j.status <> ALL(%(hidden)s::job_status_t[])", "can_see_client(j.client_id)"]
        args = {"me": user.user_id, "hidden": list(HIDDEN), "n": limit + 1,
                "after": after[0] if after else None, "after_id": after[1] if after else None}
        if filter == "mine":
            where.append("(j.owner_id = %(me)s OR j.reviewer_id = %(me)s)")
        where.append("(%(after)s::timestamptz IS NULL OR (j.created_at, j.id::text) < (%(after)s::timestamptz, "
                     "%(after_id)s))")
        rows = conn.execute(
            f"""SELECT j.id::text, j.code, j.client_id::text, c.name, j.owner_id::text, o.display_name,
                       j.reviewer_id::text, r.display_name, j.status::text, j.stage, j.trust::text, j.problem_enc,
                       j.files_complete_at, j.eta_minutes, j.created_at, j.delivered_at
                FROM jobs j JOIN clients c ON c.id = j.client_id JOIN users o ON o.id = j.owner_id
                LEFT JOIN users r ON r.id = j.reviewer_id
                WHERE {' AND '.join(where)} ORDER BY j.created_at DESC, j.id DESC LIMIT %(n)s""", args).fetchall()
        keys = ("id", "code", "client_id", "client_name", "owner_id", "owner_name", "reviewer_id", "reviewer_name",
                "status", "stage", "trust", "problem", "files_complete_at", "eta_minutes", "created_at",
                "delivered_at")
        jobs = []
        for r in rows[:limit]:
            job = dict(zip(keys, r))
            job["problem"] = bytes(job["problem"]).decode("utf-8", "replace") if job["problem"] is not None else ""
            jobs.append(job)
        cards = []
        for j in jobs:
            try:
                files = load_files(conn, j["id"])
            except UNREADABLE:                        # one job whose client key this server can't open never takes
                log.warning("home: job %s files not shown, client key unreadable", j["code"])   # Home down for
                files = []                            # every other job (it still lists, without its files)
            cards.append(_card(j, files, user.user_id, filter == "all"))
        nxt = encode_cursor(iso(rows[limit - 1][14]), rows[limit - 1][0]) if len(rows) > limit else None

        # Needs across every job I run or review (not only this page), newest first, at most 50.
        mine = conn.execute(
            f"""SELECT j.id::text, j.code, j.client_id::text, c.name, j.owner_id::text, j.reviewer_id::text,
                       j.status::text
                FROM jobs j JOIN clients c ON c.id = j.client_id
                WHERE (j.owner_id = %(me)s OR j.reviewer_id = %(me)s) AND j.status <> ALL(%(hidden)s::job_status_t[])
                  AND can_see_client(j.client_id)
                ORDER BY j.created_at DESC LIMIT 50""", args).fetchall()
        needs = []
        for jid, code, cid, cname, owner, reviewer, status in mine:
            # client_id: records_need (MR-02) reads the client's industry pack; without it Home failed with a 500
            job = {"id": jid, "client_id": cid, "owner_id": owner, "reviewer_id": reviewer, "status": status}
            try:
                job_needs = needs_for(job, load_files(conn, jid) if owner == user.user_id else [], user.user_id, conn)
            except UNREADABLE:                        # e.g. a test client keyed with another local KMS key file
                log.warning("home: job %s needs skipped, client key unreadable", code)
                continue
            for n in job_needs:
                needs.append(n | {"jobId": jid, "jobCode": code, "clientName": cname})

        # Quarterly re-check due (change request 2026-11-22 A-11): one line per client whose plan is due, for the
        # person who ran the delivered job; it opens New job pre-filled (client, link to the earlier job).
        # A lapsed plan whose client sent records since (owner decision 2026-12-02, "ask a person"): the job owner and
        # the admins are asked to restart it; it never restarts by itself (action rediagnosis.restart).
        admin = "admin" in user.roles
        for jid, code, cid, cname, state, offered in conn.execute(
                """SELECT p.baseline_job_id::text, j.code, p.client_id::text, c.name, p.state,
                          p.restart_offered_at IS NOT NULL FROM rediag_plans p
                     JOIN jobs j ON j.id = p.baseline_job_id JOIN clients c ON c.id = p.client_id
                    WHERE (j.owner_id = %s OR (%s AND p.state = 'lapsed' AND p.restart_offered_at IS NOT NULL))
                      AND p.state IN ('due', 'waiting_files', 'lapsed')
                      AND can_see_client(p.client_id) ORDER BY p.next_due""", (user.user_id, admin)).fetchall():
            if state == "lapsed" and offered:
                needs.append({"type": "recheck_restart", "text": RESTART_ASK.format(client=cname),
                              "href": f"/?restart={cid}", "action": "restart_recheck", "clientId": cid,
                              "jobId": jid, "jobCode": code, "clientName": cname})
                continue
            needs.append({"type": "recheck", "text": f"Quarterly re-check due: {cname}",
                          "href": f"/new?client={cid}&recheck_of={jid}", "jobId": jid, "jobCode": code,
                          "clientName": cname})

        can_start = bool({"analyst", "admin"} & set(user.roles)) or (
            "reviewer" in user.roles and live_value(conn, "reviewers_can_start_jobs") is True)
        team = None
        if "admin" in user.roles:
            window = live_value(conn, "presence_window_minutes")
            online = conn.execute("""SELECT count(*) FROM presence WHERE last_human_signal_at >
                                     now() - make_interval(mins => %s)""", (int(window),)).fetchone()[0]
            helpers = conn.execute("""SELECT count(DISTINCT user_id) FROM ai_connections WHERE status = 'connected'
                                      AND last_seen_at > now() - make_interval(mins => %s)""",
                                   (int(window),)).fetchone()[0]
            waiting = conn.execute("SELECT count(*) FROM tasks WHERE status = 'queued'").fetchone()[0]
            team = {"online": str(online), "aiHelpersOpen": str(helpers), "aiWorkWaiting": str(waiting)}
        me = {"id": user.user_id, "name": user.display_name, "roles": list(user.roles),
              "viewAs": user.acting_role or user.roles[0]}
        return Done({"me": me, "canStartJob": can_start, "needs": needs, "headsUp": [],
                     "jobs": {"items": cards, "next_cursor": nxt}, "teamToday": team, "opportunities": None})

    if not user.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Your account has no role in Tivor yet.", "Ask an admin.")
    return run_action(user, "home.get", work)
