"""Task 3: three-year trend comparison. How each metric changes between adjacent fiscal years, like with like,
with missing and partial periods disclosed.

    from pg.analysis.three_year_comparison import compare_periods
    comparison = compare_periods(conn, run_id)          # a Task 2 run (metric_runs.id); reads only
    comparison.to_dict()                                  # periods, warnings, one row per metric and year pair

Inputs, never recalculated: the Task 2 result rows of one run, and the locked model's own values for the model-
source metrics (e.g. revenue_invoiced), read through Task 1's `read_admitted_model` (fingerprint re-checked).
Eligibility: Task 1's latest recorded decision must be PASS for exactly that model version, and the version must
still be the job's current one. The gate is not re-run and nothing is written, so this never takes the audit lock.

Rules (rule version three_year_comparison@1; values are exact Decimal, percentages are fractions as everywhere):
  money, count, per_unit -> absolute change = current − previous (exact); percentage change = (current − previous)
                            ÷ previous at scale 10 ROUND_HALF_EVEN, only when previous > 0 (else null + warning)
  pct (margins, growth)  -> percentage-point movement = current − previous, as a fraction difference
                            (0.35 − 0.40 = −0.05, shown "−5.0 pts"); never a relative % change
  ratio                  -> difference = current − previous
  table, unknown         -> not compared
Only full fiscal years are compared, each with the immediately preceding fiscal year. Quarters and months are
partial and never compared with years; nothing is annualised. Missing values never become zero.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from typing import Any, Mapping, Sequence

from pg.analysis import financial_metrics as fm
from pg.analysis.input_gate import GATE_KEY, AdmittedModel, GateRequest, contract, evaluate, read_admitted_model
from pg.analysis.input_gate.evidence import load_evidence
from pg.audit import canonical_json
from pg.core.errors import TivorError, not_found
from pg.core.format import MINUS, fmt
from pg.core.log import get_logger
from pg.db.queries import three_year_comparison as q

log = get_logger(__name__)

RULE_VERSION = "three_year_comparison@1"
PCT_SCALE = 10
ROUNDING = "ROUND_HALF_EVEN"
THREE_YEARS = 3
GATE_PERIOD_CHECKS = ("P04", "P05", "P06")          # Task 1's period checks (coverage, scope, part-year)
COMPARISON_TYPE = {"money": "change", "count": "change", "per_unit": "change", "pct": "points", "ratio": "difference"}

CALCULATED, MISSING, INVALID = "calculated", "missing", "invalid"
NOT_APPLICABLE, UNAVAILABLE = "not_applicable", "unavailable"
BLOCKED, LIMITED, CAVEAT, INFO = "blocked", "limited", "allowed_with_caveat", "info"


# --- types -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Warning:
    """A disclosed limitation: what, where, why it matters, its effect on the comparison, what would resolve it."""
    code: str
    condition: str
    why: str
    effect: str                           # blocked | limited | allowed_with_caveat | info
    needed: str
    metric_id: str | None = None
    periods: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "metric_id": self.metric_id, "periods": list(self.periods),
                "condition": self.condition, "why": self.why, "effect": self.effect, "needed": self.needed}


@dataclass(frozen=True)
class PeriodInfo:
    period: str
    kind: str                             # year | quarter | month
    start: date
    end: date
    completeness: str                     # complete | partial | unknown (for full years); partial for quarters/months
    completeness_basis: str

    def to_dict(self) -> dict[str, Any]:
        return {"period": self.period, "kind": self.kind, "start": self.start.isoformat(),
                "end": self.end.isoformat(), "completeness": self.completeness,
                "completeness_basis": self.completeness_basis}


@dataclass(frozen=True)
class SeriesValue:
    """One metric in one period, exactly as its source holds it."""
    metric_id: str
    display_name: str
    period: str
    unit: str
    currency: str | None
    value: str | None                     # exact decimal string; None when not available
    reason_code: str                      # OK, or why there is no value
    formula_version: str | None
    source: str                           # metric_results:<id> or efm_versions:<id>#<metric>@<period>
    lineage: Any = None


@dataclass(frozen=True)
class ComparisonRow:
    metric_id: str
    display_name: str
    unit: str
    currency: str | None
    comparison_type: str                  # change | points | difference | not_comparable
    previous_period: str | None
    current_period: str
    previous_value: str | None
    current_value: str | None
    absolute_change: str | None           # change and difference types (exact)
    pct_change: str | None                # change type only: fraction at scale 10 (0.2 = 20%)
    points_change: str | None             # points type only: fraction difference (−0.05 = −5 percentage points)
    display: Mapping[str, str | None]
    status: str
    reason_code: str
    explanation: str
    warnings: tuple[Warning, ...] = ()
    previous_source: str | None = None
    current_source: str | None = None
    previous_lineage: Any = None
    current_lineage: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {"metric_id": self.metric_id, "display_name": self.display_name, "unit": self.unit,
                "currency": self.currency, "comparison_type": self.comparison_type,
                "previous_period": self.previous_period, "current_period": self.current_period,
                "previous_value": self.previous_value, "current_value": self.current_value,
                "absolute_change": self.absolute_change, "pct_change": self.pct_change,
                "points_change": self.points_change, "display": dict(self.display), "status": self.status,
                "reason_code": self.reason_code, "explanation": self.explanation,
                "warnings": [w.to_dict() for w in self.warnings], "previous_source": self.previous_source,
                "current_source": self.current_source, "previous_lineage": self.previous_lineage,
                "current_lineage": self.current_lineage}


@dataclass(frozen=True)
class PeriodComparison:
    rows: tuple[ComparisonRow, ...]
    periods: tuple[PeriodInfo, ...]
    warnings: tuple[Warning, ...]
    three_year_complete: bool
    gate_period_checks: tuple[Mapping[str, Any], ...] = ()
    rule_version: str = RULE_VERSION
    job_id: str | None = None
    efm_version_id: str | None = None
    efm_version: int | None = None
    efm_sha256: str | None = None
    gate_result_id: str | None = None
    run_id: str | None = None
    definitions_sha256: str | None = None

    def body(self) -> dict[str, Any]:
        """Everything that defines the result (no ids): what result_sha256 hashes."""
        return {"rule_version": self.rule_version, "three_year_complete": self.three_year_complete,
                "periods": [p.to_dict() for p in self.periods], "warnings": [w.to_dict() for w in self.warnings],
                "gate_period_checks": [dict(c) for c in self.gate_period_checks],
                "rows": [r.to_dict() for r in self.rows]}

    def result_sha256(self) -> str:
        return hashlib.sha256(canonical_json(self.body())).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {"schema": "period_comparison.v1", "job_id": self.job_id, "efm_version_id": self.efm_version_id,
                "efm_version": self.efm_version, "efm_sha256": self.efm_sha256,
                "gate_result_id": self.gate_result_id, "run_id": self.run_id,
                "definitions_sha256": self.definitions_sha256, "result_sha256": self.result_sha256(),
                **self.body()}


# --- 1. period validation and mapping ---------------------------------------------------------------------------

def map_periods(period_ids: Sequence[Any], form: fm.ClientForm,
                file_periods: Sequence[tuple[date | None, date | None]] | None) -> tuple[list[PeriodInfo], list[Warning]]:
    """Parse, de-duplicate and order the declared periods by date (never as text); decide each full year's
    completeness from the checked files' date coverage. Returns (periods ordered by start, warnings)."""
    warnings: list[Warning] = []
    seen: set[str] = set()
    parsed: list[tuple[str, contract.Period]] = []
    for pid in period_ids:
        if pid in seen:
            warnings.append(Warning("DUPLICATE_PERIOD", f"{pid} is listed more than once.",
                                    "A period counted twice would distort every comparison that uses it.",
                                    BLOCKED, "Correct the locked model's period list (step 8).", periods=(str(pid),)))
            continue
        seen.add(pid)
        p = contract.parse_period(pid, country=form.country, fy_start_month=form.fy_start_month,
                                   fy_week_end=form.fy_week_end)
        if p is None or p.kind == "all":
            warnings.append(Warning("PERIOD_ID_INVALID", f"{pid!r} is not a valid fiscal period for this client.",
                                    "Its dates cannot be known, so it cannot be ordered or compared.", BLOCKED,
                                    "Correct the period id in the locked model.", periods=(str(pid),)))
            continue
        parsed.append((pid, p))
    parsed.sort(key=lambda item: (item[1].start, item[1].end))
    coverage = _coverage(file_periods)
    infos = []
    for pid, p in parsed:
        if p.kind != "year":
            completeness, basis = "partial", f"a {p.kind} is part of a fiscal year"
        else:
            completeness, basis = _completeness(p, coverage)
        infos.append(PeriodInfo(pid, p.kind, p.start, p.end, completeness, basis))
    return infos, warnings


