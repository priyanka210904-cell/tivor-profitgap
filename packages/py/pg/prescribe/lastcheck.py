"""Re-check jobs: "How our last forecast did" (15-FORECAST-TEAM §11.4, §8.7; 11-PROACTIVE §7.8, §9.3; service
`forecast.lastcheck`, 15 §17). Code only: no AI, no typed number.

    check_recheck_of(conn, client_id, earlier_job_id)   # jobs.create / pg_job_create_prepare: the earlier job is valid
    compute(conn, job_id, efm_version)                   # after 10c's compute on a re-check job: writes forecast_checks

A re-check job (`jobs.recheck_of_job_id`) names an earlier, delivered job of the same client. What that job delivered
is its locked model's version (`jobs.current_efm_id`): its forecasts and its shown impacts.

Forecasts (15 §11.4 bullet 1): every point of a delivered forecast whose period is now in this job's locked model as a
verified or derived figure (tag V or D; an assumption is not a record) is compared with its range: `inside` when
low <= actual <= high, `above`, `below`. One row per forecast and period.

Impacts (bullet 2): an impact shown last time is checked once every period of its window is in the records: the same
rule's test (forecast_impacts.TESTS) on the actual path, against the threshold stored with the impact when it was
shown, gives `happened`; otherwise `avoided_actions_done` when at least one of its shown actions was marked done,
else `did_not_happen`. An action counts as marked done when it matches a playbook action (`plan_action_id`) whose
follow-up (`action:<id>`) of the earlier job is `done`; an action with no playbook action has no follow-up, so it is
counted in the total and never as done.

The rows replace this job's earlier rows only when they differ (the 10c step calls this on every pass through it;
the locked model is fixed per version, so a repeat run writes nothing; a follow-up of the earlier job marked done
meanwhile changes the action counts and is written). Display strings are written by
pg.core.format through the earlier job's renderer, so the range reads exactly as it was delivered.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from pg.core.errors import TivorError

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
RECORD_TAGS = ("V", "D")


def check_recheck_of(conn, client_id: str, earlier_job_id: Any) -> str | None:
    """None when no re-check is asked; else the earlier job's id, or a refusal (11 §7.8: a delivered job of the same
    client)."""
    if earlier_job_id in (None, ""):
        return None
    bad = TivorError("invalid", "SCHEMA", "A re-check must name an earlier job of this client that was delivered.",
                     "Pick a delivered job of this client, or start an ordinary job.",
                     details={"field_errors": [{"field": "recheck_of_job_id",
                                                "problem": "not a delivered job of this client"}]})
    if not isinstance(earlier_job_id, str) or not UUID.match(earlier_job_id):
        raise bad
    # delivered: its status says so, or it has a delivery time (a delivered job that went on to be closed or re-opened
    # keeps delivered_at; the quarterly re-check of change request A-12 checks that). One rule on web and chat.
    row = conn.execute("SELECT client_id::text, status::text, delivered_at IS NOT NULL FROM jobs WHERE id = %s",
                       (earlier_job_id,)).fetchone()
    if row is None or row[0] != client_id or not (row[1] == "delivered" or row[2]):
        raise bad
    return earlier_job_id


def _delivered_version(conn, job_id: str) -> int | None:
    row = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s AND j.status = 'delivered'""", (job_id,)).fetchone()
    return int(row[0]) if row else None


def _metric_of(series_id: str, subject_key: str, cfg, industry: str | None) -> str | None:
    """The locked-model metric a series was forecast from (the mapping of forecast.compute.prepare)."""
    from pg.prescribe.forecast.compute import MARGIN

    entry = next((s for k, s in cfg.series.items() if k.replace("[*]", "") == series_id), None)
    if entry is None:
        return None
    metric = str(entry["metric"])
    if metric == "$pack.margin_metric":
        return MARGIN.get(industry or "", "contribution_pct")
    if metric.startswith("party_days_to_pay["):
        return f"party_days_to_pay[{subject_key.split(':', 1)[1]}]" if subject_key.startswith("party:") else None
    return metric


def _actuals(doc: dict) -> dict[tuple[str, str], Decimal]:
    return {(m["id"], m["period"]): Decimal(m["value"]) for m in doc.get("metrics") or []
            if isinstance(m.get("value"), str) and m.get("tag") in RECORD_TAGS and m.get("status") != "not_measurable"}


def _period_label(cal, period_id: str) -> str:
    """The display label of CLAUDE.md §9.3 in the client's calendar ("Jan 2024", "Q1 FY 2024"); an id the client's
    form does not allow (a Live-only week id) keeps the forecast views' label (pg.prescribe.forecast_impacts)."""
    from pg.core import periods
    from pg.prescribe import forecast_impacts as fi

    try:
        return periods.label(cal, period_id)
    except Exception:
        return fi.period_label(period_id)


def _inside(actual: Decimal, low: Decimal, high: Decimal) -> str:
    return "inside" if low <= actual <= high else "above" if actual > high else "below"


def _actions(conn, earlier_job_id: str, impact_id: str) -> tuple[int, int]:
    total, done = conn.execute(
        """SELECT count(*), count(*) FILTER (WHERE EXISTS (
               SELECT 1 FROM followups f WHERE f.job_id = %s AND f.source_ref = 'action:' || a.plan_action_id
                  AND f.status = 'done'))
           FROM forecast_actions a WHERE a.impact_id = %s AND a.status = 'shown'""",
        (earlier_job_id, impact_id)).fetchone()
    return int(done), int(total)


