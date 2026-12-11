"""Prescribe stage 9: size the business impact (build/reports/prescribe-plan.md; P1 part b).

    from pg.prescribe import impact
    impact.problem_cost_year(inputs, finding, is_synthetic=True)              # the finding's measured yearly cost, D
    impact.cost_of_waiting(inputs, finding, solution_id="sol_x", is_synthetic=True)   # b.problem_cost_year, D
    impact.turnaround(inputs, finding, levers, is_synthetic=True)             # lever effects vs the problem, A
    impact.placeholders(inputs, is_synthetic=True, main_finding="F1", solutions=[...])   # data for the writer

What the spec asks (the one source per point):
- `problem_cost_year` is the finding's own measured yearly cost of the problem, a money figure of the locked model
  for a full fiscal year, tag D (10-TIVOR-SOLUTIONS §5.1, §5.2; registry/projections.yaml `standard_inputs`).
  `design_solution` may bind it by `metric_ref` (solution.v1 `story.projection.baseline`); `CANNOT_DETERMINE` there
  means not measurable (10 §5.2 segment binding).
- `cost_of_waiting` = the registered standard-tail formula `b.problem_cost_year`, money, tag D, the same in every
  scenario; when it cannot be worked out the writer prints `copy.cost_of_waiting_not_measurable` (10 §5.2, §5.4).
- `{{block:turnaround}}` sums the lever effects worked out by code (tag A) against the problem's size; with no lever
  that has a measurable target it prints `copy.turnaround_not_measurable` (04 §12.2 after item 7, §14.2).
- Not measurable is never zero: it carries a reason code, the reason in plain words and the suggestions of CLAUDE.md
  §0 item 17 (which records, how to get them with the fixed two-versions sentence of §9.2 item 106, and what can be
  said meanwhile).
- The same money is never counted twice: levers on the same metric, or on metrics one of which is built from the
  other (the locked model's `depends_on`), form one overlap group; only the largest effect of a group enters the
  sum, every other effect stays visible with the lever it overlaps. Nothing is forced to balance: the difference
  between the problem and the sum is shown as it is, negative included (N6).
- Exact decimals only (N3): every value is a decimal string, every operation exact (no rounding before display; the
  share is a ratio at scale 10, ROUND_HALF_EVEN, 04 §10.2); a float anywhere in what we read is refused.
- A real (non-synthetic) client is refused while a registry this module reads is `status: draft` (§9.2 items 101,
  129): registry/projections.yaml and the metric definitions.

Pure: reads the PrescribeInputs it is given and the registry files; never writes. The only formula evaluated here
(`cost_of_waiting`) goes through `_evaluate`, the projection evaluator's server twin.
"""

from __future__ import annotations

import hashlib
import re
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.prescribe.inputs import ModelFigure, PrescribeInputs, Step10Finding, Step10Lever

REGISTRY = Path(__file__).resolve().parents[4] / "registry"
PROJECTIONS_FILE = REGISTRY / "projections.yaml"
SCENARIOS = ("cautious", "expected", "ambitious")
CANNOT_DETERMINE = "CANNOT_DETERMINE"
PROVED = frozenset({"V", "D"})
RATIO_TYPES = frozenset({"pct", "ratio"})
RATIO_SCALE = 10                                   # N3 / 04 §10.2: ratios at scale 10, ROUND_HALF_EVEN

TWO_VERSIONS = ("Best results: send two versions of the same records, for example the bank statement as PDF and "
                "Excel, or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the "
                "errors that survived every other check.")                            # CLAUDE.md §9.2 item 106
MEANWHILE_LINE = ("We can describe this problem with the figures listed, but we can't put a yearly money amount "
                  "on it yet.")

COPY_COST_OF_WAITING_NM = "cost_of_waiting_not_measurable"        # 10 §5.2; SCHEMAS-2026-10-02b §378 point 5
COPY_TURNAROUND_NM = "turnaround_not_measurable"                  # 04 §12.2, §14.2