def _coverage(file_periods) -> list[tuple[date, date]] | None:
    """Merged date ranges of the checked files; None when coverage cannot be known (no files, or a file
    without dates)."""
    if not file_periods:
        return None
    ranges = []
    for start, end in file_periods:
        if start is None or end is None:
            return None
        ranges.append((start, end))
    ranges.sort()
    merged = [list(ranges[0])]
    for start, end in ranges[1:]:
        if start <= merged[-1][1] + timedelta(days=1):
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(a, b) for a, b in merged]


def _completeness(p: contract.Period, coverage) -> tuple[str, str]:
    if coverage is None:
        return "unknown", "the checked files' date coverage is not available"
    if any(a <= p.start and b >= p.end for a, b in coverage):
        return "complete", f"checked files cover {p.start.isoformat()} to {p.end.isoformat()}"
    touching = [(max(a, p.start), min(b, p.end)) for a, b in coverage if a <= p.end and b >= p.start]
    if not touching:
        return "unknown", "no checked file covers any date of this year"
    spans = ", ".join(f"{a.isoformat()} to {b.isoformat()}" for a, b in touching)
    return "partial", f"checked files cover only {spans}"


def _previous_year_id(p: PeriodInfo, form: fm.ClientForm) -> str:
    start_year = contract.fiscal_start_year(p.start, form.fy_start_month, form.fy_week_end)
    return contract.fiscal_year_id(start_year - 1, country=form.country, fy_start_month=form.fy_start_month,
                                   fy_week_end=form.fy_week_end)


