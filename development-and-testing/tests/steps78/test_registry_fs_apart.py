"""Owner decision 2026-11-14 (audited statements vs P&L / balance sheet): no "which file counts" question at step 7;
instead the registry refuses any formula that reads audited-statement rows (`fs`) together with P&L (`pl`) or
balance-sheet (`bs`) rows, directly or through a metric it refers to, so the same year is never counted twice. Both
sources stay separate figures and neither is suppressed."""

import shutil

import pytest
import yaml

from pg.compute.registry import RegistryError, load_metrics
from pg.core.registry import REGISTRY_DIR


def _with(tmp_path, *metrics, tables=()):
    reg = tmp_path / "registry"
    shutil.copytree(REGISTRY_DIR, reg)
    raw = yaml.safe_load((reg / "metrics.yaml").read_text(encoding="utf-8"))
    for mid, formula, sources in metrics:
        raw["metrics"].append({"id": mid, "display_name": "Probe", "definition": "A test metric.",
                               "includes": "rows the formula selects", "excludes": "every other row",
                               "sources_required": sources, "if_missing": "Not measurable.", "polarity": "neutral",
                               "type": "money", "display": "money_short", "formula": formula})
    raw.setdefault("tables", []).extend(tables)
    (reg / "metrics.yaml").write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return load_metrics(reg)


FS_REV = ("zz_fs_rev", "sum(records where doc_type = fs and section = income_statement and direction = in)",
          ["financial_statements"])


def test_the_approved_registry_keeps_both_sources_as_separate_figures():
    reg = load_metrics()
    assert {"pl_income", "pl_net_result", "bs_total_assets"} <= set(reg.metrics)   # neither source suppressed


@pytest.mark.parametrize("metric", [
    FS_REV,
    ("zz_fs_assets", "sum(records where doc_type = fs and section = balance_sheet)", ["financial_statements"]),
    ("zz_pl", "sum(records where doc_type = pl and direction = in)", ["profit_and_loss"]),
    ("zz_fs_bank", "sum(records where doc_type in [fs, bank] and direction = in)",
     ["financial_statements", "bank_statement"]),
    ("zz_not_fs", "sum(records where doc_type != fs and doc_type in [pl, bank])", ["profit_and_loss"])])
def test_a_formula_reading_one_side_only_is_accepted(tmp_path, metric):
    assert metric[0] in _with(tmp_path, metric).metrics


@pytest.mark.parametrize("metric", [
    ("zz_mix", "sum(records where doc_type in [fs, pl])", ["financial_statements"]),
    ("zz_mix", "sum(records where doc_type = fs) - sum(records where doc_type = bs)", ["financial_statements"]),
    ("zz_mix", "sum(records where doc_type = fs or doc_type = pl)", ["financial_statements"]),
    ("zz_mix", "sum(records where direction = in)", ["bank_statement"]),           # no type filter: every type
    ("zz_mix", "sum(records where doc_type != bank)", ["bank_statement"]),
    ("zz_mix", "sum(records where doc_type = fs) + metric(pl_income)", ["financial_statements"]),   # by reference
    ("zz_mix", "sum(records where doc_type = fs)", ["financial_statements", "balance_sheet"])])     # by sources
def test_a_formula_reading_audited_statements_with_a_pl_or_balance_sheet_is_refused(tmp_path, metric):
    with pytest.raises(RegistryError, match="owner's approval"):
        _with(tmp_path, metric)


def test_a_metric_built_on_one_that_reads_audited_statements_is_refused_when_it_adds_a_pl(tmp_path):
    with pytest.raises(RegistryError, match="zz_sum"):
        _with(tmp_path, FS_REV, ("zz_sum", "metric(zz_fs_rev) + sum(records where doc_type = pl)", ["profit_and_loss"]))


def test_a_table_column_mixing_them_is_refused(tmp_path):
    table = {"id": "zz_table", "group_by": "category", "rows": "records where doc_type in [fs, pl]",
             "columns": [{"id": "total", "type": "money", "formula": "sum(records where direction = in)"}],
             "share_of": None, "sort": ["-total"], "limit": None}
    with pytest.raises(RegistryError, match="table zz_table.total: reads audited-statement rows"):
        _with(tmp_path, tables=[table])
