"""After delivery: follow-ups (11-PROACTIVE §7; 04 step 15, §6.7a.5; 03 §8.9c #121, #122, #123; CLAUDE.md §9.2
item 122, §0 item 12). Shared by the MCP tools and the web twins (`followups.list`, `followup.done`):

    due_on(rule, anchor)                         code computes every due date (11 §7.4); pure
    list_followups(conn, user, ...)              #121 follow-ups due, each with its figures, proof and next step
    done_check / done_apply                      #122 done or snoozed with the person's note
    handle_followup_plan(conn, submit_ctx)       #123 the owner hook of pg_submit_followup_plan

Honest state (2026-11-20): step 15 posts the `followup_plan` task after delivery with its `followup_inputs` slice
(pg.publish.followup); `registry/followup_rules.yaml` (copied from the seed in `build/registry-drafts/` on 2026-12-02,
still `status: draft`) is read only from `registry/`. The code below is complete for what the contract needs; inputs that are not served yet
(approved playbook actions, forecast thresholds) are treated as not served, so a plan that cites them is refused,
never accepted on a guess. No AI ever types a date: the plan has no date field and code sets `due_on`.
"""

from __future__ import annotations

import calendar
import json
from datetime import date, timedelta
from typing import Any, Iterable

from pg.core.errors import TivorError
from pg.prescribe import dashboard_spec as DS

PLAN_KINDS = ("checkin", "action_due", "forecast_near", "recheck_data", "radar_recheck")
OUTCOMES = ("done", "snooze")
SNOOZE_DAYS = (7, 14, 30, 60, 90)       # followup_rules.yaml snooze.options_days
MAX_SNOOZES = 3
DEFAULT_CADENCE = (30, 60, 90)          # setting followup_cadence_days
RECHECK_AFTER_QUARTER_DAYS = 45         # 11 §7.4 default (setting followup_cadence.recheck_after_quarter_end_days)
NOTE_MAX = 2000
SOURCE_KIND = {"job": "job", "action": "action", "radar": "radar", "forecast_impact": "forecast"}   # rule source -> ref
KIND_WORDS = {"checkin": "Check-in", "action_due": "An action's date passed", "forecast_near": "A forecast date is near",
              "recheck_data": "New records should be ready", "radar_recheck": "Look again at something we found",
              "statutory_deadline": "A tax date is near", "opportunity_nudge": "A confirmed solution to ask about"}


def rules() -> tuple[dict, str]:
    doc, where, _sha = DS._load("followup_rules.yaml")
    return doc, f"{where} ({doc.get('status') or 'draft'})"


def rule_index(doc: dict) -> dict[str, dict]:
    return {r["id"]: r for r in doc.get("rules") or []}


# =============================================================== due dates (11 §7.4) ===========================

def _month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def _add_months(y: int, m: int, n: int) -> tuple[int, int]:
    t = y * 12 + (m - 1) + n
    return t // 12, t % 12 + 1


def period_end_after(d: date, by: str, fy_start_month: int, fy_week_end: str | None = None) -> date | None:
    """The first month, fiscal-quarter or fiscal-year end strictly after `d` (a playbook action's `by`).
    `set_at_review` has no date (the plan must list it as skipped, reason no_date). A 52/53-week client
    (fy_week_end) takes its quarter and year ends from pg.core.periods."""
    if by == "next_month_end":
        end = _month_end(d.year, d.month)
        return end if end > d else _month_end(*_add_months(d.year, d.month, 1))
    step = {"next_quarter_end": 3, "next_year_end": 12}.get(by)
    if step is None:
        return None
    if fy_week_end:
        from pg.core.periods import Calendar, fy_start_year, quarter_bounds, year_bounds
        cal = Calendar("US", fy_start_month, fy_week_end)
        y = fy_start_year(cal, d)
        ends = ([year_bounds(cal, y + k)[1] for k in (0, 1)] if step == 12
                else [quarter_bounds(cal, y + k, q)[1] for k in (0, 1) for q in range(1, 5)])
        return next(e for e in ends if e > d)
    y, m = (d.year if d.month >= fy_start_month else d.year - 1), fy_start_month
    while True:
        ey, em = _add_months(y, m, step - 1)
        end = _month_end(ey, em)
        if end > d:
            return end
        y, m = _add_months(y, m, step)


def quarter_end_after(last_period_end: date, fy_start_month: int, fy_week_end: str | None = None) -> date:
    """The end of the fiscal quarter that starts after the job's last period (11 §7.4 `recheck_data`)."""
    return period_end_after(last_period_end, "next_quarter_end", fy_start_month, fy_week_end)


