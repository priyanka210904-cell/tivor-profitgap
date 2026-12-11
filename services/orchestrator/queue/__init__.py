"""The AI task queue (03 §5, 02 §10): code posts tasks; a person's AI session claims one, holds it with a
15-minute lease kept alive by heartbeats, and submits. Nothing here calls an AI.

    from services.orchestrator.queue import post_task
    task_id = post_task(conn, job_id=..., step_no=4, kind="read_b", role_class="worker", ...)

Claiming (all 9 rules of 03 §5.4, one transaction, FOR UPDATE SKIP LOCKED, plus the analysis input gate run
again for analysis work) lives in `claim.py`;
heartbeat, release and expiry in `leases.py`.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

import yaml

from pg.analysis.input_gate import require_admitted, require_admitted_in_transaction
from pg.audit import holds_chain_lock
from pg.core.errors import TivorError

LEASE_MINUTES = 15                 # 03 §5.5 default (owner can change)
SETTINGS_REGISTRY = Path(__file__).resolve().parents[3] / "registry" / "settings.yaml"
MAX_ACTIVE_TASKS_PER_JOB = 64      # 03 §5.4 rule 9 (02 §3 limits table; JOB_BUSY)
DEFAULT_MAX_ATTEMPTS = 3           # 04 §2.4: 3 per step; steps 6 and 8 always 1
ONE_TRY_STEPS = {6, 8}
ANALYSIS_STEP = 10                 # 04 step 10 (Analyse): its work reads the locked model
ANALYSIS_KINDS = ("analyse", "analyse_blind")


def is_analysis_work(step_no: int, kind: str, sub_step: str | None) -> bool:
    """Work that reads the locked model: any analyse task, and step-10 job-level work. Posting and claiming both
    use this one rule, so the gate guards the same work at both points."""
    return kind in ANALYSIS_KINDS or (step_no == ANALYSIS_STEP and sub_step is None)


@lru_cache(maxsize=1)
def _registry_defaults() -> dict[str, Any]:
    rows = yaml.safe_load(SETTINGS_REGISTRY.read_text(encoding="utf-8"))
    return {r["key"]: r["default"] for r in rows}


def person_rule(snapshot: dict[str, Any] | None) -> tuple[str, int]:
    """(`person_rule`, `other_person_first_minutes`) for a job (03 §6.3, D-49). Both rows are `snapshot`
    rows of 02 §5.6: read from jobs.settings_snapshot, with the registry default when the snapshot has none."""
    snapshot, defaults = snapshot or {}, _registry_defaults()
    rule = snapshot.get("person_rule", defaults["person_rule"])
    if rule not in ("prefer", "require"):
        raise ValueError(f"person_rule {rule!r} is not prefer or require")
    minutes = int(str(snapshot.get("other_person_first_minutes", defaults["other_person_first_minutes"])))
    if not 0 <= minutes <= 120:
        raise ValueError(f"other_person_first_minutes {minutes} is outside 0-120")
    return rule, minutes


def _admit_analysis(conn, job_id: str, step_no: int, efm_version: int | None) -> None:
    """Analysis work is queued only for the exact model version the analysis input gate passes, run again
    now for this post (pg.analysis.input_gate). REVIEW or FAIL raises REFUSED_STAGE_LOCKED; nothing is queued.

    The decision is committed on its own, so a refusal stays on record, unless this transaction has already
    written to the audit log (the job engine's tick): then it is decided inside this transaction, together with
    the post."""
    if step_no != ANALYSIS_STEP:
        raise TivorError("invalid", "SCHEMA", "Analysis work belongs to step 10.", "Post it with step_no=10.")
    if efm_version is None:
        raise TivorError("invalid", "SCHEMA", "Analysis work needs the exact locked model version it will read.",
                         "Pass efm_version.")
    if holds_chain_lock(conn):
        require_admitted_in_transaction(conn, job_id, efm_version, purpose="task.post")
    else:
        require_admitted(conn, job_id, efm_version, purpose="task.post")


def _job_step(conn, job_id: str, client_id: str, step_no: int, sub_step: str | None, file_id: str | None) -> str:
    row = conn.execute(
        """SELECT id FROM job_steps WHERE job_id = %s AND step_no = %s
             AND sub_step IS NOT DISTINCT FROM %s AND file_id IS NOT DISTINCT FROM %s AND area_key IS NULL""",
        (job_id, step_no, sub_step, file_id),
    ).fetchone()
    if row:
        return row[0]
    max_attempts = 1 if step_no in ONE_TRY_STEPS else DEFAULT_MAX_ATTEMPTS
    return conn.execute(
        """INSERT INTO job_steps (job_id, client_id, step_no, sub_step, file_id, status, max_attempts)
           VALUES (%s, %s, %s, %s, %s, 'working', %s) RETURNING id""",
        (job_id, client_id, step_no, sub_step, file_id, max_attempts),
    ).fetchone()[0]


def post_task(conn, *, job_id: str, step_no: int, kind: str, role_class: str, input_slice_ids: Sequence[str],
              prompt_id: str, prompt_version: str, schema_id: str, schema_version: str, model_tier: str,
              priority: int, vendor_required: str | None = None, sub_step: str | None = None,
              file_id: str | None = None, independence_group: str | None = None,
              differ_session_from: Sequence[str] = (), prefer_other_person_from: Sequence[str] = (),
              route_required: Sequence[str] = (), route_forbidden: Sequence[str] = (),
              chain_owner: str | None = None, parent_task_id: str | None = None,
              efm_version: int | None = None) -> str:
    """Put one piece of AI work on the queue. Returns the task id.

    vendor_required defaults to the job's AI (D-13). A non-empty prefer_other_person_from opens the
    "other person first" window (03 §6.3): `other_person_first_minutes` long under `person_rule = prefer`,
    never ending under `require` (only a different person may claim; AI-14). Step-10 work (and any analyse task) needs `efm_version` and a
    pass from the analysis input gate for that exact version.
    """
    job = conn.execute("SELECT client_id, ai_vendor::text, settings_snapshot FROM jobs WHERE id = %s",
                       (job_id,)).fetchone()
    if job is None:
        raise ValueError(f"no job {job_id}")
    if is_analysis_work(step_no, kind, sub_step):
        _admit_analysis(conn, job_id, step_no, efm_version)
    client_id, job_ai, snapshot = job
    rule, window_minutes = person_rule(snapshot)
    vendor = vendor_required or job_ai
    if vendor is None:
        raise ValueError("the job has no AI yet; pass vendor_required")
    step_id = _job_step(conn, job_id, client_id, step_no, sub_step, file_id)
    return str(conn.execute(
        """INSERT INTO tasks (job_id, client_id, job_step_id, step_no, kind, role_class, vendor_required,
                              independence_group, route_required, route_forbidden, differ_session_from,
                              prefer_other_person_from, input_slice_ids, prompt_id, prompt_version, schema_id,
                              schema_version, model_tier, priority, chain_owner, parent_task_id, efm_version,
                              person_exclusive_until)
           VALUES (%s, %s, %s, %s, %s, %s, %s::vendor_t, %s, %s::route_t[], %s::route_t[], %s::uuid[],
                   %s::uuid[], %s::uuid[], %s, %s, %s, %s, %s::model_tier_t, %s, %s, %s, %s,
                   CASE WHEN cardinality(%s::uuid[]) = 0 THEN NULL
                        WHEN %s THEN 'infinity'::timestamptz
                        ELSE now() + make_interval(mins => %s) END)
           RETURNING id""",
        (job_id, client_id, step_id, step_no, kind, role_class, vendor, independence_group,
         list(route_required), list(route_forbidden), list(differ_session_from), list(prefer_other_person_from),
         list(input_slice_ids), prompt_id, prompt_version, schema_id, schema_version, model_tier, priority,
         chain_owner, parent_task_id, efm_version, list(prefer_other_person_from), rule == "require",
         window_minutes),
    ).fetchone()[0])
