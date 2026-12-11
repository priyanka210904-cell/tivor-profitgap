"""Sub-step 10c What's coming, the part after compute: impact candidates, actions now with their registered effects,
the forecast_write submit checks (C-F1..C-F10), the store, the renderer and the display rows (04 step 10c, 10c-2,
10c-3; 15-FORECAST-TEAM §5.7-§5.8, §6, §7, §10.3-§10.6; CLAUDE.md §9.2 items 107, 128, 132; N2, N11, W13).

    from pg.prescribe.forecast_impacts import prepare_job, handle_forecast_write, list_whats_coming
    block = prepare_job(conn, job_id, efm_version)       # code runs forecast_rules.yaml impact_rules on the replays
    handle_forecast_write(conn, ctx)                     # the owner handler of pg_submit_forecast_write (#132)
    list_whats_coming(conn, job_id)                      # display rows (shown items only by default)

What code does and what it never does:
- Reads only what compute (10c-1, pg.prescribe.forecast) wrote: `forecasts` rows (status, points, track record) and
  the chosen method's `forecast_backtests.replays_enc` (the replays block: `paths` = each past error path applied to
  today's forecast, `windows` = independent windows). It never refits, re-ranges or tunes a forecast.
- An impact exists only when an impact rule fires on those paths (FP8). when / how likely / how big, severity,
  must-show and code's order are worked out here with exact decimals (15 §5.8, §6.2-§6.4). A rule whose inputs code
  does not have (a threshold input, scheduled payments by date, covenant facts, pack KPI limits, a party) "could not
  run" and is counted with its reason, never guessed (N5).
- Actions now: the rule's registered actions whose formula inputs are bound and whose every lever has a source; the
  effect is applied to every replay at the Cautious, Expected and Ambitious presets and the rule re-run (15 §7.2).
  Code orders them by effect (15 §7.4); the AI cannot reorder (C-F4).
- Every item is a forecast: tag A, the "Forecast" label, strength at most moderate (15 §7.5).
- Real clients are refused while registry/forecast_rules.yaml is a draft (CLAUDE.md §9.2 items 101, 129).

Interface assumptions (reported in the P4-b report):
- Threshold and effect inputs (`b.` names such as fixed_monthly, loan_monthly, overdue_top) are read from the forecast
  row's `params["bindings"]` and, failing that, from a locked-model metric of the same id at its latest period.
  P4-a's compute does not write bindings yet, so on real data most rules report "could not run" until it does.
- forecast_impacts.size_enc (code JSON) also keeps the "if all the actions are done" result and the AI's also_helps
  references (the DDL has no other place for them).
- a recommendation for subject 'forecast_action' has the one option 'act_now' (0017; effect = the action's code
  effect); pg.prescribe.recommend allows one option for it (D91).
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

import yaml

from pg.audit import append
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.prescribe import projection_formulas as pf
from pg.prescribe import radar

REGISTRY = Path(__file__).resolve().parents[4] / "registry"
RULES_FILE = REGISTRY / "forecast_rules.yaml"
CANDIDATES_KEY = "forecast_candidates"
PURPOSE = "prescribe.forecast"
SEV_ORDER = {"high": 0, "medium": 1, "low": 2}
STRENGTH_CAP = "moderate"                                   # 15 §7.5: forecast figures count as A
PRESETS = ("cautious", "expected", "ambitious")
NOT_CHOSEN_IMPACT = ("weaker", "not_material", "cannot_follow_proof")
NOT_CHOSEN_ACTION = ("weaker", "not_doable_now", "conflicts_with_plan", "cannot_follow_proof")
FI_FIELDS = frozenset("""when when_distance earliest latest likelihood_word hits replays windows held_at_when
    tested_at_when rel_called rel_happened floor floor_basis floor_period lowest_low lowest_mid lowest_high short_mid
    short_high size_low size_mid size_high size_days limit window_end window_label depth_high step_points
    value_per_step event_label title""".split())
FC_FIELDS = frozenset("""low middle high total_low total_middle total_high basis_from basis_to horizon horizon_label
    horizon_far_label method_plain held tested held_far tested_far typical_miss change_at needed have fix_needed
    history_period best_period driver_label covenant_label kpi_label""".split())
FA_FIELDS = frozenset("by from_word to_word from_hits to_hits replays gain title cost_line_label".split())

# How each rule's test runs on a path (15 §6.1); the threshold comes from _threshold.
TESTS = {"fi_cash_below_floor": "min_below", "fi_cash_below_zero": "min_below",
         "fi_margin_below_breakeven": "min_below", "fi_customer_late_pay": "max_above",
         "fi_concentration_rising": "max_at_or_above", "fi_collections_slowdown": "max_above",
         "fi_revenue_drop": "sum_below"}
NEEDS_DATA = {"fi_loan_payment_gap": "the loan repayment schedule by date",
              "fi_payables_bunching": "supplier bills by due week",
              "fi_statutory_due_shortfall": "verified statutory due dates and amounts",
              "fi_covenant_breach": "covenant facts with their limits",
              "fi_pack_kpi_breach": "the pack's sourced, owner-confirmed KPI limits"}
_PH = re.compile(r"\{\{([^{}]*)\}\}")
_FI = re.compile(r"^fi:([A-Za-z0-9_.:-]+?)\.([a-z_]+)$")
_FC = re.compile(r"^fc:([A-Za-z0-9_\[\]:-]+?)\.([a-z_]+)(?:@([A-Za-z0-9_-]+))?$")
_FA = re.compile(r"^fa:(all@)?([A-Za-z0-9_.:-]+?)\.([a-z_]+)(?:\|sc=(cautious|expected|ambitious))?$")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# --- the catalogue ------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=4)
def _load(path: str, sha: str) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def registry_sha(path: Path | None = None) -> str:
    return hashlib.sha256(Path(path or RULES_FILE).read_bytes()).hexdigest()


def load_rules(path: Path | None = None) -> dict:
    p = Path(path or RULES_FILE)
    return _load(str(p), registry_sha(p))


def require_rules_allowed(is_synthetic: bool, path: Path | None = None) -> None:
    """CLAUDE.md §9.2 items 101, 129: a real client is refused while registry/forecast_rules.yaml is a draft."""
    if is_synthetic is True:
        return
    if (load_rules(path) or {}).get("status") != "approved":
        raise TivorError(
            "refused", "REFUSED_PREFLIGHT",
            "What's coming for a real client needs owner-approved rules, and registry/forecast_rules.yaml is still a "
            "draft.", "Ask the owner to approve the forecast rules. Until then, only synthetic clients get it.",
            details={"refusal": "REGISTRY_NOT_APPROVED", "drafts": ["registry/forecast_rules.yaml"]})


def caps(settings: Mapping[str, Any] | None, rules: dict | None = None) -> tuple[int, int]:
    d = (rules or load_rules()).get("defaults") or {}
    n = int(d.get("max_impacts_shown", 3))
    try:
        n = min(n, int((settings or {}).get("forecast_max_impacts", n)))
    except (TypeError, ValueError):
        pass
    return max(n, 0), int(d.get("max_actions_per_impact", 3))


# --- the pure parts: likelihood, severity, order statistics (15 §5.7, §5.8, §6.3) ----------------------------------

def likelihood(share: Decimal, windows: int, rules: dict | None = None) -> str:
    """'hidden' below the lowest share; 'not_given' with fewer than 2 independent windows; else the word."""
    lk = (rules or load_rules())["likelihood"]
    words = lk["words"]
    if share < Decimal(words["unlikely"]["min_share"]):
        return "hidden"
    if windows < int(lk["windows"]["none_below"]):
        return "not_given"
    for w in ("likely", "possible", "unlikely"):
        if share >= Decimal(words[w]["min_share"]):
            return w
    return "hidden"                                                     # pragma: no cover


def severity(word: str, windows: int, size: Decimal, materiality: Decimal, earliest: int, grain: str,
             rules: dict | None = None) -> str | None:
    """The one rule set, in order (15 §6.3; registry severity.steps). None = not raised (listed for the team)."""
    r = rules or load_rules()
    if word == "hidden":
        return None
    if word == "unlikely":
        return "low"
    if size < materiality:
        return None
    sev = "high" if size >= 2 * materiality else "medium"
    if sev == "high" and earliest > int(r["severity"]["act_soon_within"][grain]):
        sev = "medium"
    if sev == "high" and (word == "not_given" or windows < int(r["likelihood"]["windows"]["cap_below"])):
        sev = "medium"
    return sev


def order_stats(values: list[Decimal], level: Decimal = Decimal("0.8")) -> tuple[Decimal, Decimal, Decimal]:
    """(low, middle, high) by the split-conformal order statistics of 15 §5.7 (1-based ranks)."""
    s = sorted(values)
    n = len(s)
    tail = (1 - level) / 2
    k_lo = max(1, math.floor((n + 1) * tail))
    k_hi = min(n, math.ceil((n + 1) * (1 - tail)))
    mid = math.ceil(n / 2)
    return s[k_lo - 1], s[mid - 1], s[k_hi - 1]


def _median(values: list[Decimal]) -> Decimal:
    s = sorted(values)
    return s[math.ceil(len(s) / 2) - 1]


# --- reading what compute wrote -----------------------------------------------------------------------------------

def _forecast_rows(conn, job_id: str, efm_version: int) -> list[dict]:
    rows = conn.execute(
        """SELECT f.id::text, f.series_id, f.subject_key, f.grain, f.status, f.params, f.basis_from, f.basis_to,
                  f.horizon, f.points_enc, f.track_h1_held, f.track_h1_tested, f.track_far_held, f.track_far_tested,
                  f.track_by_h, f.typical_miss::text, f.method, f.cant_reason, b.replays_enc
           FROM forecasts f LEFT JOIN forecast_backtests b ON b.forecast_id = f.id AND b.chosen
           WHERE f.job_id = %s AND f.efm_version = %s ORDER BY f.series_id, f.subject_key""",
        (job_id, efm_version)).fetchall()
    keys = ("id", "series_id", "subject_key", "grain", "status", "params", "basis_from", "basis_to", "horizon",
            "points", "h1_held", "h1_tested", "far_held", "far_tested", "by_h", "typical_miss", "method",
            "cant_reason", "replays")
    out = []
    for r in rows:
        d = dict(zip(keys, r))
        d["points"] = json.loads(bytes(d["points"])) if d["points"] else []
        d["replays"] = json.loads(bytes(d["replays"])) if d["replays"] else None
        d["params"] = d["params"] or {}
        out.append(d)
    return out


def has_forecasts(conn, job_id: str, efm_version: int) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM forecasts WHERE job_id = %s AND efm_version = %s)",
                        (job_id, efm_version)).fetchone()[0]


def _year_slots(conn, job_id: str, doc: dict) -> tuple[str, str]:
    """(main year, the full year before it) as steps 10-11 see them (locked_view.main_period: the latest FULL fiscal
    year). The model lists years, then quarters, months and maybe ALL, so the list's last entries are a month or the
    three-year total, never "the latest year" (J-2026-41D95A, 2026-12-02: $fy resolved to M2026-07)."""
    from pg.analysis import step10_data as D
    from pg.diagnose.locked_view import LockedView

    info = D.client_info(conn, job_id)
    view = LockedView(doc, country=info.country, fy_start_month=info.fy_start_month, fy_week_end=info.fy_week_end)
    main = view.main_period() or ""
    years = sorted((p for p in view.periods.values() if p["kind"] == "fy"), key=lambda p: p["end"])
    ids = [y["id"] for y in years]
    prev = ids[ids.index(main) - 1] if main in ids and ids.index(main) > 0 else ""
    return main, prev


def _latest_metrics(doc: dict, main: str = "") -> dict[str, str]:
    """Each metric's figure in the main year when it has one, else its latest listed figure."""
    out: dict[str, str] = {}
    periods = {p: i for i, p in enumerate(doc.get("periods") or [])}
    if main in periods:
        periods[main] = len(periods) + 1                 # the main year wins over any later-listed period
    best: dict[str, int] = {}
    for m in doc.get("metrics") or []:
        if isinstance(m.get("value"), str) and m.get("tag") in ("V", "D"):
            rank = periods.get(m.get("period"), -1)
            if rank >= best.get(m["id"], -2):
                best[m["id"]], out[m["id"]] = rank, m["value"]
    return out


