"""The one input contract of the Prescribe sub-steps 10a, 10b and 10c (build/reports/prescribe-plan.md "Inputs").

    from pg.prescribe.inputs import read_inputs
    got = read_inputs(conn, job_id, efm_version=3)     # REFUSED_STAGE_LOCKED unless the analysis input gate passes
    got.model.figure("revenue_invoiced", "FY2024")      # exactly as the locked model holds it, with tag + provenance
    got.areas                                           # the areas the job owner confirmed (step 2)
    got.step10                                          # accepted step-10 findings, actions, levers, or None
    got.missing                                         # plain words for every part not available yet

Three sources, each reached the way its owner provides it, never copied:
- the locked model of one exact EFM version, through the analysis input gate (`require_admitted`, which records
  its decision as that gate always does) and `read_admitted_model` (re-verified against its fingerprint);
- the confirmed areas, from `job_areas` (step 2; 04 §2.1, CLAUDE.md §9.2 item 91);
- the step-10 findings, actions and levers: the accepted `analyst_tree.v2` submissions, through the hook
  `step10_findings` (services/orchestrator/hooks.py). Until step 10's owner builds it, `step10` is None and
  `missing` says so; nothing is faked.

Read-only: it never writes a figure, a finding or a Prescribe row. Values are kept exactly as stored: money and
ratios stay decimal strings (`ModelFigure.amount()` gives a Decimal); a float anywhere is refused (N3).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pg.analysis.input_gate import CODE, GATE_KEY, AdmittedModel, GateActor, read_admitted_model, require_admitted
from pg.core.errors import TivorError
from pg.db.queries import analysis_input_gate as gate_q

PURPOSE = "prescribe.inputs"           # the audited purpose when the gate refuses
V_OR_D = frozenset({"V", "D"})         # 04 §7.3: proved figures (verified or derived); A never heads anything
FINDING_TAGS = frozenset({"VERIFIED", "DERIVED", "ASSUMPTION"})
ACTION_BY = frozenset({"next_month_end", "next_quarter_end", "next_year_end", "set_at_review"})
TARGET_BASES = frozenset({"past_period", "benchmark", "set_at_review"})


# --- the dataclasses -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelFigure:
    """One figure of the locked model (04 §10.3), unchanged."""
    metric_id: str
    period: str
    value: str | None                   # the exact decimal string the model holds; None when not measurable
    type: str                           # money | ratio | pct | count | per_unit | table
    status: str                         # 04 §7.3: verified, single_source, repaired, derived, ..., not_measurable
    tag: str | None                     # V | D | A; None for not_measurable
    provenance: dict[str, Any] | None   # {query_id, record_count, locators_ref} for read figures
    depends_on: tuple[str, ...]

    @property
    def proved(self) -> bool:
        return self.tag in V_OR_D

    def amount(self) -> Decimal | None:
        """The value as an exact Decimal (never a float); None when the model holds no single value."""
        if not isinstance(self.value, str):
            return None
        try:
            return Decimal(self.value)
        except InvalidOperation:
            return None


@dataclass(frozen=True)
class LockedModel:
    """The admitted locked model of one EFM version (identity + figures)."""
    job_id: str
    efm_version_id: str
    efm_version: int
    efm_sha256: str
    gate_result_id: str                 # the analysis input gate's passing decision this read rests on
    currency: str
    periods: tuple[str, ...]
    figures: tuple[ModelFigure, ...]

    def figure(self, metric_id: str, period: str) -> ModelFigure | None:
        return next((f for f in self.figures if f.metric_id == metric_id and f.period == period), None)

    def proved(self) -> tuple[ModelFigure, ...]:
        return tuple(f for f in self.figures if f.proved)


@dataclass(frozen=True)
class ConfirmedArea:
    area_key: str                       # an id of the fixed area list (04 §12.1), e.g. M1
    confirmed_by: str
    confirmed_at: datetime


@dataclass(frozen=True)
class Step10Finding:
    finding_id: str
    area_key: str | None
    task_id: str
    claim_template: str                 # prose with placeholders only (N2)
    cites: tuple[str, ...]              # m:<metric_id>@<period_id>, fact, finding or question ids
    tag: str                            # VERIFIED | DERIVED | ASSUMPTION


@dataclass(frozen=True)
class Step10Action:
    action_id: str
    area_key: str | None
    task_id: str
    owner_role: str
    target_metric: str                  # a metric id of the locked model, or set_at_review
    by: str                             # next_month_end | next_quarter_end | next_year_end | set_at_review


@dataclass(frozen=True)
class Step10Lever:
    lever_id: str
    area_key: str | None
    task_id: str
    action_id: str
    metric_ref: str                     # <metric_id>@<period_id>
    target_basis: str                   # past_period | benchmark | set_at_review
    target_ref: str | None


@dataclass(frozen=True)
class Step10Analysis:
    task_ids: tuple[str, ...]           # the accepted analyst_tree.v2 submissions read
    findings: tuple[Step10Finding, ...]
    actions: tuple[Step10Action, ...]
    levers: tuple[Step10Lever, ...]


@dataclass(frozen=True)
class PrescribeInputs:
    model: LockedModel
    areas: tuple[ConfirmedArea, ...]
    step10: Step10Analysis | None
    missing: tuple[str, ...]            # plain words, one per part not available yet

    @property
    def ready(self) -> bool:
        return not self.missing


# --- reading ---------------------------------------------------------------------------------------------------

def _schema(message: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, "Tell an admin: the step-10 hand-over is not in the agreed shape.")


def _no_float(value: Any, where: str) -> None:
    if isinstance(value, float):
        raise _schema(f"{where} holds a float; every figure must be an exact decimal string.")
    if isinstance(value, dict):
        for k, v in value.items():
            _no_float(v, f"{where}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _no_float(v, f"{where}[{i}]")


def _text(item: dict, key: str, where: str, *, allowed: frozenset[str] | None = None, nullable: bool = False) -> Any:
    value = item.get(key)
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value:
        raise _schema(f"{where}.{key} must be text.")
    if allowed is not None and value not in allowed:
        raise _schema(f"{where}.{key} is not one of {', '.join(sorted(allowed))}.")
    return value


def _figures(doc: dict) -> tuple[ModelFigure, ...]:
    out = []
    for m in doc["metrics"]:
        out.append(ModelFigure(
            metric_id=m["id"], period=m["period"], value=m["value"] if isinstance(m["value"], str) else None,
            type=m["type"], status=m["status"], tag=m["tag"],
            provenance=copy.deepcopy(m["provenance"]) if isinstance(m["provenance"], dict) else None,
            depends_on=tuple(m.get("depends_on") or ())))
    return tuple(out)


def _model(conn, job_id: str, efm_version: int, admitted: AdmittedModel | None, actor: GateActor) -> LockedModel:
    if admitted is None:
        from pg.analysis import input_gate as gate
        if gate.holds_chain_lock(conn):   # e.g. the engine's tick, which has already written to the audit log
            admitted = gate.require_admitted_in_transaction(conn, job_id, efm_version, actor=actor, purpose=PURPOSE)
        else:
            admitted = require_admitted(conn, job_id, efm_version, actor=actor, purpose=PURPOSE)
    elif admitted.job_id != job_id or admitted.efm_version != efm_version:
        raise TivorError("invalid", "SCHEMA", "The admitted model given is for another job or version.",
                         "Pass the admission of this job and version, or none.")
    else:
        row = gate_q.admission_still_current(conn, admitted.job_id, admitted.efm_version_id,
                                             admitted.gate_result_id, GATE_KEY)
        if row is None or bytes(row["sha256"]).hex() != admitted.efm_sha256:
            raise TivorError("changed", "VERSION_MOVED",
                             f"Version {admitted.efm_version} is no longer the admitted version.",
                             "Read the inputs again: the checks will run on the current version.")
    doc = read_admitted_model(admitted)
    _no_float(doc, "model")                 # parse_strict already refuses floats; kept as the contract's own guard
    return LockedModel(job_id=admitted.job_id, efm_version_id=admitted.efm_version_id,
                       efm_version=admitted.efm_version, efm_sha256=admitted.efm_sha256,
                       gate_result_id=admitted.gate_result_id, currency=doc["currency"],
                       periods=tuple(doc["periods"]), figures=_figures(doc))


def confirmed_areas(conn, job_id: str) -> tuple[ConfirmedArea, ...]:
    rows = conn.execute(
        """SELECT area_key, confirmed_by::text, confirmed_at FROM job_areas
           WHERE job_id = %s AND confirmed_at IS NOT NULL ORDER BY length(area_key), area_key""",
        (job_id,)).fetchall()
    return tuple(ConfirmedArea(r[0], r[1], r[2]) for r in rows)


def step10_analysis(submissions: list[dict]) -> Step10Analysis:
    """Turn the hook's accepted analyst_tree.v2 submissions into the read-only dataclasses (strict shape)."""
    if not isinstance(submissions, list):
        raise _schema("The step-10 hand-over must be a list of accepted submissions.")
    task_ids, findings, actions, levers = [], [], [], []
    for i, sub in enumerate(submissions):
        where = f"step10[{i}]"
        if not isinstance(sub, dict) or not isinstance(sub.get("payload"), dict):
            raise _schema(f"{where} must carry the accepted submission as `payload`.")
        _no_float(sub, where)
        task_id = _text(sub, "task_id", where)
        area = _text(sub, "area_key", where, nullable=True)
        payload = sub["payload"]
        task_ids.append(task_id)
        for j, f in enumerate(payload.get("findings") or ()):
            w = f"{where}.findings[{j}]"
            cites = f.get("cites")
            if not isinstance(cites, list) or not all(isinstance(c, str) and c for c in cites):
                raise _schema(f"{w}.cites must be a list of ids.")
            findings.append(Step10Finding(_text(f, "finding_id", w), area, task_id,
                                          _text(f, "claim_template_with_placeholders", w), tuple(cites),
                                          _text(f, "tag", w, allowed=FINDING_TAGS)))
        for j, a in enumerate(payload.get("actions") or ()):
            w = f"{where}.actions[{j}]"
            actions.append(Step10Action(_text(a, "action_id", w), area, task_id, _text(a, "owner_role", w),
                                        _text(a, "target_metric", w), _text(a, "by", w, allowed=ACTION_BY)))
        for j, lv in enumerate(payload.get("levers") or ()):
            w = f"{where}.levers[{j}]"
            levers.append(Step10Lever(_text(lv, "lever_id", w), area, task_id, _text(lv, "action_id", w),
                                      _text(lv, "metric_ref", w), _text(lv, "target_basis", w, allowed=TARGET_BASES),
                                      _text(lv, "target_ref", w, nullable=True)))
    return Step10Analysis(tuple(task_ids), tuple(findings), tuple(actions), tuple(levers))


def read_inputs(conn, job_id: str, efm_version: int, *, admitted: AdmittedModel | None = None,
                actor: GateActor = CODE) -> PrescribeInputs:
    """Everything a Prescribe sub-step reads, for one exact EFM version. Raises REFUSED_STAGE_LOCKED when the
    analysis input gate does not admit that version (the gate records its decision on its own connection, so
    call this before the caller's transaction writes to the audit log). `admitted` reuses an admission the
    caller already holds; it is re-checked as still current."""
    from services.orchestrator import hooks       # the plug-in points live with the orchestrator (02 §9.3)

    model = _model(conn, job_id, efm_version, admitted, actor)
    areas = confirmed_areas(conn, job_id)
    missing: list[str] = []
    step10 = None
    hook = hooks.get("step10_findings")
    if hook is None:
        missing.append(hooks.missing("step10_findings"))
    else:
        submissions = hook(conn, job_id, efm_version)
        if submissions is None:
            missing.append(f"the step-10 analysis has no accepted findings for version {efm_version} yet")
        else:
            step10 = step10_analysis(submissions)
    return PrescribeInputs(model=model, areas=areas, step10=step10, missing=tuple(missing))