def _period_warnings(periods: Sequence[PeriodInfo], form: fm.ClientForm) -> tuple[list[Warning], bool]:
    """Missing years between available years, partial periods, unknown completeness, insufficient history."""
    warnings: list[Warning] = []
    years = [p for p in periods if p.kind == "year"]
    for p in periods:
        if p.kind != "year":
            warnings.append(Warning("PARTIAL_PERIOD", f"{p.period} is a {p.kind}, not a full fiscal year.",
                                    "A part of a year is not comparable with a full year.", LIMITED,
                                    "None: it is shown but not compared; figures are never annualised.",
                                    periods=(p.period,)))
        elif p.completeness == "partial":
            warnings.append(Warning("PARTIAL_PERIOD", f"{p.period} is only partly covered: {p.completeness_basis}.",
                                    "A year with missing months is not like for like with a full year.", BLOCKED,
                                    "Send the missing months' records, or accept that this year is not compared.",
                                    periods=(p.period,)))
        elif p.completeness == "unknown":
            warnings.append(Warning("COMPLETENESS_UNKNOWN", f"Whether {p.period} is complete is not verified: "
                                    f"{p.completeness_basis}.",
                                    "Comparisons using it may mix a full and a partial year.", CAVEAT,
                                    "Record the source files' periods so coverage can be checked.",
                                    periods=(p.period,)))
    for prev, cur in zip(years, years[1:]):
        gap = []
        start_year = contract.fiscal_start_year(prev.start, form.fy_start_month, form.fy_week_end) + 1
        while contract.fiscal_start_year(cur.start, form.fy_start_month, form.fy_week_end) > start_year:
            gap.append(contract.fiscal_year_id(start_year, country=form.country, fy_start_month=form.fy_start_month,
                                   fy_week_end=form.fy_week_end))
            start_year += 1
        for missing in gap:
            warnings.append(Warning("MISSING_EXPECTED_PERIOD", f"{missing} lies between {prev.period} and "
                                    f"{cur.period} but is not in the locked model.",
                                    "Years either side of a gap are not consecutive; no change is shown across it.",
                                    LIMITED, f"Add the {missing} records and rebuild the model (steps 1-8).",
                                    periods=(missing,)))
    last_three = years[-THREE_YEARS:]
    consecutive = len(last_three) == THREE_YEARS and all(
        contract.fiscal_start_year(b.start, form.fy_start_month, form.fy_week_end)
        == contract.fiscal_start_year(a.start, form.fy_start_month, form.fy_week_end) + 1
        for a, b in zip(last_three, last_three[1:]))
    complete = consecutive and all(p.completeness == "complete" for p in last_three)
    if not complete:
        reason = (f"only {len(years)} full fiscal year(s) are available" if len(years) < THREE_YEARS else
                  "the latest three full years are not consecutive" if not consecutive else
                  "not all of the latest three full years are verified complete")
        warnings.append(Warning("INSUFFICIENT_HISTORY", f"This is not a complete three-year comparison: {reason}.",
                                "Trends over fewer or broken years can mislead.", LIMITED,
                                "Provide three consecutive, complete fiscal years.",
                                periods=tuple(p.period for p in years)))
    return warnings, complete


