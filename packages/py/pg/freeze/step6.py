"""Step 6 runner: freeze, the 20-record trace by a tester on the original files, gate G6 (04 §3 step 6).

Steps 6 and 8 never retry automatically (CLAUDE.md §9.2 item 47): a failure is a bug and escalates.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from pg.core import canonical
from pg.core.registry import settings
from pg.freeze import trace
from pg.freeze.store import FreezeError, freeze


def run_step6(job_dir: Path, *, job: dict, extractions: list[dict], trust: dict[str, str],
              originals: dict[str, Path], tester: Callable[[list[dict], dict[str, Path]], dict] = trace.standin_tester,
              registry_dir: Path | None = None) -> dict[str, Any]:
    out = job_dir / "step6"
    versions = sorted((out / "fact_store").glob("v*"), key=lambda p: int(p.name[1:])) if (out / "fact_store").exists() else []
    version = int(versions[-1].name[1:]) + 1 if versions else 1
    store = out / "fact_store" / f"v{version}"
    try:
        manifest = freeze(store, extractions, job_id=job["job_id"], trust=trust, version=version)
    except FreezeError as e:   # no retries at step 6: a refusal here is a bug for an admin (04 §2.4, §3.18)
        result = {"gate": "G6", "version": version, "status": "escalated", "passed": False, "problems": [str(e)],
                  "escalation": {"choices": ["report_bug", "refreeze"], "recommendation": None,
                                 "no_recommendation_text": "We don't have a recommendation for this one."}}
        out.mkdir(parents=True, exist_ok=True)
        canonical.write(out / "gate.json", result)
        return result
    size = int(settings(registry_dir)["freeze"]["trace_sample_size"])
    ids = trace.sample_ids(store, job["job_id"], size)
    task = {"task_id": f"T6-TRACE-V{version}", "kind": "freeze_test", "role_class": "tester", "model_tier": "standard",
            "prompt_id": "freeze_test", "prompt_version": "v1", "schema_id": "test_findings.v1",
            "route": ["page_image", "cells"], "route_forbidden": ["frozen_parquet"],
            "inputs": trace.task_inputs(store, ids, originals)}
    submission = tester(task["inputs"], originals)
    gate = trace.gate(store, submission, originals, ids)
    result = {"gate": "G6", "version": version, "status": "passed" if gate["passed"] else "escalated",
              "merkle_root": manifest["merkle_root"], **gate}
    if not gate["passed"]:
        result["escalation"] = {"choices": ["report_bug", "refreeze"], "recommendation": None,
                                "no_recommendation_text": "We don't have a recommendation for this one."}
    canonical.write(out / f"trace_task_v{version}.json", task)
    canonical.write(out / f"trace_submission_v{version}.json", submission)
    canonical.write(out / "gate.json", result)
    return result