def due_on(rule: dict, *, delivered_on: date, anchor: date | None = None, severity: str | None = None,
           fy_start_month: int = 1, last_period_end: date | None = None,
           fy_week_end: str | None = None) -> date | None:
    """Code's due date for one plan follow-up (11 §7.4). None when the rule needs an anchor that is not there."""
    kind = rule.get("kind")
    due = rule.get("due") or {}
    if kind == "checkin":
        return delivered_on + timedelta(days=int(due["plus_days"]))
    if kind == "action_due":
        if anchor is None:
            return None
        if anchor <= delivered_on:
            return delivered_on + timedelta(days=int((due.get("if_on_or_before_delivery") or {}).get("plus_days", 7)))
        return anchor + timedelta(days=int(due.get("plus_days", 1)))
    if kind == "radar_recheck":
        days = (due.get("plus_days_by_severity") or {"high": 30, "medium": 60, "low": 90})
        return delivered_on + timedelta(days=int(days.get(severity or "high", min(int(v) for v in days.values()))))
    if kind == "recheck_data":
        if last_period_end is None:
            return None
        nc = due.get("not_connected") or {}
        floor = delivered_on + timedelta(days=int((nc.get("not_before") or {}).get("plus_days", 60)))
        return max(quarter_end_after(last_period_end, fy_start_month, fy_week_end)
                   + timedelta(days=RECHECK_AFTER_QUARTER_DAYS),
                   floor)
    return None                         # forecast_near: needs the forecast inputs, which are not served yet


# =============================================================== the plan's code checks (04 §6.7a.5) ===========

def check_plan(payload: dict, *, rules_by_id: dict[str, dict], cadence: Iterable[int], actions: dict[str, str],
               radar_ids: set[str], forecast_refs: set[str], figs: "DS.Figures", banned: Iterable[str]) -> list[str]:
    """Plain problems with a followup_plan.v1 submission; [] = it passes. `actions` = dated playbook action id ->
    its `by`; ids not served count as unknown."""
    probs: list[str] = []
    fus, skipped = payload.get("followups") or [], payload.get("skipped") or []
    keys = [f.get("followup_key") for f in fus]
    probs += [f"followup_key {k} is used twice" for k in sorted({k for k in keys if keys.count(k) > 1})]
    served_checkins = {r["id"] for r in rules_by_id.values()
                       if r.get("kind") == "checkin" and int((r.get("due") or {}).get("plus_days", -1)) in set(cadence)}
    for f in fus:
        rule = rules_by_id.get(f.get("rule_id"))
        where = f"follow-up {f.get('followup_key')}"
        if rule is None or rule.get("made_by") != "plan":
            probs.append(f"{where}: rule {f.get('rule_id')} is not served")
            continue
        if rule.get("kind") != f.get("kind"):
            probs.append(f"{where}: rule {rule['id']} is for {rule.get('kind')}, not {f.get('kind')}")
        if rule.get("kind") == "checkin" and rule["id"] not in served_checkins:
            probs.append(f"{where}: check-in rule {rule['id']} is not in the cadence")
        if f.get("owner_role") != rule.get("owner_role"):
            probs.append(f"{where}: the rule gives it to the {rule.get('owner_role')}")
        src = str(f.get("source_ref") or "")
        kind, _, ref = src.partition(":")
        want = SOURCE_KIND.get(rule.get("source"))
        if want is not None and kind != want:
            probs.append(f"{where}: rule {rule['id']} follows a {rule.get('source')}, not {kind or src}")
        if kind == "action" and ref not in actions:
            probs.append(f"{where}: action {ref} is not a dated playbook action of this job")
        elif kind == "radar" and ref not in radar_ids:
            probs.append(f"{where}: radar item {ref} was not shown for this job")
        elif kind == "forecast" and src not in forecast_refs:
            probs.append(f"{where}: forecast {ref} was not served (forecast follow-up inputs are not built yet)")
        for r in f.get("metric_refs") or []:
            if figs.ref_status(r) == "missing":
                probs.append(f"{where}: {r} is not in the delivered locked numbers")
        for k in ("title_tpl", "what_to_check_tpl", "data_needed_tpl", "next_step_tpl"):
            text = f.get(k)
            if isinstance(text, str):
                hit = DS._words(text, banned) + DS._words(text, DS.SELLING_TERMS)
                if hit:
                    probs.append(f"{where}: {k} avoids these words: {', '.join(sorted(set(hit)))}")
    covered = {(f.get("kind"), f.get("source_ref"), f.get("rule_id")) for f in fus}
    skipped_refs = {s.get("source_ref") for s in skipped}
    for rid in sorted(served_checkins):
        if not any(c[2] == rid for c in covered):
            probs.append(f"the check-in {rid} has no follow-up")
    for aid in sorted(actions):
        if (("action_due", f"action:{aid}") not in {(c[0], c[1]) for c in covered}) and f"action:{aid}" not in skipped_refs:
            probs.append(f"the dated action {aid} has neither a follow-up nor a skipped reason")
    for rid in sorted(radar_ids):
        if (("radar_recheck", f"radar:{rid}") not in {(c[0], c[1]) for c in covered}) and f"radar:{rid}" not in skipped_refs:
            probs.append(f"the shown radar item {rid} has neither a follow-up nor a skipped reason")
    for ref in sorted(forecast_refs):
        if ("forecast_near", ref) not in {(c[0], c[1]) for c in covered} and ref not in skipped_refs:
            probs.append(f"the forecast {ref} has neither a follow-up nor a skipped reason")
    return probs