# --- 2. series from the sources -----------------------------------------------------------------------------------

def model_series(doc: Mapping[str, Any], model_metrics: Mapping[str, Mapping[str, str]], efm_version_id: str | None,
                 periods: Sequence[str]) -> list[SeriesValue]:
    """Values the locked model holds for the model-source metrics (e.g. revenue_invoiced), read, never recomputed.
    Only metrics the model holds in at least one period are listed."""
    held = {(m.get("id"), m.get("period")): m for m in doc.get("metrics", []) if isinstance(m, dict)}
    out = []
    for metric_id, meta in model_metrics.items():
        if not any((metric_id, p) in held for p in periods):
            continue
        for period in periods:
            m = held.get((metric_id, period))
            source = f"efm_versions:{efm_version_id}#{metric_id}@{period}"
            if m is None:
                value, reason, lineage = None, "INPUT_MISSING", None
            elif m.get("status") == "not_measurable":
                value, reason, lineage = None, "INPUT_NOT_MEASURABLE", m.get("provenance")
            elif m.get("type") != meta["type"] or contract.value_problem(meta["type"], m.get("status"), m.get("value")):
                value, reason, lineage = None, "INPUT_INVALID", m.get("provenance")
            else:
                value, reason, lineage = m["value"], "OK", m.get("provenance")
            out.append(SeriesValue(metric_id, meta["display_name"], period, meta["type"],
                                   doc.get("currency") if meta["type"] == "money" else None, value, reason, None,
                                   source, lineage))
    return out


def task2_series(rows: Sequence[Mapping[str, Any]]) -> list[SeriesValue]:
    """Task 2 result rows as they are: a value only when Task 2 calculated it."""
    out = []
    for r in rows:
        ok = r["calculation_status"] == CALCULATED and r["value_text"] is not None
        out.append(SeriesValue(r["metric_id"], r["display_name"], r["period"], r["unit"], r["currency"],
                               r["value_text"] if ok else None, "OK" if ok else r["reason_code"],
                               r["formula_version"], f"metric_results:{r['id']}"))
    return out


