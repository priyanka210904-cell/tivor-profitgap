"""The 16 steps of a Tivor job, grouped into the 5 stages people see (01-PRODUCT.md §6).

Steps 6, 7 and 8 run for real (services/orchestrator/real_steps.py). Every other step is a placeholder: it does
nothing and is `skipped` (02 step_status_t), never `passed`, so no job looks checked or delivered because of it. Each owner gives their step a `runner` that calls into packages/py/pg/<package>/ and
returns "passed" only when the step's own check really passes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pg.analysis.input_gate import GateRequest, admit_now

STAGES = ["Intake and scope", "Read, verify and lock", "Build financial model", "Diagnose and produce", "Review and publish"]   # the 5 stages (owner, 2026-12-09)


@dataclass(frozen=True)
class Step:
    no: int
    name: str
    stage: str
    package: str  # where the real logic will live: packages/py/pg/<package>/
    owner: str
    runner: Callable[[dict], tuple[str, str]] | None = None   # the real step: returns (status, plain-words note)

    @property
    def real(self) -> bool:
        return self.runner is not None

    def run(self, job: dict) -> tuple[str, str]:
        """Returns the step status and a plain-words note for the screen."""
        if self.runner is None:
            return "skipped", PLACEHOLDER
        return self.runner(job)


PLACEHOLDER = "Not built yet, so this step was skipped: nothing was checked here."


def _step6(job: dict) -> tuple[str, str]:
    from services.orchestrator import real_steps
    return real_steps.run_step6(job)


def _step7(job: dict) -> tuple[str, str]:
    from services.orchestrator import real_steps
    return real_steps.run_step7(job)


def _step8(job: dict) -> tuple[str, str]:
    from services.orchestrator import real_steps
    return real_steps.run_step8(job)


@dataclass(frozen=True)
class AnalyseStep(Step):
    """Step 10 starts only on the exact locked model version the analysis input gate passes, run again now.
    The analysis itself is still a no-op. A gate that cannot decide raises; it never counts as a pass."""

    def run(self, job: dict) -> tuple[str, str]:
        if job.get("efm_version") is None:          # no locked model yet: analysis cannot start
            return "locked", "Waits for the numbers to be locked and checked."
        decision = admit_now(GateRequest(job["id"], job["efm_version"]), refusal_action="steps.run")
        if decision.admitted:
            return "passed", "The locked numbers were let in for analysis."
        if decision.status == "REVIEW":
            return "waiting_person", "Waits for a person to review the locked numbers."
        return "locked", "The locked numbers were not let in for analysis."


STEPS = [                                     # names and stages as reshaped (owner, 2026-12-08 / 2026-12-09)
    Step(0, "Start the job: 1 checklist", "Intake and scope", "checklist", "Dev 2"),
    Step(1, "Start the job: 2 files", "Intake and scope", "intake", "Dev 2"),
    Step(2, "Start the job: 3 scope", "Intake and scope", "scope", "Dev 4"),
    Step(3, "Read the file: 1 reading plan", "Read, verify and lock", "recipes", "Dev 1"),
    Step(4, "Read the file: 2 second reading", "Read, verify and lock", "parsers", "Dev 1"),
    Step(5, "Read the file: 3 proof", "Read, verify and lock", "checks", "Dev 1"),
    Step(6, "Lock the data", "Read, verify and lock", "freeze", "Dev 1", _step6),
    Step(7, "Label transactions", "Build financial model", "labels", "Dev 1", _step7),
    Step(8, "Compute: 1 both engines", "Build financial model", "compute_py", "Dev 1", _step8),
    Step(9, "Your questions", "Diagnose and produce", "questions", "Dev 4"),
    AnalyseStep(10, "Analyse", "Diagnose and produce", "analysis", "Dev 4"),
    Step(11, "Attack (red team)", "Diagnose and produce", "attack", "Dev 4"),
    Step(12, "Write", "Diagnose and produce", "render", "Dev 3"),
    Step(13, "Deliver: 1 final checks", "Review and publish", "final_checks", "Dev 3"),
    Step(14, "Deliver: 2 sign-off", "Review and publish", "signoff", "Dev 2"),
    Step(15, "Deliver: 3 publish", "Review and publish", "publish", "Dev 3"),
]
