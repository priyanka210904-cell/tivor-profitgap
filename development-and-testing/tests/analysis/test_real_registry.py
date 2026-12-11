"""Tests use the real metric registry (Task G3): tests/registry_copy.py, its drift check, the worlds' ids, and the
gate's reading of registry aliases and table rows (04 §10.2 keyed ids)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests import registry_copy as RC
from tests.analysis import model_builder as mb
from tests.analysis import step10_world as sw

TESTS = Path(__file__).resolve().parents[1]
# Negative tests of registry handling: they point the gate at an absent or draft registry on purpose.
NEGATIVE = {"analysis/test_prepare_e2e.py": 2, "analysis/test_prepare_live_fixture.py": 2,
            "analysis/test_release_for_analysis_api.py": 1}


def test_the_copy_is_the_real_registry_with_only_its_status_line_changed(tmp_path):
    path = RC.approved_copy(tmp_path)
    RC.check_drift(path)
    text = path.read_text(encoding="utf-8")
    assert "\nstatus: approved\n" in text
    path.write_text(text.replace("id: money_in\n", "id: money_in_made_up\n", 1), encoding="utf-8")
    with pytest.raises(AssertionError, match="drifted"):
        RC.check_drift(path)


def test_the_shared_worlds_use_only_real_registry_ids():
    assert RC.unregistered(mb.METRIC_IDS) == []
    assert RC.unregistered(sw.ALL_IDS) == []
    assert RC.unregistered({m["id"] for m in sw.step10_doc()["metrics"]}) == []


def test_the_gate_reads_aliases_and_table_rows_and_refuses_the_rest():
    from pg.analysis.input_gate import evidence

    known = RC.registry_ids()
    assert evidence.is_registered("category_out[rent]", known)                 # a labels category of a table row
    assert not evidence.is_registered("category_out[made_up]", known)          # not a labels category
    assert evidence.is_registered("units_sold_by_type[container]", known)      # 04 §10.2's own example
    assert evidence.is_registered("operating_net", known)                      # registry alias of operating_margin
    assert not evidence.is_registered("spend[rent]", known)
    assert not evidence.is_registered("adr", known)                            # still blocked (metrics_needed)


def test_no_test_writes_a_registry_of_its_own():
    found = {}
    for f in TESTS.rglob("*.py"):
        if "__pycache__" in f.parts or f.name in ("registry_copy.py", Path(__file__).name):
            continue
        src = f.read_text(encoding="utf-8")
        rel = f.relative_to(TESTS).as_posix()
        assert not re.search(r"status: approved\\n\s*metrics:", src), f"{rel} writes an approved registry of its own"
        n = len(re.findall(r'setattr\(evidence, "METRICS_REGISTRY"', src))
        if n:
            found[rel] = n
    assert found == NEGATIVE


def test_draft_definitions_are_registered_but_never_computed_by_step_8():
    """`draft_metrics` holds the definitions the owner approved on 2026-11-24. The gate and
    O2 accept their ids; step 8's loader (`metrics:` only) does not compute them; blocked ids stay out."""
    import yaml

    from pg.compute.formula import parse, walk
    from pg.compute.registry import _check_ast, load_metrics
    from pg.labels.registry import load_labels

    data = yaml.safe_load(RC.REAL.read_text(encoding="utf-8"))
    drafts = {m["id"]: m for m in data["draft_metrics"]}
    # cogs, gross_profit, gross_margin_pct, cogs_pct_of_revenue, cash_buffer_days and operating_expenses went live on
    # 2026-12-01 (task D3, build/registry-drafts/key_numbers.yaml)
    assert set(drafts) == {
        "revenue_growth_pct", "ebitda", "ebitda_margin_pct", "ebit", "ebit_margin_pct", "pat", "pat_margin_pct",
        "depreciation_amortisation", "interest_expense", "income_tax", "profit_before_tax", "interest_coverage_ebit",
        "borrowing_rate", "late_payment_cost", "bad_debts"}
    assert all(m["status"] == "approved" for m in drafts.values()) and data["status"] == "approved"
    source = yaml.safe_load(Path(RC.ROOT, "build", "registry-drafts", "metrics.yaml").read_text(encoding="utf-8"))
    task2 = {m["id"]: m for m in source["metrics"]}
    # Task 2 holds the same text (it has no cover_ratio, days_in_period or facts in its grammar)
    for mid in set(drafts) - {"borrowing_rate", "late_payment_cost"}:
        want = {k: v for k, v in drafts[mid].items() if k not in ("draft_status", "blocked_on")}
        want["status"] = drafts[mid]["draft_status"]
        # the registry writes the display in the live form (owner, 2026-11-25), Task 2 as a group; same content
        flat = {k: want.pop(f"display_{k}") for k in ("precision", "sign") if f"display_{k}" in want}
        want["display"] = {"format": want["display"], **flat}
        if "formula" in want:
            want["formula"] = want["formula"].replace("cover_ratio(", "ratio(")
        assert task2[mid] == want, mid

    real, labels = load_metrics().metrics, load_labels()
    for mid in ("pl_income", "pl_net_result"):
        assert task2[mid]["record_formula"] == next(m["formula"] for m in data["metrics"] if m["id"] == mid)
    known, classes_read, problems = set(real) | set(drafts), {}, []
    known |= set(data.get("aliases") or {})
    for mid, m in drafts.items():
        for f in ("display_name", "type", "definition", "includes", "excludes", "sources_required", "if_missing",
                  "polarity"):
            assert m.get(f), (mid, f)
        assert m["type"] not in ("pct", "ratio") or m.get("base"), mid
        assert m["type"] != "money" or m.get("tax_basis"), mid
        texts = [m[k] for k in ("formula", "record_formula", "computation") if m.get(k)]
        assert len(texts) == 1, mid
        if m.get("computation"):
            assert mid == "late_payment_cost" and m["blocked_on"]
            continue
        ast = parse(texts[0])                                    # the grammar step 8 uses accepts it
        _check_ast(ast, mid, known, labels, problems)
        assert not any(n.get("field") == "category" for n in walk(ast)), f"{mid}: P&L rows have no category"
        classes_read[mid] = {n["value"] for n in walk(ast) if n.get("field") == "account_class"}
    assert problems == []
    assert {k: v for k, v in classes_read.items() if v} == {
        "interest_expense": {"finance_costs"}, "income_tax": {"tax_expense"},
        "depreciation_amortisation": {"depreciation_amortisation"}, "bad_debts": {"bad_debts"}}
    for mid, v in classes_read.items():
        assert not v or drafts[mid]["blocked_on"], mid           # no class on P&L rows yet: not measurable, never zero
    # P&L figures rest on the P&L alone, and the owner's answers are in the text
    for mid in set(drafts) - {"revenue_growth_pct", "borrowing_rate", "late_payment_cost"}:
        assert drafts[mid]["sources_required"] == ["profit_and_loss"], mid
    assert drafts["ebit"]["formula"] == "metric(profit_before_tax) + metric(interest_expense)"
    assert "includes other income" in drafts["ebit"]["definition"]
    assert drafts["borrowing_rate"]["type"] == "pct" and "percent a year" in drafts["borrowing_rate"]["definition"]
    assert next(m for m in data["metrics"] if m["id"] == "cash_buffer_days")["formula"] == (
        "ratio(metric(closing_cash) * whole_period_days(bank_statement), metric(money_out))")
    assert RC.unregistered(drafts) == []
    blocked = {n["id"] for n in data["metrics_needed"] if n.get("status") == "blocked"}
    assert not blocked & set(drafts)
    assert not set(drafts) & set(real)


def test_the_render_world_uses_only_real_registry_ids_and_definitions():
    """Task G4: tests/render/render_world.py names real ids only and takes their definitions from the registry."""
    from pg.render.placeholders import registry_metric_defs

    from tests.render import render_world as rw

    real = registry_metric_defs()
    for model in (rw.us_model(), rw.in_model()):
        assert RC.unregistered({m["id"] for m in model["metrics"]}) == []
        for m in model["metrics"]:
            assert m["type"] == real[m["id"]]["type"], m["id"]
    assert rw.METRIC_DEFS == {k: real[k] for k in rw.WORLD_IDS}
