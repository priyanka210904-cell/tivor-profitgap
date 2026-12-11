"""What the client sees each quarter: "Since last time" (change request A4, A5; add-on F-11 §4, D-14).

    from pg.rediagnosis.view import since_last_time, fix_rows
    view = since_last_time(conn, job_id)     # None for a job that re-checks nothing

One read model for every place that shows the comparison (dashboard block 1b, playbook section 1a, the
before-and-after report, the job page, the chat read tool), so they can never disagree. Every number and every word
comes from code: the rediag_diffs rows (already checked on both engines), the fixed texts below, and last quarter's
targets (tag A, never recomputed from new data: H-13). It states what changed, never why.

"Did the fix work?" (A4): each playbook action of the earlier job whose follow-up a person marked done, with the
target set last time (an assumption) next to the measured change of the same metric over the same comparison. When the
metric was not compared like with like, the measured side reads "Not measured yet".
"""

from __future__ import annotations

import json
from typing import Any

PROJECTION_LINE = "A projection is not a promise; this is a record, not a fee."
WHAT_NOT_WHY = "This shows what changed in your records, not why it changed."
TITLE = "Since last time"
PLAYBOOK_TITLE = "Since the last diagnosis"
NOT_MEASURED = "Not measured yet"
VIEW_WORDS = {"quarter": "Quarter on quarter", "year_on_year": "Same quarter last year", "month": "Month by month"}
HEADLINE_TITLE = "The main change for each figure"


def _rows(conn, job_id: str) -> list[dict]:
    cols = ("metric_id", "view", "period_before", "period_after", "display_before", "display_after", "tag_before",
            "tag_after", "comparable", "reason", "change_kind", "change", "pct_change", "pct_note", "direction",
            "wording", "sha_before", "sha_after")
    rows = conn.execute(
        """SELECT metric_id, view, period_before, period_after, display_before, display_after, tag_before, tag_after,
                  comparable, not_comparable_reason, change_kind, change_dec::text, pct_change::text, pct_note,
                  direction, wording, encode(efm_sha256_before, 'hex'), encode(efm_sha256_after, 'hex')
             FROM rediag_diffs WHERE job_id = %s ORDER BY view, metric_id, period_after""", (job_id,)).fetchall()
    return [dict(zip(cols, r)) for r in rows]


def _names(metric_ids) -> dict[str, str]:
    from pg.rediagnosis.run import _registry
    reg = _registry()[1]
    return {m: (reg.get(m) or {}).get("display_name") or m.replace("_", " ").capitalize() for m in metric_ids}


def change_text(r: dict) -> str | None:
    """The change as code prints it (H-7): points for percentages, no % on a zero, flipped or negative base."""
    if not r["comparable"] or r["change"] is None:
        return None
    from decimal import Decimal

    from pg.core.format import fmt
    delta = Decimal(r["change"])
    if r["change_kind"] == "points":
        return fmt(delta, "points")
    if r["pct_change"] is not None:
        return fmt(Decimal(r["pct_change"]), "pct", precision=1, sign=True)
    return {"new": "new", "changed_sign": "changed sign", "negative_base": "no % (below zero last time)"}.get(
        r["pct_note"] or "", "no change" if delta == 0 else None)


def sentence(r: dict, name: str) -> str:
    """One fixed sentence per figure (H-9: comparison sentences come from code only)."""
    if not r["comparable"]:
        return f"{name}: not comparable ({r['reason']})."
    tail = f" ({change_text(r)})" if change_text(r) not in (None, "no change") else ""
    return (f"{name}: {r['display_before']} in {r['period_before']}, {r['display_after']} in {r['period_after']}"
            f"{tail}: {r['wording']}.")


def fix_rows(conn, job_id: str, baseline_id: str, rows: list[dict]) -> list[dict]:
    from pg.analysis.findings import step10_findings
    from pg.analysis.step10_data import client_info
    from pg.analysis.targets import build_targets
    from pg.diagnose.locked_view import LockedView
    from pg.rediagnosis.run import _open, approved_model_id

    done = {r[0]: r[1] for r in conn.execute(
        """SELECT split_part(source_ref, ':', 2), done_at FROM followups
            WHERE job_id = %s AND kind = 'action_due' AND status = 'done' AND source_ref LIKE 'action:%%'""",
        (baseline_id,)).fetchall()}
    if not done:
        return []
    efm = approved_model_id(conn, baseline_id)
    version = conn.execute("SELECT version FROM efm_versions WHERE id = %s", (efm,)).fetchone()[0]
    accepted = step10_findings(conn, baseline_id, version)
    if not accepted:
        return []
    info = client_info(conn, baseline_id)
    view = LockedView(_open(conn, efm).doc, country=info.country, fy_start_month=info.fy_start_month)
    delivered = conn.execute("SELECT delivered_at FROM jobs WHERE id = %s", (baseline_id,)).fetchone()[0]
    targets = build_targets(accepted[-1]["payload"], view, delivered.date(), fy_start_month=info.fy_start_month,
                            industry_group=info.industry_group)
    from pg.rediagnosis.compare import headline_rows
    measured = {r["metric_id"]: r for r in headline_rows(rows)}   # H-12: a seasonal metric is measured year on year
    out = []
    for t in targets:
        if t["action_id"] not in done:
            continue
        m = measured.get(t["metric"])
        ok = m is not None and m["comparable"]
        out.append({
            "action_id": t["action_id"], "owner_role": t["owner_role"], "metric": t["metric"],
            "done_on": done[t["action_id"]].date().isoformat(),
            "projected": None if t["status"] != "projection" else
            {"from": t["from"]["value"], "to": t["to"]["value"], "tag": "A", "label": "assumption"},
            "measured": {"period_before": m["period_before"], "period_after": m["period_after"],
                         "before": m["display_before"], "after": m["display_after"], "change": change_text(m),
                         "direction": m["direction"], "wording": m["wording"]} if ok else None,
            "measured_text": None if ok else NOT_MEASURED})
    return out