# =============================================================== the database side =============================

def _plain(dek, blob, column: str, row_id: str) -> str | None:
    from pg.crypto.envelope import open_text
    return open_text(dek, blob, table="followups", column=column, row_id=row_id)


def _figures(conn, job_id: str, cache: dict) -> "DS.Figures":
    if job_id not in cache:
        doc, version = DS._model_doc(conn, job_id)
        cache[job_id] = DS.Figures.from_doc(doc, version, main=DS.job_main_period(conn, job_id, doc))
    return cache[job_id]


def list_followups(conn, user, *, filter: str, job_id: str | None, due_before: str | None,
                   visible_clients: Iterable[str]) -> dict:
    from pg.crypto.keys import client_dek
    from pg.outputs import jobs as J

    if filter not in ("mine", "job", "client"):
        raise TivorError("invalid", "SCHEMA", "That filter is not offered.", "Use mine, job or client.")
    try:
        before = date.fromisoformat(due_before) if due_before else None
    except ValueError:
        raise TivorError("invalid", "SCHEMA", "due_before is a date like 2026-11-30.", "Send the date that way.") from None
    where, params = ["f.status IN ('open', 'snoozed')"], []
    if filter == "mine":
        where.append("((f.owner_role = 'owner' AND j.owner_id = %s)" + (" OR f.owner_role = 'admin')"
                                                                         if "admin" in user.roles else ")"))
        params.append(user.user_id)
    else:
        if not job_id:
            raise TivorError("invalid", "SCHEMA", "Name the job.", "Pass job_id with this filter.")
        job = J.load_job(conn, job_id)
        if job["client_id"] not in set(visible_clients):
            raise TivorError("refused", "NOT_MEMBER", "You are not on this client's team.", "Pick one of your jobs.")
        where.append("f.job_id = %s" if filter == "job" else "f.client_id = %s")
        params.append(job["id"] if filter == "job" else job["client_id"])
    if before is not None:
        where.append("coalesce(f.snoozed_until, f.due_on) <= %s")
        params.append(before)
    rows = conn.execute(
        f"""SELECT f.id::text, f.job_id::text, j.code, f.client_id::text, f.kind, f.rule_id, f.source_ref, f.metric_refs,
                   f.title_enc, f.body_enc, f.owner_role, f.due_on, f.status, f.snoozed_until, current_date
            FROM followups f JOIN jobs j ON j.id = f.job_id WHERE {' AND '.join(where)}
            ORDER BY coalesce(f.snoozed_until, f.due_on), f.created_at, j.code LIMIT 50""", params).fetchall()
    visible = set(visible_clients)
    items, cache, deks = [], {}, {}
    for (fid, jid, code, cid, kind, rule_id, src, refs, title, body, role, due, status, until, today) in rows:
        if cid not in visible and "admin" not in user.roles:
            continue
        if cid not in deks:
            deks[cid] = client_dek(conn, cid, create=False)[0]
        figs = _figures(conn, jid, cache)
        text = json.loads(_plain(deks[cid], body, "body_enc", fid) or "{}")
        when = until or due
        items.append({"followup_id": fid, "job_id": jid, "job_code": code, "kind": kind,
                      "kind_text": KIND_WORDS.get(kind, kind), "title": _plain(deks[cid], title, "title_enc", fid),
                      "what_to_check": text.get("what_to_check"), "data_needed": text.get("data_needed"),
                      "next_step": text.get("next_step"), "due_on": when.isoformat(),
                      "state": "overdue" if when < today else "due today" if when == today else
                               ("snoozed" if status == "snoozed" else "coming up"),
                      "figures": [{"ref": r, "value": (figs.by_ref.get(tuple(r.split("@", 1))) or {}).get("value"),
                                   "status": DS.STATUS_WORDS[figs.ref_status(r)]} for r in refs or []],
                      "assigned_to": "the person running the job" if role == "owner" else "admins"})
    return {"filter": filter, "followups": items,
            "note": ("Due dates were worked out by code. Never contact the client yourself; suggest the next step."
                     if items else "No follow-ups are due. Follow-ups are made after a job is delivered.")}