def _bindings(f: dict, model: dict[str, str]) -> dict[str, Decimal]:
    b = {k: Decimal(v) for k, v in model.items()}
    for k, v in ((f["params"] or {}).get("bindings") or {}).items():
        b[k] = Decimal(str(v))
    return b


def _paths(f: dict) -> list[list[Decimal]]:
    rep = f["replays"] or {}
    return [[Decimal(v) for v in p] for p in rep.get("paths") or []]


def _series_kind(series_id: str) -> str:
    if series_id.startswith("fc_cash"):
        return "balance"
    if "days" in series_id:
        return "days"
    if "margin" in series_id:
        return "margin"
    return "other"


def _unit(series_id: str) -> str:
    return "pct" if ("share" in series_id or "margin" in series_id) else "days" if "days" in series_id else "money"


def period_label(pid: str | None) -> str:
    m = re.match(r"^M(\d{4})-(\d{2})$", pid or "")
    return f"{_MONTHS[int(m.group(2)) - 1]} {m.group(1)}" if m else (pid or "")


# --- the impact rules on the paths -----------------------------------------------------------------------------------

class _CouldNotRun(Exception):
    pass


def _run(formula: str, b: dict[str, Decimal], l: dict[str, Decimal]) -> Decimal:
    tree = pf.parse(formula)
    missing = [f"{ns}.{n}" for ns, n in pf.names(tree) if n not in {"b": b, "l": l}.get(ns, {})]
    if missing:
        raise _CouldNotRun("needs " + ", ".join(sorted(missing)))
    return pf.evaluate(tree, {"b": b, "l": l})


def _fixed_levers(rules: dict) -> dict[str, Decimal]:
    fl = rules["floors"]
    out = {k: Decimal(v["value"]) for k, v in fl["materiality_base"]["levers"].items()}
    out.update({k: Decimal(v["value"]) for k, v in fl["safety_floor"]["rules"]["two_weeks_fixed"]["levers"].items()})
    return out


def _param(rule: dict, name: str) -> Decimal:
    return Decimal(str(((rule.get("params") or {}).get(name) or {}).get("value")))


def _threshold(rule_id: str, rule: dict, b: dict, l: dict, rules: dict, settings: Mapping) -> Decimal:
    if rule_id == "fi_cash_below_zero":
        return Decimal(0)
    if rule_id == "fi_cash_below_floor":
        days = settings.get("forecast_floor_days")
        lv = dict(l, floor_days=Decimal(str(days))) if days is not None else l
        return _run(rules["floors"]["safety_floor"]["rules"]["two_weeks_fixed"]["formula"], b, lv)
    if rule_id == "fi_margin_below_breakeven":
        return _run(rules["floors"]["breakeven_margin"]["formula"], b, l)
    if rule_id == "fi_customer_late_pay":
        return _run("b.agreed_terms", b, l) + _param(rule, "late_margin_days")
    if rule_id == "fi_concentration_rising":
        return _param(rule, "share_limit")
    if rule_id == "fi_collections_slowdown":
        return _run("b.days_receivable_latest", b, l) + _param(rule, "days_margin")
    if rule_id == "fi_revenue_drop":
        return (1 - _param(rule, "drop_limit")) * _run("b.same_months_last_year", b, l)
    raise _CouldNotRun("no test for this rule")                    # pragma: no cover


def _materiality(rule: dict, b: dict, l: dict) -> Decimal:
    m = rule.get("materiality") or {}
    if "formula" in m:
        return _run(m["formula"], b, l)
    try:
        return Decimal(str(m.get("value")))
    except Exception as exc:                                       # "per KPI in the pack"
        raise _CouldNotRun("no materiality") from exc


def _test(kind: str, path: list[Decimal], thr: Decimal, w: int) -> tuple[bool, int, Decimal, Decimal]:
    """(fires, first period 1-based, size past the threshold, the path statistic) on the window."""
    p = path[:w]
    if kind == "sum_below":
        stat = sum(p, Decimal(0))
        return stat < thr, len(p), thr - stat, stat
    if kind == "min_below":
        stat = min(p)
        first = next((i + 1 for i, v in enumerate(p) if v < thr), 0)
        return stat < thr, first, thr - stat, stat
    stat = max(p)
    hit = (lambda v: v >= thr) if kind == "max_at_or_above" else (lambda v: v > thr)
    first = next((i + 1 for i, v in enumerate(p) if hit(v)), 0)
    return hit(stat), first, stat - thr, stat


def _better_gain(kind: str, old: Decimal, new: Decimal) -> Decimal:
    return new - old if kind in ("min_below", "sum_below") else old - new


def _window(rule: dict, grain: str) -> int:
    w = rule.get("window") or {}
    return int(next(iter(w.values()))) if w else 0


def _assess(kind: str, paths: list[list[Decimal]], thr: Decimal, w: int) -> dict:
    res = [_test(kind, p, thr, w) for p in paths]
    fired = [r for r in res if r[0]]
    return {"hits": len(fired), "firsts": [r[1] for r in fired], "sizes": [r[2] for r in fired],
            "stats": [r[3] for r in res]}


# --- actions now: effects on the paths (15 §7.2) --------------------------------------------------------------------

def _apply(path: list[Decimal], kind: str, out: dict[str, Decimal]) -> list[Decimal]:
    at_key = "at_month" if kind == "days_reduction" and "at_month" in out else "at"
    i0 = max(int(out.get(at_key, Decimal(1))) - 1, 0)
    res = list(path)
    for i in range(i0, len(res)):
        if kind in ("one_off_inflow", "receipts_sooner"):
            res[i] += out["amount"]
        elif kind == "shift_outflow":
            if i < i0 + int(out["delay"]):
                res[i] += out["amount"]
        elif kind == "reduce_outflow_recurring":
            res[i] += out["amount"] * (i - i0 + 1)
        elif kind == "margin_points":
            res[i] += out["points"]
        elif kind == "days_reduction":
            res[i] -= out["days"]
    return res