# Reason codes (closed lists; plain words for each)
COST_REASONS = {
    "NO_COST_FIGURE": "The finding cites no money figure for this problem, so there is no yearly cost to show.",
    "COST_FIGURE_AMBIGUOUS": "The finding cites more than one yearly money figure; the problem's cost must be "
                             "bound to one of them.",
    "CANNOT_DETERMINE": "No figure for this problem's yearly cost exists in these records.",
    "NOT_CITED": "The figure bound as the problem's cost is not one the finding cites.",
    "NOT_IN_MODEL": "The figure is not in the locked numbers of this version.",
    "FIGURE_NOT_MEASURABLE": "The figure behind this problem's cost could not be measured from the records.",
    "NOT_PROVED": "The figure behind this problem's cost is an assumption, not a checked figure.",
    "NOT_MONEY": "The figure bound as the problem's cost is not a money amount.",
    "NOT_A_YEAR": "The problem's cost is only measured for part of a year, not a full fiscal year.",
}
LEVER_REASONS = {
    "BAD_REF": "The lever does not name a figure in the agreed form.",
    "SET_AT_REVIEW": "The target is set by a person at review, so code cannot size it yet.",
    "CURRENT_NOT_IN_MODEL": "The lever's current figure is not in the locked numbers.",
    "CURRENT_NOT_PROVED": "The lever's current figure is not a checked figure.",
    "NOT_A_YEAR": "The lever's figure is not for a full fiscal year.",
    "NOT_MONEY": "The lever's figure is not a money amount and has no money base to size it with.",
    "BASE_NOT_PROVED": "The money base of the lever's figure is not a checked figure.",
    "TARGET_NOT_IN_MODEL": "The lever's target figure is not in the locked numbers.",
    "TARGET_NOT_PROVED": "The lever's target figure is not a checked figure.",
    "TARGET_OTHER_METRIC": "The lever's target is for a different measure.",
    "BENCHMARK_NOT_AVAILABLE": "The benchmark named as the target is not registered.",
}
TURNAROUND_REASONS = {
    "NO_LEVERS": "The analysis names no lever for this problem.",
    "PROBLEM_NOT_MEASURABLE": "The problem's yearly cost is not measurable, so the levers cannot be set against it.",
    "NO_SIZABLE_LEVER": "No lever has a target code can measure.",
}

_CITE = re.compile(r"^m:([a-z][a-z0-9_]*)@([A-Za-z0-9-]+)$")
_REF = re.compile(r"^([a-z][a-z0-9_]*)@([A-Za-z0-9-]+)$")
_YEAR = re.compile(r"^FY(\d{4}|\d{2}-\d{2})$")                   # CLAUDE.md §9.3: full fiscal years only
_DECIMAL = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")
_TYPE_FORMAT = {"money": "money", "per_unit": "money_full", "count": "count"}
_EXACT = Context(prec=1000, rounding=ROUND_HALF_EVEN, Emax=999999, Emin=-999999)


# --- refusals ----------------------------------------------------------------------------------------------------

def _schema(message: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, "Send the figures again as exact decimal strings.")


def registry_statuses() -> dict[str, str]:
    """The approval status of every registry this module reads (path -> status)."""
    out: dict[str, str] = {}
    data = yaml.safe_load(PROJECTIONS_FILE.read_text(encoding="utf-8")) if PROJECTIONS_FILE.exists() else {}
    out["registry/projections.yaml"] = str((data or {}).get("status") or "draft")
    metrics = REGISTRY / "metrics.yaml"
    if metrics.exists():
        mdata = yaml.safe_load(metrics.read_text(encoding="utf-8")) or {}
        out["registry/metrics.yaml"] = str(mdata.get("status") or "draft")
    else:                                   # only the drafts in build/registry-drafts/ exist
        out["registry/metrics.yaml"] = "draft"
    return out


def _require_allowed(is_synthetic: Any) -> None:
    if not isinstance(is_synthetic, bool):
        raise _schema("is_synthetic must be true or false.")
    if is_synthetic:
        return
    drafts = sorted(name for name, status in registry_statuses().items() if status != "approved")
    if drafts:
        raise TivorError(
            "refused", "REFUSED_PREFLIGHT",
            f"Impact sizing for a real client needs owner-approved rules, and {', '.join(drafts)} "
            f"{'is' if len(drafts) == 1 else 'are'} still a draft.",
            "Ask the owner to approve these rules. Until then, only synthetic clients can be sized.",
            details={"refusal": "REGISTRY_NOT_APPROVED", "drafts": drafts})