# --- 3. comparability, 4. calculation, 5. warnings and output -----------------------------------------------------

def _signed(text: str, value: Decimal) -> str:
    return ("+" + text) if value > 0 and not text.startswith(("+", MINUS)) else text


def _display_value(unit: str, value: Decimal, currency: str | None) -> str:
    if unit == "money":
        return fmt(value, "money_full", currency=currency)
    if unit == "pct":
        return fmt(value, "pct", precision=1)
    if unit == "ratio":
        return fmt(value, "ratio")
    return fmt(value, "count", currency=currency)


def _compare(metric_id: str, prev: SeriesValue | None, cur: SeriesValue, prev_id: str | None,
             first_year: bool, prev_declared: bool = False) -> ComparisonRow:
    kind = COMPARISON_TYPE.get(cur.unit, "not_comparable")
    base = dict(metric_id=metric_id, display_name=cur.display_name, unit=cur.unit, currency=cur.currency,
                comparison_type=kind, previous_period=prev_id, current_period=cur.period,
                previous_value=prev.value if prev else None, current_value=cur.value,
                previous_source=prev.source if prev else None, current_source=cur.source,
                previous_lineage=prev.lineage if prev else None, current_lineage=cur.lineage)

    def row(status, reason, explanation, warnings=(), **values):
        return ComparisonRow(**base, absolute_change=values.get("absolute_change"),
                             pct_change=values.get("pct_change"), points_change=values.get("points_change"),
                             display=values.get("display", {}), status=status, reason_code=reason,
                             explanation=explanation, warnings=tuple(warnings))

    if kind == "not_comparable":
        return row(NOT_APPLICABLE, "NOT_COMPARABLE_TYPE", f"A {cur.unit} metric has no defined year-on-year rule.")
    if prev is None and prev_declared:
        w = Warning("MISSING_VALUE", f"{metric_id} has no value for {prev_id}.",
                    "A missing value is never treated as zero.", BLOCKED,
                    "Resolve why the metric is absent for that year.", metric_id, (prev_id,))
        return row(MISSING, "MISSING_VALUE", w.condition, [w])
    if prev is None:
        if first_year:
            return row(NOT_APPLICABLE, "NO_PREVIOUS_PERIOD", f"{cur.period} is the first full year available.")
        w = Warning("PREVIOUS_PERIOD_MISSING", f"{prev_id} is not available, so {cur.period} has no previous year.",
                    "Comparing with an earlier, non-adjacent year would overstate the change.", BLOCKED,
                    f"Add {prev_id} to the locked model.", metric_id, (prev_id, cur.period))
        return row(MISSING, "PREVIOUS_PERIOD_MISSING", w.condition, [w])
    if prev.unit != cur.unit:
        w = Warning("INCOMPATIBLE_UNITS", f"{metric_id} is {prev.unit} in {prev.period} but {cur.unit} in "
                    f"{cur.period}.", "Values in different units cannot be compared.", BLOCKED,
                    "Check the metric definition and the locked model.", metric_id, (prev.period, cur.period))
        return row(INVALID, "INCOMPATIBLE_UNITS", w.condition, [w])
    if prev.currency != cur.currency:
        w = Warning("CURRENCY_MISMATCH", f"{metric_id} is in {prev.currency} in {prev.period} but {cur.currency} "
                    f"in {cur.period}.", "Amounts in different currencies cannot be compared.", BLOCKED,
                    "Use one currency across the years.", metric_id, (prev.period, cur.period))
        return row(INVALID, "CURRENCY_MISMATCH", w.condition, [w])
    if prev.formula_version != cur.formula_version:
        w = Warning("FORMULA_VERSION_MISMATCH", f"{metric_id} was calculated with {prev.formula_version} in "
                    f"{prev.period} and {cur.formula_version} in {cur.period}.",
                    "A changed definition is not like for like.", BLOCKED,
                    "Recalculate both years with one formula version (Task 2).", metric_id, (prev.period, cur.period))
        return row(INVALID, "FORMULA_VERSION_MISMATCH", w.condition, [w])
    for side in (prev, cur):
        if side.value is None:
            w = Warning("MISSING_VALUE", f"{metric_id} has no value for {side.period} ({side.reason_code}).",
                        "A missing value is never treated as zero.", BLOCKED,
                        "Resolve the reason in the locked model or Task 2.", metric_id, (side.period,))
            return row(MISSING, "MISSING_VALUE", w.condition, [w])
    try:
        p_val, c_val = Decimal(prev.value), Decimal(cur.value)
    except InvalidOperation:
        w = Warning("INVALID_VALUE", f"{metric_id} has a value that is not an exact decimal.",
                    "It cannot be compared exactly.", BLOCKED, "Correct the source value.", metric_id,
                    (prev.period, cur.period))
        return row(INVALID, "INVALID_VALUE", w.condition, [w])
    with localcontext() as ctx:
        ctx.prec = 38
        delta = c_val - p_val                                          # exact: no rounding of + and −
        if delta.is_zero():
            delta = delta.copy_abs()
        if kind == "points":
            return row(CALCULATED, "OK", f"Moved {fmt(delta, 'points')} from {prev.period} to {cur.period} "
                       "(percentage points, not a percentage change).",
                       points_change=f"{delta:f}",
                       display={"previous": _display_value(cur.unit, p_val, cur.currency),
                                "current": _display_value(cur.unit, c_val, cur.currency),
                                "points_change": f"{fmt(delta, 'points')} vs {prev.period}"})
        display = {"previous": _display_value(cur.unit, p_val, cur.currency),
                   "current": _display_value(cur.unit, c_val, cur.currency),
                   "absolute_change": _signed(_display_value(cur.unit, delta, cur.currency), delta)}
        if kind == "difference":
            return row(CALCULATED, "OK", f"Changed by {display['absolute_change']} from {prev.period}.",
                       absolute_change=f"{delta:f}", display=display)
        if p_val <= 0:
            code = "BASE_ZERO" if p_val == 0 else "BASE_NEGATIVE"
            w = Warning(code, f"{metric_id} was {'zero' if p_val == 0 else 'negative'} in {prev.period}, so a "
                        "percentage change is undefined.", "A percentage of a zero or negative base would mislead.",
                        LIMITED, "None: the absolute change is shown instead.", metric_id, (prev.period, cur.period))
            display["pct_change"] = None
            return row(CALCULATED, code, f"Changed by {display['absolute_change']}; no percentage change "
                       f"({w.condition})", [w], absolute_change=f"{delta:f}", display=display)
        pct = (delta / p_val).quantize(Decimal(1).scaleb(-PCT_SCALE), rounding=ROUND_HALF_EVEN)
        if pct.is_zero():
            pct = pct.copy_abs()
        display["pct_change"] = fmt(pct, "pct", precision=1, sign=True)
        return row(CALCULATED, "OK", f"Changed by {display['absolute_change']} ({display['pct_change']}) from "
                   f"{prev.period}.", absolute_change=f"{delta:f}", pct_change=f"{pct:f}", display=display)


