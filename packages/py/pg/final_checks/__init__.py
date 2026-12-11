"""Step 13 (Analysing stage), the code half of "Final checks" (04 step 13, §15; build/modules/step-13-final-checks.md).

    from pg.final_checks import load_bundle, run_all, summary
    bundle = load_bundle(conn, job_id, version)       # what steps 12 and 12b stored, the locked model, the job's rows
    results, render_map = run_all(bundle)              # every §15 code check, one result each (or per part)
    summary(results)                                   # {"passed": [...], "failed": [...], "not_run": [...]}

Each result: {check_id, pass (True / False / None), status (passed / failed / not_run), note, section?, send_to?}.
`pass` is None and status `not_run` when the check's input cannot be made where the step runs (no DOCX or PDF
without pandoc / WeasyPrint, no dashboard before step 12b builds one, no headless browser): never a pass. Step 13
(services/orchestrator/final_step.py) lists those for the reviewer (sign-off group 8, `signoff_group8`) or
holds, by the job's `unverified_policy`.

S-2 (assumptions stated as facts) and S-3 (vague nouns) are the visual tester's and the step-12 tester's checks,
not code's; the vague-noun lint already runs in step 12's gate.
"""

from __future__ import annotations

from pg.final_checks.checks import PLAYBOOK_CHECKS, RenderMap, render_map, run_all
from pg.final_checks.core import FAILED, NOT_RUN, PASSED, Bundle, Dashboard, bad, not_run, ok
from pg.final_checks.load import load_bundle
from pg.final_checks.signoff import FOR_REVIEWER, signoff_group8


def summary(results: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {PASSED: [], FAILED: [], NOT_RUN: []}
    for r in results:
        out.setdefault(r["status"], []).append(r["check_id"])
    return out


__all__ = ["Bundle", "Dashboard", "RenderMap", "PLAYBOOK_CHECKS", "PASSED", "FAILED", "NOT_RUN", "FOR_REVIEWER",
           "bad", "not_run", "ok", "load_bundle", "render_map", "run_all", "signoff_group8", "summary"]
