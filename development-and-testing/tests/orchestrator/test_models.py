"""Model tiers are configuration, not code (CLAUDE.md W12; 03 §10.3; R-070, R-071): registry/models.yaml holds the
three tiers per vendor and the task kind -> tier map of the 03 §10.4 brief catalogue; the engine takes every posted
task's tier from it. No database needed."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from services.orchestrator import engine, models

ROOT = Path(__file__).resolve().parents[3]

# 03 §10.4 "Class" column (the independent truth for this test), plus §10.3 for forecast_write / forecast_test.
CATALOGUE = {
    "checklist_email": "light", "checklist_test": "standard", "intake_test": "light", "scope": "judgment",
    "scope_blind": "judgment", "recipe": "judgment", "recipe_test": "standard", "read_b": "standard",
    "extraction_test": "standard", "resolve_third": "standard", "diagnose": "judgment", "freeze_test": "standard",
    "label_vote_1": "standard", "label_vote_2": "standard", "label_vote_3": "standard", "label_test": "standard",
    "compute_test": "standard", "questions_write": "standard", "questions_test": "standard", "analyse": "judgment",
    "analyse_blind": "judgment", "radar": "judgment", "radar_test": "standard", "design_solution": "judgment",
    "solution_test": "standard", "build_spec": "standard", "forecast_write": "judgment",
    "forecast_test": "standard", "attack_story": "judgment", "attack_claims": "judgment",
    "analyst_reply": "judgment", "write_playbook": "judgment", "write_panel": "judgment", "write_test": "standard",
    "compose_dashboard": "judgment", "dashboard_test": "standard", "final_visual_test": "standard",
    "ship_email": "light", "ship_test": "standard", "followup_plan": "standard",
}
STEP_FILES = ["scope_step.py", "recipe_step.py", "read_step.py", "gate_step.py", "prescribe/radar_step.py",
              "prescribe/solutions_step.py", "prescribe/forecast_step.py"]


def test_file_has_three_tiers_per_vendor_and_is_owner_approved():
    reg = models.registry()
    assert (reg["status"], reg["approved_by"], reg["approved_at"]) == ("approved", "owner", "2026-12-01")   # owner
    assert set(reg["tiers"]) == {"judgment", "standard", "light"}
    for tier in reg["tiers"].values():
        assert set(tier) == {"claude", "chatgpt"} and all(tier.values())
    assert models.model_name("judgment", "claude").startswith("Opus 5.5")


@pytest.mark.parametrize("kind,tier", sorted(CATALOGUE.items()))
def test_every_catalogue_kind_has_its_tier_from_the_file(kind, tier):
    assert models.tier_for(kind) == tier


def test_unknown_kind_is_refused():
    with pytest.raises(ValueError, match="no model tier"):
        models.tier_for("read_a")


def test_step_definitions_type_no_tier():
    for name in STEP_FILES:
        tree = ast.parse((ROOT / "services" / "orchestrator" / name).read_text(encoding="utf-8"))
        typed = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.keyword) and n.arg == "model_tier"]
        typed += [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Dict)
                  for k in n.keys if isinstance(k, ast.Constant) and k.value == "model_tier"]
        assert not typed, f"{name} types a model tier at lines {typed}"


def _post_specs(monkeypatch, specs):
    seen = []
    monkeypatch.setattr(engine, "post_task", lambda conn, **kw: seen.append(kw) or f"t{len(seen)}")
    engine._post(None, {"id": "job"}, {"key": "2"}, specs)
    return seen


def test_engine_posts_every_task_with_the_tier_from_the_file(monkeypatch):
    seen = _post_specs(monkeypatch, [dict(kind="scope"), dict(kind="scope_blind"), dict(kind="radar_test")])
    assert [s["model_tier"] for s in seen] == ["judgment", "judgment", "standard"]


def test_engine_refuses_an_unknown_kind_or_a_typed_tier_that_differs(monkeypatch):
    with pytest.raises(ValueError):
        _post_specs(monkeypatch, [dict(kind="no_such_kind")])
    with pytest.raises(ValueError, match="registry/models.yaml"):
        _post_specs(monkeypatch, [dict(kind="scope", model_tier="light")])