def _effect_kind(action: dict, series_kind: str) -> str | None:
    by = action.get("effect_kind_by_series") or {}
    kind = by.get("party_days_to_pay") if series_kind == "days" and by else action["effect_kind"]
    ok = {"balance": ("one_off_inflow", "receipts_sooner", "shift_outflow", "reduce_outflow_recurring"),
          "margin": ("margin_points",), "days": ("days_reduction",)}.get(series_kind, ())
    return kind if kind in ok else None


SERVED_SOURCE_KINDS = ("benchmark", "tivor_default")


def lever_source_problem(lid: str, lv: dict) -> str | None:
    """Why a lever's range may not be served, or None (15 §7.3; owner answer 4b, 2026-11-27). Code takes every lever
    value from the file's presets (`_lever_values`), so a lever may say only what that is: a cited benchmark or a Tivor
    default (tag A). own_history and playbook_target stay refused until code works the value out from the client's
    records or the playbook's target; a relabelled lever keeps that wish as `planned_kind` (N11)."""
    src = lv.get("source")
    if not isinstance(src, dict) or not src.get("kind"):
        return f"lever {lid} has no source"
    kind = src["kind"]
    if kind == "own_history":
        return f"lever {lid} says it comes from the client's own history, which code does not work out yet"
    if kind == "playbook_target":
        return f"lever {lid} says it comes from the playbook's target, which code does not read yet"
    if kind not in SERVED_SOURCE_KINDS:
        return f"lever {lid} has an unknown source kind {kind!r}"
    if not str(src.get("text") or "").strip():
        return f"lever {lid}'s source has no text saying where the range comes from"
    return None


def _lever_values(action: dict, preset: str) -> dict[str, Decimal]:
    out = {}
    for lid, lv in (action.get("levers") or {}).items():
        raw = lv.get("fixed") if "fixed" in lv and not isinstance(lv.get("fixed"), bool) else \
            (lv.get("presets") or {}).get(preset, lv.get("value"))
        out[lid] = Decimal(str(raw))
    return out


def _action_outputs(action: dict, kind: str, b: dict, preset: str) -> dict[str, Decimal]:
    l = _lever_values(action, preset)
    formula = action.get("formula") or {}
    wanted = {"one_off_inflow": ("amount", "at"), "receipts_sooner": ("amount", "at"),
              "shift_outflow": ("amount", "at", "delay"), "reduce_outflow_recurring": ("amount", "at"),
              "margin_points": ("points", "at"), "days_reduction": ("days", "at")}[kind]
    out = {}
    for name in wanted:
        src = name
        if kind == "days_reduction" and name == "at" and "at_month" in formula:
            src = "at_month"
        if src not in formula:
            raise _CouldNotRun(f"no registered formula for {name}")
        out["at_month" if src == "at_month" else name] = _run(formula[src], b, l)
    return out


def _subst(text: str, *, impact_id: str, party: str | None, event: str | None = None) -> str:
    t = (text or "").replace("$impact", impact_id).replace("$action", impact_id)
    if party:
        t = t.replace("$party", party)
    if event:
        t = t.replace("$event", event)
    return t


def _plan_match(step10_raw: list[dict] | None, metric: str) -> str | None:
    """A step-10 analyst action whose target metric is the series' metric (analyst_tree.v2 carries no action type,
    so playbook_link types cannot be matched; see the module notes)."""
    base = re.sub(r"\[.*\]$", "", metric or "")
    for sub in step10_raw or []:
        for a in (sub.get("payload") or {}).get("actions") or []:
            if re.sub(r"\[.*\]$", "", a.get("target_metric") or "") == base and base:
                return a.get("action_id")
    return None


# --- prepare_job: impact and action candidates ----------------------------------------------------------------------

def _job(conn, job_id: str) -> dict:
    return radar._job_row(conn, job_id)


def _proof_refs(rule: dict, doc: dict, party: str | None, years: tuple[str, str] = ("", "")) -> list[dict]:
    periods = doc.get("periods") or []
    main, prev = years
    slots = {"$latest": main or (periods[-1] if periods else ""), "$fy": main or (periods[-1] if periods else ""),
             "$prev_fy": prev if main else (periods[-2] if len(periods) > 1 else "")}
    have = {(m["id"], m["period"]) for m in doc.get("metrics") or [] if m.get("tag") in ("V", "D")}
    out = []
    for ref in rule.get("proof_refs") or []:
        m = re.match(r"^m:([a-z][a-z0-9_]*)(?:\[[^\]]*\])?@(\$?[A-Za-z0-9_-]+)$", ref)
        if not m:
            continue
        period = slots.get(m.group(2), m.group(2))
        if (m.group(1), period) in have:
            out.append({"kind": "metric", "ref": f"{m.group(1)}@{period}"})
    return out


def _evaluate(rule: dict, f: dict, b: dict, rules: dict, settings: Mapping, fact_kinds: frozenset[str]) -> dict:
    rid = re.sub(r"\[\*\]$", "", rule["id"])
    if rid in NEEDS_DATA:
        raise _CouldNotRun(f"needs {NEEDS_DATA[rid]}")
    if rid == "fi_cash_below_zero" and "facility" in fact_kinds:
        raise _CouldNotRun("the client has an overdraft or cash-credit facility")
    paths = _paths(f)
    if not paths:
        raise _CouldNotRun("no error replays for this series")
    l = _fixed_levers(rules)
    thr = _threshold(rid, rule, b, l, rules, settings)
    mat = _materiality(rule, b, l)
    kind = TESTS[rid]
    w = min(_window(rule, f["grain"]) or len(paths[0]), len(paths[0]))
    got = _assess(kind, paths, thr, w)
    n = len(paths)
    windows = int((f["replays"] or {}).get("windows") or math.ceil(n / max(w, 1)))
    windows = max(1, min(windows, n))
    return {"kind": kind, "thr": thr, "mat": mat, "w": w, "paths": paths, "n": n, "windows": windows, **got}


def _impact(rule: dict, f: dict, ev: dict, rules: dict) -> dict | None:
    hits, n = ev["hits"], ev["n"]
    if hits == 0:
        return None
    share = Decimal(hits) / Decimal(n)
    word = likelihood(share, ev["windows"], rules)
    counts = Counter(ev["firsts"])
    when = min(counts, key=lambda i: (-counts[i], i))
    earliest, latest = min(ev["firsts"]), max(ev["firsts"])
    size_mid = _median(ev["sizes"])
    sev = severity(word, ev["windows"], size_mid, ev["mat"], earliest, f["grain"], rules)
    if sev is None:
        return None
    periods = [p["period"] for p in f["points"]] or [str(i + 1) for i in range(len(ev["paths"][0]))]
    s_lo, s_mid, s_hi = order_stats(ev["stats"])
    z_lo, z_mid, z_hi = order_stats(ev["sizes"])
    held = (f["by_h"] or {}).get(str(when)) or [None, None]
    return {
        "when_i": when, "earliest_i": earliest, "latest_i": latest,
        "when": periods[when - 1], "earliest": periods[earliest - 1], "latest": periods[latest - 1],
        "hits": hits, "replays": n, "windows": ev["windows"], "share": str(share.quantize(Decimal("0.0001"))),
        "likelihood_word": word, "severity": sev,
        "must_show": rule.get("must_show_at") == "high" and sev == "high",
        "held_at_when": int(held[0]) if held[0] is not None else None,
        "tested_at_when": int(held[1]) if held[1] is not None else None,
        "size": {"threshold": str(ev["thr"]), "materiality": str(ev["mat"]), "unit": _unit(f["series_id"]),
                 "stat_low": str(s_lo), "stat_mid": str(s_mid), "stat_high": str(s_hi),
                 "size_low": str(z_lo), "size_mid": str(z_mid), "size_high": str(z_hi),
                 "short_mid": str(size_mid), "short_high": str(max(ev["sizes"])),
                 "window_end": periods[ev["w"] - 1]},
    }


