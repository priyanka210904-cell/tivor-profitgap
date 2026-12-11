"""The quarterly re-check plans, kept by code (change request 2026-11-22 A1, A-3, A-4; add-on F-11 §5; 11 §7.8).

    from pg.rediagnosis.plans import sync, start_recheck, prepared
    sync(conn)                                   # the orchestrator loop calls this; safe to repeat, never raises on one plan
    job = start_recheck(conn, user_id, baseline_job_id, reviewer_id)   # "Start the re-check": the pre-filled New job

One plan per client follows the client's latest delivered job (rule fu_rediagnosis_quarter, kind recheck_data):

    scheduled ──(due: 15 days after the fiscal quarter closes)──▶ due ──(a person starts the re-check job)──▶ waiting_files ──(files in)──▶ running
                               └──────────(45 days after due, no files)──────────▶ lapsed (admins told)
    lapsed ──(records arrive: code asks once)──▶ a person restarts it (rediagnosis.restart) ──▶ scheduled, dates from the restart
    an older plan of the same client is paused when a newer delivery replaces its baseline.

When the plan falls due, code does three things once, in the job owner's time zone:
  1. a `recheck_data` follow-up on the baseline job (followups list, Home);
  2. a heads-up "Quarterly re-check due: <client>" to the job owner;
  3. the prepared drafts, encrypted with the client key: the New job draft (client, problem, recheck_of_job_id), the
     records list (every record from the start of the financial year to the end of the new quarter, each in two
     versions) and the client email draft. A person sends the email; Tivor never does (W11).
Nudges on days 7 and 14 are in-app notifications. No AI is involved anywhere here (W8).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from pg.core.log import get_logger
from pg.core.periods import Calendar, _add_months, _month_end, fy_id, fy_start_year
from pg.rediagnosis import schedule as S

log = get_logger(__name__)

TWO_VERSIONS = ("Best results: send two versions of the same records, for example the bank statement as PDF and Excel, "
                "or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the errors that "
                "survived every other check.")        # 05 §5.8, CLAUDE.md §9.2 item 106: verbatim, never shortened
KIND_NAMES = {"bank_statement": "Bank statements", "bank_book": "Bank book (Tally)", "sales_register": "Sales register",
              "purchase_register": "Purchase register", "gl": "General ledger", "tb": "Trial balance",
              "pl": "Profit and loss statement", "bs": "Balance sheet", "day_book": "Day book (Tally)"}
TITLE = "Quarterly re-check due"
ACTIVE = ("scheduled", "due", "waiting_files", "running")
RESTART_ASK = "New records arrived for {client}. Restart quarterly tracking?"


# ---------------------------------------------------------------- pure helpers ---------------------------------------

def last_full_quarter(cal: Calendar, on: date) -> tuple[str, date, date]:
    """The latest fiscal quarter that has ended on or before `on`: (period id, quarter start, quarter end)."""
    y, m = on.year, on.month
    start_year = fy_start_year(cal, on)
    q_index = ((y * 12 + m - 1) - (start_year * 12 + cal.fy_start_month - 1)) // 3   # quarter `on` is in, 0-based
    sy, sm = _add_months(start_year, cal.fy_start_month, 3 * q_index)
    qy, qm = _add_months(sy, sm, -3)                     # the quarter before it has ended
    end = _month_end(*_add_months(qy, qm, 2))
    q_fy = fy_start_year(cal, date(qy, qm, 1))
    q_no = ((qy * 12 + qm - 1) - (q_fy * 12 + cal.fy_start_month - 1)) // 3 + 1
    return f"{fy_id(cal, q_fy)}Q{q_no}", date(qy, qm, 1), end


def records_window(cal: Calendar, due: date) -> dict[str, str]:
    """Year to date: the start of the financial year of the new quarter, to the end of that quarter (A2). The overlap
    with last quarter's locked numbers is what lets H-3 catch a back-dated correction. When the new quarter is the
    first of a financial year, the year to date holds no earlier quarter, so the window starts one quarter earlier
    (the last quarter of the year before) and the overlap is kept."""
    quarter, q_start, q_end = last_full_quarter(cal, due)
    fy_start = date(fy_start_year(cal, q_start), cal.fy_start_month, 1)
    if fy_start == q_start:                               # Q1: no earlier quarter in the year to date
        fy_start = date(*_add_months(q_start.year, q_start.month, -3), 1)
        return {"quarter": quarter, "from": fy_start.isoformat(), "to": q_end.isoformat(), "first_quarter": "yes"}
    return {"quarter": quarter, "from": fy_start.isoformat(), "to": q_end.isoformat()}


def records_list(kinds: list[str], window: dict[str, str]) -> list[str]:
    span = f"{_long(window['from'])} to {_long(window['to'])}"
    names = [KIND_NAMES.get(k, k.replace("_", " ").capitalize()) for k in kinds] or ["Bank statements"]
    return [f"{n}, {span}: PDF and Excel" for n in sorted(dict.fromkeys(names))]


def email_draft(client_name: str, window: dict[str, str], records: list[str]) -> dict[str, str]:
    """Fixed text with no figures (W11: a person sends it)."""
    lines = [TWO_VERSIONS, "",
             f"It is time for your quarterly re-check. Please send every record from {_long(window['from'])} to "
             f"{_long(window['to'])}, not only the new quarter. The overlap lets us check that nothing earlier changed."
             + (" The new quarter starts your financial year, so this also covers the last quarter of the year before."
                if window.get("first_quarter") else ""),
             "", "What we need:"] + [f"- {r}" for r in records] + [
             "", "When the records are in, we compare them with last time and send you what changed."]
    return {"subject": f"{client_name}: records for your quarterly re-check", "body": "\n".join(lines)}


def _long(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b')} {d.year}"


# ---------------------------------------------------------------- the database pass ----------------------------------

def _settings(conn) -> S.Settings:
    """rediag_* settings: the Rules values when set (registry/settings.yaml rows, 02 §5.6), else their defaults."""
    rows = dict(conn.execute("SELECT key, value FROM settings WHERE key LIKE 'rediag%%'").fetchall())
    nudges = rows.get("rediag_nudge_days")
    return S.Settings(int(rows.get("rediag_months", 3)), tuple(int(n) for n in (nudges or (7, 14))),
                      int(rows.get("rediag_lapse_days", 45)), int(rows.get("rediag_close_days", 15)))


def _tz(conn, user_id: str) -> str:
    row = conn.execute("SELECT working_hours->>'tz' FROM users WHERE id = %s", (user_id,)).fetchone()
    return (row and row[0]) or "UTC"


def _latest_deliveries(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT DISTINCT ON (j.client_id) j.id::text, j.client_id::text, j.owner_id::text, j.delivered_at, c.name,
                  c.fy_start_month
             FROM jobs j JOIN clients c ON c.id = j.client_id
            WHERE j.delivered_at IS NOT NULL AND j.status = 'delivered' AND c.status = 'active'
            ORDER BY j.client_id, j.delivered_at DESC""").fetchall()
    return [dict(zip(("job_id", "client_id", "owner_id", "delivered_at", "client_name", "fy_start_month"), r))
            for r in rows]


