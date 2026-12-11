"""Task 2: financial metrics from one exact locked model version that the analysis input gate admitted.

    from pg.analysis.financial_metrics import calculate_metrics
    run = calculate_metrics(conn, job_id, efm_version=3)                 # REFUSED_STAGE_LOCKED unless the gate passes
    run = calculate_metrics(conn, job_id, 3, metric_ids=["revenue_growth_pct"], periods=["FY2024"])

Every result row keeps the exact model identity (version id, version, fingerprint, gate decision), the formula
and its version, each input exactly as the model holds it with its own provenance, the unit, scale and rounding
rule, a calculation status with a reason code, and the time. Results are stored in metric_runs / metric_results,
never in the model (CLAUDE.md N1, N12; 04 §10.4 rule 1).

Rule N12 (owner-approved design, decision D1): a metric is a figure of the locked model. If the model already
holds it, the formula is re-evaluated over the model's own inputs as a cross-check and the model's value is
reported (a difference is `mismatch`, never corrected). If the model does not hold it, the result is
`unavailable` (NOT_IN_MODEL) unless setting `metrics_compute_outside_model` is JSON true (an owner exception);
then it is computed and flagged COMPUTED_OUTSIDE_MODEL.

Arithmetic is exact Decimal; the only rounding is the stored scale of a ratio (10 places, ROUND_HALF_EVEN, 04
§10.2a). Display rounding happens only in pg.core.format. Missing values are never replaced by zero.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from pg.analysis import metric_formula as mf
from pg.analysis.input_gate import (CODE, GATE_KEY, AdmittedModel, GateActor, contract, read_admitted_model,
                                    require_admitted)
from pg.audit import append, canonical_json
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.core.log import get_logger
from pg.db.queries import analysis_input_gate as gate_q
from pg.db.queries import financial_metrics as q

log = get_logger(__name__)

ENGINE_VERSION = "financial_metrics@1"
REPO_ROOT = Path(__file__).resolve().parents[4]
REGISTRY_FILE = REPO_ROOT / "registry" / "metrics.yaml"                 # the owner-approved registry (not in the repo yet)
DRAFT_FILE = REPO_ROOT / "build" / "registry-drafts" / "metrics.yaml"   # Task 2 drafts: synthetic clients only
OUTSIDE_MODEL_SETTING = "metrics_compute_outside_model"
ROUNDING = "ROUND_HALF_EVEN"

CALCULATED, MISSING, INVALID = "calculated", "missing", "invalid"
UNAVAILABLE, NOT_APPLICABLE, MISMATCH = "unavailable", "not_applicable", "mismatch"
DEFINITION_STATUSES = ("model", "approved", "proposed", "spec_documented", "undefined")
CALCULABLE = frozenset({"approved", "proposed", "spec_documented"})
DOC_FIELDS = ("definition", "includes", "excludes", "sources_required", "if_missing", "polarity", "source")
POLARITIES = frozenset({"up_good", "up_bad", "neutral"})
TAX_BASES = frozenset({"excl_tax", "incl_tax", "not_applicable", "undeclared"})
PERIOD_RULES = frozenset({"any", "year"})
REVIEW_RULES = frozenset({None, "margin", "growth"})
STATUS_ORDER = ("verified", "single_source", "repaired", "derived", "unproven", "assumption", "projection")
V_OR_D = frozenset({"verified", "single_source", "repaired", "derived"})


# --- definitions ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MetricDefinition:
    id: str
    status: str
    display_name: str
    type: str
    version: int | None = None
    formula: str | None = None
    base: str | None = None
    periods: str = "any"                  # "year" = full fiscal years only
    review: str | None = None             # "margin" | "growth"
    non_negative: str | None = None       # an input that must not be negative (interest cover)
    tax_basis: str | None = None
    display: Mapping[str, Any] = field(default_factory=dict)
    note: str | None = None
    meaning: str | None = None
    # the documentation 04 §10.2 requires of every metric
    definition: str | None = None
    includes: str | None = None
    excludes: str | None = None
    sources_required: tuple[str, ...] = ()
    if_missing: str | None = None
    polarity: str | None = None
    source: str | None = None             # where the definition comes from (spec section or "Tivor proposal")
    # how step 8 computes a model figure: a 04 §10.2a formula over the frozen records, or words where the
    # grammar cannot say it. Documentation for step 8; Task 2 never evaluates either.
    record_formula: str | None = None
    computation: str | None = None
    keyed: bool = False                   # the model holds metric_id[key] figures (category, party, facility)

    @property
    def formula_version(self) -> str | None:
        return f"{self.id}@{self.version}" if self.version is not None else None


@dataclass(frozen=True)
class Definitions:
    source: str                           # "registry" | "draft"
    sha256: str
    version: int
    margin_max: Decimal
    growth_max: Decimal
    by_id: Mapping[str, MetricDefinition]


def _no_float(value: Any, where: str) -> None:
    if isinstance(value, float):
        raise ValueError(f"{where}: {value!r} is a float; write numbers as quoted decimal strings")
    if isinstance(value, dict):
        for k, v in value.items():
            _no_float(v, f"{where}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _no_float(v, f"{where}[{i}]")


def _approved(path: Path) -> bool:
    """True when `path` is an approved registry that holds Task 2's definitions: every entry says its own
    `status` (model, approved, proposed, ...). The step-8 registry the owner approved on 2026-11-16 holds step 8's
    record formulas only (no per-entry status), so its approval does not approve Task 2's drafts: Task 2 keeps
    them, for synthetic clients only."""
    if not path.exists():
        return False
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("status") != "approved":
        return False
    entries = data.get("metrics")
    return isinstance(entries, list) and bool(entries) and all(isinstance(e, dict) and "status" in e
                                                               for e in entries)


def load_definitions(path: Path | None = None) -> Definitions:
    """The approved registry when it holds Task 2's definitions, else the Task 2 drafts. Lints every entry: a bad
    definition stops the run instead of producing a wrong figure."""
    if path is None:   # registry/metrics.yaml is step 8's registry (record formulas); see _approved
        path, source = (REGISTRY_FILE, "registry") if _approved(REGISTRY_FILE) else (DRAFT_FILE, "draft")
    else:
        source = "registry" if path == REGISTRY_FILE else "draft"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    _no_float(data, path.name)
    by_id: dict[str, MetricDefinition] = {}
    names: dict[str, str] = {}
    for entry in data["metrics"]:
        entry = dict(entry, sources_required=tuple(entry.get("sources_required") or ()))
        d = MetricDefinition(**entry)
        if d.id in by_id:
            raise ValueError(f"{path.name}: metric {d.id} is defined twice")
        missing = [f for f in DOC_FIELDS if getattr(d, f) in (None, "", ())]
        if missing:
            raise ValueError(f"{path.name}: metric {d.id} lacks {', '.join(missing)} (04 §10.2)")
        if d.polarity not in POLARITIES:
            raise ValueError(f"{path.name}: metric {d.id} has unknown polarity {d.polarity!r}")
        if d.display_name in names:
            raise ValueError(f"{path.name}: {d.id} and {names[d.display_name]} share the display name "
                             f"{d.display_name!r}; it is the only label people see (04 §10.2)")
        names[d.display_name] = d.id
        if d.type == "money" and d.tax_basis not in TAX_BASES:
            raise ValueError(f"{path.name}: money metric {d.id} must declare its tax_basis (04 §10.2)")
        if d.status == "model" and (d.formula or bool(d.record_formula) == bool(d.computation)):
            raise ValueError(f"{path.name}: model metric {d.id} needs exactly one of record_formula or computation, "
                             "and no metric-level formula (step 8 computes it)")
        if d.status != "model" and (d.record_formula or d.computation):
            raise ValueError(f"{path.name}: {d.id} is calculated over other metrics; record_formula and computation "
                             "belong to model metrics only")
        if d.status not in DEFINITION_STATUSES:
            raise ValueError(f"{path.name}: metric {d.id} has unknown status {d.status!r}")
        if d.status in CALCULABLE and (d.formula is None or d.version is None):
            raise ValueError(f"{path.name}: metric {d.id} needs a formula and a version")
        if d.type not in contract.METRIC_TYPES:
            raise ValueError(f"{path.name}: metric {d.id} has unknown type {d.type!r}")
        if d.periods not in PERIOD_RULES:
            raise ValueError(f"{path.name}: metric {d.id} has unknown periods rule {d.periods!r}")
        if d.review not in REVIEW_RULES:
            raise ValueError(f"{path.name}: metric {d.id} has unknown review rule {d.review!r}")
        if d.status in CALCULABLE and d.type in ("pct", "ratio") and d.base is None:
            raise ValueError(f"{path.name}: ratio metric {d.id} must name its base (04 §10.2)")
        by_id[d.id] = d
    for d in by_id.values():
        if d.formula is None:
            continue
        labels = set()
        for ref in mf.refs(mf.parse(d.formula)):          # FormulaError stops the load
            if ref.metric_id not in by_id or ref.metric_id == d.id:
                raise ValueError(f"{path.name}: {d.id} reads {ref.metric_id}, which is not a defined input")
            labels.add(ref.label())
        for named in (d.base, d.non_negative):
            if named is not None and named not in labels:
                raise ValueError(f"{path.name}: {d.id} names {named!r}, which its formula does not read")
    left_out = {e["id"] for e in data.get("not_added") or ()}
    if left_out & set(by_id):
        raise ValueError(f"{path.name}: {', '.join(sorted(left_out & set(by_id)))} both defined and not_added")
    limits = data.get("review_limits") or {}
    return Definitions(source=source, sha256=hashlib.sha256(canonical_json(data)).hexdigest(),
                       version=data["version"], margin_max=Decimal(limits.get("margin_max", "1")),
                       growth_max=Decimal(limits.get("growth_max", "5")), by_id=by_id)


# --- results ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MetricInput:
    ref: str                              # as the formula names it, e.g. revenue_invoiced@PREV
    metric_id: str
    period: str | None                    # the resolved period id
    value: str | None                     # exactly as the model holds it; None when absent
    type: str | None
    unit: str | None
    currency: str | None
    status: str | None
    tag: str | None
    provenance: Any = None
    depends_on: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"ref": self.ref, "metric_id": self.metric_id, "period": self.period, "value": self.value,
                "type": self.type, "unit": self.unit, "currency": self.currency, "status": self.status,
                "tag": self.tag, "provenance": self.provenance, "depends_on": list(self.depends_on)}


@dataclass(frozen=True)
class MetricResult:
    period: str
    metric_id: str
    display_name: str
    formula: str | None
    formula_version: str | None
    inputs: tuple[MetricInput, ...]
    value: str | None                     # exact decimal string; None unless calculated
    display_text: str | None
    unit: str
    currency: str | None
    scale: int | None
    rounding: str | None
    calculation_status: str
    figure_status: str                    # 04 §7.3; not_measurable unless calculated
    tag: str | None
    reason_code: str
    explanation: str
    review_flags: tuple[str, ...] = ()

    def to_row(self) -> dict[str, Any]:
        return {"period": self.period, "metric_id": self.metric_id, "display_name": self.display_name,
                "formula": self.formula, "formula_version": self.formula_version,
                "inputs": [i.to_dict() for i in self.inputs], "value": self.value, "display_text": self.display_text,
                "unit": self.unit, "currency": self.currency, "scale": self.scale, "rounding": self.rounding,
                "calculation_status": self.calculation_status, "figure_status": self.figure_status, "tag": self.tag,
                "reason_code": self.reason_code, "explanation": self.explanation,
                "review_flags": list(self.review_flags)}


@dataclass(frozen=True)
class MetricRun:
    run_id: str
    job_id: str
    client_id: str
    efm_version_id: str
    efm_version: int
    efm_sha256: str
    gate_result_id: str
    registry_sha: str
    definitions_source: str
    definitions_sha256: str
    engine_version: str
    result_sha256: str
    calculated_at: datetime
    reused: bool                          # True: an identical earlier run was returned, nothing new stored
    results: tuple[MetricResult, ...]


def result_sha256(results: Sequence[MetricResult]) -> str:
    """Canonical hash of the results (no ids, no times): identical inputs and rules give the identical hash."""
    return hashlib.sha256(canonical_json({"results": [r.to_row() for r in results]})).hexdigest()


# --- the pure calculation ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ClientForm:
    country: str
    fy_start_month: int
    is_synthetic: bool
    fy_week_end: str | None = None   # a 52/53-week year (pg.core.periods)


def _row(defn: MetricDefinition | None, metric_id: str, period: str, status: str, reason: str, explanation: str,
         inputs: tuple[MetricInput, ...] = (), **calculated: Any) -> MetricResult:
    scale = contract.VALUE_SCALE.get(defn.type) if defn else None
    return MetricResult(
        period=period, metric_id=metric_id, display_name=defn.display_name if defn else metric_id,
        formula=defn.formula if defn else None, formula_version=defn.formula_version if defn else None,
        inputs=inputs, value=calculated.get("value"), display_text=calculated.get("display_text"),
        unit=defn.type if defn else "unknown", currency=calculated.get("currency"), scale=scale,
        rounding=ROUNDING if defn and defn.type in ("pct", "ratio") else None, calculation_status=status,
        figure_status=calculated.get("figure_status", "not_measurable"), tag=calculated.get("tag"),
        reason_code=reason, explanation=explanation, review_flags=tuple(calculated.get("review_flags", ())))


def _previous_year(period: contract.Period, form: ClientForm) -> str:
    start = contract.fiscal_start_year(period.start, form.fy_start_month, form.fy_week_end)
    return contract.fiscal_year_id(start - 1, country=form.country, fy_start_month=form.fy_start_month,
                                   fy_week_end=form.fy_week_end)


def _input(ref: mf.MetricRef, period: str | None, metric: Mapping[str, Any] | None, defs: Definitions,
           currency: str) -> MetricInput:
    d = defs.by_id.get(ref.metric_id)
    if metric is None:
        return MetricInput(ref.label(), ref.metric_id, period, None, d.type if d else None, None, None, None, None)
    return MetricInput(ref=ref.label(), metric_id=ref.metric_id, period=period, value=metric.get("value"),
                       type=metric.get("type"), unit=metric.get("type"),
                       currency=metric.get("currency", currency) if metric.get("type") == "money" else None,
                       status=metric.get("status"), tag=metric.get("tag"), provenance=metric.get("provenance"),
                       depends_on=tuple(metric.get("depends_on") or ()))


def _lineage_ok(i: MetricInput) -> bool:
    if i.status in contract.PROVEN_STATUSES:
        p = i.provenance
        return isinstance(p, dict) and all(p.get(k) not in (None, "") for k in contract.PROVENANCE_FIELDS)
    return bool(i.depends_on) or isinstance(i.provenance, dict)


def _weakest(statuses: Sequence[str]) -> tuple[str, str]:
    worst = max(statuses, key=STATUS_ORDER.index)
    return ("derived", "D") if worst in V_OR_D else (worst, "A")


def _display(defn: MetricDefinition, value: Decimal, currency: str | None) -> str:
    spec = dict(defn.display or {})
    fmt_id = spec.get("format", defn.type)
    if fmt_id == "pct":
        return fmt(value, "pct", precision=int(spec.get("precision", 1)), sign=bool(spec.get("sign", False)))
    return fmt(value, fmt_id, currency=currency)


def calculate(doc: Mapping[str, Any], defs: Definitions, form: ClientForm, metric_ids: Sequence[str],
              periods: Sequence[str], *, outside_model: bool = False) -> tuple[MetricResult, ...]:
    """Pure: one result per (metric, period), from the model's own figures only."""
    currency = doc["currency"]
    held = {(m["id"], m["period"]): m for m in doc["metrics"]}
    declared = list(doc["periods"])
    out: list[MetricResult] = []
    for metric_id in metric_ids:
        defn = defs.by_id.get(metric_id)
        for period in periods:
            out.append(_one(defn, metric_id, period, doc, held, declared, defs, form, currency, outside_model))
    return tuple(out)


