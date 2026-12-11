"""The checks of the analysis input gate and its decision rules (approved design §2-§3).

Pure: every function reads only the Evidence it is given (02 §9.3: "gates are pure functions of stored
evidence"), so a decision can be re-run later from the stored evidence bundle and gives the same answer.
Figures are never read as numbers: values are checked as text (CLAUDE.md N3). Nothing here computes a metric.

Decision: any `fail` (or anything unknown, incomplete or not run) -> FAIL; else any `review` -> REVIEW;
PASS only when every registered check passed (or is `not_applicable` where that is allowed). FAIL is never
downgraded; REVIEW never becomes PASS (no override exists: a person fixes the cause and the check re-runs).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Literal

from pg.analysis.input_gate import contract, evidence
from pg.analysis.input_gate.evidence import Evidence, ModelRow, evidence_bundle

GATE_KEY = "G10-input"
GATE_VERSION = "2"                      # bump when a check or a rule changes; stored with every decision
CODE_VERSION = f"analysis_input_gate@{GATE_VERSION}"

Severity = Literal["critical", "review"]
GateStatus = Literal["PASS", "REVIEW", "FAIL"]
CHECK_STATUSES = ("pass", "fail", "review", "not_applicable", "not_run")
_SATISFIED = frozenset({"pass", "review", "not_applicable"})       # a prerequisite in these states lets a check run
NOT_APPLICABLE_ALLOWED = frozenset({"A01", "A02", "A03", "A04", "A05"})   # only when no release is required
RELEASE_ROLES = frozenset({"reviewer", "admin"})
RELEASE_VIA = frozenset({"web", "panel"})
ENDED_JOB = frozenset({"cancelled", "archived", "purged", "recalled"})
FINISHED_STEP = frozenset({"passed", "skipped"})


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    group: str
    severity: Severity            # what a failing result of this check means: critical = FAIL, review = REVIEW
    status: str                   # one of CHECK_STATUSES
    reason_code: str              # stable, upper case; "OK" on a pass
    explanation: str              # plain English: what was found and what to do
    evidence_refs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"check_id": self.check_id, "group": self.group, "severity": self.severity,
                "status": self.status, "pass": self.status == "pass", "reason_code": self.reason_code,
                "explanation": self.explanation, "evidence_refs": list(self.evidence_refs)}


@dataclass(frozen=True)
class GateDecision:
    job_id: str
    efm_version: int                  # the exact version asked about
    efm_version_id: str | None        # efm_versions.id, when that version exists
    efm_sha256: str | None            # its fingerprint, when that version exists
    status: GateStatus
    admitted: bool                    # True only for PASS
    checks: tuple[CheckResult, ...]
    reason_codes: tuple[str, ...]     # the reason codes of every check that did not pass
    next_step: str
    evaluated_at: datetime | None
    evidence_sha256: str
    gate_key: str = GATE_KEY
    gate_version: str = GATE_VERSION
    gate_result_id: str | None = None   # set once recorded
    attempt: int | None = None
    audit_seq: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"schema": "analysis_input_gate.v1", "gate_key": self.gate_key, "gate_version": self.gate_version,
                "job_id": self.job_id, "efm_version": self.efm_version, "efm_version_id": self.efm_version_id,
                "efm_sha256": self.efm_sha256, "status": self.status, "admitted": self.admitted,
                "checks": [c.to_dict() for c in self.checks], "reason_codes": list(self.reason_codes),
                "next_step": self.next_step,
                "evaluated_at": self.evaluated_at.isoformat() if self.evaluated_at else None,
                "evidence_sha256": self.evidence_sha256, "gate_result_id": self.gate_result_id,
                "attempt": self.attempt, "audit_seq": self.audit_seq}


# --- context and result helpers ----------------------------------------------------------------------------

@dataclass(frozen=True)
class _Out:
    status: str
    reason_code: str
    explanation: str
    refs: tuple[str, ...] = ()


def _ok(explanation: str, *refs: str) -> _Out:
    return _Out("pass", "OK", explanation, refs)


def _fail(code: str, explanation: str, *refs: str) -> _Out:
    return _Out("fail", code, explanation, refs)


def _review(code: str, explanation: str, *refs: str) -> _Out:
    return _Out("review", code, explanation, refs)


@dataclass(frozen=True)
class _Ctx:
    ev: Evidence
    model: ModelRow | None
    doc: dict[str, Any] | None
    doc_error: contract.ModelFileError | None

    @property
    def metrics(self) -> list[dict[str, Any]]:
        return self.doc["metrics"]          # only read by checks that require S05

    def period(self, period_id: Any) -> contract.Period | None:
        c = self.ev.client
        return contract.parse_period(period_id, country=c.country, fy_start_month=c.fy_start_month,
                                     fy_week_end=c.fy_week_end)


def _context(ev: Evidence) -> _Ctx:
    model = ev.models[0] if len(ev.models) == 1 else None
    doc, error = None, None
    if ev.model_raw is not None:
        try:
            parsed = contract.parse_strict(ev.model_raw)
        except contract.ModelFileError as exc:
            error = exc
        else:
            if isinstance(parsed, dict):
                doc = parsed
            else:
                error = contract.ModelFileError("NOT_AN_OBJECT", "The model file is not a JSON object.")
    return _Ctx(ev, model, doc, error)


def _ref(table: str, row_id: Any) -> str:
    return f"{table}:{row_id}"


def _list(items: list[str], limit: int = 5) -> str:
    shown = ", ".join(items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


# --- E: existence ------------------------------------------------------------------------------------------

def _e01_job(x: _Ctx) -> _Out:
    job = x.ev.job
    if job is None:
        return _fail("JOB_NOT_FOUND", "There is no job with this id.")
    if x.ev.client is None:
        return _fail("CLIENT_NOT_FOUND", "The job's client record is missing.", _ref("jobs", job.id))
    if job.status in ENDED_JOB:
        return _fail("JOB_NOT_ACTIVE", f"The job is {job.status}; no analysis can start on it.", _ref("jobs", job.id))
    return _ok("The job exists and is active.", _ref("jobs", job.id))


def _e02_version(x: _Ctx) -> _Out:
    ev, version = x.ev, x.ev.request.efm_version
    if ev.model_count is None:
        return _fail("MODEL_NOT_FOUND", "The job's locked models could not be listed.")
    if ev.model_count == 0:
        return _fail("MODEL_NOT_FOUND", "This job has no locked financial model yet. Step 8 (Compute twice) "
                                        "builds it.", _ref("jobs", ev.request.job_id))
    if len(ev.models) == 0:
        return _fail("VERSION_NOT_FOUND", f"Version {version} of this job's locked model does not exist "
                                          f"(latest is version {ev.latest_version}).", _ref("jobs", ev.request.job_id))
    if len(ev.models) > 1:
        return _fail("VERSION_AMBIGUOUS", f"Version {version} matches more than one model record.",
                     *(_ref("efm_versions", m.id) for m in ev.models))
    return _ok(f"Version {version} exists, exactly once.", _ref("efm_versions", x.model.id))


def _e03_owner(x: _Ctx) -> _Out:
    m, job = x.model, x.ev.job
    if m.job_id != job.id or m.client_id != job.client_id:
        return _fail("MODEL_CLIENT_MISMATCH", "The model record belongs to a different job or client.",
                     _ref("efm_versions", m.id))
    return _ok("The model belongs to this job and client.", _ref("efm_versions", m.id))


def _e04_expected(x: _Ctx) -> _Out:
    expected = x.ev.request.expected_efm_sha256
    if expected is None:
        return _ok("No expected fingerprint was given; the version number identifies the model.")
    if bytes(x.model.sha256).hex() != expected:
        return _fail("FINGERPRINT_MISMATCH", "The model's fingerprint is not the one the request expected.",
                     _ref("efm_versions", x.model.id))
    return _ok("The model's fingerprint is the one the request expected.", _ref("efm_versions", x.model.id))


def _e05_current(x: _Ctx) -> _Out:
    job, m = x.ev.job, x.model
    if job.current_efm_id is None:
        return _fail("CURRENT_VERSION_UNSET", "The job does not name a current locked model version.",
                     _ref("jobs", job.id))
    if job.current_efm_id != m.id or x.ev.latest_version != m.version:
        return _fail("VERSION_SUPERSEDED", f"Version {m.version} is not the job's current version "
                                           f"(latest is {x.ev.latest_version}). Analysis reads only the current one.",
                     _ref("jobs", job.id), _ref("efm_versions", m.id))
    return _ok(f"Version {m.version} is the job's current version.", _ref("jobs", job.id))


# --- L: lock and immutability --------------------------------------------------------------------------------

def _l01_locked(x: _Ctx) -> _Out:
    tables = x.ev.locked_tables
    if tables is None:
        return _fail("LOCK_UNKNOWN", "Could not confirm that locked models are protected from changes.")
    missing = [t for t in ("efm_versions", "fact_store_versions") if t not in tables]
    if missing:
        return _fail("NOT_LOCKED", f"The database does not stop changes to {', '.join(missing)}, so the model "
                                   "cannot be treated as locked. Apply migration 0004.")
    return _ok("Locked models and frozen data cannot be changed (database rule).")


def _l02_file(x: _Ctx) -> _Out:
    key = x.model.r2_key
    if x.ev.model_raw is None:
        if x.ev.model_read_error == "bad_key":
            return _fail("MODEL_FILE_KEY_INVALID", "The model's storage key is not a valid key.", _ref("storage", key))
        return _fail("MODEL_FILE_MISSING", "The locked model file is not in storage.", _ref("storage", key))
    return _ok("The locked model file was read from storage.", _ref("storage", key))


def _l03_fingerprint(x: _Ctx) -> _Out:
    actual = contract.model_sha256(x.doc)
    if actual != bytes(x.model.sha256).hex():
        return _fail("MODEL_CHANGED", "The stored model file does not match the fingerprint recorded when it was "
                                      "locked: it has changed. Analysis is blocked; step 8 must build a new version.",
                     _ref("storage", x.model.r2_key), _ref("efm_versions", x.model.id))
    return _ok("The stored model file matches the fingerprint recorded when it was locked.",
               _ref("efm_versions", x.model.id))


def _l04_links(x: _Ctx) -> _Out:
    doc, m, fs = x.doc, x.model, x.ev.fact_store
    if doc["efm_sha256"] != bytes(m.sha256).hex():
        return _fail("FINGERPRINT_FIELD_MISMATCH", "The fingerprint written inside the model file differs from "
                                                   "the recorded one.", _ref("efm_versions", m.id))
    if fs is None:
        return _fail("FACT_STORE_MISSING", "The frozen data this model was built from is not on record.",
                     _ref("efm_versions", m.id))
    if doc["built_from"]["fact_store"] != contract.fact_store_ref(fs.version, bytes(fs.merkle_root)):
        return _fail("FACT_STORE_LINK_MISMATCH", "The model file names different frozen data from the record.",
                     _ref("fact_store_versions", fs.id))
    return _ok("The model file names its own fingerprint and its frozen data correctly.",
               _ref("fact_store_versions", fs.id))


# --- S: structure (04 §10.3) ---------------------------------------------------------------------------------

def _s01_readable(x: _Ctx) -> _Out:
    ref = _ref("storage", x.model.r2_key)
    if x.doc_error is not None:
        return _fail(x.doc_error.reason_code, f"The model file cannot be read: {x.doc_error}", ref)
    if contract.canonical_bytes(x.doc) != x.ev.model_raw:
        return _fail("NOT_CANONICAL", "The model file is not stored in canonical form (sorted keys, no spaces), "
                                      "so its fingerprint cannot be relied on.", ref)
    return _ok("The model file is valid canonical JSON with no decimal numbers outside strings.", ref)


def _s02_required(x: _Ctx) -> _Out:
    doc = x.doc
    missing = [k for k in contract.REQUIRED_FIELDS if k not in doc]
    if missing:
        return _fail("REQUIRED_FIELD_MISSING", f"Required fields are missing: {_list(missing)}.")
    wrong = [k for k, t in {**contract.REQUIRED_FIELDS, **contract.OPTIONAL_FIELDS}.items()
             if k in doc and not (contract.is_int(doc[k]) if t is int else isinstance(doc[k], t))]
    if wrong:
        return _fail("FIELD_WRONG_TYPE", f"Fields have the wrong type: {_list(wrong)}.")
    built = [k for k in contract.BUILT_FROM_FIELDS if not isinstance(doc["built_from"].get(k), str)]
    if built:
        return _fail("REQUIRED_FIELD_MISSING", f"built_from is missing: {_list(built)}.")
    absent = [k for k in contract.OPTIONAL_FIELDS if k not in doc]
    note = f" Optional sections not present: {_list(absent)}." if absent else ""
    return _ok("Every required field is present with the right type." + note)


def _s03_unknown(x: _Ctx) -> _Out:
    known = set(contract.REQUIRED_FIELDS) | set(contract.OPTIONAL_FIELDS)
    extra = sorted(set(x.doc) - known)
    if extra:
        return _review("UNKNOWN_FIELD", f"The model file has fields the contract does not define: {_list(extra)}. "
                                        "A person should confirm the model format before analysis.")
    return _ok("The model file has no undefined fields.")


def _s04_identity(x: _Ctx) -> _Out:
    doc, m, job, client = x.doc, x.model, x.ev.job, x.ev.client
    problems = []
    if doc["efm_version"] != m.version:
        problems.append("the version number")
    if doc["job_id"] != job.code:                       # S-6: the file names the job by its code (J-2026-0142)
        problems.append("the job")
    if doc["currency"] != client.currency:
        problems.append("the currency")
    if not doc["built_from"]["registry"].endswith(":" + m.registry_sha):
        problems.append("the metric registry")
    if problems:
        return _fail("MODEL_IDENTITY_MISMATCH", f"The model file disagrees with its record on {_list(problems)}.",
                     _ref("efm_versions", m.id))
    return _ok("The model file's version, job, currency and registry match the record.", _ref("efm_versions", m.id))


def _s05_metrics(x: _Ctx) -> _Out:
    bad: list[str] = []
    for i, metric in enumerate(x.doc["metrics"]):
        if not isinstance(metric, dict):
            bad.append(f"entry {i} is not an object")
            continue
        name = f"{metric.get('id')}@{metric.get('period')}"
        missing = [k for k in contract.METRIC_FIELDS if k not in metric]
        if missing:
            bad.append(f"{name} lacks {', '.join(missing)}")
        elif not isinstance(metric["id"], str) or not isinstance(metric["period"], str):
            bad.append(f"{name} has a bad id or period")
        elif metric["type"] not in contract.METRIC_TYPES:
            bad.append(f"{name} has unknown type {metric['type']!r}")
        elif metric["status"] not in contract.STATUS_TAG:
            bad.append(f"{name} has unknown status {metric['status']!r}")
        elif metric["tag"] != contract.STATUS_TAG[metric["status"]]:
            bad.append(f"{name} is tagged {metric['tag']!r} but status {metric['status']} means "
                       f"{contract.STATUS_TAG[metric['status']]!r}")
        elif not isinstance(metric["depends_on"], list) or not all(isinstance(d, str) for d in metric["depends_on"]):
            bad.append(f"{name} has a bad depends_on list")
        elif metric["provenance"] is not None and not isinstance(metric["provenance"], dict):
            bad.append(f"{name} has a bad provenance entry")
    if bad:
        return _fail("METRIC_INVALID", f"Some figures do not follow the model contract: {_list(bad)}.")
    return _ok(f"All {len(x.doc['metrics'])} figures have every required field, a known status and the matching "
               "V / D / A tag.")


def _s06_values(x: _Ctx) -> _Out:
    bad = []
    for metric in x.metrics:
        problem = contract.value_problem(metric["type"], metric["status"], metric["value"])
        if problem:
            bad.append(f"{metric['id']}@{metric['period']}: {problem}")
    if bad:
        return _fail("VALUE_FORMAT", f"Some figures are not stored as exact decimal strings: {_list(bad)}.")
    return _ok("Every figure is stored as an exact decimal string at its scale (no floating point).")


def _s07_unique(x: _Ctx) -> _Out:
    seen: set[tuple[str, str]] = set()
    dupes = []
    for metric in x.metrics:
        key = (metric["id"], metric["period"])
        if key in seen:
            dupes.append(f"{key[0]}@{key[1]}")
        seen.add(key)
    if dupes:
        return _fail("DUPLICATE_METRIC", f"Figures appear more than once for the same period: {_list(dupes)}.")
    return _ok("Each figure appears once per period.")


MINIMUM_REQUIRED = ("revenue_invoiced",)   # sales: the base of every margin and ratio (04 §10.2)


def missing_required(doc: dict, *, country: str, fy_start_month: int, fy_week_end: str | None = None) -> list[dict]:
    """The required figures (`required_metrics`, or at least sales) with no value in a full fiscal year the model
    declares: [{metric, period, reason}] (reason = the model's not-measurable reason, or "absent"). Shared by step 8,
    which asks a person about each one before it locks the model, and S09 here. Raises ValueError on a bad list."""
    declared = doc.get("required_metrics")
    if declared is not None and not all(isinstance(m, str) and m for m in declared):
        raise ValueError("required_metrics must be a list of figure ids.")
    required = list(dict.fromkeys([*MINIMUM_REQUIRED, *(declared or [])]))
    years = [p for p in doc["periods"]
             if (pp := contract.parse_period(p, country=country, fy_start_month=fy_start_month,
                                             fy_week_end=fy_week_end)) is not None
             and pp.kind == "year"]
    by_key = {(m["id"], m["period"]): m for m in doc["metrics"]}
    out = []
    for mid in required:
        for p in years:
            m = by_key.get((mid, p))
            if m is None or m.get("value") is None or m.get("status") == "not_measurable":
                out.append({"metric": mid, "period": p, "reason": (m or {}).get("reason") or "absent"})
    return out


def _s09_required(x: _Ctx) -> _Out:
    """The figures the model's builder declares required (`required_metrics`), or at least sales, must have a
    value in every full fiscal year the model declares (part-year periods are P06's). A figure marked not
    measurable has no value, unless a named person chose at step 8 to go ahead without it (C7 #28: shown as not
    measurable with its reason, and listed for sign-off)."""
    c = x.ev.client
    try:
        missing = missing_required(x.doc, country=c.country, fy_start_month=c.fy_start_month, fy_week_end=c.fy_week_end)
    except ValueError as exc:
        return _fail("REQUIRED_LIST_INVALID", str(exc))
    keys = [f"{m['metric']}@{m['period']}" for m in missing]
    accepted = x.ev.accepted_missing or {}
    # owner rule 2026-11-19: a year a named person chose, before step 8 asked, to go ahead without sales records keeps
    # no sales figure; only the sales minimum is waived for that year, and the year is named here
    if x.ev.sales_go_ahead_years is None:              # not read: never a pass (None = not found, never "fine")
        return _fail("GO_AHEAD_UNKNOWN", "Could not read the recorded go-aheads for years without sales records.")
    waived = {f"{mid}@{p}" for mid in MINIMUM_REQUIRED for p in x.ev.sales_go_ahead_years}
    open_ = [k for k in keys if k not in accepted and k not in waived]
    if open_:
        return _fail("REQUIRED_FIGURE_MISSING", f"Required figures have no value: {_list(open_)}.")
    if keys:
        return _ok(f"Required figures with no value, each one a named person chose to go ahead without: "
                   f"{_list(keys)}. They stay not measurable and are on the sign-off list.",
                   *(_ref("question_answers", accepted[k]) for k in keys if k in accepted))
    return _ok("Every required figure has a value in every full fiscal year.")


def metric_ids_sha256(metrics) -> bytes:
    """The exact set of figure ids a person confirms: SHA-256 of the sorted ids as canonical JSON."""
    ids = sorted({m["id"] for m in metrics})
    return hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode("utf-8")).digest()


def _s08_registry(x: _Ctx) -> _Out:
    known = x.ev.known_metric_ids
    if known is None:
        ids = metric_ids_sha256(x.metrics)
        for c in x.ev.id_confirmations or ():
            if (c.ids_sha256 == ids and c.via in RELEASE_VIA and c.decided_by != x.ev.job.owner_id
                    and c.user_status == "active" and RELEASE_ROLES & set(c.roles) and c.audit_seq is not None):
                n = len({m["id"] for m in x.metrics})
                return _ok(f"The metric registry is not available; a Reviewer confirmed these {n} figure ids for "
                           "this version.", _ref("human_decisions", c.id), _ref("audit_events", c.audit_seq))
        return _review("METRIC_REGISTRY_UNAVAILABLE", "The metric registry (registry/metrics.yaml) is not available, "
                                                      "so the figure ids cannot be confirmed. A person must confirm "
                                                      "them, or the registry must be added.")
    unknown = sorted(mid for mid in {m["id"] for m in x.metrics} if not evidence.is_registered(mid, known))
    if unknown:
        return _fail("METRIC_UNKNOWN", f"Figures are not in the metric registry: {_list(unknown)}.")
    return _ok("Every figure id is in the metric registry.")


# --- V: validation already decided by earlier steps ---------------------------------------------------------

def _v01_compute_step(x: _Ctx) -> _Out:
    step, version = x.ev.steps.get(8), x.model.version
    if step is None:
        return _fail("COMPUTE_STEP_MISSING", "There is no record of step 8 (Compute twice) for this job.")
    ref = _ref("job_steps", step.id)
    if step.status != "passed":
        return _fail("COMPUTE_STEP_NOT_PASSED", f"Step 8 (Compute twice) is '{step.status}', not passed.", ref)
    if step.efm_version is None:
        return _fail("COMPUTE_STEP_VERSION_UNKNOWN", "Step 8 does not record which model version it built.", ref)
    if step.efm_version != version:
        return _fail("COMPUTE_STEP_OTHER_VERSION", f"Step 8 passed for version {step.efm_version}, "
                                                   f"not version {version}.", ref)
    return _ok(f"Step 8 (Compute twice) passed for version {version}.", ref)


def _v02_compute_gate(x: _Ctx) -> _Out:
    gate, step = x.ev.step8_gate, x.ev.steps.get(8)
    if step is None or gate is None:
        return _fail("COMPUTE_GATE_MISSING", "There is no recorded check result for step 8.")
    ref = _ref("gate_results", gate.id)
    if gate.passed is not True:
        return _fail("COMPUTE_GATE_FAILED", "Step 8's check did not pass.", ref)
    if gate.attempt != step.attempt:
        return _fail("COMPUTE_GATE_STALE", "Step 8's latest check is not for its latest attempt.", ref)
    if gate.check_count == 0:
        return _fail("COMPUTE_GATE_EMPTY", "Step 8's check result lists no checks.", ref)
    return _ok("Step 8's own check passed on its latest attempt.", ref)


def _v03_engines(x: _Ctx) -> _Out:
    m = x.model
    if m.engines_equal is not True or bytes(m.engine_py_sha) != bytes(m.engine_sql_sha):
        return _fail("ENGINES_DIFFER", "The two independent engines did not produce identical results (rule N12).",
                     _ref("efm_versions", m.id))
    return _ok("Both engines (Python and SQL) produced byte-identical results.", _ref("efm_versions", m.id))


def _v04_xtests(x: _Ctx) -> _Out:
    if x.model.xtests_passed is not True:
        return _fail("XTESTS_FAILED", "The cross-figure tests (X-tests) did not all pass.",
                     _ref("efm_versions", x.model.id))
    return _ok("The cross-figure tests (X-tests) passed.", _ref("efm_versions", x.model.id))


def _v05_freeze(x: _Ctx) -> _Out:
    step, fs = x.ev.steps.get(6), x.ev.fact_store
    if step is None or step.status != "passed":
        return _fail("FREEZE_NOT_PASSED", "Step 6 (Lock the data) has not passed.",
                     *((_ref("job_steps", step.id),) if step else ()))
    if fs is None:
        return _fail("FACT_STORE_MISSING", "The frozen data this model was built from is not on record.")
    ref = _ref("fact_store_versions", fs.id)
    if fs.job_id != x.ev.job.id:
        return _fail("FACT_STORE_MISMATCH", "The frozen data belongs to a different job.", ref)
    if fs.trace_sample_passed is None:
        return _fail("TRACE_SAMPLE_UNKNOWN", "There is no result for the 20-record trace check of the frozen data.", ref)
    if fs.trace_sample_passed is not True:
        return _fail("TRACE_SAMPLE_FAILED", "The 20-record trace check of the frozen data failed.", ref)
    return _ok("The data was frozen and its 20-record trace check passed.", ref)


def _v06_questions(x: _Ctx) -> _Out:
    open_count, step = x.ev.open_questions, x.ev.steps.get(9)
    if open_count is None:
        return _review("QUESTIONS_UNKNOWN", "Could not confirm that every question for the person is settled.")
    if open_count:
        return _review("QUESTIONS_OPEN", f"{open_count} question(s) for the person are not answered or skipped yet. "
                                         "Answer them (or choose 'Not sure, skip') on the Job page.")
    if step is not None and step.status not in FINISHED_STEP:
        return _review("QUESTIONS_STEP_OPEN", f"Step 9 (Your questions) is '{step.status}', not finished.",
                       _ref("job_steps", step.id))
    return _ok("Every question for the person is answered or skipped.")


def _v07_answers_applied(x: _Ctx) -> _Out:
    last = x.ev.last_answer_at
    if last is not None and x.model.built_at < last:
        return _fail("ANSWERS_NOT_APPLIED", "An answer was given after this version was built, so it does not "
                                            "include every answer. Step 9 must build a new version (04 step 9).",
                     _ref("efm_versions", x.model.id))
    return _ok("This version was built after the last answer.", _ref("efm_versions", x.model.id))


def _v08_escalations(x: _Ctx) -> _Out:
    n = x.ev.open_escalations
    if n is None:
        return _review("ESCALATIONS_UNKNOWN", "Could not confirm that no problem is waiting for a person.")
    if n:
        return _review("ESCALATION_OPEN", f"{n} problem(s) are waiting for a person's decision. Decide them first.")
    return _ok("No problem is waiting for a person's decision.")


def _v09_findings(x: _Ctx) -> _Out:
    n = x.ev.open_blocking_findings
    if n is None:
        return _review("FINDINGS_UNKNOWN", "Could not confirm that no blocking finding is open.")
    if n:
        return _review("BLOCKING_FINDING_OPEN", f"{n} blocking finding(s) from a tester are still open. They must "
                                                "be fixed or decided first.")
    return _ok("No blocking finding is open.")


def _v10_registry(x: _Ctx) -> _Out:
    job, m = x.ev.job, x.model
    if job.registry_sha is None:
        return _fail("REGISTRY_UNKNOWN", "The job does not record which metric registry it uses.", _ref("jobs", job.id))
    if job.registry_sha != m.registry_sha:
        return _fail("REGISTRY_MISMATCH", "The model was built with a different metric registry from the job's.",
                     _ref("efm_versions", m.id))
    return _ok("The model was built with the job's metric registry.", _ref("efm_versions", m.id))


# --- A: a person released this exact version (only when the setting requires it) ----------------------------

def _latest_release(x: _Ctx):
    return x.ev.releases[0] if x.ev.releases else None


def _not_required(x: _Ctx) -> _Out | None:
    if x.ev.release_required is False:
        return _Out("not_applicable", "RELEASE_NOT_REQUIRED", "Setting analysis_release_required is off, so no "
                                                              "person's release is needed.",
                    ("settings:analysis_release_required",))
    return None


def _a01_release(x: _Ctx) -> _Out:
    if (na := _not_required(x)) is not None:
        return na
    release = _latest_release(x)
    if release is None:
        return _fail("RELEASE_MISSING", f"No person has released version {x.model.version} for analysis. A Reviewer "
                                        "or Admin who is not the job owner must release it.",
                     _ref("efm_versions", x.model.id))
    if release.via not in RELEASE_VIA:
        return _fail("RELEASE_CHANNEL_INVALID", f"The release was made through '{release.via}'; only the web app or "
                                                "a chat panel can record it.", _ref("human_decisions", release.id))
    return _ok(f"Version {x.model.version} was released for analysis.", _ref("human_decisions", release.id))


def _a02_not_owner(x: _Ctx) -> _Out:
    if (na := _not_required(x)) is not None:
        return na
    release = _latest_release(x)
    if release.decided_by == x.ev.job.owner_id:
        return _fail("RELEASE_BY_OWNER", "The job owner released this version; someone else must (rule W3).",
                     _ref("human_decisions", release.id))
    return _ok("The release was made by someone other than the job owner.", _ref("human_decisions", release.id))


def _a03_role(x: _Ctx) -> _Out:
    if (na := _not_required(x)) is not None:
        return na
    release = _latest_release(x)
    if release.user_status != "active" or not RELEASE_ROLES & set(release.roles):
        return _fail("RELEASE_NOT_AUTHORISED", "The person who released this version is not an active Reviewer or "
                                               "Admin.", _ref("human_decisions", release.id))
    return _ok("The release was made by an active Reviewer or Admin.", _ref("human_decisions", release.id))


def _a04_order(x: _Ctx) -> _Out:
    if (na := _not_required(x)) is not None:
        return na
    release, gate = _latest_release(x), x.ev.step8_gate
    if release.decided_at < x.model.built_at or (gate is not None and release.decided_at < gate.decided_at):
        return _fail("RELEASE_BEFORE_BUILD", "The release is older than the model's build or its step-8 check.",
                     _ref("human_decisions", release.id))
    return _ok("The release came after the model was built and checked.", _ref("human_decisions", release.id))


def _a05_audit(x: _Ctx) -> _Out:
    if (na := _not_required(x)) is not None:
        return na
    release = _latest_release(x)
    if release.audit_seq is None:
        return _fail("RELEASE_NOT_AUDITED", "The release has no matching audit record for this exact fingerprint.",
                     _ref("human_decisions", release.id))
    return _ok("The release is in the audit log with this exact fingerprint.", _ref("audit_events", release.audit_seq))


# --- P: reporting periods (CLAUDE.md §9.3) ------------------------------------------------------------------

def _p01_ids(x: _Ctx) -> _Out:
    bad = [p for p in x.doc["periods"] if x.period(p) is None or x.period(p).kind == "all"]
    if bad:
        return _fail("PERIOD_ID_INVALID", f"Period ids are not valid for this client: {_list([str(b) for b in bad])}.")
    return _ok(f"All {len(x.doc['periods'])} period ids are valid for this client.")


def _p02_duplicates(x: _Ctx) -> _Out:
    periods = x.doc["periods"]
    dupes = sorted({p for p in periods if periods.count(p) > 1})
    if dupes:
        return _fail("PERIOD_DUPLICATE", f"Periods are listed more than once: {_list(dupes)}.")
    return _ok("No period is listed twice.")


def _p03_declared(x: _Ctx) -> _Out:
    declared = set(x.doc["periods"]) | {"ALL"}
    undeclared = sorted({m["period"] for m in x.metrics} - declared)
    if undeclared:
        return _fail("PERIOD_UNDECLARED", f"Figures use periods the model does not declare: {_list(undeclared)}.")
    return _ok("Every figure's period is one the model declares.")


def _covered(x: _Ctx) -> list[str] | None:
    """Fiscal years touched by the in-scope files; None if any in-scope file has no period."""
    years: list[str] = []
    for f in x.ev.files:
        if f.period_from is None or f.period_to is None:
            return None
        for y in contract.fiscal_years_between(f.period_from, f.period_to, country=x.ev.client.country,
                                               fy_start_month=x.ev.client.fy_start_month,
                                               fy_week_end=x.ev.client.fy_week_end):
            if y not in years:
                years.append(y)
    return years


def _p04_coverage(x: _Ctx) -> _Out:
    if x.ev.files is None:
        return _fail("FILES_UNKNOWN", "The job's files could not be listed.")
    if not x.ev.files:
        return _fail("NO_IN_SCOPE_FILES", "No file of this job passed reading, so the model has nothing behind it.")
    covered = _covered(x)
    if covered is None:
        return _fail("FILE_PERIOD_UNKNOWN", "A file that passed reading has no recorded period, so the expected "
                                            "years cannot be worked out.")
    in_model = {x.period(p).year_id for p in x.doc["periods"]}
    missing = [y for y in covered if y not in in_model]
    if missing:
        return _fail("PERIOD_MISSING", f"The files cover {_list(missing)} but the model has no figures period for "
                                       "it. The model must not drop a year the records cover.")
    return _ok(f"Every fiscal year the files cover is in the model: {_list(covered, 6)}.")


def _p05_scope(x: _Ctx) -> _Out:
    covered = sorted(_covered(x) or [], key=lambda y: x.period(y).start)
    first, last = x.period(covered[0]), x.period(covered[-1])
    expected = contract.fiscal_years_between(first.start, last.start, country=x.ev.client.country,
                                             fy_start_month=x.ev.client.fy_start_month,
                                             fy_week_end=x.ev.client.fy_week_end)
    holes = [y for y in expected if y not in covered]
    short = len(expected) < 3                       # the job's 3-year scope (04 §1; S-7)
    if not holes and not short:
        return _ok(f"The files cover {len(expected)} consecutive fiscal years.")
    gap = (f"missing {_list(holes)}" if holes else "") + (" and " if holes and short else "") + \
          (f"only {len(expected)} of the 3 years" if short else "")
    if x.ev.job.gaps_accepted_at is not None and x.ev.open_gap_questions == 0:
        return _ok(f"Coverage gap ({gap}) was accepted by a person on {x.ev.job.gaps_accepted_at:%Y-%m-%d}.",
                   _ref("jobs", x.ev.job.id))
    return _review("COVERAGE_GAP", f"The records have a gap: {gap}. A person must send the missing records or "
                                   "accept the gap ('Go ahead without them').", _ref("jobs", x.ev.job.id))


def _p06_partial(x: _Ctx) -> _Out:
    files = x.ev.files
    span_from, span_to = min(f.period_from for f in files), max(f.period_to for f in files)
    years = [x.period(p) for p in x.doc["periods"] if x.period(p).kind == "year"]
    last_full_end = max((y.end for y in years), default=None)
    bad = []
    for pid in x.doc["periods"]:
        p = x.period(pid)
        if p.kind not in ("quarter", "month"):
            continue
        if any(y.start <= p.start and p.end <= y.end for y in years):
            # A quarter or month inside a declared full year is that year's breakdown (step 8 builds one for every
            # year, 2026-11-20); the year's own coverage is P04/P05's, so its first and last record dates do not
            # decide it (a register whose last invoice is 20 March still covers its year's last quarter).
            continue
        if p.start < span_from or p.end > span_to or (last_full_end is not None and p.start <= last_full_end):
            bad.append(pid)
    if bad:
        return _review("PARTIAL_PERIOD_INCONSISTENT", f"Part-year periods fall outside the records or outside any "
                                                      f"full year before the last one ends: {_list(bad)}. "
                                                      "A person should confirm.")
    return _ok("Part-year periods (if any) sit inside the records, each inside a full year or after the last one.")


# --- R: provenance (CLAUDE.md N1, N11; 04 §10.3) ------------------------------------------------------------

def _proven(x: _Ctx) -> list[dict[str, Any]]:
    return [m for m in x.metrics if m["status"] in contract.PROVEN_STATUSES]


def _r01_present(x: _Ctx) -> _Out:
    bad = []
    for m in _proven(x):
        prov = m["provenance"]
        if not isinstance(prov, dict) or not isinstance(prov.get("query_id"), str) or not prov["query_id"] \
                or not contract.is_int(prov.get("record_count")) or prov["record_count"] < 0 \
                or not isinstance(prov.get("locators_ref"), str) or not prov["locators_ref"]:
            bad.append(f"{m['id']}@{m['period']}")
    if bad:
        return _fail("PROVENANCE_MISSING", f"Checked figures have no complete source reference (query, record count "
                                           f"and locators): {_list(bad)}.")
    return _ok(f"All {len(_proven(x))} checked figures name their query, record count and source locators.")


def _r02_resolves(x: _Ctx) -> _Out:
    outside, missing = [], []
    for m in _proven(x):
        key = contract.provenance_key(x.model.r2_key, m["provenance"]["locators_ref"])
        if key is None:
            outside.append(f"{m['id']}@{m['period']}")
        elif x.ev.provenance_files.get(key) is None:
            missing.append(f"{m['id']}@{m['period']}")
    if outside:
        return _fail("PROVENANCE_REF_OUTSIDE", f"Source references point outside this model's folder: {_list(outside)}.")
    if missing:
        return _fail("PROVENANCE_REF_MISSING", f"Source reference files are missing from storage: {_list(missing)}.")
    return _ok("Every checked figure's source reference file is in storage.")


def _r03_traceable(x: _Ctx) -> _Out:
    in_scope = {bytes(f.sha256).hex() for f in x.ev.files or ()}
    invalid, count_bad, unknown_source, undefined = [], [], [], []
    for m in _proven(x):
        name = f"{m['id']}@{m['period']}"
        key = contract.provenance_key(x.model.r2_key, m["provenance"]["locators_ref"])
        try:
            entries = contract.parse_strict(x.ev.provenance_files[key])
        except contract.ModelFileError:
            invalid.append(name)
            continue
        if not isinstance(entries, list) or len(entries) != m["provenance"]["record_count"]:
            count_bad.append(name)
            continue
        shas = [e.get("file_sha256") if isinstance(e, dict) else None for e in entries]
        if any(not isinstance(s, str) for s in shas):
            undefined.append(name)                  # S-3: the entry does not name its source file
        elif any(s not in in_scope for s in shas):
            unknown_source.append(name)
    if invalid:
        return _fail("PROVENANCE_FILE_INVALID", f"Source reference files are not valid JSON without decimal numbers: "
                                                f"{_list(invalid)}.")
    if count_bad:
        return _fail("PROVENANCE_COUNT_MISMATCH", f"Source reference files do not list the stated number of records: "
                                                  f"{_list(count_bad)}.")
    if unknown_source:
        return _fail("PROVENANCE_SOURCE_UNKNOWN", f"Figures trace to files that are not this job's checked files: "
                                                  f"{_list(unknown_source)}.")
    if undefined:
        return _review("PROVENANCE_FORMAT_UNDEFINED", f"Source references do not name their file fingerprint, so they "
                                                      f"cannot be traced to a file: {_list(undefined)}. (Open point S-3.)")
    return _ok("Every checked figure traces record by record to this job's checked files.")


def _r04_derived(x: _Ctx) -> _Out:
    ids = {m["id"] for m in x.metrics}
    bad = []
    for m in x.metrics:
        if m["status"] != "derived":
            continue
        own = [d for d in m["depends_on"] if not d.startswith(contract.DEPENDENCY_PREFIXES)]
        if not own or any(d not in ids for d in own):
            bad.append(f"{m['id']}@{m['period']}")
    if bad:
        return _fail("DERIVATION_UNTRACEABLE", f"Derived figures do not name figures in this model they come from: "
                                               f"{_list(bad)}.")
    return _ok("Every derived figure names the figures it is computed from.")


def _r05_references(x: _Ctx) -> _Out:
    ids = {m["id"] for m in x.metrics}
    facts = x.ev.fact_codes or frozenset()
    malformed, missing_fact, file_refs = [], [], []
    for m in x.metrics:
        for dep in m["depends_on"]:
            if dep.startswith("fact:"):
                if dep[len("fact:"):] not in facts:
                    missing_fact.append(dep)
            elif dep.startswith("file:"):
                file_refs.append(dep)
            elif ":" in dep or dep not in ids:
                malformed.append(dep)
    if malformed:
        return _fail("DEPENDENCY_UNRESOLVED", f"Dependencies name nothing in this model: {_list(sorted(set(malformed)))}.")
    if missing_fact:
        return _fail("FACT_NOT_FOUND", f"Dependencies name client facts that do not exist: "
                                       f"{_list(sorted(set(missing_fact)))}.")
    job_files = {f.id for f in x.ev.files or ()}
    file_refs = [d for d in file_refs if d[len("file:"):] not in job_files]   # a job file's own id resolves (S-8)
    if file_refs:
        return _review("FILE_LABEL_UNRESOLVED", f"Dependencies name files by label ({_list(sorted(set(file_refs)))}), "
                                                "which cannot yet be matched to file records (open point S-8).")
    return _ok("Every dependency resolves to a figure in the model, a recorded client fact or a file of this job.")


def _r06_assumptions(x: _Ctx) -> _Out:
    bad = [f"{m['id']}@{m['period']}" for m in x.metrics if m["status"] == "assumption" and not m["depends_on"]]
    if bad:
        return _review("ASSUMPTION_UNSOURCED", f"Assumed figures do not say what they rest on: {_list(bad)}.")
    return _ok("Every assumed figure says what it rests on.")


# --- the registry --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Check:
    check_id: str
    group: str
    severity: Severity
    requires: tuple[str, ...]
    run: Callable[[_Ctx], _Out]


_E = ("E01", "E02")
CHECKS: tuple[Check, ...] = (
    Check("E01", "existence", "critical", (), _e01_job),
    Check("E02", "existence", "critical", ("E01",), _e02_version),
    Check("E03", "existence", "critical", _E, _e03_owner),
    Check("E04", "existence", "critical", _E, _e04_expected),
    Check("E05", "existence", "critical", _E, _e05_current),
    Check("L01", "lock", "critical", (), _l01_locked),
    Check("L02", "lock", "critical", _E, _l02_file),
    Check("S01", "structure", "critical", ("L02",), _s01_readable),
    Check("L03", "lock", "critical", ("S01",), _l03_fingerprint),
    Check("S02", "structure", "critical", ("L03",), _s02_required),
    Check("L04", "lock", "critical", ("S02",), _l04_links),
    Check("S03", "structure", "review", ("S02",), _s03_unknown),
    Check("S04", "structure", "critical", ("S02",), _s04_identity),
    Check("S05", "structure", "critical", ("S02",), _s05_metrics),
    Check("S06", "structure", "critical", ("S05",), _s06_values),
    Check("S07", "structure", "critical", ("S05",), _s07_unique),
    Check("S08", "structure", "critical", ("S05",), _s08_registry),
    Check("S09", "structure", "critical", ("S05",), _s09_required),
    Check("V01", "validation", "critical", _E, _v01_compute_step),
    Check("V02", "validation", "critical", _E, _v02_compute_gate),
    Check("V03", "validation", "critical", _E, _v03_engines),
    Check("V04", "validation", "critical", _E, _v04_xtests),
    Check("V05", "validation", "critical", _E, _v05_freeze),
    Check("V06", "validation", "review", ("E01",), _v06_questions),
    Check("V07", "validation", "critical", _E, _v07_answers_applied),
    Check("V08", "validation", "review", ("E01",), _v08_escalations),
    Check("V09", "validation", "review", ("E01",), _v09_findings),
    Check("V10", "validation", "critical", _E, _v10_registry),
    Check("A01", "approval", "critical", _E, _a01_release),
    Check("A02", "approval", "critical", ("A01",), _a02_not_owner),
    Check("A03", "approval", "critical", ("A01",), _a03_role),
    Check("A04", "approval", "critical", ("A01",), _a04_order),
    Check("A05", "approval", "critical", ("A01",), _a05_audit),
    Check("P01", "periods", "critical", ("S02",), _p01_ids),
    Check("P02", "periods", "critical", ("S02",), _p02_duplicates),
    Check("P03", "periods", "critical", ("S05", "P01"), _p03_declared),
    Check("P04", "periods", "critical", ("P01",), _p04_coverage),
    Check("P05", "periods", "review", ("P04",), _p05_scope),
    Check("P06", "periods", "review", ("P04",), _p06_partial),
    Check("R01", "provenance", "critical", ("S05",), _r01_present),
    Check("R02", "provenance", "critical", ("R01",), _r02_resolves),
    Check("R03", "provenance", "critical", ("R02",), _r03_traceable),
    Check("R04", "provenance", "critical", ("S05",), _r04_derived),
    Check("R05", "provenance", "critical", ("S05",), _r05_references),
    Check("R06", "provenance", "review", ("S05",), _r06_assumptions),
)
CHECK_IDS = tuple(c.check_id for c in CHECKS)


# --- decision ------------------------------------------------------------------------------------------------

def decide(results: tuple[CheckResult, ...]) -> GateStatus:
    """FAIL > REVIEW > PASS. Anything not positively passed is never PASS: a fail, a check that did not run,
    an unknown status, a missing or repeated check, or not_applicable where it is not allowed is FAIL."""
    if tuple(r.check_id for r in results) != CHECK_IDS:
        return "FAIL"
    status: GateStatus = "PASS"
    for r in results:
        if r.status == "pass" or (r.status == "not_applicable" and r.check_id in NOT_APPLICABLE_ALLOWED):
            continue
        if r.status == "review":
            status = "REVIEW"
            continue
        return "FAIL"
    return status


def _next_step(status: GateStatus, version: int, results: tuple[CheckResult, ...]) -> str:
    if status == "PASS":
        return f"Analysis may start on version {version} of the locked numbers, and only on that version."
    wanted = "fail" if status == "FAIL" else "review"
    items = [r.explanation for r in results if r.status == wanted]
    if status == "FAIL":
        head = f"Analysis is blocked for version {version}. Fix these first: "
    else:
        head = f"Analysis waits for a person on version {version}: "
    return head + " ".join(items[:5]) + (f" ({len(items) - 5} more in the check list.)" if len(items) > 5 else "") \
        + " Then run this check again. The locked numbers were not changed."


def evaluate(ev: Evidence) -> GateDecision:
    """Run every check in order and decide. Pure: same evidence -> same decision, byte for byte."""
    ctx = _context(ev)
    results: list[CheckResult] = []
    by_id: dict[str, CheckResult] = {}
    for check in CHECKS:
        blocked = [r for r in check.requires if by_id[r].status not in _SATISFIED]
        if blocked:
            out = _Out("not_run", "PREREQUISITE_NOT_MET", f"Not run, because {', '.join(blocked)} did not pass.")
        else:
            out = check.run(ctx)
        result = CheckResult(check.check_id, check.group, check.severity, out.status, out.reason_code,
                             out.explanation, out.refs)
        results.append(result)
        by_id[check.check_id] = result
    checks = tuple(results)
    status = decide(checks)
    model = ctx.model
    return GateDecision(
        job_id=ev.request.job_id,
        efm_version=ev.request.efm_version,
        efm_version_id=model.id if model else None,
        efm_sha256=bytes(model.sha256).hex() if model else None,
        status=status,
        admitted=status == "PASS",
        checks=checks,
        reason_codes=tuple(r.reason_code for r in checks if r.status != "pass"),
        next_step=_next_step(status, ev.request.efm_version, checks),
        evaluated_at=ev.observed_at,
        evidence_sha256=hashlib.sha256(evidence_bundle(ev)).hexdigest(),
    )