def new_problems(conn, job_id: str, baseline_id: str) -> list[dict]:
    """Radar items shown on this job whose rule and figure were not shown last time (A: "new problems")."""
    old = {(r[0], r[1].partition("@")[0]) for r in conn.execute(
        "SELECT rule_id, figure_ref FROM radar_items WHERE job_id = %s AND status = 'shown'", (baseline_id,))}
    return [{"rule_id": r[0], "figure_ref": r[1], "rank": r[2]} for r in conn.execute(
        "SELECT rule_id, figure_ref, rank FROM radar_items WHERE job_id = %s AND status = 'shown' ORDER BY rank",
        (job_id,)) if (r[0], r[1].partition("@")[0]) not in old]


def since_last_time(conn, job_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT recheck_of_job_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None or row[0] is None:
        return None
    baseline = row[0]
    rows = _rows(conn, job_id)
    names = _names({r["metric_id"] for r in rows})
    for r in rows:
        r["name"] = names[r["metric_id"]]
        r["change_text"] = change_text(r)
        r["sentence"] = sentence(r, r["name"])
    restated = [dict(zip(("metric_id", "period", "before", "after", "confirmed"), r)) for r in conn.execute(
        """SELECT metric_id, period, value_before::text, value_after::text, confirmed_by IS NOT NULL
             FROM rediag_restatements WHERE job_id = %s ORDER BY metric_id, period""", (job_id,))]
    try:
        fixes = fix_rows(conn, job_id, baseline, rows)
    except Exception:                                   # no accepted analysis on the earlier job: nothing to show
        fixes = []
    from pg.prescribe.whats_coming_view import lastcheck_view
    from pg.rediagnosis.benchmarks import comparison_lines
    from pg.rediagnosis.compare import headline_rows
    headline = headline_rows(rows)
    views = {}
    for r in rows:
        views.setdefault(r["view"], []).append(r)
    return {
        "job_id": job_id, "baseline_job_id": baseline, "title": TITLE, "playbook_title": PLAYBOOK_TITLE,
        "what_not_why": WHAT_NOT_WHY, "projection_line": PROJECTION_LINE, "headline_title": HEADLINE_TITLE,
        "fingerprints": {"before": rows[0]["sha_before"] if rows else None,
                         "after": rows[0]["sha_after"] if rows else None},
        "views": [{"view": v, "title": VIEW_WORDS[v], "rows": views[v]} for v in ("quarter", "year_on_year", "month")
                  if v in views],
        # H-12: one headline per figure (seasonal ones year on year); the summary lists come from the headlines only,
        # so a seasonal dip quarter on quarter is never counted as "worse" when the year-on-year view rose
        "headline": headline,
        "improved": [r for r in headline if r["direction"] == "improved"],
        "worse": [r for r in headline if r["direction"] == "worse"],
        "not_comparable": [r for r in rows if not r["comparable"]],
        "restatements": restated, "fixes": fixes, "new_problems": new_problems(conn, job_id, baseline),
        "forecast_check": lastcheck_view(conn, job_id),
        "industry": comparison_lines(conn, job_id),
    }


def read_back(text: str, view: dict) -> list[str]:
    """H-10: every locked display string of a comparable row (each view, and each headline sentence) that is not found
    exactly as printed in `text` (a rendered report, playbook or page). [] when everything reads back."""
    rows = [r for v in view.get("views") or [] for r in v.get("rows") or []]
    want = [s for r in rows if r.get("comparable") for s in (r.get("display_before"), r.get("display_after")) if s]
    want += [r["sentence"] for r in view.get("headline") or [] if r.get("comparable") and r.get("sentence")]
    return [s for s in dict.fromkeys(want) if s not in text]


def block_mismatches(block: dict, view: dict) -> list[str]:
    """H-10 for dashboard block 1b: each row the block shows must carry exactly the locked view's display strings and
    word for that figure, view and period (the block is built from the view; a later edit must not change a figure)."""
    def key(r):
        return (r.get("metric_id"), r.get("period_before"), r.get("period_after"))

    def fields(r):
        return (r.get("display_before"), r.get("display_after"), r.get("wording"), r.get("comparable"))

    locked = {(v["view"],) + key(r): fields(r) for v in view.get("views") or [] for r in v.get("rows") or []}
    shown = {(v["view"],) + key(r): fields(r) for v in block.get("views") or [] for r in v.get("rows") or []}
    out = [f"{k[1]} ({k[0]}, {k[3]})" for k in sorted(set(locked) | set(shown), key=str)
           if locked.get(k) != shown.get(k)]
    return out


def to_json(view: dict | None) -> str:
    return json.dumps(view, ensure_ascii=False, sort_keys=True, default=str)
