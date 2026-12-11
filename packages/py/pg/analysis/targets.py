"""Targets from actions and levers (04 §12.2 "Targets from actions and levers", E2E F3, PD-06; AN-T05, AN-T06) for the
accepted step-10 analysis. Owner: Priyanka (Diagnose). Code works out every target; the analyst types no value and
no date.

    build_targets(payload, view, delivery, fy_start_month=1, industry_group=None)   # pure: list of targets
    step10_targets(conn, job_id, efm_version, delivery)                            # the accepted analysis's targets
    target_signoff_items(targets)                                                  # the §16 items they add

One target per action of the accepted analyst_tree.v2:

    from    the target metric's figure in the main period (its own tag)
    to      past_period lever: the same metric's figure in the named past full year, tag D;
            benchmark lever: the registered benchmark's reference value (the industry pack, registry/industries), tag A
    by      a calendar date from the delivery date and the horizon (next_month_end / next_quarter_end /
            next_year_end, the client's fiscal year), pg.diagnose.analysis.by_date
    status  "projection"; or "set_at_review" when the target metric, the horizon or the lever basis is
            set_at_review, or there is no lever: then from / to / by stay empty and `line` is the fixed text
            "Target and date set by <owner role> at review" that {{block:target_and_date:<action_id>}} prints

Values stay decimal strings (never a float). Nothing is stored: the targets are worked out again from the accepted
submission and the admitted locked model, so they always match them. The `targets` table, the writer's
{{block:target_and_date}} / {{block:turnaround}} rendering and the sign-off list (approval refused while an item is
open) belong to steps 12 and 14; they read these functions.
"""

from __future__ import annotations

from datetime import date

from pg.core.errors import TivorError

OPEN = "set_at_review"


def _line(owner_role: str) -> str:
    return f"Target and date set by {owner_role} at review"


def _benchmark(industry_group: str | None, ref: str) -> dict | None:
    from pg.diagnose import registry

    for pack in (industry_group, "generic"):
        if not pack:
            continue
        try:
            hit = registry.benchmarks(pack).get(ref)
        except (FileNotFoundError, OSError):
            continue
        if hit is not None:
            return hit
    return None


def _short_year(view, lever: dict) -> bool:
    """D185: a past-period target from a fiscal year the records cover only in part (fewer than 12 listed months)
    is not a fair goal for a full main year (§14.3 periods of the same kind; write_test periods_comparable), so
    the target is left to the reviewer. J-2026-41D95A 2026-12-08: the related-party target was the earlier year's
    shorter-span figure. Only when the model lists months; otherwise unchanged."""
    if lever.get("target_basis") != "past_period":
        return False
    pid = (lever.get("target_ref") or "").rpartition("@")[2]
    periods = getattr(view, "periods", {}) or {}
    year = periods.get(pid)
    months = [p for p in periods.values() if p.get("kind") == "month"]
    if not year or year.get("kind") != "fy" or not months:
        return False
    inside = sum(1 for m in months if year["start"] <= m["start"] and m["end"] <= year["end"])
    return inside < 12


def build_targets(payload: dict, view, delivery: date, *, fy_start_month: int = 1,
                  industry_group: str | None = None, fy_week_end: str | None = None) -> list[dict]:
    """The targets of one accepted analyst_tree.v2 payload against the locked model it was checked on (a
    pg.diagnose.locked_view.LockedView). Raises SCHEMA if a measurable target can no longer be worked out (the
    submit checks guarantee it can)."""
    from pg.diagnose.analysis import by_date

    mp = view.main_period()
    levers = {lv.get("action_id"): lv for lv in payload.get("levers") or []}
    out = []
    for a in payload.get("actions") or []:
        aid, metric, horizon = a.get("action_id"), a.get("target_metric"), a.get("by")
        lv = levers.get(aid)
        t = {"target_id": f"T-{aid}", "action_id": aid, "owner_role": a.get("owner_role"), "metric": metric,
             "horizon": horizon}
        if OPEN in (metric, horizon) or lv is None or lv.get("target_basis") == OPEN or _short_year(view, lv):
            out.append(t | {"status": OPEN, "from": None, "to": None, "by": None, "line": _line(a.get("owner_role"))})
            continue
        frm = view.get(metric, mp) if mp else None
        if frm is None or frm.get("value") is None:
            raise TivorError("invalid", "SCHEMA", f"Action {aid}: {metric} has no figure in the main period.",
                             "Tell an admin: the accepted analysis no longer matches its locked model.")
        t["from"] = {"figure": f"m:{metric}@{mp}", "value": frm["value"], "tag": frm["tag"]}
        if lv.get("target_basis") == "past_period":
            mid, _, pid = (lv.get("target_ref") or "").rpartition("@")
            to = view.get(mid, pid)
            if to is None or to.get("value") is None:
                raise TivorError("invalid", "SCHEMA", f"Action {aid}: {lv.get('target_ref')} has no figure.",
                                 "Tell an admin: the accepted analysis no longer matches its locked model.")
            t["to"] = {"figure": f"m:{mid}@{pid}", "value": to["value"], "tag": "D"}
        else:
            bm = _benchmark(industry_group, lv.get("target_ref") or "")
            if bm is None or not isinstance(bm.get("reference_value"), str):
                raise TivorError("invalid", "SCHEMA", f"Action {aid}: benchmark {lv.get('target_ref')} is not "
                                 "registered with a decimal-string value.",
                                 "Tell an admin: the industry pack changed after the analysis.")
            t["to"] = {"benchmark": lv["target_ref"], "value": bm["reference_value"], "tag": "A"}
        t["by"] = by_date(horizon, delivery, fy_start_month, fy_week_end).isoformat()
        t["status"] = "projection"
        t["line"] = None
        out.append(t)
    return out


def target_signoff_items(targets: list[dict]) -> list[dict]:
    """The sign-off items (04 §16) the targets add: one open `target_and_date` item per target left to the reviewer.
    Approval is refused while one is open (AN-T06; enforced by step 14)."""
    return [{"kind": "target_and_date", "action_id": t["action_id"], "text": t["line"], "open": True}
            for t in targets if t["status"] == OPEN]


def step10_targets(conn, job_id: str, efm_version: int, delivery: date) -> list[dict] | None:
    """The targets of the accepted analysis of exactly that version (None while none is accepted). Reads the model
    through the analysis input gate (require_admitted, so call it before the transaction writes the audit log)."""
    from pg.analysis.findings import step10_findings
    from pg.analysis.input_gate import read_admitted_model, require_admitted
    from pg.analysis.step10_data import client_info
    from pg.diagnose.locked_view import LockedView

    accepted = step10_findings(conn, job_id, efm_version)
    if not accepted:
        return None
    admitted = require_admitted(conn, job_id, efm_version, purpose="analysis.targets")
    info = client_info(conn, job_id)
    view = LockedView(read_admitted_model(admitted), country=info.country, fy_start_month=info.fy_start_month,
                      fy_week_end=info.fy_week_end)
    return build_targets(accepted[-1]["payload"], view, delivery, fy_start_month=info.fy_start_month,
                         industry_group=info.industry_group, fy_week_end=info.fy_week_end)
