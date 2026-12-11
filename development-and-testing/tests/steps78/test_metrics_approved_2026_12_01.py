"""Owner approval of 2026-12-01 (build/registry-drafts/metrics-proposed-2026-12-01.yaml; suggested answers to every
owner_choice accepted): 19 metrics added to registry/metrics.yaml, 13 aliases registered, every other approved id kept
in metrics_needed with what it waits for. Both engines evaluate the new formulas from the one parsed AST (04 §10.2a);
the parity test runs them on the synthetic v34 job with the real registry and needs equal answers (04 §10.4 rule 2)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
REG = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))
PROP = yaml.safe_load((ROOT / "build" / "registry-drafts" / "metrics-proposed-2026-12-01.yaml").read_text(encoding="utf-8"))
BY_ID = {e["id"]: e for e in PROP["proposed"]}
METRICS = {m["id"]: m for m in REG["metrics"]}
ALIASES = REG.get("aliases") or {}
NEEDED = {m["id"]: m for m in REG["metrics_needed"] if isinstance(m, dict)}
# status approved: applied as drafted; held: an owner decision of 2026-11-24 (key_numbers.yaml) blocks it; replaced: the
# 2026-11-24 definition of the same id is the live one
# labor_cost_pct: owner answer G2 (2026-12-02) made it an alias of payroll_pct_of_sales (the same formula), not a metric
G2_ALIASED = {"labor_cost_pct": "payroll_pct_of_sales"}
READY = [i for i, e in BY_ID.items() if e["build"] == "formula_now" and e["status"] == "approved" and i not in G2_ALIASED]
ALIAS_NOW = ["borrowing_used", "buying_price_per_unit", "client_net_cash", "days_in_ar", "days_to_pay",
             "days_to_pay_by_payer", "dso_days", "selling_price_per_unit", "stock_bought_at_cost", "top_supplier_share",
             "stock_sold_at_cost", "factory_gross_margin_pct", "job_gross_margin_pct", "saas_gross_margin_pct",
             "trade_margin_pct", "delivery_margin_pct"]
HELD = {"weight_loss_pct", "days_shipment_to_cash", "net_sales", "cost_per_unit", "fabric_per_unit"}


def test_the_proposal_file_is_approved():
    assert PROP["status"] == "approved" and PROP["approved_at"] == "2026-12-01"
    assert {e["id"] for e in PROP["proposed"] if e["status"] == "held"} == HELD
    assert all(e["status"] in ("approved", "held", "replaced") for e in PROP["proposed"])


def test_every_ready_metric_is_in_the_registry_with_its_approved_formula():
    assert len(READY) == 12
    assert all(ALIASES[a] == m for a, m in G2_ALIASED.items())
    for mid in READY:
        m = METRICS[mid]
        if mid != "paying_customers":                     # moved to the D3 block with the same formula
            assert m["formula"] == BY_ID[mid]["formula"], mid
            assert m.get("base") == BY_ID[mid].get("base"), mid
        for f in ("display_name", "definition", "includes", "excludes", "if_missing", "polarity", "display"):
            assert str(m.get(f) or "").strip(), (mid, f)
        assert mid not in NEEDED, mid


def test_aliases_point_at_computed_ids():
    tables = {t["id"] for s in ("tables", "engine_tables", "shared_tables") for t in REG.get(s) or []}
    assert ALIASES["food_cost_pct"] == "cogs_pct_of_revenue"            # the 2026-11-24 alias
    for a in ALIAS_NOW:
        assert ALIASES[a] == BY_ID[a]["alias_of"], a
        assert ALIASES[a] in METRICS or ALIASES[a] in tables, a
        assert a not in NEEDED, a


def test_nothing_approved_is_lost():
    """Every approved id is computed, aliased, or still listed with what it waits for."""
    for mid, e in BY_ID.items():
        if e.get("helper"):
            assert mid in METRICS or e["build"] != "formula_now", mid
            continue
        assert mid in METRICS or mid in ALIASES or mid in NEEDED, mid
        # 2026-12-03 (owner, key-numbers-proposed-2026-12-03.yaml): the key numbers' formulas were approved; their
        # notes now say so, and cost_per_unit (held on 2026-11-24) is live with the wider meaning
        if mid in NEEDED and e["build"] != "stays_blocked" and e["status"] == "approved":
            assert "approved 2026-12-01" in NEEDED[mid]["note"] or "approved 2026-12-03" in NEEDED[mid]["note"], mid
        if e["status"] == "held":
            assert mid in METRICS or (mid in NEEDED and ("2026-11-24" in NEEDED[mid]["note"]
                                                         or "approved 2026-12-03" in NEEDED[mid]["note"])
                                      and mid not in ALIASES), mid


def test_the_registry_loads_and_the_new_ratios_name_their_base():
    from pg.compute.registry import load_metrics

    reg = load_metrics()
    assert set(READY) <= set(reg.metrics)
    assert set(ALIAS_NOW) <= set(reg.aliases)


def test_the_pl_figures_are_live_with_the_missing_section_rule():
    assert METRICS["cogs"]["formula"] == "0 - net_sum_present(records where doc_type = pl and section = cogs)"
    assert METRICS["operating_expenses"]["formula"].startswith("0 - net_sum_present(")
    assert {"gross_profit", "gross_margin_pct", "operating_profit", "total_costs", "stock_days", "gmroi"} <= set(METRICS)


def test_generic_has_all_six_key_numbers_so_every_pack_can_reach_four():
    """A dashboard needs four computed key numbers (V-03); a pack with fewer of its own adds the generic pack's
    (key_number_set). Counted from the registry, not from a model."""
    have = set(METRICS) | set(ALIASES)
    kpis = lambda pack: [k["metric"] for k in yaml.safe_load(  # noqa: E731
        (ROOT / "registry" / "industries" / f"{pack}.yaml").read_text(encoding="utf-8"))["kpis"]]
    assert all(m in have for m in kpis("generic"))
    # od-1203-1: profit after interest (cash) and (invoiced) are one tile now, invoiced as its second line; weight lost
    # and days to money held back still wait for data, so agro has 3 of its own and key_number_set adds generic's
    assert sum(1 for m in kpis("agro_exports") if m in have) == 3


# ---- both engines on one synthetic job, with the real registry ---------------------------------------------------

@pytest.fixture(scope="module")
def both(tmp_path_factory):
    import shutil
    import sys

    sys.path.insert(0, str(ROOT / "development-and-testing" / "tests" / "golden"))
    import v34_support

    from pg.compute.inputs import load_inputs
    from pg.compute_py import engine as py
    from pg.compute_sql import engine as sql
    from pg.core.registry import REGISTRY_DIR

    tmp = tmp_path_factory.mktemp("approved")
    job_dir = v34_support._builder().build(tmp / "job")
    reg = tmp / "registry"
    shutil.copytree(REGISTRY_DIR, reg)                    # the real registry, unchanged
    a = py.run(load_inputs(job_dir, registry_dir=reg))
    b = sql.run(load_inputs(job_dir, registry_dir=reg))
    return a, b


def test_both_engines_agree_on_every_new_metric(both):
    a, b = both
    pick = lambda p: {(m["id"], m["period"]): (m["status"], m.get("value"), m.get("reason"))  # noqa: E731
                      for m in p["metrics"] if m["id"] in READY}
    got_a, got_b = pick(a), pick(b)
    assert got_a and got_a == got_b
    assert {mid for mid, _ in got_a} == set(READY)        # every new metric is evaluated for the job's periods