def _actions(rule: dict, f: dict, ev: dict, imp: dict, impact_id: str, b: dict, rules: dict, party: str | None,
             skipped: list[dict]) -> list[dict]:
    reg = {a["id"]: a for a in rules.get("actions") or []}
    skind = _series_kind(f["series_id"])
    b2 = dict(b, low_weeks_start=Decimal(imp["earliest_i"]))
    periods = [p["period"] for p in f["points"]] or [str(i + 1) for i in range(len(ev["paths"][0]))]
    old_med = _median(ev["stats"])
    out = []
    ids = rule.get("actions") if isinstance(rule.get("actions"), list) else []
    for aid in ids:
        a = reg.get(aid)
        try:
            if a is None:
                raise _CouldNotRun("not in the registry")
            if "$party" in json.dumps(a.get("text")) + json.dumps(a.get("money_pool")) and not party:
                raise _CouldNotRun("needs a customer as the subject")
            if "event_label" in (a.get("text") or ""):
                raise _CouldNotRun("needs a dated known event with its label")
            if "cost_line_label" in (a.get("text") or ""):
                raise _CouldNotRun("needs the spending category of an analyst cost action")
            kind = _effect_kind(a, skind)
            if kind is None:
                raise _CouldNotRun("does not act on this series")
            if not a.get("formula"):
                raise _CouldNotRun("no registered effect formula")
            for lid, lv in (a.get("levers") or {}).items():
                if (why := lever_source_problem(lid, lv)) is not None:
                    raise _CouldNotRun(why)
            effects, amounts = {}, {}
            for preset in PRESETS:
                o = _action_outputs(a, kind, b2, preset)
                moved = [_apply(p, kind, o) for p in ev["paths"]]
                got = _assess(ev["kind"], moved, ev["thr"], ev["w"])
                at = int(o.get("at_month", o.get("at", Decimal(1))))
                share = Decimal(got["hits"]) / Decimal(ev["n"])
                effects[preset] = {"hits": got["hits"], "word": likelihood(share, ev["windows"], rules),
                                   "gain": str(_better_gain(ev["kind"], old_med, _median(got["stats"]))),
                                   "by": periods[min(max(at, 1), len(periods)) - 1]}
                amounts[preset] = {k: str(v) for k, v in o.items()}
        except (_CouldNotRun, pf.ProjectionError) as exc:
            skipped.append({"impact_id": impact_id, "action_id": aid, "reason": str(exc)})
            continue
        pool = _subst(a.get("money_pool") or aid, impact_id=impact_id, party=party, event=aid)
        out.append({"action_id": aid, "action_key": f"{impact_id}:{aid}", "effect_kind": kind,
                    "money_pool": pool, "text": _subst(a.get("text") or "", impact_id=impact_id, party=party),
                    "owner_role": a.get("owner_role"), "effects": effects, "outputs": amounts,
                    "levers": a.get("levers") or {}, "formula": a.get("formula"),
                    "from_word": imp["likelihood_word"], "from_hits": imp["hits"]})
    out.sort(key=lambda x: (x["effects"]["expected"]["hits"], -Decimal(x["effects"]["expected"]["gain"]),
                            x["action_id"]))
    for i, x in enumerate(out, start=1):
        x["code_rank"] = i
    return out


def _all_done(actions: list[dict], ev: dict, rules: dict) -> dict:
    """15 §7.4: every served action together; within a money pool only the largest amount counts."""
    res = {}
    for preset in ("expected", "cautious"):
        best: dict[str, dict] = {}
        for x in actions:
            amt = Decimal(next((v for k, v in x["outputs"][preset].items() if k in ("amount", "points", "days")), "0"))
            if x["money_pool"] not in best or amt > best[x["money_pool"]][0]:
                best[x["money_pool"]] = (amt, x)
        paths = ev["paths"]
        for _, x in best.values():
            o = {k: Decimal(v) for k, v in x["outputs"][preset].items()}
            paths = [_apply(p, x["effect_kind"], o) for p in paths]
        got = _assess(ev["kind"], paths, ev["thr"], ev["w"])
        res[preset] = {"hits": got["hits"], "word": likelihood(Decimal(got["hits"]) / Decimal(ev["n"]),
                                                               ev["windows"], rules)}
    res["pool_note"] = len({x["money_pool"] for x in actions}) < len(actions)
    return res


def scan(conn, job_id: str, efm_version: int, *, rules: dict | None = None) -> dict:
    """Run every impact rule over the forecasts of one version. Pure of the database writes: returns
    {impacts: [ ... in code order ...], could_not_run, not_raised, actions_not_served}."""
    rules = rules or load_rules()
    job = _job(conn, job_id)
    doc = radar.locked_doc(conn, job_id, efm_version)
    years = _year_slots(conn, job_id, doc)
    model = _latest_metrics(doc, years[0])
    fact_kinds = radar._fact_kinds(conn, job["client_id"])
    forecasts = _forecast_rows(conn, job_id, efm_version)
    found, could_not_run, not_raised = [], [], []
    for rule in rules.get("impact_rules") or []:
        series = re.sub(r"\[\*\]$", "", str(rule.get("series")))
        for f in forecasts:
            if f["series_id"] != series:
                continue
            if f["status"] != "forecast":
                could_not_run.append({"rule_id": rule["id"], "subject_key": f["subject_key"],
                                      "reason": f"the series could not be forecast ({f['cant_reason']})"})
                continue
            party = f["subject_key"].split(":", 1)[1] if f["subject_key"].startswith("party:") else None
            b = _bindings(f, model)
            try:
                ev = _evaluate(rule, f, b, rules, job["settings"], fact_kinds)
            except (_CouldNotRun, pf.ProjectionError) as exc:
                could_not_run.append({"rule_id": rule["id"], "subject_key": f["subject_key"], "reason": str(exc)})
                continue
            imp = _impact(rule, f, ev, rules)
            if imp is None:
                not_raised.append({"rule_id": rule["id"], "subject_key": f["subject_key"],
                                   "hits": ev["hits"], "replays": ev["n"]})
                continue
            found.append((rule, f, ev, imp, b, party))
    found.sort(key=lambda x: (SEV_ORDER[x[3]["severity"]], -Decimal(x[3]["share"]), x[3]["earliest_i"],
                              x[0]["id"], x[1]["subject_key"]))
    return {"found": found, "could_not_run": could_not_run, "not_raised": not_raised, "doc": doc, "years": years,
            "job": job,
            "forecasts": forecasts}


def prepare_job(conn, job_id: str, efm_version: int) -> dict:
    """Write (or refresh) the impact and action candidates of one version and return the block served to the
    forecast_write task: {candidates (code order), forecasts, max_impacts, max_actions_per_impact, stats, ...}.
    Rows already proposed or shown are never touched. Raises REFUSED_PREFLIGHT for a real client with draft rules."""
    rules = load_rules()
    job = _job(conn, job_id)
    require_rules_allowed(job["is_synthetic"])
    from services.orchestrator import hooks

    hook = hooks.get("step10_findings")
    raw = hook(conn, job_id, efm_version) if hook else []
    s = scan(conn, job_id, efm_version, rules=rules)
    candidates, skipped = [], []
    series_reg = {re.sub(r"\[\*\]$", "", x["id"]): x for x in rules.get("series") or []}
    for rank, (rule, f, ev, imp, b, party) in enumerate(s["found"], start=1):
        size = dict(imp["size"])
        row = conn.execute(
            """INSERT INTO forecast_impacts (job_id, client_id, efm_version, forecast_id, rule_id, rule_version,
                                             subject_key, when_period, earliest_period, latest_period, hits, replays,
                                             windows, held_at_when, tested_at_when, likelihood_word, size_enc,
                                             severity, must_show, code_rank, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'candidate')
               ON CONFLICT (job_id, efm_version, rule_id, subject_key) DO UPDATE SET
                 forecast_id = EXCLUDED.forecast_id, when_period = EXCLUDED.when_period,
                 earliest_period = EXCLUDED.earliest_period, latest_period = EXCLUDED.latest_period,
                 hits = EXCLUDED.hits, replays = EXCLUDED.replays, windows = EXCLUDED.windows,
                 held_at_when = EXCLUDED.held_at_when, tested_at_when = EXCLUDED.tested_at_when,
                 likelihood_word = EXCLUDED.likelihood_word, size_enc = EXCLUDED.size_enc,
                 severity = EXCLUDED.severity, must_show = EXCLUDED.must_show, code_rank = EXCLUDED.code_rank
               WHERE forecast_impacts.status = 'candidate'
               RETURNING id::text""",
            (job_id, job["client_id"], efm_version, f["id"], rule["id"], int(rule.get("version", 1)),
             f["subject_key"], imp["when"], imp["earliest"], imp["latest"], imp["hits"], imp["replays"],
             imp["windows"], imp["held_at_when"], imp["tested_at_when"], imp["likelihood_word"],
             json.dumps(size, sort_keys=True).encode(), imp["severity"], imp["must_show"], rank)).fetchone()
        impact_id = row[0] if row else conn.execute(
            """SELECT id::text FROM forecast_impacts WHERE job_id = %s AND efm_version = %s AND rule_id = %s
               AND subject_key = %s""", (job_id, efm_version, rule["id"], f["subject_key"])).fetchone()[0]
        acts = _actions(rule, f, ev, imp, impact_id, b, rules, party, skipped)
        if row is not None:
            size["all_done"] = _all_done(acts, ev, rules) if acts else None
            conn.execute("UPDATE forecast_impacts SET size_enc = %s WHERE id = %s",
                         (json.dumps(size, sort_keys=True).encode(), impact_id))
        plan = _plan_match(raw, (series_reg.get(f["series_id"]) or {}).get("metric", ""))
        for x in acts:
            x["plan_action_id"] = plan
            conn.execute(
                """INSERT INTO forecast_actions (impact_id, client_id, action_id, effect_kind, formula_sha, levers_enc,
                                                 effects_enc, code_rank, plan_action_id, status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'candidate')
                   ON CONFLICT (impact_id, action_id) DO UPDATE SET effects_enc = EXCLUDED.effects_enc,
                     levers_enc = EXCLUDED.levers_enc, code_rank = EXCLUDED.code_rank,
                     plan_action_id = EXCLUDED.plan_action_id
                   WHERE forecast_actions.status = 'candidate' AND forecast_actions.text_tpl_enc IS NULL""",
                (impact_id, job["client_id"], x["action_id"], x["effect_kind"],
                 hashlib.sha256(json.dumps(x["formula"], sort_keys=True).encode()).hexdigest(),
                 json.dumps(x["levers"], sort_keys=True).encode(),
                 json.dumps({"effects": x["effects"], "outputs": x["outputs"], "money_pool": x["money_pool"]},
                            sort_keys=True).encode(), x["code_rank"], plan))
        candidates.append({
            "impact_id": impact_id, "rule_id": rule["id"], "rule_version": int(rule.get("version", 1)),
            "title": rule.get("title"), "family": rule.get("family"), "forecast_id": f["id"],
            "series_id": f["series_id"], "subject_key": f["subject_key"], "grain": f["grain"],
            "when": imp["when"], "earliest": imp["earliest"], "latest": imp["latest"], "hits": imp["hits"],
            "replays": imp["replays"], "windows": imp["windows"], "share": imp["share"],
            "likelihood_word": imp["likelihood_word"], "severity": imp["severity"],
            "severity_label": rules["severity"][imp["severity"]]["label"], "must_show": imp["must_show"],
            "code_rank": rank, "tag": "A", "is_forecast": True,
            "proof_refs": _proof_refs(rule, s["doc"], party, s.get("years") or ("", "")),
            "copy": {k: _subst(v, impact_id=impact_id, party=party) for k, v in (rule.get("copy") or {}).items()},
            "assumptions_tpl": [_subst(a, impact_id=impact_id, party=party) for a in rule.get("assumptions") or []],
            "counter_evidence": rule.get("counter_evidence") or [], "would_change_if": rule.get("would_change_if") or [],
            "size": {k: v for k, v in size.items() if k != "all_done"},
            "actions": [{k: x[k] for k in ("action_key", "action_id", "code_rank", "effect_kind", "money_pool",
                                           "text", "owner_role", "effects", "plan_action_id")} for x in acts]})
    max_i, max_a = caps(job["settings"], rules)
    return {"job_id": job_id, "efm_version": efm_version, "max_impacts": max_i, "max_actions_per_impact": max_a,
            "registry_sha": registry_sha(), "candidates": candidates,
            "forecasts": [{"forecast_id": f["id"], "series_id": f["series_id"], "subject_key": f["subject_key"],
                           "status": f["status"], "cant_reason": f["cant_reason"]} for f in s["forecasts"]],
            "tree_labels": radar._tree_labels(raw),
            "stats": {"could_not_run": s["could_not_run"], "not_raised": s["not_raised"],
                      "actions_not_served": skipped}}