def _find_float(value: Any, where: str) -> None:
    if isinstance(value, float):
        raise _schema(f"{where} holds a float; every figure must be an exact decimal string.")
    if isinstance(value, Mapping):
        for k, v in value.items():
            _find_float(v, f"{where}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _find_float(v, f"{where}[{i}]")


def _guard(inputs: PrescribeInputs, benchmarks: Mapping[str, Any] | None = None,
           levers: Iterable[Step10Lever] = ()) -> None:
    if not isinstance(inputs, PrescribeInputs):
        raise _schema("inputs must be the Prescribe input contract (pg.prescribe.inputs.PrescribeInputs).")
    for f in inputs.model.figures:
        where = f"model.{f.metric_id}@{f.period}"
        _find_float(f.value, where)
        _find_float(f.provenance, f"{where}.provenance")
        if f.value is not None and (not isinstance(f.value, str) or not _DECIMAL.fullmatch(f.value)):
            if f.type != "table":
                raise _schema(f"{where} is not an exact decimal string.")
    for lv in levers:
        _find_float([lv.metric_ref, lv.target_ref], f"lever {lv.lever_id}")
    if benchmarks is not None:
        _find_float(benchmarks, "benchmarks")


# --- small helpers -----------------------------------------------------------------------------------------------

_DEFS: Any = ...


def _definitions():
    global _DEFS
    if _DEFS is ...:
        try:
            from pg.analysis.financial_metrics import load_definitions
            _DEFS = load_definitions()
        except Exception:                   # no definitions file: the model's own type decides
            _DEFS = None
    return _DEFS


def _label(metric_id: str) -> str:
    defs = _definitions()
    d = defs.by_id.get(metric_id) if defs is not None else None
    return d.display_name if d is not None else metric_id.replace("_", " ")


def _base_of(metric_id: str) -> str | None:
    defs = _definitions()
    d = defs.by_id.get(metric_id) if defs is not None else None
    base = d.base if d is not None else None
    return base if isinstance(base, str) and _REF.fullmatch(base + "@X") else None   # a plain metric id only


def _display(value: Decimal | str, type_: str, currency: str, metric_id: str | None = None) -> str | None:
    if type_ in RATIO_TYPES:
        defs = _definitions()
        d = defs.by_id.get(metric_id) if (defs is not None and metric_id) else None
        spec = dict(d.display or {}) if d is not None else {}
        return fmt(value, "pct", precision=int(spec.get("precision", 1)), sign=bool(spec.get("sign", False)))
    fmt_id = _TYPE_FORMAT.get(type_)
    return fmt(value, fmt_id, currency=currency) if fmt_id else None


def _text(value: Decimal) -> str:
    return format(value, "f")


def _measured(f: ModelFigure | None) -> bool:
    return f is not None and f.tag in PROVED and f.status != "not_measurable" and f.amount() is not None


def _ref_of(text: str) -> tuple[str, str] | None:
    m = _REF.fullmatch(text) if isinstance(text, str) else None
    return (m.group(1), m.group(2)) if m else None


def _cites(f: Step10Finding) -> list[tuple[str, str]]:
    out = []
    for c in f.cites:
        m = _CITE.fullmatch(c)
        if m and (m.group(1), m.group(2)) not in out:
            out.append((m.group(1), m.group(2)))
    return out


def _finding(inputs: PrescribeInputs, finding: Step10Finding | str) -> Step10Finding:
    if isinstance(finding, Step10Finding):
        return finding
    for f in (inputs.step10.findings if inputs.step10 else ()):
        if f.finding_id == finding:
            return f
    raise _schema(f"There is no accepted step-10 finding {finding!r} in these inputs.")


def _identity(inputs: PrescribeInputs) -> dict:
    m = inputs.model
    return {"efm_version": m.efm_version, "efm_version_id": m.efm_version_id, "efm_sha256": m.efm_sha256,
            "gate_result_id": m.gate_result_id}


def _figure_view(f: ModelFigure, currency: str) -> dict:
    return {"ref": f"{f.metric_id}@{f.period}", "metric_id": f.metric_id, "period": f.period, "value": f.value,
            "display": _display(f.value, f.type, currency, f.metric_id), "tag": f.tag}


# --- 1. problem_cost_year ----------------------------------------------------------------------------------------

def _records(inputs: PrescribeInputs, metric_id: str, period: str) -> list[dict]:
    """The figure and every figure it is built from that is missing or unproved, for the same period."""
    out: list[dict] = []
    seen: set[str] = set()
    todo = [metric_id]
    while todo:
        mid = todo.pop(0)
        if mid in seen:
            continue
        seen.add(mid)
        f = inputs.model.figure(mid, period)
        if f is None:
            state = "not_in_model"
        elif f.tag is None or f.status == "not_measurable" or f.amount() is None:
            state = "not_measurable"
        elif f.tag not in PROVED:
            state = "assumption"
        else:
            continue
        out.append({"metric_id": mid, "period": period, "label": _label(mid), "state": state})
        if f is not None:
            todo.extend(d for d in f.depends_on if ":" not in d)
    return out


def _not_measurable(inputs: PrescribeInputs, f: Step10Finding, reason: str, *, ref: tuple[str, str] | None,
                    records: list[dict], metric_ref: str | None) -> dict:
    if not records:
        records = [{"metric_id": None, "period": None, "label": "records that put a money amount on this problem "
                    "for a full fiscal year", "state": "missing"}]
    labels = ", ".join(dict.fromkeys(r["label"] for r in records))
    meanwhile = [_figure_view(fig, inputs.model.currency) for mid, per in _cites(f)
                 for fig in [inputs.model.figure(mid, per)] if _measured(fig) and (mid, per) != ref
                 and fig.type != "table"]
    return {
        "kind": "problem_cost_year", "finding_id": f.finding_id, "status": "not_measurable",
        "value": None, "display": None, "tag": None, "currency": inputs.model.currency,
        "reason_code": reason, "reason": COST_REASONS[reason],
        "suggestions": {
            "records": records,
            "how_to_get": {"ways": [
                {"kind": "files", "text": f"Ask the client for the records behind: {labels}."},
                {"kind": "connection", "text": "Or, if the client allows, connect their accounting system or bank "
                                               "feed so these records come in directly."}],
                "two_versions": TWO_VERSIONS},
            "meanwhile": meanwhile,
            "meanwhile_line": MEANWHILE_LINE,
        },
        "provenance": {**_identity(inputs), "finding_id": f.finding_id, "metric_ref": metric_ref,
                       "metric_id": ref[0] if ref else None, "period": ref[1] if ref else None},
    }


def _judge(inputs: PrescribeInputs, f: Step10Finding, ref: tuple[str, str], metric_ref: str | None) -> dict:
    mid, per = ref
    fig = inputs.model.figure(mid, per)
    reason = None
    if fig is None:
        reason = "NOT_IN_MODEL"
    elif fig.tag is None or fig.status == "not_measurable" or fig.value is None:
        reason = "FIGURE_NOT_MEASURABLE"
    elif fig.tag not in PROVED:
        reason = "NOT_PROVED"
    elif fig.type != "money":
        reason = "NOT_MONEY"
    elif not _YEAR.fullmatch(per):
        reason = "NOT_A_YEAR"
    elif fig.amount() is None:
        reason = "FIGURE_NOT_MEASURABLE"
    if reason is not None:
        recs = _records(inputs, mid, per) if reason != "NOT_A_YEAR" and reason != "NOT_MONEY" else \
            [{"metric_id": mid, "period": None, "label": f"{_label(mid)} for a full fiscal year", "state": "missing"}]
        return _not_measurable(inputs, f, reason, ref=ref, records=recs, metric_ref=metric_ref)
    return {
        "kind": "problem_cost_year", "finding_id": f.finding_id, "status": "measured",
        "value": fig.value, "display": fmt(fig.value, "money", currency=inputs.model.currency), "tag": "D",
        "currency": inputs.model.currency, "reason_code": None, "reason": None, "suggestions": None,
        "provenance": {**_identity(inputs), "finding_id": f.finding_id, "metric_ref": f"{mid}@{per}",
                       "metric_id": mid, "period": per, "figure_tag": fig.tag, "figure_status": fig.status,
                       "figure_provenance": fig.provenance, "depends_on": list(fig.depends_on)},
    }


def _problem_cost(inputs: PrescribeInputs, f: Step10Finding, metric_ref: str | None) -> dict:
    cited = _cites(f)
    if metric_ref is not None:
        if metric_ref == CANNOT_DETERMINE:
            recs = [r for mid, per in cited for fig in [inputs.model.figure(mid, per)]
                    if fig is None or fig.type == "money" for r in _records(inputs, mid, per)]
            return _not_measurable(inputs, f, "CANNOT_DETERMINE", ref=None, records=recs, metric_ref=metric_ref)
        ref = _ref_of(metric_ref)
        if ref is None:
            raise _schema(f"metric_ref {metric_ref!r} is not <metric_id>@<period_id> or {CANNOT_DETERMINE}.")
        if ref not in cited:
            recs = [{"metric_id": mid, "period": per, "label": _label(mid), "state": "bind_one"}
                    for mid, per in cited]
            return _not_measurable(inputs, f, "NOT_CITED", ref=None, records=recs, metric_ref=metric_ref)
        return _judge(inputs, f, ref, metric_ref)

    money = [(mid, per) for mid, per in cited
             if (fig := inputs.model.figure(mid, per)) is not None and fig.type == "money"]
    yearly = [r for r in money if _YEAR.fullmatch(r[1])]
    proved = [r for r in yearly if _measured(inputs.model.figure(*r))]
    if len(proved) == 1:
        return _judge(inputs, f, proved[0], None)
    if len(proved) > 1:
        recs = [{"metric_id": mid, "period": per, "label": _label(mid), "state": "bind_one"} for mid, per in proved]
        return _not_measurable(inputs, f, "COST_FIGURE_AMBIGUOUS", ref=None, records=recs, metric_ref=None)
    if yearly:
        return _judge(inputs, f, yearly[0], None)
    if money:
        return _judge(inputs, f, money[0], None)
    absent = [(mid, per) for mid, per in cited if inputs.model.figure(mid, per) is None]
    recs = [r for mid, per in absent for r in _records(inputs, mid, per)]
    return _not_measurable(inputs, f, "NO_COST_FIGURE", ref=None, records=recs, metric_ref=None)


def problem_cost_year(inputs: PrescribeInputs, finding: Step10Finding | str, *, is_synthetic: bool,
                      metric_ref: str | None = None) -> dict:
    """The finding's own measured yearly cost (10 §5.2), tag D, with provenance; or not measurable with the
    reason and the C7 #28 suggestions (never zero). `metric_ref` is design_solution's binding of the
    `problem_cost_year` input (`<metric_id>@<period_id>` or CANNOT_DETERMINE); without it the finding's one cited
    yearly money figure is used."""
    _require_allowed(is_synthetic)
    _guard(inputs)
    return _problem_cost(inputs, _finding(inputs, finding), metric_ref)


# --- 2. cost_of_waiting ------------------------------------------------------------------------------------------

def _standard_output(output_id: str) -> tuple[dict, str]:
    raw = PROJECTIONS_FILE.read_bytes()
    data = yaml.safe_load(raw.decode("utf-8"))
    _find_float(data, "registry/projections.yaml")
    for entry in data.get("standard_tail") or ():
        if entry.get("id") == output_id:
            return entry, hashlib.sha256(raw).hexdigest()
    raise TivorError("server", "INTERNAL", f"registry/projections.yaml defines no standard output {output_id}.",
                     "Tell an admin: the projection rules are incomplete.")


def _evaluate(formula: str, scope: dict[str, dict[str, Decimal]]) -> Decimal:
    """The one place a projection formula is evaluated here: the server twin of the projection evaluator
    (pg.prescribe.projection_formulas, the grammar and arithmetic of registry/projections.yaml)."""
    from pg.prescribe.projection_formulas import run
    return run(formula, scope)


def cost_of_waiting(inputs: PrescribeInputs, finding: Step10Finding | str, *, solution_id: str,
                    is_synthetic: bool, metric_ref: str | None = None) -> dict:
    """`{{pj:<solution_id>.cost_of_waiting}}`: the registered standard-tail output (`b.problem_cost_year`), money,
    tag D, the same in every scenario (10 §5.4). Not measurable -> `copy.cost_of_waiting_not_measurable`."""
    _require_allowed(is_synthetic)
    _guard(inputs)
    if not isinstance(solution_id, str) or not solution_id:
        raise _schema("solution_id must be text.")
    entry, registry_sha = _standard_output("cost_of_waiting")
    problem = _problem_cost(inputs, _finding(inputs, finding), metric_ref)
    out = {"kind": "cost_of_waiting", "solution_id": solution_id, "formula": entry["formula"],
           "format": entry.get("format"), "scenario_free": bool(entry.get("scenario_free")),
           "currency": inputs.model.currency, "problem": problem}
    if problem["status"] != "measured":
        return {**out, "status": "not_measurable", "value": None, "display": None, "tag": None,
                "by_scenario": None, "copy_key": COPY_COST_OF_WAITING_NM, "reason_code": problem["reason_code"],
                "reason": problem["reason"], "suggestions": problem["suggestions"],
                "provenance": {**problem["provenance"], "output_id": "cost_of_waiting",
                               "registry_sha256": registry_sha}}
    value = _evaluate(entry["formula"], {"b": {"problem_cost_year": Decimal(problem["value"])}})
    text = _text(value)
    display = fmt(value, "money", currency=inputs.model.currency)
    return {**out, "status": "measured", "value": text, "display": display, "tag": entry.get("tag", "D"),
            "by_scenario": {s: {"value": text, "display": display} for s in SCENARIOS},
            "copy_key": None, "reason_code": None, "reason": None, "suggestions": None,
            "provenance": {**problem["provenance"], "output_id": "cost_of_waiting", "registry_sha256": registry_sha}}


# --- 3. turnaround -----------------------------------------------------------------------------------------------

def _closure(model, metric_id: str) -> set[str]:
    """Every metric id this metric is built from, through the locked model's `depends_on` (any period)."""
    seen: set[str] = set()
    todo = [metric_id]
    while todo:
        mid = todo.pop()
        for f in model.figures:
            if f.metric_id == mid:
                for d in f.depends_on:
                    if ":" not in d and d not in seen:
                        seen.add(d)
                        todo.append(d)
    return seen


def _size_lever(inputs: PrescribeInputs, lv: Step10Lever, benchmarks: Mapping[str, Any] | None) -> dict:
    model, cur_code = inputs.model, inputs.model.currency
    row: dict[str, Any] = {"lever_id": lv.lever_id, "action_id": lv.action_id, "metric_ref": lv.metric_ref,
                           "target_basis": lv.target_basis, "target_ref": lv.target_ref, "status": "not_sized",
                           "reason_code": None, "reason": None, "current": None, "target": None, "base": None,
                           "effect": None, "direction": None, "overlap_group": None, "counted": False,
                           "not_added_because": None}

    def stop(code: str) -> dict:
        row["reason_code"], row["reason"] = code, LEVER_REASONS[code]
        return row

    ref = _ref_of(lv.metric_ref)
    if ref is None:
        return stop("BAD_REF")
    if lv.target_basis == "set_at_review":
        return stop("SET_AT_REVIEW")
    cur = model.figure(*ref)
    if cur is None:
        return stop("CURRENT_NOT_IN_MODEL")
    if not _measured(cur):
        return stop("CURRENT_NOT_PROVED")
    row["current"] = _figure_view(cur, cur_code)
    if not _YEAR.fullmatch(ref[1]):
        return stop("NOT_A_YEAR")
    base_fig = None
    if cur.type in RATIO_TYPES:
        base_id = _base_of(ref[0])
        if base_id is None:
            return stop("NOT_MONEY")
        base_fig = model.figure(base_id, ref[1])
        if base_fig is None or base_fig.type != "money" or not _measured(base_fig):
            return stop("BASE_NOT_PROVED")
        row["base"] = _figure_view(base_fig, cur_code)
    elif cur.type != "money":
        return stop("NOT_MONEY")

    if lv.target_basis == "past_period":
        tref = _ref_of(lv.target_ref or "")
        if tref is None:
            return stop("BAD_REF")
        if tref[0] != ref[0]:
            return stop("TARGET_OTHER_METRIC")
        tfig = model.figure(*tref)
        if tfig is None:
            return stop("TARGET_NOT_IN_MODEL")
        if not _measured(tfig):
            return stop("TARGET_NOT_PROVED")
        target = Decimal(tfig.value)
        row["target"] = {**_figure_view(tfig, cur_code), "tag": "D", "figure_tag": tfig.tag, "source": "past_period"}
    elif lv.target_basis == "benchmark":
        bm = (benchmarks or {}).get(lv.target_ref or "")
        if not isinstance(bm, Mapping):
            return stop("BENCHMARK_NOT_AVAILABLE")
        if bm.get("metric_id") != ref[0]:
            return stop("TARGET_OTHER_METRIC")
        if not isinstance(bm.get("value"), str) or not _DECIMAL.fullmatch(bm["value"]):
            raise _schema(f"benchmark {lv.target_ref} must give its value as an exact decimal string.")
        target = Decimal(bm["value"])
        row["target"] = {"ref": lv.target_ref, "metric_id": ref[0], "period": None, "value": bm["value"],
                         "display": _display(target, cur.type, cur_code, ref[0]), "tag": "A",
                         "source": bm.get("source") or "registered benchmark"}
    else:
        return stop("BAD_REF")

    with localcontext(_EXACT):
        current = Decimal(cur.value)
        gap = abs(current - target)
        effect = gap * Decimal(base_fig.value) if base_fig is not None else gap
    row["direction"] = "down" if target < current else ("up" if target > current else "none")
    row["effect"] = {"value": _text(effect), "display": fmt(effect, "money", currency=cur_code), "tag": "A"}
    row["status"] = "sized"
    return row


def _overlaps(inputs: PrescribeInputs, rows: list[dict]) -> list[dict]:
    """Union the sized levers that may count the same money; keep only the largest effect of each group."""
    sized = [r for r in rows if r["status"] == "sized"]
    metric = {r["lever_id"]: r["metric_ref"].split("@")[0] for r in sized}
    closure = {mid: _closure(inputs.model, mid) for mid in set(metric.values())}
    parent = {r["lever_id"]: r["lever_id"] for r in sized}
    basis: dict[frozenset, str] = {}

    def root(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(sized):
        for b in sized[i + 1:]:
            ma, mb = metric[a["lever_id"]], metric[b["lever_id"]]
            why = "same_metric" if ma == mb else ("built_from" if ma in closure[mb] or mb in closure[ma] else None)
            if why:
                basis[frozenset((a["lever_id"], b["lever_id"]))] = why
                parent[root(a["lever_id"])] = root(b["lever_id"])

    groups: dict[str, list[dict]] = {}
    for r in sized:
        groups.setdefault(root(r["lever_id"]), []).append(r)
    out = []
    for n, members in enumerate(sorted(groups.values(), key=lambda g: [m["lever_id"] for m in g][0]), start=1):
        best = max(members, key=lambda m: Decimal(m["effect"]["value"]))   # first of equals stays (stable)
        gid = f"g{n}"
        for m in members:
            m["overlap_group"] = gid
            m["counted"] = m is best
            if m is not best:
                m["not_added_because"] = {"overlaps_with": best["lever_id"],
                                          "basis": basis.get(frozenset((m["lever_id"], best["lever_id"])),
                                                             "built_from")}
        if len(members) > 1:
            out.append({"group": gid, "lever_ids": [m["lever_id"] for m in members],
                        "counted_lever_id": best["lever_id"],
                        "not_added": [{"lever_id": m["lever_id"], "value": m["effect"]["value"],
                                       "display": m["effect"]["display"]} for m in members if m is not best]})
    return out


def _default_levers(inputs: PrescribeInputs, f: Step10Finding) -> list[Step10Lever]:
    levers = list(inputs.step10.levers) if inputs.step10 else []
    return [lv for lv in levers if f.area_key is None or lv.area_key == f.area_key]


def turnaround(inputs: PrescribeInputs, finding: Step10Finding | str, levers: Sequence[Step10Lever] | None = None,
               *, is_synthetic: bool, metric_ref: str | None = None,
               benchmarks: Mapping[str, Mapping[str, str]] | None = None) -> dict:
    """`{{block:turnaround}}`: the lever effects worked out by code (tag A), overlap-reviewed, summed against the
    problem's yearly cost (04 §12.2). `levers` defaults to the step-10 levers of the finding's area. `benchmarks`
    maps a registered benchmark id to {metric_id, value (exact decimal string in the model's units), source}."""
    _require_allowed(is_synthetic)
    f = _finding(inputs, finding)
    chosen = list(levers) if levers is not None else _default_levers(inputs, f)
    if not all(isinstance(lv, Step10Lever) for lv in chosen):
        raise _schema("levers must be step-10 levers (pg.prescribe.inputs.Step10Lever).")
    _guard(inputs, benchmarks, chosen)
    if benchmarks is not None and not isinstance(benchmarks, Mapping):
        raise _schema("benchmarks must map a benchmark id to its figure.")
    problem = _problem_cost(inputs, f, metric_ref)
    rows = [_size_lever(inputs, lv, benchmarks) for lv in chosen]
    overlaps = _overlaps(inputs, rows)
    cur = inputs.model.currency
    out: dict[str, Any] = {
        "kind": "turnaround", "finding_id": f.finding_id, "tag": "A", "currency": cur, "problem": problem,
        "levers": rows, "overlaps": overlaps, "sum": None, "problem_size": None, "difference": None,
        "share_of_problem": None, "covers": None,
        "provenance": {**_identity(inputs), "finding_id": f.finding_id,
                       "problem_ref": problem["provenance"].get("metric_ref"),
                       "lever_ids": [r["lever_id"] for r in rows],
                       "counted_lever_ids": [r["lever_id"] for r in rows if r["counted"]]},
    }

    def nm(code: str) -> dict:
        return {**out, "status": "not_measurable", "copy_key": COPY_TURNAROUND_NM, "reason_code": code,
                "reason": TURNAROUND_REASONS[code]}

    if not rows:
        return nm("NO_LEVERS")
    if problem["status"] != "measured":
        return nm("PROBLEM_NOT_MEASURABLE")
    counted = [r for r in rows if r["counted"]]
    if not counted:
        return nm("NO_SIZABLE_LEVER")

    with localcontext(_EXACT):
        total = sum((Decimal(r["effect"]["value"]) for r in counted), Decimal(0))
        size = Decimal(problem["value"])
        difference = size - total
        share = (total / size).quantize(Decimal(1).scaleb(-RATIO_SCALE), rounding=ROUND_HALF_EVEN) if size else None
    out.update({
        "status": "measured", "copy_key": None, "reason_code": None, "reason": None,
        "sum": {"value": _text(total), "display": fmt(total, "money", currency=cur), "tag": "A"},
        "problem_size": {"value": problem["value"], "display": problem["display"], "tag": problem["tag"]},
        "difference": {"value": _text(difference), "display": fmt(difference, "money", currency=cur), "tag": "A"},
        "share_of_problem": ({"value": _text(share), "display": fmt(share, "pct", precision=0), "tag": "A"}
                             if share is not None else None),
        "covers": "full" if total == size else ("partial" if total < size else "beyond"),
    })
    return out


# --- 4. the writer's data ----------------------------------------------------------------------------------------

def placeholders(inputs: PrescribeInputs, *, is_synthetic: bool, main_finding: Step10Finding | str,
                 solutions: Sequence[Mapping[str, Any]] = (), levers: Sequence[Step10Lever] | None = None,
                 benchmarks: Mapping[str, Mapping[str, str]] | None = None,
                 main_metric_ref: str | None = None) -> dict:
    """Data only, keyed the way the placeholders name it (04 §14.2, 10 §5.4):
        block.turnaround                         -> {{block:turnaround}} (Solution panel only)
        b[<solution_id>].problem_cost_year       -> the projection baseline input b.problem_cost_year
        pj["<solution_id>.cost_of_waiting"]      -> {{pj:<solution_id>.cost_of_waiting}} (any |sc=, scenario-free)
    `solutions`: [{solution_id, finding_id, metric_ref (optional: design_solution's binding)}]."""
    _require_allowed(is_synthetic)
    out: dict[str, Any] = {"block": {}, "b": {}, "pj": {}}
    out["block"]["turnaround"] = turnaround(inputs, main_finding, levers, is_synthetic=is_synthetic,
                                            metric_ref=main_metric_ref, benchmarks=benchmarks)
    for s in solutions:
        if not isinstance(s, Mapping) or not isinstance(s.get("solution_id"), str):
            raise _schema("every solution needs a solution_id and a finding_id.")
        cow = cost_of_waiting(inputs, s.get("finding_id"), solution_id=s["solution_id"], is_synthetic=is_synthetic,
                              metric_ref=s.get("metric_ref"))
        out["b"][s["solution_id"]] = {"problem_cost_year": cow["problem"]}
        out["pj"][f"{s['solution_id']}.cost_of_waiting"] = cow
    return out