def _not_in_run(metric_id: str, period: str, prev_id: str, prev: SeriesValue | None,
                sample: SeriesValue) -> ComparisonRow:
    """A declared year the Task 2 run has no result for (for example a run asked for fewer years): shown as missing,
    never dropped and never zero."""
    w = Warning("MISSING_VALUE", f"{metric_id} has no result for {period} in this Task 2 run.",
                "A missing value is never treated as zero, and an absent year must not disappear from the table.",
                BLOCKED, f"Run Task 2 for {period} as well, then compare again.", metric_id, (period,))
    return ComparisonRow(metric_id=metric_id, display_name=sample.display_name, unit=sample.unit,
                         currency=sample.currency, comparison_type=COMPARISON_TYPE.get(sample.unit, "not_comparable"),
                         previous_period=prev_id, current_period=period, previous_value=prev.value if prev else None,
                         current_value=None, absolute_change=None, pct_change=None, points_change=None, display={},
                         status=MISSING, reason_code="NOT_IN_TASK2_RUN", explanation=w.condition, warnings=(w,),
                         previous_source=prev.source if prev else None, current_source=None,
                         previous_lineage=prev.lineage if prev else None, current_lineage=None)


def build_comparison(doc: Mapping[str, Any], form: fm.ClientForm, task2_rows: Sequence[Mapping[str, Any]],
                     model_metrics: Mapping[str, Mapping[str, str]],
                     file_periods: Sequence[tuple[date | None, date | None]] | None,
                     gate_period_checks: Sequence[Mapping[str, Any]] = (), *,
                     efm_version_id: str | None = None) -> PeriodComparison:
    """Pure: the whole comparison from its inputs. Same inputs -> identical result."""
    periods, warnings = map_periods(doc.get("periods", []), form, file_periods)
    period_warnings, complete = _period_warnings(periods, form)
    warnings.extend(period_warnings)
    for c in gate_period_checks:                     # Task 1's own period findings for this version, passed on
        if c.get("status") != "pass":
            warnings.append(Warning(f"GATE_{c.get('reason_code')}", f"Task 1 check {c.get('check_id')}: "
                                    f"{c.get('explanation')}", "The analysis input gate flagged this period issue.",
                                    CAVEAT, "See the gate decision for this model version."))
    ordered_ids = [p.period for p in periods]
    series = model_series(doc, model_metrics, efm_version_id, ordered_ids) + task2_series(task2_rows)
    by_metric: dict[str, dict[str, SeriesValue]] = {}
    order: list[str] = []
    for s in series:
        if s.metric_id not in by_metric:
            by_metric[s.metric_id] = {}
            order.append(s.metric_id)
        by_metric[s.metric_id][s.period] = s
    years = [p for p in periods if p.kind == "year"]
    year_info = {p.period: p for p in years}
    rows: list[ComparisonRow] = []
    for metric_id in order:
        values = by_metric[metric_id]
        for i, year in enumerate(years):
            cur = values.get(year.period)
            prev_id = _previous_year_id(year, form)
            prev_info = year_info.get(prev_id)
            prev = values.get(prev_id) if prev_info else None
            if cur is None:                                 # the Task 2 run has no row for this declared year
                rows.append(_not_in_run(metric_id, year.period, prev_id, prev, next(iter(values.values()))))
                continue
            r = _compare(metric_id, prev, cur, prev_id, first_year=(i == 0 and prev_info is None),
                         prev_declared=prev_info is not None)
            partial = [p for p in (prev_info, year) if p is not None and p.completeness == "partial"]
            if partial and r.status == CALCULATED:
                w = Warning("PARTIAL_PERIOD", f"{', '.join(p.period for p in partial)} is only partly covered.",
                            "A partial year is not like for like with a full year.", BLOCKED,
                            "Complete the year's records.", metric_id, tuple(p.period for p in partial))
                r = replace(r, absolute_change=None, pct_change=None, points_change=None, display={},
                            status=NOT_APPLICABLE, reason_code="PARTIAL_PERIOD", explanation=w.condition,
                            warnings=r.warnings + (w,))
            unknown = [p for p in (prev_info, year) if p is not None and p.completeness == "unknown"]
            if unknown and r.status == CALCULATED:
                w = Warning("COMPLETENESS_UNKNOWN", f"Completeness of {', '.join(p.period for p in unknown)} is "
                            "not verified.", "The change may compare a full and a partial year.", CAVEAT,
                            "Record the source files' periods.", metric_id, tuple(p.period for p in unknown))
                r = replace(r, warnings=r.warnings + (w,))
            rows.append(r)
    return PeriodComparison(rows=tuple(rows), periods=tuple(periods), warnings=tuple(warnings),
                            three_year_complete=complete, gate_period_checks=tuple(gate_period_checks),
                            efm_version_id=efm_version_id)