def _notify(conn, user_ids: list[str], job_id: str, kind: str, text: str) -> None:
    for uid in user_ids:
        conn.execute("INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, %s, %s, %s)",
                     (uid, job_id, kind, text))


def _admins(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT id::text FROM users WHERE 'admin' = ANY(roles) AND status = 'active'")]


def _audit(conn, action: str, d: dict, reason: str) -> None:
    from pg.audit import append
    append(conn, actor_kind="code", channel="code", action=action, outcome="ok", job_id=d["job_id"],
           client_id=d["client_id"], reason=reason)


def _prepare(conn, plan_id: str, d: dict, due: date) -> bytes:
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    country, fy = conn.execute("SELECT country::text, fy_start_month FROM clients WHERE id = %s",
                               (d["client_id"],)).fetchone()
    window = records_window(Calendar(country, int(fy)), due)
    kinds = [r[0] for r in conn.execute(
        """SELECT DISTINCT kind_detected FROM files WHERE job_id = %s AND status <> 'excluded'
             AND kind_detected IS NOT NULL ORDER BY 1""", (d["job_id"],))]
    records = records_list(kinds, window)
    doc = {"job_draft": {"client_id": d["client_id"], "recheck_of_job_id": d["job_id"], "problem": "copied"},
           "records_window": window, "records": records, "two_versions": TWO_VERSIONS,
           "email_draft": email_draft(d["client_name"], window, records)}
    dek, _ = client_dek(conn, d["client_id"])
    return encrypt_value(dek, json.dumps(doc, ensure_ascii=False).encode("utf-8"), table="rediag_plans",
                         column="prepared_enc", row_id=plan_id)


def _followup(conn, d: dict, due: date) -> str:
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    from pg.prescribe.followups import rule_index, rules

    rule = rule_index(rules()[0]).get(S.RULE_ID) or {}
    text = rule.get("default_text") or {}
    key = f"rediag:{due.isoformat()}"
    row = conn.execute("SELECT id::text FROM followups WHERE job_id = %s AND followup_key = %s",
                       (d["job_id"], key)).fetchone()
    if row:
        return row[0]
    fid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
    dek, _ = client_dek(conn, d["client_id"])
    body = json.dumps({"what_to_check": text.get("what_to_check"), "data_needed": text.get("data_needed"),
                       "next_step": text.get("next_step")}, ensure_ascii=False).encode("utf-8")
    conn.execute(
        """INSERT INTO followups (id, job_id, client_id, followup_key, kind, rule_id, source_ref, metric_refs,
                                  title_enc, body_enc, owner_role, due_on)
           VALUES (%s, %s, %s, %s, 'recheck_data', %s, 'job', %s, %s, %s, 'owner', %s)""",
        (fid, d["job_id"], d["client_id"], key, S.RULE_ID, ["all_figures"],
         encrypt_value(dek, (text.get("title") or TITLE).encode("utf-8"), table="followups", column="title_enc",
                       row_id=fid),
         encrypt_value(dek, body, table="followups", column="body_enc", row_id=fid), due))
    return fid


def _plan(conn, d: dict, settings: S.Settings) -> dict:
    tz = _tz(conn, d["owner_id"])
    restarted = conn.execute("SELECT restarted_at FROM rediag_plans WHERE client_id = %s AND baseline_job_id = %s",
                             (d["client_id"], d["job_id"])).fetchone()
    start = [d["delivered_at"]] + ([restarted[0]] if restarted and restarted[0] else [])   # a restart counts anew
    dates = S.plan_dates(start, tz, settings, fy_start_month=int(d.get("fy_start_month") or 1))
    row = conn.execute(
        """INSERT INTO rediag_plans (client_id, baseline_job_id, cadence_months, next_due, state, assignee_tz)
           VALUES (%s, %s, %s, %s, 'scheduled', %s)
           ON CONFLICT (client_id, baseline_job_id) DO UPDATE SET next_due = EXCLUDED.next_due,
                 assignee_tz = EXCLUDED.assignee_tz, cadence_months = EXCLUDED.cadence_months
           RETURNING id::text, state, due_notified_at, nudges_sent, lapsed_at, restart_offered_at""",
        (d["client_id"], d["job_id"], settings.rediag_months, dates.due, tz)).fetchone()
    conn.execute("""UPDATE rediag_plans SET state = 'paused' WHERE client_id = %s AND baseline_job_id <> %s
                       AND state = ANY(%s)""", (d["client_id"], d["job_id"], list(ACTIVE)))
    return {"id": row[0], "state": row[1], "notified": row[2], "nudges": row[3], "lapsed_at": row[4],
            "restart_offered_at": row[5], "dates": dates, "tz": tz}


def _keep_definitions(conn, d: dict) -> None:
    """Record the delivered model's per-metric definition fingerprints once (pg.rediagnosis.run.record_definitions),
    so next quarter's comparison can tell a changed definition from an unrelated registry edit (H-1)."""
    from pg.rediagnosis.run import _open, approved_model_id, record_definitions

    efm = approved_model_id(conn, d["job_id"])
    if efm is None or conn.execute("SELECT 1 FROM efm_definitions WHERE efm_version_id = %s LIMIT 1",
                                   (efm,)).fetchone():
        return
    try:
        with conn.transaction():
            record_definitions(conn, efm, d["client_id"], _open(conn, efm).doc)
    except Exception:                                    # unreadable model: the comparison will say so; the plan goes on
        log.warning("definitions of the delivered model of job %s could not be recorded", d["job_id"])


def _offer_restart(conn, d: dict, p: dict, now: datetime) -> None:
    """Owner decision 2026-12-02 ("ask a person"): a lapsed plan never restarts by itself. When records for the client
    arrive after it lapsed, code asks once: the job owner and the admins are told, and a person restarts it
    (pg.rediagnosis.actions.restart_apply) or leaves it."""
    if p["restart_offered_at"] is not None or p["lapsed_at"] is None:
        return
    arrived = conn.execute(
        """SELECT 1 FROM files f JOIN jobs j ON j.id = f.job_id
            WHERE j.client_id = %s AND j.status <> 'cancelled' AND f.status <> 'excluded' AND f.uploaded_at > %s
            LIMIT 1""", (d["client_id"], p["lapsed_at"])).fetchone()
    if not arrived:
        return
    conn.execute("UPDATE rediag_plans SET restart_offered_at = %s WHERE id = %s", (now, p["id"]))
    _notify(conn, list(dict.fromkeys([d["owner_id"], *_admins(conn)])), d["job_id"], "heads_up",
            RESTART_ASK.format(client=d["client_name"]))
    _audit(conn, "rediagnosis.restart_offered", d, "records arrived after the plan lapsed")


def step_plan(conn, d: dict, settings: S.Settings, now: datetime | None = None) -> str:
    """Bring one client's plan up to date; returns its state."""
    now = now or datetime.now(timezone.utc)
    p = _plan(conn, d, settings)
    _keep_definitions(conn, d)
    if p["state"] == "lapsed":
        _offer_restart(conn, d, p, now)
    if p["state"] in ("paused", "lapsed"):
        return p["state"]
    today = S.local_date(now, p["tz"])
    job = conn.execute(
        """SELECT j.id::text, EXISTS (SELECT 1 FROM files f WHERE f.job_id = j.id AND f.status <> 'excluded')
             FROM jobs j WHERE j.recheck_of_job_id = %s AND j.status <> 'cancelled'
            ORDER BY j.created_at DESC LIMIT 1""", (d["job_id"],)).fetchone()
    recheck_id, files_in = (job[0], bool(job[1])) if job else (None, False)
    state, nudge = S.state_on(today, p["dates"], files_in)
    if state == "due" and recheck_id:
        state = "waiting_files"
    sets: dict[str, Any] = {"state": state, "recheck_job_id": recheck_id}
    if state in ("due", "waiting_files", "lapsed") and p["notified"] is None:
        sets["followup_id"] = _followup(conn, d, p["dates"].due)
        sets["prepared_enc"] = _prepare(conn, p["id"], d, p["dates"].due)
        sets["due_notified_at"] = now
        _notify(conn, [d["owner_id"]], d["job_id"], "heads_up", f"Quarterly re-check due: {d['client_name']}")
        _audit(conn, "rediagnosis.due", d, f"{S.RULE_ID} due {p['dates'].due.isoformat()} ({p['tz']})")
    if nudge and p["nudges"] < nudge and state in ("due", "waiting_files"):
        sets["nudges_sent"] = nudge
        _notify(conn, [d["owner_id"]], d["job_id"], "followup_due",
                f"Reminder: the quarterly re-check for {d['client_name']} is waiting for the client's records.")
    if state == "lapsed":
        sets["lapsed_at"] = now
        _notify(conn, _admins(conn), d["job_id"], "heads_up",
                f"Quarterly re-check lapsed: {d['client_name']} sent no records within "
                f"{settings.rediag_lapse_days} days.")
        _audit(conn, "rediagnosis.lapsed", d, f"no files {settings.rediag_lapse_days} days after due")
    cols = ", ".join(f"{k} = %s" for k in sets)
    conn.execute(f"UPDATE rediag_plans SET {cols} WHERE id = %s", (*sets.values(), p["id"]))
    return state


def sync(conn=None, now: datetime | None = None) -> dict[str, int]:
    """Every client's plan, one transaction per client; one failing client never stops the others."""
    from pg.db.connect import connect

    counts: dict[str, int] = {}
    with (connect() if conn is None else _same(conn)) as c:
        deliveries = _latest_deliveries(c)
        settings = _settings(c)
    for d in deliveries:
        try:
            with (connect() if conn is None else _same(conn)) as c:
                state = step_plan(c, d, settings, now)
            counts[state] = counts.get(state, 0) + 1
        except Exception:
            log.exception("quarterly re-check plan for client %s could not be updated", d["client_id"])
    return counts


class _same:
    """Use the caller's connection (tests) as if it were a fresh one, without closing it."""
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False


def prepared(conn, plan_id: str) -> dict | None:
    from pg.crypto.envelope import open_text
    from pg.crypto.keys import client_dek

    row = conn.execute("SELECT client_id::text, prepared_enc FROM rediag_plans WHERE id = %s", (plan_id,)).fetchone()
    if row is None or row[1] is None:
        return None
    dek, _ = client_dek(conn, row[0], create=False)
    return json.loads(open_text(dek, row[1], table="rediag_plans", column="prepared_enc", row_id=plan_id))