def _followup(conn, followup_id: str) -> dict:
    from pg.outputs import jobs as J

    row = conn.execute(
        """SELECT f.id::text, f.job_id::text, f.client_id::text, f.status, f.owner_role, j.owner_id::text, j.code, f.kind
           FROM followups f JOIN jobs j ON j.id = f.job_id WHERE f.id = %s FOR UPDATE""",
        (followup_id,)).fetchone() if J.is_uuid(followup_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That follow-up was not found.", "List them with pg_followups_list.")
    return dict(zip(("id", "job_id", "client_id", "status", "owner_role", "owner_id", "code", "kind"), row))


def _snoozes(conn, followup_id: str) -> int:
    return conn.execute("""SELECT count(*) FROM audit_events WHERE action = 'followup.snoozed' AND outcome = 'ok'
                           AND reason LIKE %s""", (f"{followup_id}%",)).fetchone()[0]


def done_check(conn, user, args: dict) -> dict:
    f = _followup(conn, args.get("followup_id"))
    if user.user_id != f["owner_id"] and "admin" not in user.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job or an admin can close or snooze "
                         "this follow-up.", "Ask the person running the job.")
    if f["status"] not in ("open", "snoozed"):
        raise TivorError("changed", "VERSION_MOVED", "Someone already closed this.", "List the follow-ups again.")
    outcome = args.get("outcome")
    if outcome not in OUTCOMES:
        raise TivorError("invalid", "SCHEMA", "Say whether it is done or should be snoozed.", "Use done or snooze.")
    note = (args.get("note") or "").strip() if isinstance(args.get("note"), str) else ""
    if not note or len(note) > NOTE_MAX:
        raise TivorError("invalid", "SCHEMA", "A short note in the person's own words is needed.",
                         f"Add a note (up to {NOTE_MAX} characters).")
    days = None
    if outcome == "snooze":
        try:
            days = int(str(args.get("snooze_days")))
        except ValueError:
            days = None
        if days not in SNOOZE_DAYS:
            raise TivorError("invalid", "SCHEMA", "A follow-up can be snoozed for 7, 14, 30, 60 or 90 days.",
                             "Pick one of those.")
        if _snoozes(conn, f["id"]) >= MAX_SNOOZES:
            raise TivorError("refused", "RETRY_LIMIT", "This has been snoozed 3 times. Mark it done or not needed.",
                             "Mark it done with a note.")
    what = "done" if outcome == "done" else f"snoozed for {days} days"
    return {"client_id": f["client_id"], "followup": f, "outcome": outcome, "days": days, "note": note,
            "summary": f"Mark the follow-up of job {f['code']} as {what}. Your note: {note}"}


def done_apply(conn, user, args: dict, via: str) -> dict:
    from pg.audit import append
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    info = done_check(conn, user, args)
    f = info["followup"]
    dek, _ = client_dek(conn, f["client_id"])
    note = encrypt_value(dek, info["note"].encode("utf-8"), table="followups", column="note_enc", row_id=f["id"])
    if info["outcome"] == "done":
        conn.execute("""UPDATE followups SET status = 'done', snoozed_until = NULL, note_enc = %s, done_by = %s,
                        done_via = %s, done_at = now() WHERE id = %s""", (note, user.user_id, via, f["id"]))
        back = None
    else:
        back = conn.execute("""UPDATE followups SET status = 'snoozed', snoozed_until = current_date + %s,
                               note_enc = %s, done_by = %s, done_via = %s, done_at = now() WHERE id = %s
                               RETURNING snoozed_until""", (info["days"], note, user.user_id, via, f["id"])).fetchone()[0]
    append(conn, actor_kind="person", channel="web" if via == "web" else "mcp",
           action="followup.done" if info["outcome"] == "done" else "followup.snoozed", outcome="ok",
           user_id=user.user_id, job_id=f["job_id"], client_id=f["client_id"],
           reason=f"{f['id']} {info['outcome']}" + (f" {info['days']} days" if info["days"] else ""))
    return {"followup_id": f["id"], "state": "done" if back is None else "snoozed",
            "comes_back_on": None if back is None else back.isoformat()}


# --- #123 the owner hook of pg_submit_followup_plan --------------------------------------------------------------