# --- the service ----------------------------------------------------------------------------------------------------

def compare_periods(conn, run_id: str) -> PeriodComparison:
    """Compare the years of one Task 2 run. Reads only. Refuses unless Task 1's latest decision is PASS for exactly
    the run's model version, that version is still current, and the gate's evidence still passes when evaluated
    now (in memory, nothing recorded; closes D52); re-verifies the model bytes before reading."""
    run = q.metric_run(conn, run_id)
    if run is None:
        raise not_found("metric run")
    gate = q.latest_input_gate(conn, run["job_id"], GATE_KEY)
    if gate is None or gate["outcome"] != "pass":
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The analysis input gate has not passed this job's "
                         "locked model, so its years cannot be compared.",
                         "Resolve the gate's findings and run Task 2 again.",
                         details={"status": (gate or {}).get("outcome")})
    if gate["efm_version_id"] != run["efm_version_id"] or not gate["is_current"] or not gate["is_latest"]:
        raise TivorError("changed", "VERSION_MOVED", f"Task 2 run {run_id} is for version {run['efm_version']}, "
                         "which is no longer the admitted, current version.",
                         "Run Task 2 on the current version, then compare again.")
    fresh = evaluate(load_evidence(conn, GateRequest(run["job_id"], run["efm_version"])))   # in memory: nothing recorded
    if not fresh.admitted:
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The analysis input gate would no longer pass this "
                         "version, so its years cannot be compared.", fresh.next_step,
                         details={"status": fresh.status, "reason_codes": list(fresh.reason_codes)})
    admitted = AdmittedModel(job_id=run["job_id"], efm_version_id=run["efm_version_id"],
                             efm_version=run["efm_version"], efm_sha256=bytes(run["efm_sha256"]).hex(),
                             r2_key=run["r2_key"], gate_result_id=gate["gate_result_id"])
    doc = read_admitted_model(admitted)
    defs = fm.load_definitions()
    model_metrics = {d.id: {"display_name": d.display_name, "type": d.type}
                     for d in defs.by_id.values() if d.status == "model"}
    form = fm.ClientForm(run["country"], run["fy_start_month"], bool(run["is_synthetic"]), run.get("fy_week_end"))
    files = [(f["period_from"], f["period_to"]) for f in q.checked_file_periods(conn, run["job_id"])]
    checks = [{"check_id": c.get("check_id"), "status": c.get("status"), "reason_code": c.get("reason_code"),
               "explanation": c.get("explanation")}
              for c in (gate["checks"] or []) if c.get("check_id") in GATE_PERIOD_CHECKS]
    result = build_comparison(doc, form, q.metric_results(conn, run_id), model_metrics, files, checks,
                              efm_version_id=run["efm_version_id"])
    if bytes(run["definitions_sha256"]).hex() != defs.sha256:
        result = replace(result, warnings=result.warnings + (Warning(
            "DEFINITIONS_CHANGED", "The metric definitions changed after this Task 2 run.",
            "Model-source metrics are listed with today's definitions; Task 2 rows keep the run's.", INFO,
            "Run Task 2 again to align both."),))
    result = replace(result, job_id=run["job_id"], efm_version=run["efm_version"], efm_sha256=admitted.efm_sha256,
                     gate_result_id=gate["gate_result_id"], run_id=run_id,
                     definitions_sha256=bytes(run["definitions_sha256"]).hex())
    log.info("periods compared", extra={"job_id": run["job_id"], "run_id": run_id, "rows": len(result.rows),
                                        "warnings": len(result.warnings),
                                        "three_year_complete": result.three_year_complete})
    return result