def _one(defn, metric_id, period, doc, held, declared, defs, form, currency, outside_model) -> MetricResult:
    if defn is None:
        return _row(None, metric_id, period, UNAVAILABLE, "METRIC_UNKNOWN",
                    f"'{metric_id}' is not a defined metric.")
    if defn.status == "model":
        return _row(defn, metric_id, period, UNAVAILABLE, "SOURCE_VALUE_NOT_CALCULATED",
                    f"{defn.display_name} is a value of the locked model, not a calculated metric; read it from "
                    "the model.")
    if defn.status == "undefined":
        return _row(defn, metric_id, period, UNAVAILABLE, "METRIC_NOT_DEFINED",
                    f"{defn.display_name} has no approved definition: {defn.note}.")
    if defs.source == "draft" and not form.is_synthetic:
        return _row(defn, metric_id, period, UNAVAILABLE, "REGISTRY_NOT_APPROVED",
                    "The metric definitions are drafts awaiting owner approval; they are used for synthetic "
                    "clients only.")
    if defs.source == "registry" and defn.status != "approved" and not form.is_synthetic:
        return _row(defn, metric_id, period, UNAVAILABLE, "METRIC_NOT_APPROVED",
                    f"{defn.display_name} is '{defn.status}' in the registry, not approved.")

    target = contract.parse_period(period, country=form.country, fy_start_month=form.fy_start_month,
                                   fy_week_end=form.fy_week_end)
    if target is None or target.kind == "all":
        return _row(defn, metric_id, period, INVALID, "PERIOD_ID_INVALID",
                    f"'{period}' is not a valid fiscal period for this client.")
    if period not in declared:
        return _row(defn, metric_id, period, MISSING, "PERIOD_NOT_IN_MODEL",
                    f"The locked model has no figures for {period}.")
    if defn.periods == "year" and target.kind != "year":
        return _row(defn, metric_id, period, NOT_APPLICABLE, "PERIOD_NOT_FULL_YEAR",
                    f"{defn.display_name} compares full fiscal years; {period} is part of a year.")

    formula = mf.parse(defn.formula)
    inputs: list[MetricInput] = []
    resolved: dict[mf.MetricRef, MetricInput] = {}
    for ref in mf.refs(formula):
        if ref.period == "PREV":
            if target.kind != "year":
                return _row(defn, metric_id, period, NOT_APPLICABLE, "PREV_NOT_SUPPORTED",
                            "A previous-period comparison is supported for full fiscal years only.")
            ref_period = _previous_year(target, form)
        else:
            ref_period = ref.period or period
        key = ref.metric_id + (f"[{ref.key}]" if ref.key else "")
        i = _input(ref, ref_period, held.get((key, ref_period)), defs, currency)
        inputs.append(i)
        resolved[ref] = i
    ins = tuple(inputs)

    for i in ins:
        if i.value is None and i.status is None:
            prev = i.ref.endswith("@PREV")
            if prev and i.period not in declared:
                return _row(defn, metric_id, period, MISSING, "PREVIOUS_YEAR_MISSING",
                            f"The locked model has no {i.period}, so there is nothing to compare {period} with.", ins)
            return _row(defn, metric_id, period, MISSING, "INPUT_MISSING",
                        f"The locked model has no {i.metric_id} for {i.period}.", ins)
    for i in ins:
        if i.status == "not_measurable":
            return _row(defn, metric_id, period, NOT_APPLICABLE, "INPUT_NOT_MEASURABLE",
                        f"{i.metric_id} for {i.period} is not measurable in the locked model.", ins)
    for i in ins:
        expected = defs.by_id[i.metric_id].type
        if i.type != expected:
            return _row(defn, metric_id, period, INVALID, "UNIT_MISMATCH",
                        f"{i.metric_id} for {i.period} is '{i.type}' in the model; the definition expects "
                        f"'{expected}'.", ins)
        if contract.value_problem(i.type, i.status, i.value) is not None:
            return _row(defn, metric_id, period, INVALID, "INPUT_INVALID",
                        f"{i.metric_id} for {i.period} is not a valid exact value "
                        f"({contract.value_problem(i.type, i.status, i.value)}).", ins)
        if i.type == "money" and i.currency != currency:
            return _row(defn, metric_id, period, INVALID, "CURRENCY_MISMATCH",
                        f"{i.metric_id} for {i.period} is in {i.currency}, the model in {currency}.", ins)
        if not _lineage_ok(i):
            return _row(defn, metric_id, period, INVALID, "LINEAGE_MISSING",
                        f"{i.metric_id} for {i.period} has no source reference in the model.", ins)
    bases = {defs.by_id[i.metric_id].tax_basis for i in ins if i.type == "money"} - {"not_applicable", None}
    if "undeclared" in bases:
        return _row(defn, metric_id, period, UNAVAILABLE, "TAX_BASIS_UNDECLARED",
                    "An input does not declare whether it includes tax, so the ratio could mix tax bases.", ins)
    if len(bases) > 1:
        return _row(defn, metric_id, period, INVALID, "TAX_BASIS_MISMATCH",
                    "The inputs are on different tax bases; a ratio needs one basis.", ins)

    value_of = {ref: Decimal(i.value) for ref, i in resolved.items()}
    by_label = {ref.label(): ref for ref in resolved}
    if defn.base:
        base_ref = by_label[defn.base]
        base, base_value = resolved[base_ref], value_of[base_ref]
        if base_value == 0:
            return _row(defn, metric_id, period, NOT_APPLICABLE, "BASE_ZERO",
                        f"{base.metric_id} for {base.period} is zero, so the ratio has no meaning.", ins)
        if base_value < 0:
            return _row(defn, metric_id, period, NOT_APPLICABLE, "BASE_NEGATIVE",
                        f"{base.metric_id} for {base.period} is negative, so the ratio would mislead.", ins)
    if defn.non_negative:
        if value_of[by_label[defn.non_negative]] < 0:
            return _row(defn, metric_id, period, NOT_APPLICABLE, "RESULT_BEFORE_INTEREST_NEGATIVE",
                        "The result before interest is negative: the business did not cover its interest.", ins)
    try:
        computed = mf.evaluate(formula, lambda r: value_of[r])
    except mf.ZeroDenominator:
        return _row(defn, metric_id, period, NOT_APPLICABLE, "BASE_ZERO", "A denominator is zero.", ins)
    except InvalidOperation:
        return _row(defn, metric_id, period, INVALID, "INPUT_INVALID", "The inputs cannot be combined exactly.", ins)
    scale = contract.VALUE_SCALE.get(defn.type)
    if scale is not None:
        computed = computed.quantize(Decimal(1).scaleb(-scale))
    if computed.is_zero():
        computed = computed.copy_abs()              # canonical zero: never store "-0.0000000000"
    text = f"{computed:f}"

    in_model = held.get((metric_id, period))
    flags: list[str] = []
    if in_model is not None:
        if in_model.get("status") == "not_measurable":
            return _row(defn, metric_id, period, NOT_APPLICABLE, "NOT_MEASURABLE_IN_MODEL",
                        f"The locked model marks {defn.display_name} for {period} as not measurable.", ins)
        if not isinstance(in_model.get("value"), str) or contract.value_problem(defn.type, in_model.get("status"),
                                                                                in_model.get("value")):
            return _row(defn, metric_id, period, INVALID, "MODEL_VALUE_INVALID",
                        f"The locked model's {metric_id} for {period} is not a valid exact value.", ins)
        if Decimal(in_model["value"]) != computed:
            return _row(defn, metric_id, period, MISMATCH, "MODEL_VALUE_DIFFERS",
                        f"The locked model holds {in_model['value']} but the formula over the model's own inputs "
                        f"gives {text}. Nothing was changed; step 8 must be checked.", ins)
        value, status, tag = in_model["value"], in_model.get("status"), in_model.get("tag")
        reason, explanation = "OK", "Read from the locked model and confirmed by re-evaluating its formula."
    elif outside_model:
        value = text
        status, tag = _weakest([i.status for i in ins])
        flags.append("COMPUTED_OUTSIDE_MODEL")
        reason, explanation = "OK", ("Calculated from the locked model's own figures. It is not part of the "
                                     "locked model (owner exception to rule N12).")
    else:
        return _row(defn, metric_id, period, UNAVAILABLE, "NOT_IN_MODEL",
                    f"The locked model does not hold {defn.display_name} for {period}. Figures come only from the "
                    "locked model (rule N12): add it to the registry so step 8 computes it.", ins)

    decimal_value = Decimal(value)
    if defn.review == "margin" and abs(decimal_value) > defs.margin_max:
        flags.append("MARGIN_ABOVE_LIMIT")
    if defn.review == "growth" and decimal_value > defs.growth_max:
        flags.append("GROWTH_ABOVE_LIMIT")
    return _row(defn, metric_id, period, CALCULATED, reason, explanation, ins, value=value,
                display_text=_display(defn, decimal_value, currency), figure_status=status, tag=tag,
                currency=currency if defn.type == "money" else None, review_flags=flags)


