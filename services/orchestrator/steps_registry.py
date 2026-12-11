"""The step definitions the engine runs (02 §9.3). Each step owner adds theirs here as it is built; a step
not listed stays `ready` and the engine reports it as "not built yet" (never passed by default). The Prescribe
sub-steps 10a, 10b and 10c are registered as skeletons: they wait "blocked" and name what is missing. Steps 9 (questions to the
person), 11 (red team) and 12 (the writer) run on Postgres (kamal/steps-9-15, 2026-11-03). Step 13 (final checks
for the playbook) is registered by Task G; it opens only after 12b (Priyanka's step 12b, taken alone on 2026-11-24)."""

from __future__ import annotations

from services.orchestrator.analyse_step import AnalyseStep
from services.orchestrator.attack_step import AttackStep
from services.orchestrator.checklist_step import ChecklistStep
from services.orchestrator.dashboard_step import DashboardStep
from services.orchestrator.final_step import FinalCheckStep
from services.orchestrator.intake_step import IntakeStep
from services.orchestrator.prescribe.forecast_step import ForecastStep
from services.orchestrator.prescribe.radar_step import RadarStep
from services.orchestrator.prescribe.solutions_step import SolutionsStep
from services.orchestrator.questions_step import QuestionsStep
from services.orchestrator.gate_step import GateStep
from services.orchestrator.read_step import ReadStep
from services.orchestrator.recipe_step import RecipeStep
from services.orchestrator.scope_step import ScopeStep
from services.orchestrator.signoff_step import SignoffStep
from services.orchestrator.ship_step import ShipStep
from services.orchestrator.freeze_step import FreezeStep
from services.orchestrator.steps78 import ComputeStep, LabelStep
from services.orchestrator.steps8a import MatchReviewStep
from services.orchestrator.write_step import WriteStep

STEP_DEFS: dict = {"0": ChecklistStep(), "1": IntakeStep(),                       # 0-1: before the clock
                   "2": ScopeStep(), "3": RecipeStep(), "4": ReadStep(), "5": GateStep(),
                   "6": FreezeStep(), "7": LabelStep(), "8": ComputeStep(),   # 6: freeze_step.py; 7-8: harshan (steps78.py)
                   "8a": MatchReviewStep(), "9": QuestionsStep(), "10": AnalyseStep(),            # 8a: harshan (steps8a.py)
                   "11": AttackStep(), "12": WriteStep(), "12b": DashboardStep(),       # 9, 11: Postgres ports
                   "13": FinalCheckStep(), "14": SignoffStep(),                        # 13: final checks; 14: sign-off
                   "10a": RadarStep(), "10b": SolutionsStep(), "10c": ForecastStep(),   # kamal/prescribe
                   "15": ShipStep()}                                                    # 15: ship_step.py