def candidates_slice(block: dict) -> str:
    return json.dumps({CANDIDATES_KEY: block}, sort_keys=True, ensure_ascii=False)


def served_block(conn, task_id: str) -> dict | None:
    row = conn.execute("SELECT input_slice_ids FROM tasks WHERE id = %s", (task_id,)).fetchone()
    for sid in (row[0] if row else []) or []:
        kind = conn.execute("SELECT kind FROM slices WHERE id = %s", (sid,)).fetchone()
        if not kind or kind[0] != "forecast_candidates":
            continue
        try:
            doc = json.loads(radar._slice_text(conn, sid))
        except ValueError:
            continue
        if isinstance(doc, dict) and CANDIDATES_KEY in doc:
            return doc[CANDIDATES_KEY]
    return None


# --- the submit checks C-F1..C-F10 (pure) ----------------------------------------------------------------------------

def _err(check: str, kind: str, message: str, impact_id: str | None = None, fld: str | None = None) -> dict:
    return {"check": check, "kind": kind, "impact_id": impact_id, "field": fld, "message": message}


def _texts(item: dict) -> dict[str, str]:
    out = {"headline_tpl": item.get("headline_tpl") or "", "why_tpl": item.get("why_tpl") or ""}
    for i, a in enumerate(item.get("actions") or []):
        out[f"actions[{i}].text_tpl"] = a.get("text_tpl") or ""
        out[f"actions[{i}].owner_role_tpl"] = a.get("owner_role_tpl") or ""
        rec = a.get("recommendation") or {}
        for k in ("reasoning_tpl", "counter_evidence_tpl", "would_change_if_tpl"):
            out[f"actions[{i}].recommendation.{k}"] = rec.get(k) or ""
    return out


def _placeholder_errors(text: str, fld: str, c: dict, fc_status: dict[str, str], proof_refs: set[str]) -> list[dict]:
    iid, errors = c["impact_id"], []
    own_actions = {a["action_key"] for a in c["actions"]}
    for body in _PH.findall(text):
        body = body.strip()
        bad = "$" in body
        if not bad and body.startswith("fi:"):
            m = _FI.match(body)
            bad = not m or m.group(1) not in (iid, c["rule_id"]) or m.group(2) not in FI_FIELDS
        elif not bad and body.startswith("fc:"):
            m = _FC.match(body)
            fid = m.group(1) if m else None
            if fid in fc_status and fc_status[fid] != "forecast":
                errors.append(_err("C-F10", "unsupported_claim", "This cites a series code could not forecast.",
                                   iid, fld))
                continue
            bad = not m or fid not in (c["forecast_id"], c["series_id"]) or m.group(2) not in FC_FIELDS
        elif not bad and body.startswith("fa:"):
            m = _FA.match(body)
            bad = not m or m.group(3) not in FA_FIELDS or \
                (m.group(1) and m.group(2) != iid) or (not m.group(1) and m.group(2) not in own_actions)
        elif not bad and body.startswith("m:"):
            bad = body[2:] not in proof_refs
        elif not bad and body.startswith("rp:"):
            bad = body[3:].split(".", 1)[0] not in {c["rule_id"], *(a["action_id"] for a in c["actions"])}
        elif not bad and body.startswith("p:"):
            bad = False
        else:
            bad = True
        if bad:
            errors.append(_err("C-F6", "unsupported_claim", f"{{{{{body}}}}} is not one of this item's own figures.",
                               iid, fld))
    return errors


