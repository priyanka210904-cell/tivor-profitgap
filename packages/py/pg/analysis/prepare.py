"""The Prepare phase (Tasks 1-3) in one call, for one exact locked model version:

    LOCKED MODEL -> Task 1 analysis input gate -> (PASS only) Task 2 financial metrics -> Task 3 three-year comparison

    from pg.analysis.prepare import run_prepare
    result = run_prepare(job_id, efm_version)            # PrepareResult; result.to_dict() -> "prepare_phase.v1"
    python -m pg.analysis.prepare <job_id> <efm_version> [out.json]

Nothing here re-implements a task. `calculate_metrics` runs the gate itself (it cannot be skipped), calculates from
the admitted version and stores the run, committed in its own transaction; `compare_periods` then reads exactly
that run. Outcomes:

    completed        the gate passed, metrics were calculated and stored, the years were compared
    stopped_at_gate  the gate said REVIEW or FAIL: no metrics, no comparison (the decision and refusal are recorded)
    could_not_run    a task raised (version moved, bad request, database or storage error): nothing downstream ran

The gate has no BLOCKED status (its contract is PASS / REVIEW / FAIL); a gate that cannot decide raises INTERNAL,
which ends here as could_not_run and is never treated as a pass.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Any

from pg.analysis import financial_metrics as fm
from pg.analysis import three_year_comparison as t3
from pg.analysis.input_gate import GATE_KEY, CODE, GateActor
from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.db.queries import analysis_input_gate as gate_q

SCHEMA = "prepare_phase.v1"
COMPLETED, STOPPED_AT_GATE, COULD_NOT_RUN = "completed", "stopped_at_gate", "could_not_run"


@dataclass(frozen=True)
class PrepareResult:
    job_id: str
    efm_version: int
    outcome: str
    gate: dict[str, Any] = field(default_factory=dict)         # Task 1: the recorded decision used (or refused)
    metrics: fm.MetricRun | None = None                         # Task 2: the stored run
    comparison: t3.PeriodComparison | None = None               # Task 3: the comparison of that run
    error: dict[str, Any] | None = None                         # where and why the phase stopped, if it did

    def to_dict(self) -> dict[str, Any]:
        m = self.metrics
        counts: dict[str, int] = {}
        for r in (m.results if m else ()):
            counts[r.calculation_status] = counts.get(r.calculation_status, 0) + 1
        return {
            "schema": SCHEMA, "job_id": self.job_id, "efm_version": self.efm_version, "outcome": self.outcome,
            "task1_gate": self.gate,
            "task2_metrics": None if m is None else {
                "run_id": m.run_id, "efm_version_id": m.efm_version_id, "efm_sha256": m.efm_sha256,
                "gate_result_id": m.gate_result_id, "engine_version": m.engine_version,
                "definitions_source": m.definitions_source, "definitions_sha256": m.definitions_sha256,
                "result_sha256": m.result_sha256, "reused": m.reused, "counts": counts,
                "results": [r.to_row() for r in m.results]},
            "task3_comparison": None if self.comparison is None else self.comparison.to_dict(),
            "error": self.error,
        }


def _gate_record(conn, job_id: str) -> dict[str, Any]:
    """The gate's latest recorded decision for the job: what Task 2 was admitted (or refused) on."""
    row = gate_q.latest_decision(conn, job_id, GATE_KEY)
    if row is None:
        return {}
    checks = row["checks"] or []
    return {"gate_result_id": row["gate_result_id"], "attempt": row["attempt"], "status": row["outcome"].upper(),
            "efm_version_id": row["efm_version_id"], "checks_total": len(checks),
            "checks_passed": sum(1 for c in checks if c.get("status") == "pass"),
            "not_passed": [{k: c.get(k) for k in ("check_id", "status", "reason_code", "explanation")}
                           for c in checks if c.get("status") != "pass"]}


def _error(stage: str, err: TivorError) -> dict[str, Any]:
    return {"stage": stage, "code": err.code, "reason": err.reason, "message": err.message, "fix": err.fix,
            "retryable": err.retryable, "details": getattr(err, "details", None)}


def run_prepare(job_id: str, efm_version: int, *, metric_ids: list[str] | None = None,
                actor: GateActor = CODE) -> PrepareResult:
    """Run Tasks 1-3 for one exact model version. Each task commits on its own; a stop leaves no later output."""
    try:
        with connect() as conn:
            run = fm.calculate_metrics(conn, job_id, efm_version, metric_ids=metric_ids, actor=actor)
    except TivorError as err:
        with connect() as conn:
            gate = _gate_record(conn, job_id)
        outcome = STOPPED_AT_GATE if err.reason == "REFUSED_STAGE_LOCKED" else COULD_NOT_RUN
        return PrepareResult(job_id, efm_version, outcome, gate=gate, error=_error("task1_task2", err))

    with connect() as conn:
        gate = _gate_record(conn, job_id)
    if gate.get("gate_result_id") != run.gate_result_id or gate.get("status") != "PASS":
        # a newer decision was recorded between Task 2 and now: report the one Task 2 was admitted on
        gate = {**gate, "note": "A newer gate decision exists; Task 2 used gate_result_id " + run.gate_result_id}
    try:
        with connect() as conn:
            comparison = t3.compare_periods(conn, run.run_id)
    except TivorError as err:
        return PrepareResult(job_id, efm_version, COULD_NOT_RUN, gate=gate, metrics=run, error=_error("task3", err))
    return PrepareResult(job_id, efm_version, COMPLETED, gate=gate, metrics=run, comparison=comparison)


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print("usage: python -m pg.analysis.prepare <job_id> <efm_version> [out.json]")
        return 2
    result = run_prepare(argv[0], int(argv[1]))
    body = json.dumps(result.to_dict(), indent=1, default=str, ensure_ascii=False)
    if len(argv) == 3:
        with open(argv[2], "w", encoding="utf-8") as f:
            f.write(body)
    d = result.to_dict()
    print(f"outcome: {result.outcome}   gate: {d['task1_gate'].get('status')}")
    if d["task2_metrics"]:
        print(f"task 2: {d['task2_metrics']['counts']}")
    if d["task3_comparison"]:
        rows = d["task3_comparison"]["rows"]
        print(f"task 3: {sum(r['status'] == 'calculated' for r in rows)} of {len(rows)} changes calculated")
    if result.error:
        print(f"stopped at {result.error['stage']}: {result.error['reason']}: {result.error['message']}")
    return 0 if result.outcome == COMPLETED else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
