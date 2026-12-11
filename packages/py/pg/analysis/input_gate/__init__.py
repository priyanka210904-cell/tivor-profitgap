"""Analysis input gate (Task 1): the check in front of step 10 (Analyse).

From Tivor's own records only, it decides whether one exact version of the locked financial model
(`efm_versions`, 04 §10) may enter analysis: PASS (admitted), REVIEW (a person must resolve something first)
or FAIL (blocked). It never changes the model and never computes a figure.

    from pg.analysis.input_gate import require_admitted, read_admitted_model
    admitted = require_admitted(conn, job_id, efm_version=3)   # REFUSED_STAGE_LOCKED unless PASS, re-checked now
    model = read_admitted_model(admitted)                      # the exact bytes that were checked, re-verified

Every decision is one gate_results row (gate_key 'G10-input') and one audit row ('gate.decide'), committed
in its own transaction so a refusal is never lost, plus its evidence bundle in storage, so it can be re-run
later and gives the same answer (02 §9.3). There is no way to set the outcome: a person fixes the cause and
the check runs again.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace

import psycopg

from pg import storage
from pg.analysis.input_gate import contract
from pg.analysis.superseded import cancel_superseded_work
from pg.analysis.input_gate.checks import (metric_ids_sha256, CHECK_IDS, CHECKS, CODE_VERSION, GATE_KEY, GATE_VERSION, CheckResult,
                                           GateDecision, decide, evaluate)
from pg.analysis.input_gate.evidence import CODE, Evidence, GateActor, GateRequest, evidence_bundle, load_evidence
from pg.analysis.input_gate.evidence import _read as _read_model
from pg.audit import append, append_now, append_seq, canonical_json, holds_chain_lock
from pg.core.errors import TivorError, not_found
from pg.core.log import get_logger
from pg.db.connect import connect
from pg.db.queries import analysis_input_gate as q

__all__ = [
    "AdmittedModel", "CHECKS", "CHECK_IDS", "CODE", "CheckResult", "Evidence", "GATE_KEY", "GATE_VERSION",
    "GateActor", "GateDecision", "GateRequest", "admit", "admit_now", "assert_still_admitted", "current_decision",
    "decide", "evaluate", "gate_refused", "read_admitted_model", "require_admitted", "require_admitted_in_transaction", "confirm_metric_ids", "release_for_analysis",
]

log = get_logger(__name__)

ANALYSIS_STEP_MAX_ATTEMPTS = 3          # 04 §2.4: the step-10 row's retry limit (3 per step; owner can change)
LOCK_TIMEOUT = "10s"                    # never wait forever for another decision on the same job
EVIDENCE_PREFIX = "gate_evidence"       # storage: gate_evidence/<sha256>.json (content-addressed)


@dataclass(frozen=True)
class AdmittedModel:
    """A handle on the one model version the gate admitted. Task 2 reads the model only through it."""
    job_id: str
    efm_version_id: str
    efm_version: int
    efm_sha256: str
    r2_key: str
    gate_result_id: str


def _sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def gate_refused(decision: GateDecision) -> TivorError:
    """The refusal for analysis work when the gate did not pass (02 §19.4 REFUSED_STAGE_LOCKED)."""
    if decision.status == "REVIEW":
        message = f"Analysis cannot start yet: version {decision.efm_version} needs a person's review first."
    else:
        message = f"Analysis is blocked: version {decision.efm_version} did not pass the checks before analysis."
    return TivorError("refused", "REFUSED_STAGE_LOCKED", message, decision.next_step, retryable=False,
                      details={"status": decision.status, "efm_version": decision.efm_version,
                               "gate_result_id": decision.gate_result_id, "reason_codes": list(decision.reason_codes)})


def admit(conn, request: GateRequest, actor: GateActor = CODE, *, refusal_action: str | None = None) -> GateDecision:
    """Decide and record, inside the caller's transaction. Reads the evidence, evaluates, stores the evidence
    bundle, writes the gate_results row and the audit row, and on a pass moves the step-10 job row to
    `ready`. `refusal_action` (e.g. 'task.post') also audits the refused action when the outcome is not PASS."""
    q.lock_job(conn, request.job_id)
    ev = load_evidence(conn, request)
    if actor.client_ids is not None and (ev.job is None or ev.job.client_id not in actor.client_ids):
        raise not_found("job")                      # never tell a person whether another client's job exists
    decision = evaluate(ev)
    bundle = evidence_bundle(ev)
    storage.put_bytes(f"{EVIDENCE_PREFIX}/{decision.evidence_sha256}.json", bundle)

    gate_result_id, attempt = None, None
    if ev.job is not None:
        step_id = q.analysis_step_row(conn, ev.job.id, ev.job.client_id, ANALYSIS_STEP_MAX_ATTEMPTS)
        attempt = q.next_gate_attempt(conn, step_id, GATE_KEY)
        gate_result_id, _ = q.insert_gate_result(
            conn, job_step_id=step_id, attempt=attempt, passed=decision.admitted,
            checks=[c.to_dict() for c in decision.checks], code_version=CODE_VERSION, gate_key=GATE_KEY,
            outcome=decision.status.lower(), efm_version_id=decision.efm_version_id,
            evidence_sha256=bytes.fromhex(decision.evidence_sha256))
        if decision.admitted:
            q.open_analysis_step(conn, step_id, request.efm_version)

    decision = replace(decision, gate_result_id=gate_result_id, attempt=attempt)
    not_passed = [c.check_id for c in decision.checks if c.status != "pass"]
    common = dict(user_id=actor.user_id, client_id=ev.job.client_id if ev.job else None, job_id=request.job_id,
                  attempt=attempt, input_sha256=_sha(canonical_json(request.to_dict())))
    seq = append_seq(conn, actor_kind=actor.kind, channel=actor.channel, action="gate.decide", outcome="ok",
                 output_sha256=_sha(canonical_json(decision.to_dict())),
                 reason=f"{GATE_KEY} {decision.status.lower()}: {','.join(not_passed) or 'all passed'}", **common)
    if refusal_action and not decision.admitted:
        append(conn, actor_kind=actor.kind, channel=actor.channel, action=refusal_action, outcome="refused",
               reason=f"REFUSED_STAGE_LOCKED: {GATE_KEY} {decision.status.lower()}", **common)
    if ev.job is not None:
        _cancel_superseded(conn, request.job_id, actor, common)
    log.info("analysis input gate decided", extra={
        "job_id": request.job_id, "efm_version": request.efm_version, "status": decision.status,
        "gate_result_id": gate_result_id, "reason_codes": list(decision.reason_codes)})
    return replace(decision, audit_seq=seq)


def _cancel_superseded(conn, job_id: str, actor: GateActor, common: dict) -> None:
    """Queued step-10 work of an older version is cancelled whenever the gate decides for the job, so it never
    keeps step 10 waiting (pg.analysis.superseded); audited as 'task.cancel'."""
    version, cancelled = cancel_superseded_work(conn, job_id)
    if cancelled:
        append(conn, actor_kind=actor.kind, channel=actor.channel, action="task.cancel", outcome="ok",
               **dict(common, input_sha256=_sha(canonical_json({"cancelled": cancelled}))),
               reason=f"{len(cancelled)} queued analysis task(s) of an older model version cancelled: version "
                      f"{version} is current")


def admit_now(request: GateRequest, actor: GateActor = CODE, *, refusal_action: str | None = None) -> GateDecision:
    """`admit` in a transaction of its own, committed whatever the outcome, so a refusal is always on record.
    A database or storage failure is never a decision: it raises INTERNAL (retryable) and is audited."""
    try:
        with connect() as conn:
            conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            return admit(conn, request, actor, refusal_action=refusal_action)
    except (psycopg.Error, OSError) as exc:
        log.error("analysis input gate could not decide", extra={
            "job_id": request.job_id, "efm_version": request.efm_version, "error": type(exc).__name__})
        try:
            append_now(actor_kind=actor.kind, channel=actor.channel, action="gate.decide", outcome="error",
                       user_id=actor.user_id, job_id=request.job_id, reason=f"{GATE_KEY} {type(exc).__name__}",
                       lock_timeout=LOCK_TIMEOUT)
        except psycopg.Error:
            log.error("analysis input gate error could not be audited", extra={"job_id": request.job_id})
        raise TivorError("server", "INTERNAL", "The checks before analysis could not run. Nothing was admitted.",
                         "Try again in a minute. If it keeps failing, tell an admin.", retryable=True) from exc


def require_admitted_in_transaction(conn, job_id: str, efm_version: int, *, actor: GateActor = CODE,
                                    purpose: str = "analysis.start") -> AdmittedModel:
    """`require_admitted` for a caller whose transaction has already written to the audit log, such as the job
    engine's tick posting step-10 work: the decision is made and recorded inside that transaction (never on a
    second connection, which could not get the audit lock), so it commits or rolls back with the caller's work.
    A refusal raised here stays on record only if the caller commits."""
    decision = admit(conn, GateRequest(job_id, efm_version), actor, refusal_action=purpose)
    if not decision.admitted:
        raise gate_refused(decision)
    return assert_still_admitted(conn, decision)


CONFIRM_ROLES = frozenset({"reviewer", "admin"})       # the same people A03 accepts for a release
CONFIRM_VIA = frozenset({"web", "panel"})               # the same channels A01 accepts
AUDIT_CHANNEL = {"web": "web", "panel": "mcp"}         # audit channel_t: a chat panel runs through MCP


def _reviewer_on_locked_model(conn, job_id: str, efm_version: int, user_id: str, via: str, doing: str):
    """Shared rules of a person's decision on one locked version: web or panel only; an active Reviewer or Admin
    who is not the job owner (rule W3); the stored bytes still match the locked fingerprint. Returns (job, model,
    parsed model file)."""
    if via not in CONFIRM_VIA:
        raise TivorError("invalid", "SCHEMA", f"A person {doing} on the web or in a chat panel.", "Use web or panel.")
    q.lock_job(conn, job_id)
    job = q.job(conn, job_id)
    if job is None:
        raise not_found("job")
    models = q.model_versions(conn, job_id, efm_version)
    if len(models) != 1:
        raise TivorError("not_found", "VERSION_NOT_FOUND", f"Version {efm_version} does not exist for this job.",
                         "Use the job's current locked version.")
    model = models[0]
    if user_id == job["owner_id"]:
        raise TivorError("refused", "REFUSED_MAKER_CHECKER", f"The job owner cannot do this ({doing}) on their own model.",
                         "Ask a Reviewer who is not the job owner (rule W3).")
    person = conn.execute("SELECT status, roles::text[] FROM users WHERE id = %s", (user_id,)).fetchone()
    if person is None or person[0] != "active" or not CONFIRM_ROLES & set(person[1]):
        raise TivorError("refused", "REFUSED_ROLE", f"Only an active Reviewer or Admin can do this ({doing}).",
                         "Ask a Reviewer to look at it.")
    raw, _ = _read_model(model["r2_key"], conn, model["client_id"])    # opens step 8's encrypted model (S3)
    if raw is None:
        raise TivorError("not_found", "MODEL_NOT_FOUND", "The stored model file is missing.",
                         "Nothing was recorded. Step 8 must build a new version.")
    doc = contract.parse_strict(raw)
    if contract.model_sha256(doc) != bytes(model["sha256"]).hex():          # the same fingerprint rule as L03
        raise TivorError("changed", "MODEL_CHANGED", "The stored model no longer matches its locked fingerprint.",
                         "Nothing was recorded. Step 8 must build a new version.")
    return job, model, doc


def release_for_analysis(conn, job_id: str, efm_version: int, user_id: str, *, via: str = "web") -> dict:
    """The human approval the gate checks (A01-A05): a Reviewer releases one exact locked version for analysis.
    Recorded as a human decision naming the version plus a 'model.release' audit row carrying the model's
    fingerprint, so the gate can match it. The web and panel controls are not built yet (a new action in
    registry/actions.yaml needs the owner's OK, PROGRESS D27): this is the action they will call."""
    job, model, _ = _reviewer_on_locked_model(conn, job_id, efm_version, user_id, via, "releases a model")
    sha = bytes(model["sha256"])
    decision_id = conn.execute("""INSERT INTO human_decisions (job_id, kind, payload_enc, decided_by, via, efm_version_id)
                                  VALUES (%s, 'release_for_analysis', %s, %s, %s, %s) RETURNING id::text""",
                               (job_id, hashlib.sha256(sha.hex().encode()).digest(), user_id, via,
                                model["id"])).fetchone()[0]
    seq = append_seq(conn, actor_kind="person", channel=AUDIT_CHANNEL[via], action="model.release", outcome="ok", user_id=user_id,
                 job_id=job_id, client_id=job["client_id"], output_sha256=sha,
                 reason=f"version {efm_version} released for analysis")
    _cancel_superseded(conn, job_id, GateActor("person", AUDIT_CHANNEL[via], user_id, None),
                       dict(user_id=user_id, client_id=job["client_id"], job_id=job_id))
    return {"decision_id": decision_id, "audit_seq": seq, "efm_version": efm_version, "efm_sha256": sha.hex()}


def confirm_metric_ids(conn, job_id: str, efm_version: int, user_id: str, *, via: str = "web") -> dict:
    """A person's review input for the gate's S08 REVIEW (no metric registry yet): they confirm the exact figure
    ids of one locked model version. Recorded as a human decision plus an audit row; the gate then accepts it for
    exactly these ids (a changed set needs a new confirmation). The web and panel controls are not built yet:
    this is the action they will call."""
    job, model, doc = _reviewer_on_locked_model(conn, job_id, efm_version, user_id, via, "confirms figure ids")
    metrics = doc["metrics"]
    ids = sorted({m["id"] for m in metrics})
    ids_sha = metric_ids_sha256(metrics)
    decision_id = conn.execute("""INSERT INTO human_decisions (job_id, kind, payload_enc, decided_by, via, efm_version_id)
                                  VALUES (%s, 'confirm_metric_ids', %s, %s, %s, %s) RETURNING id::text""",
                               (job_id, ids_sha, user_id, via, model["id"])).fetchone()[0]
    seq = append_seq(conn, actor_kind="person", channel=AUDIT_CHANNEL[via], action="metrics.confirm_ids", outcome="ok", user_id=user_id,
                 job_id=job_id, client_id=job["client_id"], output_sha256=ids_sha,
                 reason=f"{len(ids)} figure ids of version {efm_version}")
    return {"decision_id": decision_id, "audit_seq": seq, "efm_version": efm_version, "metric_ids": ids}


def current_decision(conn, request: GateRequest, actor: GateActor = CODE) -> GateDecision:
    """For a caller that asks again and again (the job engine's step 10, every tick): decide inside the caller's
    transaction like `admit`, but record a new decision (gate_results row, audit row, evidence bundle) only when
    the outcome, the version or any check result differs from the latest recorded one. Otherwise the fresh
    evaluation is returned with the recorded decision's ids, and nothing is written.

    It does not admit work: posting, claiming and reading still run the gate again themselves."""
    q.lock_job(conn, request.job_id)
    decision = evaluate(load_evidence(conn, request))
    latest = q.latest_decision(conn, request.job_id, GATE_KEY)
    if latest is not None and (latest["outcome"], latest["efm_version_id"], latest["checks"]) == (
            decision.status.lower(), decision.efm_version_id, [c.to_dict() for c in decision.checks]):
        return replace(decision, gate_result_id=latest["gate_result_id"], attempt=latest["attempt"])
    return admit(conn, request, actor)


def assert_still_admitted(conn, decision: GateDecision) -> AdmittedModel:
    """Time-of-use re-check, in the caller's transaction: the admitted version is still the job's current
    one and this gate's latest decision on it is that same pass. Raises VERSION_MOVED otherwise."""
    if not decision.admitted or decision.gate_result_id is None or decision.efm_version_id is None:
        raise gate_refused(decision)
    row = q.admission_still_current(conn, decision.job_id, decision.efm_version_id, decision.gate_result_id, GATE_KEY)
    if row is None or bytes(row["sha256"]).hex() != decision.efm_sha256 or row["version"] != decision.efm_version:
        raise TivorError("changed", "VERSION_MOVED",
                         f"Version {decision.efm_version} stopped being the admitted version while the work was "
                         "being started.", "Start again: the checks will run on the current version.")
    return AdmittedModel(job_id=decision.job_id, efm_version_id=decision.efm_version_id,
                         efm_version=decision.efm_version, efm_sha256=decision.efm_sha256, r2_key=row["r2_key"],
                         gate_result_id=decision.gate_result_id)


def require_admitted(conn, job_id: str, efm_version: int, *, actor: GateActor = CODE,
                     purpose: str = "analysis.start") -> AdmittedModel:
    """The one door into analysis. Runs the gate now (never reuses an older pass), records the decision,
    and returns the admitted model only on PASS, re-checked inside the caller's transaction. Raises
    REFUSED_STAGE_LOCKED on REVIEW or FAIL (the decision and the refusal stay on record).

    The decision is committed on a connection of its own, so it must be able to write the audit log. If the
    caller's transaction has already written to it (e.g. the engine's tick), the decision is made and recorded
    in that transaction instead (require_admitted_in_transaction), so no call site can hit TRANSACTION_ORDER."""
    if holds_chain_lock(conn):     # e.g. inside the engine's tick: decide and record in the caller's transaction
        return require_admitted_in_transaction(conn, job_id, efm_version, actor=actor, purpose=purpose)
    decision = admit_now(GateRequest(job_id, efm_version), actor, refusal_action=purpose)
    if not decision.admitted:
        if "VERSION_SUPERSEDED" in decision.reason_codes:
            _cancel_held_superseded(conn, job_id)
        raise gate_refused(decision)
    return assert_still_admitted(conn, decision)


def _cancel_held_superseded(conn, job_id: str) -> None:
    """The caller (e.g. a claim) may hold the very task the gate just refused for an older version, which the
    gate's own transaction had to skip: cancel it in the caller's transaction. Not audited here (the caller may not
    take the audit lock now); the gate's recorded decision names VERSION_SUPERSEDED."""
    try:
        with conn.transaction():
            version, cancelled = cancel_superseded_work(conn, job_id, skip_locked=False)
    except psycopg.Error as exc:
        log.error("superseded analysis work could not be cancelled", extra={"job_id": job_id,
                                                                             "error": type(exc).__name__})
        return
    if cancelled:
        log.info("superseded analysis work cancelled", extra={"job_id": job_id, "efm_version": version,
                                                             "tasks": cancelled})


def read_admitted_model(admitted: AdmittedModel, conn=None) -> dict:
    """The model file of an admitted version, re-verified against its fingerprint at the moment of reading. Step 8
    stores it encrypted with the client's key, bound to its storage key (CLAUDE.md S3); it is opened here (harshan,
    step 4c). `conn`: the caller's connection, when the version row may not be committed yet (the engine locks a
    rebuilt model and reads it in the same tick); without it a fresh connection is opened."""
    from pg.analysis.input_gate.evidence import _read

    if conn is not None:
        return _read_admitted(admitted, conn, _read)
    with connect() as own:
        return _read_admitted(admitted, own, _read)


def _read_admitted(admitted: AdmittedModel, conn, _read) -> dict:
    row = conn.execute("SELECT client_id::text FROM efm_versions WHERE id = %s",
                       (admitted.efm_version_id,)).fetchone()
    if row is None:
        raise TivorError("changed", "VERSION_MOVED", "The locked model version is not on record.",
                         "Stop. Tell an admin: a locked model must never change.")
    raw, _ = _read(admitted.r2_key, conn, row[0])
    if raw is None:
        raise TivorError("changed", "VERSION_MOVED", "The locked model file is not in storage.",
                         "Stop. Tell an admin: a locked model must never change.")
    doc = contract.parse_strict(raw)
    if not isinstance(doc, dict) or contract.model_sha256(doc) != admitted.efm_sha256:
        raise TivorError("changed", "VERSION_MOVED", "The locked model file no longer matches the admitted version.",
                         "Stop. Tell an admin: a locked model must never change.")
    return doc