def _cadence(conn, job_id: str) -> tuple[int, ...]:
    row = conn.execute("SELECT settings_snapshot -> 'followup_cadence_days' FROM jobs WHERE id = %s",
                       (job_id,)).fetchone()
    val = row[0] if row else None
    if isinstance(val, list) and all(isinstance(v, int) for v in val):
        return tuple(val)
    return DEFAULT_CADENCE


def _dated_actions(conn, job_id: str, efm_version: int | None) -> dict[str, str]:
    """Approved playbook actions with a date. The approved playbook (step 12) is not built; the actions step 10
    proposed are the only ones there are, and only those with a `by` other than set_at_review count."""
    if efm_version is None:
        return {}
    from services.orchestrator import hooks

    hook = hooks.get("step10_findings")
    subs = hook(conn, job_id, efm_version) if hook else None
    return {a.get("action_id"): a.get("by") for s in subs or [] for a in s["payload"].get("actions") or []
            if a.get("by") and a.get("by") != "set_at_review"}


def handle_followup_plan(conn, sctx) -> dict:
    from pg.audit import append
    from pg.core.periods import Calendar, resolve
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    from pg.outputs import jobs as J
    from pg.prescribe.radar import BANNED_WORDS

    job = J.load_job(conn, sctx.task["job_id"])
    if job["delivered_at"] is None:
        raise J.stage_locked("Follow-ups are planned after delivery, and this job is not delivered.",
                             "Wait until the job is delivered.")
    doc, where = rules()
    by_id = rule_index(doc)
    figs = _figures(conn, job["id"], {})
    actions = _dated_actions(conn, job["id"], figs.efm_version)
    radar = {r[0] for r in conn.execute("SELECT id::text FROM radar_items WHERE job_id = %s AND status = 'shown'",
                                        (job["id"],)).fetchall()}
    cadence = _cadence(conn, job["id"])
    probs = check_plan(sctx.payload, rules_by_id=by_id, cadence=cadence, actions=actions, radar_ids=radar,
                       forecast_refs=set(), figs=figs, banned=BANNED_WORDS)
    if probs:
        raise TivorError("invalid", "SCHEMA", "The follow-up plan did not pass code's checks: " + "; ".join(probs[:10])
                         + ".", "Fix each point and send it again.", details={"problems": probs})
    country, fy, week_end = conn.execute("SELECT country::text, fy_start_month, fy_week_end FROM clients WHERE id = %s",
                                         (job["client_id"],)).fetchone()
    last_end = None
    if figs.periods:
        try:
            last_end = resolve(Calendar(country, int(fy), week_end), figs.periods[-1])[1]
        except (ValueError, KeyError):
            last_end = None
    delivered = job["delivered_at"].date()
    dek, _ = client_dek(conn, job["client_id"])
    made = []
    for f in sctx.payload.get("followups") or []:
        rule = by_id[f["rule_id"]]
        anchor = None
        if f["kind"] == "action_due":
            anchor = period_end_after(delivered, actions[f["source_ref"].partition(":")[2]], int(fy), week_end)
        when = due_on(rule, delivered_on=delivered, anchor=anchor, fy_start_month=int(fy), last_period_end=last_end,
                      fy_week_end=week_end)
        if when is None:
            raise TivorError("invalid", "SCHEMA", f"Code could not work out a date for {f['followup_key']}.",
                             "List it under skipped with reason no_date.")
        fid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
        body = json.dumps({"what_to_check": f["what_to_check_tpl"], "data_needed": f.get("data_needed_tpl"),
                           "next_step": f["next_step_tpl"]}, ensure_ascii=False).encode("utf-8")
        conn.execute(
            """INSERT INTO followups (id, job_id, client_id, followup_key, kind, rule_id, source_ref, metric_refs,
                                      title_enc, body_enc, owner_role, due_on, created_by_task)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (fid, job["id"], job["client_id"], f["followup_key"], f["kind"], f["rule_id"], f["source_ref"],
             f["metric_refs"], encrypt_value(dek, f["title_tpl"].encode("utf-8"), table="followups",
                                             column="title_enc", row_id=fid),
             encrypt_value(dek, body, table="followups", column="body_enc", row_id=fid), f["owner_role"], when,
             sctx.task["id"]))
        append(conn, actor_kind="code", channel="code", action="followup.created", outcome="ok", job_id=job["id"],
               client_id=job["client_id"], reason=f"{f['rule_id']} {f['source_ref']} due {when.isoformat()}")
        made.append({"followup_key": f["followup_key"], "due_on": when.isoformat()})
    return {"followups_created": made, "rules_used": where}
