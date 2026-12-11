"""The draft metric registry (build/registry-drafts/metrics.yaml) against the spec itself: every metric id named in
04 §10.2's tables is defined (or deliberately left out with a reason), and every definition carries the fields 04
§10.2 requires. The spec file is the independent truth here, read as text. No database.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from pg.analysis import financial_metrics as fm
from pg.analysis.input_gate import contract

ROOT = Path(__file__).resolve().parents[3]
SPEC = (ROOT / "build" / "04-PIPELINE.md").read_text(encoding="utf-8")
DRAFT = yaml.safe_load(fm.DRAFT_FILE.read_text(encoding="utf-8"))
DEFINED = {m["id"]: m for m in DRAFT["metrics"]}
NOT_ADDED = {m["id"]: m["reason"] for m in DRAFT.get("not_added", [])}
DOC_FIELDS = ("definition", "includes", "excludes", "sources_required", "if_missing", "polarity", "source")


def _table(heading: str, until: str) -> str:
    start = SPEC.index(heading)
    return SPEC[start:SPEC.index(until, start)]


def _ids_in_first_column(table: str) -> set[str]:
    """`money_in` / `money_out`, `related_party_in` / `_out` / `_net`, `category_out[*]`, `category_out[salaries]`."""
    ids: set[str] = set()
    for line in table.splitlines():
        if not line.startswith("| `"):
            continue
        first = line.split("|")[1]
        stem = None
        for token in re.findall(r"`([^`]+)`", first):
            token = re.sub(r"\[[^\]]*\]$", "", token)            # keyed family: category_out[*] -> category_out
            if token.startswith("_") and stem:                    # `related_party_in` / `_out` -> related_party_out
                token = stem + token
            stem = token.rsplit("_", 1)[0]
            ids.add(token)
    return ids


STARTER = _ids_in_first_column(_table("Starter set (must exist in v1)", "**Fields every metric has"))
WHATS_COMING = _ids_in_first_column(_table("**Metric ids added by \"What's coming\"", "Forecasts are EFM objects"))
TO_ADD = _ids_in_first_column(_table("**Metrics to add (E2E C2, ND-04)**", "**Registry lint (E2E C2).**"))
LIVE_ONLY = set(re.findall(r"`([a-z_0-9]+_(?:w|m3))`", SPEC[SPEC.index("**Live only**"):SPEC.index("**Live only**") + 400]))
# 04 §10.2 lists one table under the same id as the per-category figures (`category_out` (table)).
RENAMED = {"category_out": "category_out_table"}


def test_the_spec_tables_were_read():
    assert {"money_in", "money_out", "related_party_out", "related_party_net", "interest_cover", "category_out",
            "margin_ladder"} <= STARTER and len(STARTER) >= 50
    assert WHATS_COMING == {"cash_available", "party_days_to_pay", "payables_due", "fixed_monthly", "loan_monthly",
                            "daily_sales_party", "breakeven_margin_pct"}
    assert {"duplicate_payment_amount", "cash_runway_months", "credit_tranches_overdue"} <= TO_ADD
    assert LIVE_ONLY == {"cash_closing_w", "credit_headroom_w", "customer_collections_w", "supplier_payments_w",
                         "stock_usage_w", "top_customer_share_m3"}


@pytest.mark.parametrize("metric_id", sorted(STARTER | WHATS_COMING | TO_ADD | LIVE_ONLY))
def test_every_metric_the_spec_names_is_defined_or_left_out_with_a_reason(metric_id):
    assert metric_id in DEFINED or metric_id in NOT_ADDED, f"{metric_id} is named in 04 §10.2 but not defined"
    if metric_id in RENAMED:
        assert RENAMED[metric_id] in DEFINED


def test_left_out_ids_say_why_and_are_not_also_defined():
    assert NOT_ADDED and all(len(reason) > 20 for reason in NOT_ADDED.values())
    assert not set(NOT_ADDED) & set(DEFINED)


@pytest.mark.parametrize("metric_id", sorted(DEFINED))
def test_every_definition_carries_the_fields_of_04_10_2(metric_id):
    m = DEFINED[metric_id]
    for f in DOC_FIELDS:
        assert m.get(f) not in (None, "", []), f"{metric_id} has no {f}"
    assert m["polarity"] in ("up_good", "up_bad", "neutral")
    assert isinstance(m["sources_required"], list)
    assert m["type"] in contract.METRIC_TYPES
    assert m.get("display", {}).get("format")
    if m["type"] == "money":
        assert m.get("tax_basis") in ("excl_tax", "incl_tax", "not_applicable", "undeclared")


@pytest.mark.parametrize("metric_id", sorted(DEFINED))
def test_every_definition_says_how_it_is_computed(metric_id):
    m = DEFINED[metric_id]
    if m["status"] == "model":                     # step 8 computes it: a record formula, or words where the grammar
        assert bool(m.get("record_formula")) != bool(m.get("computation"))   # cannot say it
        assert not m.get("formula")
    else:                                          # Task 2 re-evaluates it over other metrics
        assert m["status"] in ("spec_documented", "proposed") and m.get("formula") and m.get("version")
        assert not m.get("record_formula") and not m.get("computation")


def test_spec_documented_means_the_formula_is_written_in_the_spec():
    for m in DEFINED.values():
        if m["status"] == "spec_documented":
            assert m["source"] == "04 §10.2", m["id"]
        if m["source"] == "Tivor proposal" and m["status"] != "model":
            assert m["status"] == "proposed", m["id"]


def test_display_names_are_unique():
    """04 §10.2: display_name is the only label people see, so two metrics may never share one."""
    seen: dict[str, str] = {}
    for m in DRAFT["metrics"]:
        assert m["display_name"] not in seen, f"{m['id']} and {seen.get(m['display_name'])} share a name"
        seen[m["display_name"]] = m["id"]


def test_the_registry_loads_and_its_lint_refuses_a_duplicate_name(tmp_path):
    defs = fm.load_definitions()
    assert set(defs.by_id) == set(DEFINED)
    bad = fm.DRAFT_FILE.read_text(encoding="utf-8").replace('display_name: "Gross profit"', 'display_name: "Gross margin"')
    path = tmp_path / "metrics.yaml"
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(ValueError, match="display name"):
        fm.load_definitions(path)


def test_the_lint_refuses_a_definition_without_its_fields(tmp_path):
    bad = fm.DRAFT_FILE.read_text(encoding="utf-8").replace(
        '    if_missing: "Not measurable when EBIT or depreciation and amortisation is not measurable."\n', "")
    path = tmp_path / "metrics.yaml"
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(ValueError, match="if_missing"):
        fm.load_definitions(path)


def test_the_analysis_gate_accepts_every_type_step_8_writes():
    """The analysis input gate (S05) refuses a model figure of an unknown type, so every type step 8's contract can
    write (pg.compute.registry.TYPES_SCALE) must be one the gate knows. Found by the 0-10 run: `days` and
    `quantity` blocked step 10 on a correct model."""
    from pg.compute.registry import TYPES_SCALE

    assert set(TYPES_SCALE) <= contract.METRIC_TYPES