def check_submission(payload: dict, block: dict, *, max_impacts: int, max_actions: int,
                     rules: dict | None = None) -> list[dict]:
    """The code checks of 15 §10.5 that need no database (C-F7's confirmation runs in the handler). [] = pass."""
    copy_rules = radar.load_rules().get("copy_rules") or {}
    selling = list(copy_rules.get("selling_terms_blocked") or [])
    alarm = list(copy_rules.get("alarm_terms_blocked") or [])
    never = [w for w in copy_rules.get("never") or [] if "(" not in w]
    verbs = set(copy_rules.get("verbs_allowed_first") or [])
    cands = block.get("candidates") or []
    by_id = {c["impact_id"]: c for c in cands}
    fc_status = {f["forecast_id"]: f["status"] for f in block.get("forecasts") or []}
    fc_status.update({f["series_id"]: f["status"] for f in block.get("forecasts") or []
                      if f["series_id"] not in fc_status or f["status"] == "forecast"})
    items = payload.get("impacts") or []
    nci = payload.get("not_chosen_impacts") or []
    nca = payload.get("not_chosen_actions") or []
    errors: list[dict] = []

    if len(items) > max_impacts:                                                                     # C-F2
        errors.append(_err("C-F2", "proactive_rule", f"{len(items)} impacts; at most {max_impacts} may be shown."))
    seen = Counter(x.get("impact_id") for x in [*items, *nci])
    for iid, n in seen.items():
        if iid not in by_id:
            errors.append(_err("C-F1", "proactive_rule", "This impact was not served.", iid))
        elif n > 1:
            errors.append(_err("C-F3", "proactive_rule", "An impact appears more than once.", iid))
    for iid in by_id:
        if iid not in seen:
            errors.append(_err("C-F3", "proactive_rule", "A served impact is neither chosen nor explained.", iid))
    chosen = {x.get("impact_id") for x in items}
    chosen_must = [by_id[i] for i in chosen if i in by_id and by_id[i]["must_show"]]
    worst_chosen = max((by_id[i]["code_rank"] for i in chosen if i in by_id), default=0)
    for x in nci:                                                                                    # C-F3
        c = by_id.get(x.get("impact_id"))
        if c is None:
            continue
        reason = x.get("reason")
        if reason not in NOT_CHOSEN_IMPACT:
            errors.append(_err("C-F3", "proactive_rule", "The reason for leaving it out is not one of the list.",
                               c["impact_id"], "reason"))
            continue
        if c["must_show"] and reason != "cannot_follow_proof":
            better = [m for m in chosen_must if m["code_rank"] < c["code_rank"]]
            if not (reason == "weaker" and len(better) >= max_impacts):
                errors.append(_err("C-F3", "proactive_rule", "A must-show impact was left out without an allowed "
                                   "reason.", c["impact_id"], "not_chosen_impacts"))
        if reason == "weaker" and c["code_rank"] < worst_chosen and not c["must_show"]:
            errors.append(_err("C-F3", "proactive_rule", "An impact code ranks higher was left out as weaker while "
                               "a lower one was chosen.", c["impact_id"], "not_chosen_impacts"))

    nca_keys = Counter(x.get("action_key") for x in nca)
    for x in nca:
        if x.get("reason") not in NOT_CHOSEN_ACTION:
            errors.append(_err("C-F3", "proactive_rule", "The reason for leaving an action out is not one of the list.",
                               None, "not_chosen_actions"))
    earlier: dict[str, set[str]] = {}
    for x in items:
        c = by_id.get(x.get("impact_id"))
        if c is None:
            continue
        iid = c["impact_id"]
        if x.get("rule_id") != c["rule_id"] or x.get("tag") != "ASSUMPTION":                         # C-F1
            errors.append(_err("C-F1", "proactive_rule", "The rule or the tag is not the candidate's.", iid))
        served = [a["action_key"] for a in c["actions"]]
        acts = x.get("actions") or []
        keys = [a.get("action_key") for a in acts]
        if len(acts) > max_actions:                                                                   # C-F2
            errors.append(_err("C-F2", "proactive_rule", f"{len(acts)} actions; at most {max_actions} per impact.",
                               iid, "actions"))
        for k in keys:
            if k not in served:
                errors.append(_err("C-F1", "proactive_rule", "This action was not served for this impact.", iid,
                                   "actions"))
        if [k for k in served if k in keys] != keys:                                                  # C-F4
            errors.append(_err("C-F4", "proactive_rule", "The actions must keep code's order.", iid, "actions"))
        for k in served:
            n = keys.count(k) + nca_keys.get(k, 0)
            if n != 1:
                errors.append(_err("C-F3", "proactive_rule", "Every served action is written or explained once.",
                                   iid, "actions"))
        for h in x.get("also_helps") or []:
            src = h.get("from_impact_id")
            aid = str(h.get("action_key") or "").split(":")[-1]
            if src not in earlier or h.get("action_key") not in earlier[src] or \
                    aid not in {a["action_id"] for a in c["actions"]}:
                errors.append(_err("C-F1", "proactive_rule", "Also-helps must name an action written under an "
                                   "earlier impact that code also served here.", iid, "also_helps"))
        earlier[iid] = set(keys)
        proof = x.get("proof") or []
        if not 1 <= len(proof) <= 4:                                                                  # C-F7 shape
            errors.append(_err("C-F7", "proactive_rule", "Give 1 to 4 proof items.", iid, "proof"))
        refs = {p.get("ref") for p in proof if isinstance(p, dict) and p.get("kind") == "metric"}
        refs |= {p["ref"] for p in c.get("proof_refs") or []}
        for a in acts:
            refs |= {e.get("ref") for e in (a.get("recommendation") or {}).get("evidence") or []
                     if isinstance(e, dict) and e.get("kind") == "metric"}
        refs = {r for r in refs if isinstance(r, str)}
        texts = _texts(x)
        for fld, text in texts.items():
            errors += _placeholder_errors(text, fld, c, fc_status, refs)                            # C-F6, C-F10
            if radar._digits(text) or radar.number_words(text):                                     # C-F5 numeral
                errors.append(_err("C-F5", "numeral", "A number is typed in the text; numbers come only from "
                                   "placeholders.", iid, fld))
            if radar._words(text, selling):
                errors.append(_err("C-F5", "selling_out_of_place", "The text sells (software, Tivor, an app or a "
                                   "service); an action is the client's own step.", iid, fld))
            if radar._words(text, alarm) or radar._words(text, radar.BANNED_WORDS) or radar._words(text, never):
                errors.append(_err("C-F5", "wording", "The text uses a word the client must not see.", iid, fld))
        if re.search(r"\bwill\b", radar._strip(texts["headline_tpl"]), re.IGNORECASE):
            errors.append(_err("C-F5", "wording", "A forecast never says what will happen.", iid, "headline_tpl"))
        for i, a in enumerate(acts):
            first = (radar._strip(a.get("text_tpl") or "").split() or [""])[0]
            if first not in verbs:
                errors.append(_err("C-F5", "proactive_rule", "An action starts with a plain verb.", iid,
                                   f"actions[{i}].text_tpl"))
            if (a.get("recommendation") or {}).get("recommended_option_key") != "act_now":
                errors.append(_err("C-F1", "proactive_rule", "The recommendation is to act now.", iid,
                                   f"actions[{i}].recommendation"))
        if not re.search(r"forecast", texts["headline_tpl"] + " " + texts["why_tpl"], re.IGNORECASE):  # C-F9
            errors.append(_err("C-F9", "proactive_rule", "Every item must be called a forecast.", iid, "why_tpl"))
    for x in [*nci, *nca]:
        note = x.get("note_tpl") or ""
        if radar._digits(note) or radar.number_words(note):
            errors.append(_err("C-F5", "numeral", "A number is typed in a note.", x.get("impact_id"), "note_tpl"))
    return errors


# --- the owner handler of pg_submit_forecast_write -------------------------------------------------------------------

def _refuse(errors: list[dict]) -> TivorError:
    if any(e["kind"] == "numeral" for e in errors):
        return TivorError("invalid", "NUMERAL_SCAN", "The text has typed numbers; numbers come only from code "
                          "placeholders.", "Replace each typed number or number word with the item's placeholder, "
                          "then submit again.", details={"field_errors": errors, "reaskable": True})
    return TivorError("invalid", "SCHEMA", "The What's coming items break the rules: "
                      + "; ".join(dict.fromkeys(e["message"] for e in errors[:5])),
                      "Fix the listed items (served ids only, at most the caps, code's order, called a forecast, "
                      "no selling, placeholders only), then submit again.", details={"field_errors": errors, "reaskable": True})


def _task_row(conn, task_id: str) -> dict:
    return radar._task_row(conn, task_id)


