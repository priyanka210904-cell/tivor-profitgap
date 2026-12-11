"""The shared metric contract: formula grammar (04 §10.2a) and the registry lint (06 U-CMPT-03)."""

import shutil
from pathlib import Path

import pytest

from pg.compute.formula import FormulaError, parse, parse_rows
from pg.compute.registry import RegistryError, load_metrics
from pg.core.registry import REGISTRY_DIR


def test_registry_loads_in_dependency_order():
    reg = load_metrics()
    assert reg.status == "approved"      # owner decision 2026-11-14 (build/reports/owner-questions-step8-2026-11-14.md Q1)
    pos = {m: i for i, m in enumerate(reg.order)}
    assert pos["revenue_invoiced"] < pos["operating_margin"] < pos["margin_before_interest_pct"]
    assert pos["customer_collections"] < pos["after_interest_cash"]


def test_parse_examples_from_the_pack():
    ast = parse("sum(records where doc_type = bank and direction = out and category != contra_out)")
    assert ast["op"] == "agg" and ast["fn"] == "sum" and ast["where"]["op"] == "and"
    assert parse("metric(revenue_invoiced) - metric(operating_spend)")["op"] == "sub"
    r = parse("ratio(metric(raw_material_spend), metric(revenue_invoiced))")
    assert r == {"op": "func", "fn": "ratio", "args": [
        {"op": "metric", "id": "raw_material_spend", "key": None, "period": None},
        {"op": "metric", "id": "revenue_invoiced", "key": None, "period": None}]}
    assert parse("metric(category_out[salaries]@PREV)")["key"] == "salaries"
    assert parse_rows("records where doc_type in [bank, sales]")["op"] == "in"


@pytest.mark.parametrize("bad", ["sum(records doc_type = bank)", "metric(x", "ratio(metric(a))", "1 +", "foo(1)"])
def test_bad_formulas_are_refused(bad):
    with pytest.raises(FormulaError):
        parse(bad)


def _registry_with(tmp_path: Path, old: str, new: str) -> Path:
    for name in ("metrics.yaml", "labels.yaml", "settings.yaml"):
        shutil.copyfile(REGISTRY_DIR / name, tmp_path / name)
    text = (tmp_path / "metrics.yaml").read_text(encoding="utf-8")
    assert old in text
    (tmp_path / "metrics.yaml").write_text(text.replace(old, new, 1), encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("old,new,problem", [
    # R-038: "drawn minus repaid" may never be called debt
    # (debt_outstanding's formula is balance_owed() since contract v26, part B2)
    ('"balance_owed()"', '"metric(financing_in) - metric(financing_out)"', "debt"),
    # R-039: customer collections must count only matched receipts
    ('sum(records where doc_type = bank and direction = in and matched = invoice)',
     'sum(records where doc_type = bank and direction = in and category = customer_receipts)', "matched"),
    ('metric(financing_in) - metric(financing_out)', 'metric(financing_in) - metric(no_such_metric)', "unknown metric"),
    ('category = raw_material)', 'category = raw_materials)', "unknown value"),
    ('ratio(metric(operating_margin), metric(revenue_invoiced))', 'metric(operating_margin) / metric(revenue_invoiced)', "ratio("),
    # 04 §10.2 (owner 2026-10-27): every metric has includes, excludes and if_missing
    ('excludes: "every receipt not labelled tax refunds"', 'excludes: ""', "needs a non-empty 'excludes'"),
    ('if_missing: "Not measurable when sales invoiced or variable spend is not measurable for this period."',
     'if_missing: ""', "needs a non-empty 'if_missing'"),
])
def test_registry_lint_catches(tmp_path, old, new, problem):
    with pytest.raises(RegistryError) as e:
        load_metrics(_registry_with(tmp_path, old, new))
    assert any(problem in p for p in e.value.problems), e.value.problems


def test_cycles_are_refused(tmp_path):
    d = _registry_with(tmp_path, 'formula: "metric(money_in) - metric(financing_in) - metric(related_party_in)"',
                       'formula: "metric(trade_type_receipts)"')
    with pytest.raises(RegistryError) as e:
        load_metrics(d)
    assert any("cycle" in p for p in e.value.problems)


def test_yaml_values_never_become_floats():
    from pg.core.registry import settings
    s = settings()
    assert s["labels"]["money_threshold_share"] == "0.005"
    assert isinstance(s["matching"]["tolerance_share"], str)


def test_the_registry_says_who_approved_it_and_when():
    """C7 #31, §9.2 item 101: real client jobs run only on registry content the owner approved; the file names who and
    when, so the approval is traceable."""
    from pg.core.registry import load_yaml
    raw = load_yaml("metrics.yaml")
    assert raw["status"] == "approved" and raw["approved_by"] and str(raw["approved_at"]) == "2026-11-14"
