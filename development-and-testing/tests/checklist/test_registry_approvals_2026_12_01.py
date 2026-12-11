"""Owner decision 2026-12-01 (registry-review-remaining-drafts-2026-12-01.md, decision 2): escalation_rules, models,
source_systems and diagnose/checks are approved; Gusto and ADP are named payroll systems in the step-0 checklist,
each asked for in two versions (the provider's Excel or CSV download and its PDF report). Synthetic sources only."""

from __future__ import annotations

import pytest
import yaml

from pg.checklist.build import checklist_rows
from pg.core.registry import ROOT

FILES = ("registry/escalation_rules.yaml", "registry/models.yaml", "registry/source_systems.yaml",
         "registry/checks.yaml")


@pytest.mark.parametrize("path", FILES)
def test_the_four_files_are_approved_by_the_owner(path):
    doc = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    assert (doc["status"], doc["approved_by"], doc["approved_at"]) == ("approved", "owner", "2026-12-01")


@pytest.mark.parametrize("system,name", [("gusto", "Gusto"), ("adp", "ADP")])
def test_gusto_and_adp_payroll_are_asked_for_in_two_versions(system, name):
    [row] = checklist_rows([{"id": "p1", "kind": "payroll", "system": system}])
    assert row["two_versions"]
    assert name in row["record"]
    assert (row["say_1"], row["say_2"]) == ("Excel or CSV download", "the payroll provider's PDF report")