def handle_forecast_write(conn, task_or_ctx: Any, payload: dict | None = None) -> dict:
    """The owner handler the submit pipeline calls for forecast_write.v1 (handler(conn, ctx) with ctx.task and
    ctx.payload, or handle_forecast_write(conn, task, payload)). Runs C-F1..C-F10, confirms every proof item
    (EVIDENCE_UNCONFIRMED otherwise), caps strength at moderate, then stores the chosen impacts as 'proposed' with
    their recommendation, the chosen actions' wording with theirs, and the rest as 'held_back' with the reason.
    A refusal raises (nothing stored). Returns {"forecast": {status, impacts_stored, actions_stored, held_back}}."""
    from pg.prescribe.recommend import STRENGTHS, confirm_evidence, store_recommendation

    if payload is None:
        task, payload = getattr(task_or_ctx, "task"), getattr(task_or_ctx, "payload")
    else:
        task = task_or_ctx
    t = _task_row(conn, str(task["id"]))
    if t["kind"] != "forecast_write" or t["efm_version"] is None:
        raise TivorError("invalid", "SCHEMA", "This piece of AI work is not a What's coming task.",
                         "Use the submit tool the brief names.")
    block = served_block(conn, t["id"])
    if block is None:
        raise TivorError("invalid", "SCHEMA", "No What's coming candidates were served for this work.",
                         "Stop now; the person will see why.")
    rules = load_rules()
    max_i, max_a = caps(t["settings"], rules)
    max_i = min(max_i, int(block.get("max_impacts") or max_i))
    errors = check_submission(payload, block, max_impacts=max_i, max_actions=max_a, rules=rules)
    if errors:
        raise _refuse(errors)

    items = payload.get("impacts") or []
    evidence = [p for x in items for p in x["proof"]]
    evidence += [e for x in items for a in x.get("actions") or [] for e in a["recommendation"]["evidence"]]
    from pg.analysis.input_gate import require_admitted

    admitted = require_admitted(conn, t["job_id"], t["efm_version"], purpose=PURPOSE)    # once, before any write
    confirmed = confirm_evidence(conn, t["job_id"], t["efm_version"], evidence, admitted=admitted) if evidence else []
    bad = [i for i in confirmed if not i["confirmed"]]
    if bad:                                                                                          # C-F7
        raise TivorError("invalid", "EVIDENCE_UNCONFIRMED",
                         "A figure behind a What's coming item could not be confirmed: "
                         + "; ".join(str(i["reason"]) for i in bad),
                         "Cite only figures of the locked numbers or the candidate's proof, then submit again.",
                         details={"unconfirmed": [{"kind": i["kind"], "ref": i["ref"], "reason": i["reason"]}
                                                  for i in bad]})

    by_id = {c["impact_id"]: c for c in block["candidates"]}
    job_id, efm = t["job_id"], t["efm_version"]
    ids = list(by_id)
    conn.execute("""UPDATE forecast_actions SET status = 'candidate', text_tpl_enc = NULL, owner_role_tpl_enc = NULL,
                    by_tpl_enc = NULL, rec_id = NULL WHERE impact_id = ANY(%s::uuid[]) AND status <> 'shown'""", (ids,))
    conn.execute("""UPDATE forecast_impacts SET status = 'candidate', display_order = NULL, headline_tpl_enc = NULL,
                    why_tpl_enc = NULL, rec_id = NULL, created_by_task = NULL, not_chosen_reason = NULL
                    WHERE job_id = %s AND efm_version = %s AND status IN ('proposed', 'held_back')""", (job_id, efm))
    chosen = sorted(items, key=lambda x: by_id[x["impact_id"]]["code_rank"])                    # code re-sorts
    lowered, n_actions = [], 0
    for order, x in enumerate(chosen, start=1):
        c = by_id[x["impact_id"]]
        rec = store_recommendation(
            conn, job_id=job_id, efm_version=efm, subject_type="forecast_impact", subject_id=c["impact_id"],
            options=[], recommended_option_key=None, strength=STRENGTH_CAP, reasoning_tpl=x["why_tpl"],
            counter_evidence_tpl=" ".join(c["counter_evidence"]) or "None recorded.",
            would_change_if_tpl=" ".join(c["would_change_if"]) or "None recorded.", evidence=x["proof"],
            created_by_task=t["id"], admitted=admitted)
        size = json.loads(bytes(conn.execute("SELECT size_enc FROM forecast_impacts WHERE id = %s",
                                             (c["impact_id"],)).fetchone()[0]))
        size["also_helps"] = x.get("also_helps") or []
        conn.execute(
            """UPDATE forecast_impacts SET status = 'proposed', display_order = %s, headline_tpl_enc = %s,
                 why_tpl_enc = %s, rec_id = %s, created_by_task = %s, size_enc = %s WHERE id = %s""",
            (order, x["headline_tpl"].encode(), x["why_tpl"].encode(), rec.rec_id, t["id"],
             json.dumps(size, sort_keys=True).encode(), c["impact_id"]))
        served = {a["action_key"]: a for a in c["actions"]}
        for a in x.get("actions") or []:
            s = served[a["action_key"]]
            r = a["recommendation"]
            strength = r["strength"] if STRENGTHS.index(r["strength"]) <= STRENGTHS.index(STRENGTH_CAP) \
                else STRENGTH_CAP
            if strength != r["strength"]:
                lowered.append(a["action_key"])
            arec = store_recommendation(
                conn, job_id=job_id, efm_version=efm, subject_type="forecast_action", subject_id=_action_row_id(
                    conn, c["impact_id"], s["action_id"]),
                options=[{"key": "act_now", "label": "Do it now", "effect_ref": a["action_key"]}],
                recommended_option_key="act_now", strength=strength, reasoning_tpl=r["reasoning_tpl"],
                counter_evidence_tpl=r["counter_evidence_tpl"], would_change_if_tpl=r["would_change_if_tpl"],
                evidence=r["evidence"], created_by_task=t["id"], admitted=admitted)
            conn.execute(
                """UPDATE forecast_actions SET text_tpl_enc = %s, owner_role_tpl_enc = %s, by_tpl_enc = %s,
                     rec_id = %s WHERE impact_id = %s AND action_id = %s""",
                (a["text_tpl"].encode(), a["owner_role_tpl"].encode(),
                 s["effects"]["expected"]["by"].encode(), arec.rec_id, c["impact_id"], s["action_id"]))
            n_actions += 1
    for x in payload.get("not_chosen_impacts") or []:
        conn.execute("""UPDATE forecast_impacts SET status = 'held_back', not_chosen_reason = %s, created_by_task = %s
                        WHERE id = %s""", (x["reason"], t["id"], x["impact_id"]))
    for x in payload.get("not_chosen_actions") or []:
        iid, _, aid = x["action_key"].rpartition(":")
        conn.execute("UPDATE forecast_actions SET status = 'held_back' WHERE impact_id = %s AND action_id = %s",
                     (iid, aid))
    append(conn, actor_kind="code", channel="code", action="forecast.store", outcome="ok", job_id=job_id,
           client_id=t["client_id"], task_id=t["id"],
           input_sha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).digest(),
           reason=f"{len(chosen)} impact(s) proposed, {n_actions} action(s); "
                  f"{len(payload.get('not_chosen_impacts') or [])} held back"
                  + (f"; strength lowered to moderate on {len(lowered)} action(s): forecast figures count as "
                     "assumptions" if lowered else ""))
    return {"forecast": {"status": "proposed", "impacts_stored": len(chosen), "actions_stored": n_actions,
                         "held_back": len(payload.get("not_chosen_impacts") or []), "strength_lowered": lowered}}


def _action_row_id(conn, impact_id: str, action_id: str) -> str:
    return conn.execute("SELECT id::text FROM forecast_actions WHERE impact_id = %s AND action_id = %s",
                        (impact_id, action_id)).fetchone()[0]


# --- rendering (code fills every figure; 04 §14.2, 15 §7.9) ----------------------------------------------------------

class Renderer:
    """Fills {{fi:}}, {{fc:}}, {{fa:}} from the stored rows, and {{m:}} / {{p:}} through the radar renderer."""

    def __init__(self, conn, job_id: str, efm_version: int, *, parties: bool = True) -> None:
        self.rules = load_rules()
        self.doc = radar.locked_doc(conn, job_id, efm_version)
        self.base = radar.Renderer(self.doc, parties=parties)
        self.cur = self.doc["currency"]
        self.fc = {f["id"]: f for f in _forecast_rows(conn, job_id, efm_version)}
        self.fi, self.fa = {}, {}
        for r in conn.execute(
                """SELECT id::text, rule_id, forecast_id::text, when_period, earliest_period, latest_period, hits,
                          replays, windows, held_at_when, tested_at_when, likelihood_word, size_enc, severity
                   FROM forecast_impacts WHERE job_id = %s AND efm_version = %s""", (job_id, efm_version)).fetchall():
            self.fi[r[0]] = dict(zip(("id", "rule_id", "forecast_id", "when", "earliest", "latest", "hits", "replays",
                                      "windows", "held", "tested", "word", "size", "severity"), r))
            self.fi[r[0]]["size"] = json.loads(bytes(r[12]))
        for r in conn.execute(
                """SELECT a.impact_id::text, a.action_id, a.effects_enc FROM forecast_actions a
                   JOIN forecast_impacts i ON i.id = a.impact_id WHERE i.job_id = %s AND i.efm_version = %s""",
                (job_id, efm_version)).fetchall():
            self.fa[f"{r[0]}:{r[1]}"] = json.loads(bytes(r[2]))
        self.reg_actions = {a["id"]: a for a in self.rules.get("actions") or []}

    def word(self, w: str | None) -> str | None:
        words = self.rules["likelihood"]["words"]
        return words[w]["label"] if w in ("likely", "possible", "unlikely") else \
            "Can't say how likely" if w == "not_given" else w

    def num(self, value: str | None, unit: str) -> str | None:
        if value is None:
            return None
        try:
            if unit == "money":
                return fmt(Decimal(value), "money", currency=self.cur)
            if unit == "pct":
                return fmt(Decimal(value), "pct", precision=1)
            return fmt(Decimal(value), unit)
        except Exception:                                        # an unknown format id: the exact digits
            return str(value)

    def _impact(self, key: str) -> dict | None:
        return self.fi.get(key) or next((i for i in self.fi.values() if i["rule_id"] == key), None)

    def _forecast(self, key: str, impact: dict | None = None) -> dict | None:
        if key in self.fc:
            return self.fc[key]
        if impact and self.fc.get(impact["forecast_id"], {}).get("series_id") == key:
            return self.fc[impact["forecast_id"]]
        return next((f for f in self.fc.values() if f["series_id"] == key), None)

    def fi_field(self, imp: dict, field: str) -> str | None:
        s, unit = imp["size"], imp["size"].get("unit", "money")
        f = self.fc.get(imp["forecast_id"]) or {}
        if field in ("when", "earliest", "latest"):
            return period_label(imp[field])
        if field == "window_end":
            return period_label(s.get("window_end"))
        if field == "likelihood_word":
            return self.word(imp["word"])
        if field in ("hits", "replays", "windows"):
            return str(imp[field])
        if field in ("held_at_when", "tested_at_when"):
            v = imp["held" if field == "held_at_when" else "tested"]
            return None if v is None else str(v)
        if field == "title":
            return next((r.get("title") for r in self.rules["impact_rules"] if r["id"] == imp["rule_id"]), None)
        mapping = {"lowest_low": "stat_low", "lowest_mid": "stat_mid", "lowest_high": "stat_high",
                   "size_low": "size_low", "size_mid": "size_mid", "size_high": "size_high", "short_mid": "short_mid",
                   "short_high": "short_high", "floor": "threshold", "limit": "threshold", "depth_high": "size_high",
                   "size_days": "size_mid"}
        if field in mapping:
            u = "days" if field == "size_days" else ("points" if unit == "pct" and field.startswith(("size", "short",
                                                                                                  "depth")) else unit)
            return self.num(s.get(mapping[field]), u)
        if field == "when_distance":
            return f"{period_label(imp['when'])} ({f.get('grain', '')})"
        return None

    def fc_field(self, f: dict, field: str, period: str | None) -> str | None:
        unit = _unit(f["series_id"])
        if field in ("low", "middle", "high"):
            p = next((x for x in f["points"] if x["period"] == period), None)
            return self.num(p[field], unit) if p else None
        if field in ("basis_from", "basis_to"):
            return period_label(f[field])
        simple = {"held": f["h1_held"], "tested": f["h1_tested"], "held_far": f["far_held"],
                  "tested_far": f["far_tested"], "horizon": f["horizon"]}
        if field in simple:
            return None if simple[field] is None else str(simple[field])
        if field == "typical_miss":
            return self.num(f["typical_miss"], unit if unit != "pct" else "points")
        if field == "method_plain":
            m = next((x for x in self.rules.get("methods") or [] if x.get("id") == f["method"]), {})
            return m.get("plain")
        return None

    def fa_field(self, key: str, field: str, preset: str, all_of: bool) -> str | None:
        if all_of:
            imp = self._impact(key)
            done = (imp or {}).get("size", {}).get("all_done") or {}
            eff = done.get(preset if preset in done else "expected")
            if not imp or not eff:
                return None
            return {"from_word": self.word(imp["word"]), "to_word": self.word(eff["word"]),
                    "from_hits": str(imp["hits"]), "to_hits": str(eff["hits"]),
                    "replays": str(imp["replays"])}.get(field)
        e = self.fa.get(key)
        if e is None:
            return None
        iid, _, aid = key.rpartition(":")
        imp = self.fi.get(iid) or {}
        eff = e["effects"].get(preset) or {}
        unit = (imp.get("size") or {}).get("unit", "money")
        return {"by": period_label(eff.get("by")), "from_word": self.word(imp.get("word")),
                "to_word": self.word(eff.get("word")), "from_hits": str(imp.get("hits")),
                "to_hits": str(eff.get("hits")), "replays": str(imp.get("replays")),
                "gain": self.num(eff.get("gain"), unit if unit != "pct" else "points"),
                "title": (self.reg_actions.get(aid) or {}).get("text")}.get(field)

    def one(self, body: str) -> str | None:
        if body.startswith("fi:"):
            m = _FI.match(body)
            imp = self._impact(m.group(1)) if m else None
            return self.fi_field(imp, m.group(2)) if imp else None
        if body.startswith("fc:"):
            m = _FC.match(body)
            f = self._forecast(m.group(1)) if m else None
            return self.fc_field(f, m.group(2), m.group(3)) if f and f["status"] == "forecast" else None
        if body.startswith("fa:"):
            m = _FA.match(body)
            return self.fa_field(m.group(2), m.group(3), m.group(4) or "expected", bool(m.group(1))) if m else None
        return self.base.one(body)

    def __call__(self, text: str) -> str:
        def sub(m: re.Match) -> str:
            got = self.one(m.group(1).strip())
            return got if got is not None else m.group(0)
        return _PH.sub(sub, text or "")

    def effect_line(self, key: str) -> str:
        return self(self.rules["copy"]["effect_line"].replace("$action", key))

    def all_done_line(self, impact_id: str) -> str:
        line = self(self.rules["copy"]["all_done"].replace("$impact", impact_id))
        done = (self.fi.get(impact_id) or {}).get("size", {}).get("all_done") or {}
        return line + (" " + self.rules["copy"]["all_done_pool_note"] if done.get("pool_note") else "")


