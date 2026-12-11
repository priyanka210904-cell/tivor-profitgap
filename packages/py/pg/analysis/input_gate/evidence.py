"""What the analysis input gate is asked, by whom, and the evidence it reads to decide.

The request carries identifiers only: whether a model is locked, checked or released is always read from
Tivor's own records here, never taken from the caller. `load_evidence` only reads; every field it cannot
find stays None, so missing evidence is visible to the checks and can never look like a pass.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Mapping

from pg import storage
from pg.crypto.envelope import decrypt_object, is_encrypted_object
from pg.crypto.keys import client_dek
from pg.analysis.input_gate import contract
from pg.core.errors import TivorError
from pg.db.queries import analysis_input_gate as q

REPO_ROOT = Path(__file__).resolve().parents[5]
METRICS_REGISTRY = REPO_ROOT / "registry" / "metrics.yaml"      # 04 §10.2; not in the repo yet (S-11)
RELEASE_SETTING = "analysis_release_required"
LOCKED_TABLES = ("efm_versions", "fact_store_versions")
GATE_STEPS = (6, 8, 9)                                          # freeze, compute twice, questions
_REQUEST_KEYS = frozenset({"job_id", "efm_version", "expected_efm_sha256"})


def _schema(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


@dataclass(frozen=True)
class GateRequest:
    """One exact model version: the job it belongs to and its version number (efm_versions (job_id, version))."""
    job_id: str
    efm_version: int
    expected_efm_sha256: str | None = None      # optional extra binding: refuse if the fingerprint differs

    def __post_init__(self) -> None:
        try:
            uuid.UUID(str(self.job_id))
        except ValueError:
            raise _schema("The job id is not valid.", "Send the job's id.") from None
        if not contract.is_int(self.efm_version) or self.efm_version < 1:
            raise _schema("The model version must be a whole number from 1.", "Send the exact version to check.")
        sha = self.expected_efm_sha256
        if sha is not None and (not isinstance(sha, str) or len(sha) != 64
                                or any(c not in "0123456789abcdef" for c in sha)):
            raise _schema("The expected fingerprint must be 64 lower-case hex characters.",
                          "Leave it out, or send the fingerprint exactly.")

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> GateRequest:
        """For an API or tool body. Anything beyond the identifiers is refused: a caller cannot say a model
        is locked, checked or released."""
        extra = set(payload) - _REQUEST_KEYS
        if extra:
            raise _schema(f"Unexpected fields: {', '.join(sorted(extra))}. Only the job id, model version and "
                          "expected fingerprint are accepted; everything else is read from Tivor's records.",
                          "Send only job_id, efm_version and (optionally) expected_efm_sha256.")
        if "job_id" not in payload or "efm_version" not in payload:
            raise _schema("job_id and efm_version are required.", "Send both.")
        return cls(payload["job_id"], payload["efm_version"], payload.get("expected_efm_sha256"))

    def to_dict(self) -> dict[str, Any]:
        return {"job_id": self.job_id, "efm_version": self.efm_version,
                "expected_efm_sha256": self.expected_efm_sha256}


@dataclass(frozen=True)
class GateActor:
    """Who asked. Code (the orchestrator, post_task) sees every client; a person only their clients."""
    kind: Literal["code", "person"]
    channel: Literal["code", "web", "mcp"]
    user_id: str | None = None
    client_ids: tuple[str, ...] | None = None


CODE = GateActor("code", "code")


@dataclass(frozen=True)
class JobRow:
    id: str
    client_id: str
    code: str
    owner_id: str
    status: str
    current_efm_id: str | None
    registry_sha: str | None
    gaps_accepted_at: datetime | None


@dataclass(frozen=True)
class ClientRow:
    country: str
    currency: str
    fy_start_month: int
    fy_week_end: str | None = None   # a 52/53-week year (pg.core.periods)


@dataclass(frozen=True)
class ModelRow:
    id: str
    job_id: str
    client_id: str
    version: int
    fact_store_id: str
    sha256: bytes
    r2_key: str
    engine_py_sha: bytes
    engine_sql_sha: bytes
    engines_equal: bool | None
    xtests_passed: bool | None
    registry_sha: str
    built_at: datetime


@dataclass(frozen=True)
class FactStoreRow:
    id: str
    job_id: str
    version: int
    merkle_root: bytes
    trace_sample_passed: bool | None


@dataclass(frozen=True)
class StepRow:
    id: str
    status: str
    attempt: int
    efm_version: int | None


@dataclass(frozen=True)
class StepGateRow:
    id: str
    attempt: int
    passed: bool | None
    check_count: int
    decided_at: datetime


@dataclass(frozen=True)
class FileRow:
    id: str
    sha256: bytes
    period_from: date | None
    period_to: date | None


@dataclass(frozen=True)
class ReleaseRow:
    id: str
    decided_by: str
    via: str
    decided_at: datetime
    user_status: str
    roles: tuple[str, ...]
    audit_seq: int | None           # the matching 'model.release' audit row, if any


@dataclass(frozen=True)
class ConfirmationRow:
    """A person's confirmation of a model version's figure ids (S08, while the registry is missing)."""
    id: str
    decided_by: str
    via: str
    decided_at: datetime
    user_status: str
    roles: tuple[str, ...]
    ids_sha256: bytes
    audit_seq: int | None           # the matching 'metrics.confirm_ids' audit row, if any


@dataclass(frozen=True)
class Evidence:
    """Everything one decision is based on. None = not found (never "fine")."""
    request: GateRequest
    observed_at: datetime | None = None
    job: JobRow | None = None
    client: ClientRow | None = None
    model_count: int | None = None
    latest_version: int | None = None
    models: tuple[ModelRow, ...] = ()
    fact_store: FactStoreRow | None = None
    steps: Mapping[int, StepRow] = field(default_factory=dict)
    step8_gate: StepGateRow | None = None
    open_questions: int | None = None
    open_gap_questions: int | None = None
    last_answer_at: datetime | None = None
    open_escalations: int | None = None
    open_blocking_findings: int | None = None
    files: tuple[FileRow, ...] | None = None
    release_required: bool | None = None
    releases: tuple[ReleaseRow, ...] | None = None
    # "<metric>@<period>" -> question_answers id: required figures a named person chose at step 8 to go ahead without
    accepted_missing: Mapping[str, str] = field(default_factory=dict)
    locked_tables: frozenset[str] | None = None
    model_raw: bytes | None = None
    model_read_error: str | None = None         # "missing" | "bad_key"
    provenance_files: Mapping[str, bytes | None] = field(default_factory=dict)   # storage key -> bytes (None: missing)
    fact_codes: frozenset[str] | None = None
    known_metric_ids: frozenset[str] | None = None   # None: the metric registry is not available
    id_confirmations: tuple[ConfirmationRow, ...] | None = None
    # years a named person chose to analyse without sales records (owner rule 2026-11-19; S09 lists, never invents)
    sales_go_ahead_years: frozenset[str] | None = None


# --- the evidence bundle (stored by content hash; re-run audits read it) -------------------------------------

def _jsonable(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, frozenset, set)):
        items = [_jsonable(v) for v in value]
        return sorted(items, key=str) if isinstance(value, (frozenset, set)) else items
    if hasattr(value, "__dataclass_fields__"):
        return {name: _jsonable(getattr(value, name)) for name in value.__dataclass_fields__}
    return value


def evidence_bundle(ev: Evidence) -> bytes:
    """Canonical JSON of the evidence. File contents are kept as fingerprints, so the bundle holds ids,
    statuses, dates and hashes only, never a figure."""
    body = _jsonable(ev)
    body["model_raw"] = None if ev.model_raw is None else hashlib.sha256(ev.model_raw).hexdigest()
    body["provenance_files"] = {k: (None if v is None else hashlib.sha256(v).hexdigest())
                                for k, v in sorted(ev.provenance_files.items())}
    return contract.canonical_bytes(body)


# --- loading ----------------------------------------------------------------------------------------------

def _read(key: str, conn=None, client_id: str | None = None) -> tuple[bytes | None, str | None]:
    """Model storage read. A missing object or a refused key is evidence ("not there"); any other storage
    error is not, and propagates so no decision is made from half the evidence. An object stored encrypted with the
    client's data key (step 8 stores the model that way, CLAUDE.md S3; bound to its storage key) is opened here; one
    that does not open (changed, or another client's key) raises, so no decision is made either (harshan, step 4c)."""
    try:
        blob = storage.get_bytes(key)
    except FileNotFoundError:
        return None, "missing"
    except ValueError:                      # pg.storage refuses keys with '..' or a leading '/'
        return None, "bad_key"
    if is_encrypted_object(blob):
        dek, _ = client_dek(conn, client_id, create=False)
        blob = decrypt_object(dek, blob, bind=key)
    return blob, None


def _metric_registry_ids() -> frozenset[str] | None:
    """The approved registry's ids. A draft registry (status: draft, steps 7-8) is not the registry: None, so a
    Reviewer confirms the ids instead (same rule as pg.analysis.financial_metrics.load_definitions)."""
    if not METRICS_REGISTRY.exists():
        return None
    import yaml

    data = yaml.safe_load(METRICS_REGISTRY.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("status") != "approved":
        return None
    items = data.get("metrics")
    if not isinstance(items, list):
        return None
    return registry_ids(data, _label_categories())


TABLE_SECTIONS = ("tables", "engine_tables", "shared_tables")
# Metric sections whose ids are registered: `metrics` (step 8 computes them) and `draft_metrics` (draft
# definitions copied from build/registry-drafts/, not computed by step 8; Task G4, owner 2026-11-21).
METRIC_SECTIONS = ("metrics", "draft_metrics")


def _label_categories() -> frozenset[str]:
    """The record categories of the labels registry next to the metric registry (registry/labels.yaml)."""
    import yaml

    path = METRICS_REGISTRY.parent / "labels.yaml"
    if not path.exists():
        return frozenset()                             # no categories: a category-keyed figure is not registered
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return frozenset(str(k) for k in (data.get("categories") or {}))


def registry_ids(data: dict, categories: frozenset[str] = frozenset()) -> frozenset[str]:
    """Every figure id the metric registry defines (04 §10.2): each metric; each alias (`aliases`, one meaning, one
    id); and each row of a registry table as `<table>[<key>]` (04 §10.2 names `units_sold_by_type[container]`,
    `facility_drawn[*]`): a table grouped by category takes the labels registry's categories as its keys, any other
    table any key (written `<table>[*]`); and each draft definition (`draft_metrics`). Test with `is_registered`."""
    ids = {m["id"] for sec in METRIC_SECTIONS for m in data.get(sec) or []
           if isinstance(m, dict) and isinstance(m.get("id"), str)}
    tables = {t["id"]: t for sec in TABLE_SECTIONS for t in data.get(sec) or []
              if isinstance(t, dict) and isinstance(t.get("id"), str)}

    def keyed(name: str, table: dict) -> set[str]:
        if table.get("group_by") == "category":
            return {f"{name}[{c}]" for c in categories}
        return {f"{name}[*]"}

    for tid, t in tables.items():
        ids |= keyed(tid, t)
    for alias, target in (data.get("aliases") or {}).items():
        if target in tables:
            ids |= keyed(str(alias), tables[target])
        elif target in ids:
            ids.add(str(alias))
    return frozenset(ids)


def is_registered(metric_id: str, known: frozenset[str]) -> bool:
    if metric_id in known:
        return True
    if "[" in metric_id and metric_id.endswith("]"):
        base, key = metric_id[:-1].split("[", 1)
        return bool(key) and f"{base}[*]" in known
    return False


def _model_refs(raw: bytes | None, model_key: str) -> tuple[set[str], set[str]]:
    """Storage keys of the provenance files and fact codes the model names. Only from a strictly valid file;
    an invalid one fails its own checks and the provenance checks do not run."""
    if raw is None:
        return set(), set()
    try:
        doc = contract.parse_strict(raw)
    except contract.ModelFileError:
        return set(), set()
    metrics = doc.get("metrics") if isinstance(doc, dict) else None
    keys: set[str] = set()
    facts: set[str] = set()
    for metric in metrics if isinstance(metrics, list) else []:
        if not isinstance(metric, dict):
            continue
        prov = metric.get("provenance")
        if metric.get("status") in contract.PROVEN_STATUSES and isinstance(prov, dict):
            ref = prov.get("locators_ref")
            key = contract.provenance_key(model_key, ref) if isinstance(ref, str) else None
            if key:
                keys.add(key)
        for dep in metric.get("depends_on") or []:
            if isinstance(dep, str) and dep.startswith("fact:"):
                facts.add(dep[len("fact:"):])
    return keys, facts


REQUIRED_MISSING_FORK = "8:S09:required_missing@"


def accepted_missing(conn, job_id) -> dict[str, str]:
    """"<metric>@<period>" -> answer id, for every step-8 required-figure question whose latest answer is a named
    person's "go ahead" (C). Code never answers these; a later answer replaces an earlier one."""
    rows = conn.execute(
        """SELECT DISTINCT ON (q.id) q.fork_key, a.answer, a.answered_by, a.id::text
             FROM questions q JOIN question_answers a ON a.question_id = q.id
            WHERE q.job_id = %s AND q.origin_step = 8 AND q.fork_key LIKE %s
            ORDER BY q.id, a.answered_at DESC, a.id DESC""", (job_id, REQUIRED_MISSING_FORK + "%")).fetchall()
    return {fork[len(REQUIRED_MISSING_FORK):]: aid for fork, answer, by, aid in rows
            if str(answer).strip() == "C" and by is not None}


def load_evidence(conn, request: GateRequest) -> Evidence:
    """Read everything the checks need, inside the caller's transaction. Reads only."""
    observed_at = q.db_now(conn)
    job_row = q.job(conn, request.job_id)
    if job_row is None:
        return Evidence(request=request, observed_at=observed_at, locked_tables=q.no_update_tables(conn, LOCKED_TABLES))
    job = JobRow(**job_row)
    client_row = q.client(conn, job.client_id)
    model_count, latest = q.model_version_summary(conn, job.id)
    models = tuple(ModelRow(**r) for r in q.model_versions(conn, job.id, request.efm_version))
    model = models[0] if len(models) == 1 else None

    fact_store = None
    releases = None
    confirmations = None
    model_raw, read_error = None, None
    provenance: dict[str, bytes | None] = {}
    fact_codes: frozenset[str] | None = None
    if model is not None:
        fs = q.fact_store(conn, model.fact_store_id)
        fact_store = FactStoreRow(**fs) if fs else None
        releases = tuple(
            ReleaseRow(id=r["id"], decided_by=r["decided_by"], via=r["via"], decided_at=r["decided_at"],
                       user_status=r["user_status"], roles=tuple(r["roles"]),
                       audit_seq=q.release_audit_seq(conn, job.id, r["decided_by"], bytes(model.sha256)))
            for r in q.releases(conn, model.id))
        confirmations = tuple(
            ConfirmationRow(id=r["id"], decided_by=r["decided_by"], via=r["via"], decided_at=r["decided_at"],
                            user_status=r["user_status"], roles=tuple(r["roles"]), ids_sha256=bytes(r["ids_sha256"]),
                            audit_seq=q.confirmation_audit_seq(conn, job.id, r["decided_by"], bytes(r["ids_sha256"])))
            for r in q.id_confirmations(conn, model.id))
        model_raw, read_error = _read(model.r2_key, conn, job.client_id)
        keys, facts = _model_refs(model_raw, model.r2_key)
        for key in sorted(keys):
            provenance[key] = _read(key, conn, job.client_id)[0]
        fact_codes = q.fact_codes(conn, job.client_id, sorted(facts))

    steps = {n: StepRow(id=r["id"], status=r["status"], attempt=r["attempt"], efm_version=r["efm_version"])
             for n, r in q.job_level_steps(conn, job.id, GATE_STEPS).items()}
    gate8 = q.latest_step_gate(conn, steps[8].id) if 8 in steps else None
    questions = q.question_state(conn, job.id)
    setting = q.setting(conn, RELEASE_SETTING)
    files = tuple(FileRow(**r) for r in q.in_scope_files(conn, job.id))

    return Evidence(
        request=request,
        observed_at=observed_at,
        job=job,
        client=ClientRow(**client_row) if client_row else None,
        model_count=model_count,
        latest_version=latest,
        models=models,
        fact_store=fact_store,
        steps=steps,
        step8_gate=StepGateRow(**gate8) if gate8 else None,
        open_questions=questions["open_questions"],
        open_gap_questions=questions["open_gap_questions"],
        last_answer_at=questions["last_answer_at"],
        open_escalations=q.open_escalations(conn, job.id),
        open_blocking_findings=q.open_blocking_findings(conn, job.id),
        files=files,
        # No setting row = required (the stricter rule). Only an explicit JSON false turns it off.
        release_required=setting is not False,
        releases=releases,
        locked_tables=q.no_update_tables(conn, LOCKED_TABLES),
        model_raw=model_raw,
        model_read_error=read_error,
        provenance_files=provenance,
        fact_codes=fact_codes,
        known_metric_ids=_metric_registry_ids(),
        id_confirmations=confirmations,
        accepted_missing=accepted_missing(conn, job.id),
        sales_go_ahead_years=q.sales_go_ahead_years(conn, job.client_id, job.id),
    )