def compute(conn, job_id: str, efm_version: int) -> dict:
    """Write this re-check job's forecast_checks. Returns {applies, forecasts, impacts, waiting, written}."""
    from pg.audit import append
    from pg.prescribe import forecast_impacts as fi
    from pg.prescribe import radar
    from pg.prescribe.forecast import backtest as bt

    from pg.core.periods import calendar_of

    job = conn.execute("""SELECT j.recheck_of_job_id::text, j.client_id::text, c.industry_group, c.country,
                                 c.fy_start_month FROM jobs j
                          JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    if job is None or job[0] is None:
        return {"applies": False, "forecasts": 0, "impacts": 0, "waiting": 0, "written": False}
    earlier, client_id, industry = job[:3]
    cal = calendar_of({"country": job[3], "fy_start_month": job[4]})
    version = _delivered_version(conn, earlier)
    rows: list[tuple] = []
    waiting = 0
    if version is not None and fi.has_forecasts(conn, earlier, version):
        cfg = bt.load_config()
        actual = _actuals(radar.locked_doc(conn, job_id, efm_version))
        then = fi.Renderer(conn, earlier, version, parties=False)
        for f in then.fc.values():
            if f["status"] != "forecast":
                continue
            metric = _metric_of(f["series_id"], f["subject_key"], cfg, industry)
            unit = fi._unit(f["series_id"])
            for p in f["points"]:
                a = actual.get((metric, p["period"])) if metric else None
                if a is None:
                    waiting += 1
                    continue
                result = _inside(a, Decimal(p["low"]), Decimal(p["high"]))
                detail = {"series_id": f["series_id"], "subject_key": f["subject_key"],
                          "low": then.fc_field(f, "low", p["period"]), "high": then.fc_field(f, "high", p["period"]),
                          "actual": then.num(str(a), unit), "low_value": p["low"], "high_value": p["high"],
                          "actual_value": str(a), "period_label": _period_label(cal, p["period"])}
                rows.append(("forecast", f["id"], p["period"], result, None, None, detail))
        for imp in then.fi.values():
            shown = conn.execute("SELECT status FROM forecast_impacts WHERE id = %s", (imp["id"],)).fetchone()[0]
            f = then.fc.get(imp["forecast_id"])
            kind = fi.TESTS.get(imp["rule_id"])
            if shown != "shown" or f is None or kind is None:
                continue
            metric = _metric_of(f["series_id"], f["subject_key"], cfg, industry)
            end = imp["size"].get("window_end")
            periods = [p["period"] for p in f["points"]]
            window = periods[:periods.index(end) + 1] if end in periods else []
            path = [actual.get((metric, pid)) for pid in window] if metric else []
            if not window or any(v is None for v in path):
                waiting += 1
                continue
            fired = fi._test(kind, path, Decimal(imp["size"]["threshold"]), len(path))[0]
            done, total = _actions(conn, earlier, imp["id"])
            result = "happened" if fired else "avoided_actions_done" if done else "did_not_happen"
            detail = {"rule_id": imp["rule_id"], "title": then.fi_field(imp, "title"),
                      "when": _period_label(cal, imp["when"]), "window_end": _period_label(cal, end),
                      "period_label": _period_label(cal, imp["when"])}
            rows.append(("impact", imp["id"], imp["when"], result, done, total, detail))

    def key(r) -> tuple:
        return (r[0], str(r[1]), r[2], r[3], r[4], r[5], json.dumps(r[6], sort_keys=True, ensure_ascii=False))

    stored = conn.execute("""SELECT kind, previous_ref::text, period, result, actions_done, actions_total, detail_enc
                             FROM forecast_checks WHERE job_id = %s""", (job_id,)).fetchall()
    same = sorted(key(r) for r in rows) == sorted(key((*r[:6], json.loads(bytes(r[6])))) for r in stored)
    out = {"applies": True, "forecasts": sum(1 for r in rows if r[0] == "forecast"),
           "impacts": sum(1 for r in rows if r[0] == "impact"), "waiting": waiting, "written": not same}
    if same:
        return out                                     # nothing changed since the last run: no write, no audit row
    with conn.transaction():
        conn.execute("DELETE FROM forecast_checks WHERE job_id = %s", (job_id,))
        for kind, ref, period, result, done, total, detail in rows:
            conn.execute(
                """INSERT INTO forecast_checks (job_id, client_id, previous_job_id, kind, previous_ref, period, result,
                                                actions_done, actions_total, detail_enc)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (job_id, client_id, earlier, kind, ref, period, result, done, total,
                 json.dumps(detail, sort_keys=True, ensure_ascii=False).encode("utf-8")))
        n_fc = sum(1 for r in rows if r[0] == "forecast")
        append(conn, actor_kind="code", channel="code", action="forecast.lastcheck", outcome="ok", job_id=job_id,
               client_id=client_id,
               reason=(f"re-check of {earlier}: {n_fc} forecast points and {len(rows) - n_fc} effects checked, "
                       f"{waiting} not in the records yet" if version is not None
                       else f"re-check of {earlier}: that job has no delivered locked model"))
    return out