# --- the service ------------------------------------------------------------------------------------------------

def _request(metric_ids: Sequence[str] | None, periods: Sequence[str] | None,
             defs: Definitions, doc: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    if metric_ids is None:
        metric_ids = [d.id for d in defs.by_id.values() if d.status != "model"]
    if periods is None:
        periods = list(doc["periods"])
    if isinstance(metric_ids, str) or not all(isinstance(m, str) and m for m in metric_ids):
        raise TivorError("invalid", "SCHEMA", "metric_ids must be a list of metric ids.", "Send a list of ids.")
    if isinstance(periods, str) or not all(isinstance(p, str) and p for p in periods):
        raise TivorError("invalid", "SCHEMA", "periods must be a list of period ids.", "Send a list such as ['FY2024'].")
    if not metric_ids or not periods:
        raise TivorError("invalid", "SCHEMA", "Ask for at least one metric and one period.",
                         "Leave them out to calculate every defined metric for every period of the model.")
    return list(dict.fromkeys(metric_ids)), list(dict.fromkeys(periods))


def _still_admitted(conn, admitted: AdmittedModel) -> None:
    row = gate_q.admission_still_current(conn, admitted.job_id, admitted.efm_version_id, admitted.gate_result_id,
                                         GATE_KEY)
    if row is None or bytes(row["sha256"]).hex() != admitted.efm_sha256:
        raise TivorError("changed", "VERSION_MOVED",
                         f"Version {admitted.efm_version} stopped being the admitted version during the calculation. "
                         "Nothing was stored.", "Run the calculation again on the current version.")


def calculate_metrics(conn, job_id: str, efm_version: int, *, metric_ids: Sequence[str] | None = None,
                      periods: Sequence[str] | None = None, actor: GateActor = CODE) -> MetricRun:
    """The one way to calculate metrics. Runs the analysis input gate first (REVIEW or FAIL -> REFUSED_STAGE_LOCKED,
    nothing calculated), reads the admitted model, calculates, re-checks the admission, then stores the run and
    its rows in the caller's transaction. A repeat with identical inputs and rules returns the stored run."""
    q.lock_job(conn, job_id)
    admitted = require_admitted(conn, job_id, efm_version, actor=actor, purpose="metrics.calculate")
    doc = read_admitted_model(admitted)
    client = q.client_of_job(conn, job_id)
    form = ClientForm(client["country"], client["fy_start_month"], bool(client["is_synthetic"]), client.get("fy_week_end"))
    defs = load_definitions()
    ids, wanted = _request(metric_ids, periods, defs, doc)
    outside = q.setting(conn, OUTSIDE_MODEL_SETTING) is True
    results = calculate(doc, defs, form, ids, wanted, outside_model=outside)
    result_hash = result_sha256(results)
    request_hash = hashlib.sha256(canonical_json({"metric_ids": ids, "periods": wanted,
                                                  "outside_model": outside})).digest()

    _still_admitted(conn, admitted)                         # time of use: the version must still be the admitted one
    registry_sha = q.model_registry_sha(conn, admitted.efm_version_id)
    common = dict(job_id=job_id, client_id=client["client_id"], efm_version_id=admitted.efm_version_id,
                  efm_version=admitted.efm_version, efm_sha256=admitted.efm_sha256,
                  gate_result_id=admitted.gate_result_id, registry_sha=registry_sha, definitions_source=defs.source,
                  definitions_sha256=defs.sha256, engine_version=ENGINE_VERSION, result_sha256=result_hash,
                  results=results)
    existing = q.existing_run(conn, admitted.efm_version_id, bytes.fromhex(defs.sha256), ENGINE_VERSION, request_hash)
    if existing is not None:
        if bytes(existing["result_sha256"]).hex() != result_hash:
            log.error("metric results differ from an identical earlier run", extra={"job_id": job_id,
                                                                                    "run_id": existing["id"]})
            raise TivorError("server", "INTERNAL", "These results differ from an earlier run with identical inputs "
                             "and rules, so neither is trusted.", "Tell an admin: the calculation is not repeatable.")
        return MetricRun(run_id=existing["id"], calculated_at=existing["calculated_at"], reused=True, **common)

    run_id, calculated_at = q.insert_run(
        conn, job_id=job_id, client_id=client["client_id"], efm_version_id=admitted.efm_version_id,
        efm_version=admitted.efm_version, efm_sha256=bytes.fromhex(admitted.efm_sha256),
        gate_result_id=admitted.gate_result_id, registry_sha=registry_sha, definitions_source=defs.source,
        definitions_sha256=bytes.fromhex(defs.sha256), request_sha256=request_hash, engine_version=ENGINE_VERSION,
        result_sha256=bytes.fromhex(result_hash), actor_kind=actor.kind, user_id=actor.user_id)
    q.insert_results(conn, run_id, [r.to_row() for r in results])
    counts: dict[str, int] = {}
    for r in results:
        counts[r.calculation_status] = counts.get(r.calculation_status, 0) + 1
    append(conn, actor_kind=actor.kind, channel=actor.channel, action="metrics.calculate", outcome="ok",
           user_id=actor.user_id, client_id=client["client_id"], job_id=job_id,
           input_sha256=hashlib.sha256(bytes.fromhex(admitted.efm_sha256) + bytes.fromhex(defs.sha256)
                                       + request_hash).digest(),
           output_sha256=bytes.fromhex(result_hash),
           reason=f"{ENGINE_VERSION} " + ",".join(f"{k}={v}" for k, v in sorted(counts.items())))
    log.info("metrics calculated", extra={"job_id": job_id, "run_id": run_id, "efm_version": admitted.efm_version,
                                          "counts": counts})
    return MetricRun(run_id=run_id, calculated_at=calculated_at, reused=False, **common)
