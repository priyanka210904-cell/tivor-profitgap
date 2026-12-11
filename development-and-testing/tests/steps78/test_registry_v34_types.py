"""Contract v34 (owner 2026-11-14): formulas may select the rows of the new business types (`fs`, `payment`,
`payroll`, `ageing`, with `section` for a statement and `age_band` for ageing), and the registry lint refuses any
formula that selects `gov` or `sefa` rows: those are records only and never enter a business metric."""

import shutil

import pytest
import yaml

from pg.compute.registry import RegistryError, load_metrics
from pg.core.registry import REGISTRY_DIR


def _with(tmp_path, formula: str, sources):
    reg = tmp_path / "registry"
    shutil.copytree(REGISTRY_DIR, reg)
    raw = yaml.safe_load((reg / "metrics.yaml").read_text(encoding="utf-8"))
    raw["metrics"].append({"id": "zz_probe", "display_name": "Probe", "definition": "A test metric.",
                           "includes": "rows the formula selects", "excludes": "every other row",
                           "sources_required": sources, "if_missing": "Not measurable.", "polarity": "neutral",
                           "type": "money", "display": "money_short", "formula": formula})
    (reg / "metrics.yaml").write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return load_metrics(reg)


@pytest.mark.parametrize("formula, sources", [
    ("sum(records where doc_type = fs and section = cash_flow)", ["financial_statements"]),
    ("sum(records where doc_type = payment and direction = out)", ["payment_register"]),
    ("sum(records where doc_type = payroll)", ["payroll_register"]),
    ("sum(records where doc_type = ageing and account_class = receivables and age_band = 'over-90')", ["ageing"])])
def test_a_formula_may_select_the_new_business_types(tmp_path, formula, sources):
    assert "zz_probe" in _with(tmp_path, formula, sources).metrics


@pytest.mark.parametrize("formula, sources", [
    ("sum(records where doc_type = gov)", ["government_tables"]), ("sum(records where doc_type = sefa)", ["sefa"])])
def test_a_formula_selecting_public_sector_records_is_refused(tmp_path, formula, sources):
    with pytest.raises(RegistryError):
        _with(tmp_path, formula, sources)