# --- the display rows ------------------------------------------------------------------------------------------------

def _evidence(conn, rec_id: str | None, efm_version: int) -> list[dict]:
    if not rec_id:
        return []
    rows = conn.execute("""SELECT kind, ref, printed_value_enc FROM recommendation_evidence WHERE rec_id = %s
                           ORDER BY ordinal""", (rec_id,)).fetchall()
    return [{"kind": k, "display": bytes(v).decode(), "link": ref,
             "where": radar._proof_where({"kind": k, "ref": ref}, efm_version)} for k, ref, v in rows]


def list_whats_coming(conn, job_id: str, *, include_proposed: bool = False, efm_version: int | None = None,
                      parties: bool = True) -> list[dict]:
    """The What's coming items of a job in display order (15 §3.1 cards): every item is a forecast (label
    "Forecast", tag A, the fixed note), with when / how likely / how big, the rendered headline and why, the
    confirmed proof, the assumptions and the actions now (strongest first, by code) with their effect lines.
    Shown items only unless include_proposed (then proposed too, for the team and the tester)."""
    efm_version = efm_version if efm_version is not None else radar._current_efm(conn, job_id)
    if efm_version is None:
        return []
    statuses = ["shown"] + (["proposed"] if include_proposed else [])
    rows = conn.execute(
        """SELECT i.id::text, i.rule_id, i.display_order, i.status, i.headline_tpl_enc, i.why_tpl_enc, i.rec_id::text,
                  i.created_by_task::text, i.tester_task::text, i.size_enc, r.strength
           FROM forecast_impacts i LEFT JOIN recommendations r ON r.id = i.rec_id
           WHERE i.job_id = %s AND i.efm_version = %s AND i.status = ANY(%s) ORDER BY i.display_order""",
        (job_id, efm_version, statuses)).fetchall()
    if not rows:
        return []
    render = Renderer(conn, job_id, efm_version, parties=parties)
    rules = render.rules
    reg = {r["id"]: r for r in rules["impact_rules"]}
    out = []
    for iid, rule_id, order, status, head, why, rec_id, by_task, tester, size_enc, strength in rows:
        imp = render.fi[iid]
        rule = reg.get(rule_id) or {}
        party = None
        f = render.fc.get(imp["forecast_id"]) or {}
        if str(f.get("subject_key", "")).startswith("party:"):
            party = f["subject_key"].split(":", 1)[1]
        acts = []
        for aid, a_order, text, who, by, a_rec, a_strength, plan, a_status in conn.execute(
                """SELECT a.action_id, a.code_rank, a.text_tpl_enc, a.owner_role_tpl_enc, a.by_tpl_enc, a.rec_id::text,
                          r.strength, a.plan_action_id, a.status
                   FROM forecast_actions a LEFT JOIN recommendations r ON r.id = a.rec_id
                   WHERE a.impact_id = %s AND a.text_tpl_enc IS NOT NULL ORDER BY a.code_rank""", (iid,)).fetchall():
            key = f"{iid}:{aid}"
            acts.append({"action_key": key, "action_id": aid, "order": a_order, "text": render(bytes(text).decode()),
                         "who": render(bytes(who).decode()), "by": period_label(bytes(by).decode()),
                         "strength": a_strength, "effect": render.effect_line(key), "plan_action_id": plan,
                         "proof": _evidence(conn, a_rec, efm_version), "status": a_status})
        sev = imp["severity"]
        size = imp["size"]
        size_line = render(_subst((rule.get("copy") or {}).get("size") or "", impact_id=iid, party=party)) or None
        out.append({
            "impact_id": iid, "rule_id": rule_id, "title": rule.get("title"), "order": order, "status": status,
            "forecast": True, "tag": "A", "label": rules["copy"]["chip"], "note": rules["copy"]["note"],
            "severity": sev, "severity_label": rules["severity"][sev]["label"],
            "severity_icon": rules["severity"][sev]["icon"], "strength": strength,
            "headline": render(bytes(head).decode()), "why": render(bytes(why).decode()),
            "facts": {"when": render.fi_field(imp, "when"),
                      "how_likely": f"{render.word(imp['word'])}: in {imp['hits']} of {imp['replays']} tests on your "
                                    "past records",
                      "how_big": size_line},
            "proof": _evidence(conn, rec_id, efm_version),
            "assumptions": [render(_subst(a, impact_id=iid, party=party)) for a in rule.get("assumptions") or []],
            "actions": acts, "all_done": render.all_done_line(iid) if size.get("all_done") and acts else None,
            "also_helps": size.get("also_helps") or [], "created_by_task": by_task, "tester_task": tester})
    return out


def mark_shown(conn, job_id: str, efm_version: int, worker_task: str, tester_task: str,
               finding_kinds: list[str]) -> list[str]:
    """G10c passed: proposed items become 'shown' (with the tester), their written actions too, and the tester's
    verdict goes on each recommendation (04 §6.8 rule 5). Returns the shown impact ids."""
    from pg.prescribe.recommend import record_tester_verdict

    rows = conn.execute(
        """UPDATE forecast_impacts SET status = 'shown', tester_task = %s
           WHERE job_id = %s AND efm_version = %s AND created_by_task = %s AND status = 'proposed'
           RETURNING id::text, rec_id::text""", (tester_task, job_id, efm_version, worker_task)).fetchall()
    ids = [r[0] for r in rows]
    acts = conn.execute(
        """UPDATE forecast_actions SET status = 'shown' WHERE impact_id = ANY(%s::uuid[])
           AND text_tpl_enc IS NOT NULL AND rec_id IS NOT NULL RETURNING rec_id::text""", (ids,)).fetchall()
    for rec in [r[1] for r in rows] + [a[0] for a in acts]:
        if rec:
            record_tester_verdict(conn, rec, tester_task=tester_task, finding_kinds=finding_kinds)
    return ids
