"""Key-number definitions (build/registry-drafts/key_numbers.yaml, owner 2026-11-24), live in registry/metrics.yaml
since 2026-12-01 (task D3): both step-8 engines give byte-equal figures; values are worked out from the synthetic answer
keys, never read from an engine. weight_loss_pct stays held back: it is loaded beside a copy of the registry here only.
"""

from __future__ import annotations

import copy
import shutil
import sys
from decimal import ROUND_HALF_EVEN, Decimal

import pytest
import yaml

from pg.compute.inputs import load_inputs
from pg.compute.registry import load_metrics
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.core.registry import ROOT

sys.path.insert(0, str(ROOT / "development-and-testing" / "tests" / "golden"))
from test_golden_pl_bs_engine1 import BANK, BS, PL, _envs, cents, key, make_job  # noqa: E402

DRAFTS = ROOT / "build" / "registry-drafts" / "key_numbers.yaml"
SALES_2023 = Decimal("500000.00")      # this corpus has no sales register: see _registry
PL_FILE, BS_FILE = "profit_and_loss_by_month_2023.xlsx", "balance_sheet_2023.pdf"
CLASSES = {"1000": "bank", "1010": "bank", "1200": "receivables", "1300": "inventory", "1500": "fixed_assets",
           "1510": "fixed_assets", "2000": "payables"}
FIXED = {"contribution": "900.00", "units_shipped_one_unit": "7", "material_quantity": "8"}


def drafts() -> dict:
    return yaml.safe_load(DRAFTS.read_text(encoding="utf-8"))


def _registry(tmp, fixed, registers=False):
    """A copy of the registry plus the drafts. `fixed` gives registered figures this corpus has no records for a fixed
    value, so that the drafts built on them can be checked; the drafts' own formulas are never changed."""
    reg = tmp / "registry"
    reg.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "registry", reg)
    doc = yaml.safe_load((reg / "metrics.yaml").read_text(encoding="utf-8"))
    live = {m["id"] for m in doc["metrics"]}
    doc["metrics"] += [m for m in drafts()["metrics"] if m["id"] not in live]     # the held-back weight_loss_pct
    for m in doc["metrics"]:
        if m["id"] in fixed:
            m.update(formula=f"0 + {fixed[m['id']]}", sources_required=[])
        if m["id"] == "days_sales_outstanding" and not registers:      # this corpus has no sales register: any kind
            m["sources_required"] = ["balance_sheet"]                  # that covers the year stands in for its months
            m["formula"] = m["formula"].replace("(sales_register)", "(profit_and_loss)")
    (reg / "metrics.yaml").write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return reg


def _bs_label(row, rec):
    if row["file_id"] in (BS, "bs_2022"):
        row["account_class"] = CLASSES.get(rec["label"].split()[0], "other_assets")
        if row["file_id"] == "bs_2022":
            row["as_at"] = "2022-12-31"


def _both(tmp, envs, label=_bs_label):
    fixed = {"revenue_invoiced": SALES_2023, **FIXED}
    inp = load_inputs(make_job(tmp, envs, label=label), registry_dir=_registry(tmp, fixed))
    a, b = engine_py.run(inp), engine_sql.run(inp)
    assert canonical.dumps(a) == canonical.dumps(b)
    return {(m["id"], m["period"]): m for m in a["metrics"]}


def _q(a, b) -> str:
    return str((Decimal(a) / Decimal(b)).quantize(Decimal("1e-10"), ROUND_HALF_EVEN))


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    return _both(tmp_path_factory.mktemp("kn"), _envs(PL, BS, BANK))


def _v(m, mid, p="FY2023"):
    return m[(mid, p)]["value"] if m[(mid, p)]["status"] == "ok" else m[(mid, p)]["reason"]


def _bs_line(start):
    return cents(next(r for r in key(BS_FILE)["records"] if r["label"].startswith(start))["amount_cents"])


def _totals():
    t = key(PL_FILE)["controls"]["section_totals"]
    return cents(t["income"]), cents(t["cogs"])


def test_the_approved_definitions_are_live_unchanged_and_weight_loss_is_held_back():
    d = drafts()
    assert (d["status"], d["approved_by"], str(d["approved_at"])) == ("approved", "owner", "2026-11-24")
    held = {m["id"] for m in d["metrics"] if m["status"] != "approved"}
    assert held == {"weight_loss_pct"} and "weight_loss_pct" in d["cannot_be_computed"]["agro_exports"]
    ids = [m["id"] for m in d["metrics"]]
    assert len(ids) == len(set(ids)) and all(m["basis"] for m in d["metrics"])
    live = {m["id"]: m for m in yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))["metrics"]}
    assert "weight_loss_pct" not in live
    for m in d["metrics"]:
        if m["status"] != "approved":
            continue
        for k in ("display_name", "definition", "includes", "excludes", "if_missing", "polarity", "type", "formula",
                  "sources_required"):
            assert live[m["id"]][k] == m[k], (m["id"], k)


def test_the_moved_drafts_left_draft_metrics():
    """cogs, gross_profit, gross_margin_pct, cogs_pct_of_revenue and cash_buffer_days moved from draft_metrics to the
    live metrics (task D3): one definition per id."""
    doc = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))
    moved = {"cogs", "gross_profit", "gross_margin_pct", "cogs_pct_of_revenue", "cash_buffer_days"}
    assert not moved & {m["id"] for m in doc["draft_metrics"]}
    assert moved <= {m["id"] for m in doc["metrics"]}


def test_each_packs_key_numbers_are_live_drafted_or_listed_as_not_possible_with_the_reason():
    d = drafts()
    reg = load_metrics()
    have = {m["id"] for m in d["metrics"] if m["status"] == "approved"} | set(reg.metrics) | set(reg.aliases)
    assert set(d["aliases"].values()) <= have and "net_sales" not in d["aliases"]
    needed = {n["id"] for n in yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))[
        "metrics_needed"] if isinstance(n, dict)}
    for p in (DRAFTS.parent / "industries").glob("*.yaml"):
        blocked = d["cannot_be_computed"].get(p.stem, {})
        kpis = {k["metric"] for k in yaml.safe_load(p.read_text(encoding="utf-8"))["kpis"]}
        assert set(blocked) <= kpis, p.stem
        # every key number not computed has a reason: the 2026-11-24 list or registry/metrics.yaml metrics_needed
        # (2026-12-01 made some of the 2026-11-24 list live, e.g. labor_cost_pct once payroll was merged)
        assert kpis - have <= set(blocked) | needed, p.stem


def test_profit_figures_equal_the_answer_key(got):
    income, cogs = _totals()
    assert Decimal(_v(got, "cogs")) == cogs and Decimal(_v(got, "gross_profit")) == income - cogs
    assert _v(got, "gross_margin_pct") == _q(income - cogs, income)
    q1 = sum(cents(c) for r in key(PL_FILE)["records"] if r["section"] == "cogs" for c in r["period_cents"][:3])
    assert Decimal(_v(got, "cogs", "FY2023Q1")) == q1


def test_period_end_balances_and_days_equal_the_answer_key(got):
    ar, ap, inv = _bs_line("1200"), _bs_line("2000"), _bs_line("1300")
    cogs = _totals()[1]
    assert [Decimal(_v(got, i)) for i in ("bs_receivables", "bs_payables", "bs_inventory")] == [ar, ap, inv]
    dso, dpo, dio = _q(ar * 365, SALES_2023), _q(ap * 365, cogs), _q(inv * 365, cogs)
    assert [_v(got, i) for i in ("days_sales_outstanding", "days_payable", "stock_days")] == [dso, dpo, dio]
    assert Decimal(_v(got, "cash_conversion_days")) == Decimal(dso) + Decimal(dio) - Decimal(dpo)
    assert _v(got, "bs_receivables", "FY2023Q2") == "source_missing"
    assert _v(got, "stock_turns") == "depends_not_measurable"      # no earlier balance sheet to average with


def test_cash_buffer_days_needs_the_whole_period(got):
    """The bank file covers December only: the year is a part period; its figure is never shown."""
    assert got[("closing_cash", "FY2023")]["status"] == "ok"
    assert got[("cash_buffer_days", "FY2023")]["status"] == "not_measurable"
    assert got[("cash_buffer_days", "FY2023Q4")]["status"] == "not_measurable"


def test_cash_buffer_days_over_whole_months_is_closing_balance_over_daily_money_out(tmp_path):
    """Twelve bank files, one a month (the December file re-dated), cover the year."""
    envs = _envs(PL, BS, BANK)
    bank = next(e for e in envs if e["file_id"] == BANK)
    for mo in range(1, 12):
        env = copy.deepcopy(bank)
        env["file_id"] = env["doc"] = f"bank_{mo:02d}"
        for rec in env["records"]:
            rec["record_id"] = rec["record_id"].replace(BANK, env["file_id"])
            day = min(int(rec["date"][8:]), 28)
            rec["date"] = f"2023-{mo:02d}-{day:02d}"
        envs.append(env)
    m = _both(tmp_path, envs)
    assert _v(m, "cash_buffer_days") == _q(Decimal(_v(m, "closing_cash")) * 365, _v(m, "money_out"))


def test_a_part_year_pl_makes_day_figures_not_measurable_and_leaves_the_money_figures(tmp_path):
    envs = _envs(PL, BS, BANK)
    pl = next(e for e in envs if e["file_id"] == PL)
    pl["controls"]["periods"] = pl["controls"]["periods"][:11] + ["Jan 2024"]      # December is missing
    m = _both(tmp_path, envs)
    for mid in ("days_payable", "stock_days", "days_sales_outstanding", "cash_conversion_days"):
        assert m[(mid, "FY2023")]["status"] == "not_measurable", mid
    assert m[("cogs", "FY2023")]["status"] == "ok"


def test_the_sample_job_with_real_registers_agrees_and_only_whole_periods_show_days(tmp_path):
    """The committed sample (bank and sales register, no figure replaced)."""
    from helpers import job_through_step7

    inp = load_inputs(job_through_step7(tmp_path)[0], registry_dir=_registry(tmp_path / "r", {}, registers=True))
    a, b = engine_py.run(inp), engine_sql.run(inp)
    assert canonical.dumps(a) == canonical.dumps(b)
    m = {(x["id"], x["period"]): x for x in a["metrics"]}
    bank = [f for f in inp.manifest["files"] if f["doc_type"] == "bank_statement"]
    shown = 0
    for (mid, p), x in m.items():
        if mid != "cash_buffer_days":
            continue
        start, end = inp.period_range(p)
        months = {(start.year + (start.month - 1 + k) // 12, (start.month - 1 + k) % 12 + 1)
                  for k in range((end.year - start.year) * 12 + end.month - start.month + 1)}
        whole = all(any(f["period_start"][:7] <= f"{y}-{mo:02d}" <= f["period_end"][:7] for f in bank)
                    for y, mo in months)
        if x["status"] == "ok":
            assert whole, p
            days = (end - start).days + 1
            assert x["value"] == _q(Decimal(m[("closing_cash", p)]["value"]) * days, m[("money_out", p)]["value"])
            shown += 1
        else:
            assert not whole or m[("money_out", p)]["status"] != "ok" or Decimal(m[("money_out", p)]["value"]) == 0, p
    assert shown


def test_agro_figures_are_the_stated_ratios(got):
    assert _v(got, "contribution_per_unit") == _q("900", "7")
    assert _v(got, "weight_loss_pct") == _q("1", "8")


def test_a_pl_with_no_cost_of_sales_section_is_not_measurable_never_zero(tmp_path):
    envs = _envs(PL, BS, BANK)
    pl = next(e for e in envs if e["file_id"] == PL)
    pl["records"] = [r for r in pl["records"] if r["section"] != "cogs"]
    m = _both(tmp_path, envs)
    assert all(m[(i, "FY2023")]["status"] == "not_measurable" for i in ("cogs", "gross_margin_pct", "days_payable"))
    assert m[("pl_income", "FY2023")]["status"] == "ok"


def test_a_balance_sheet_inside_the_period_is_not_the_period_end(tmp_path):
    def mid(row, rec):
        _bs_label(row, rec)
        if row["file_id"] == BS:
            row["as_at"] = "2023-09-30"

    m = _both(tmp_path, _envs(PL, BS, BANK), label=mid)
    assert _v(m, "bs_receivables") == "no_records"
    assert Decimal(_v(m, "bs_receivables", "FY2023Q3")) == _bs_line("1200")


@pytest.mark.parametrize("cls", ["unclassified", "n/a"])
def test_one_line_with_no_class_stops_every_period_end_figure(tmp_path, cls):
    def one(row, rec):
        _bs_label(row, rec)
        if row["file_id"] == BS and rec["label"].startswith("1500"):
            row["account_class"] = cls

    m = _both(tmp_path, _envs(PL, BS, BANK), label=one)
    assert _v(m, "bs_receivables") == "unclassified_lines"
    assert m[("days_sales_outstanding", "FY2023")]["status"] == "not_measurable"


def test_two_year_ends_give_average_stock_turns_and_gmroi(tmp_path):
    """A balance sheet dated a year earlier, in which a different line is the stock, and a bank file of that year (the
    job's years come from its dated files)."""
    envs = _envs(PL, BS, BANK)

    def year_before(file_id, new):
        env = copy.deepcopy(next(e for e in envs if e["file_id"] == file_id))
        env["file_id"], env["doc"] = new, new
        for r in env["records"]:
            r["record_id"] = r["record_id"].replace(file_id, new)
            for k in ("date", "value_date"):
                if r.get(k):
                    r[k] = r[k].replace("2023-", "2022-")
        return env

    def label(row, rec):
        _bs_label(row, rec)
        if row["file_id"] == "bs_2022" and row["account_class"] in ("receivables", "inventory"):
            row["account_class"] = {"receivables": "inventory", "inventory": "receivables"}[row["account_class"]]

    m = _both(tmp_path, envs + [year_before(BS, "bs_2022"), year_before(BANK, "bank_2022")], label=label)
    income, cogs = _totals()
    avg = (_bs_line("1300") + _bs_line("1200")) / 2
    assert Decimal(_v(m, "bs_inventory_average")) == avg
    assert _v(m, "stock_turns") == _q(cogs, avg) and _v(m, "gmroi") == _q(income - cogs, avg)
    assert _v(m, "stock_turns", "FY2022") == "source_missing"      # no P&L for that year


def test_g2_labor_cost_is_the_live_payroll_share_of_sales():
    """Owner answer G2 (approval pack 2026-12-02): the restaurants pack's labor cost tile is the live
    payroll_pct_of_sales (one meaning, one figure), registered as an alias like food cost; it is no longer held back,
    and the pack's own words say what the figure sums (N13)."""
    d = drafts()
    reg = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))
    assert d["aliases"]["labor_cost_pct"] == reg["aliases"]["labor_cost_pct"] == "payroll_pct_of_sales"
    assert "payroll_pct_of_sales" in load_metrics().metrics
    assert "labor_cost_pct" not in d["cannot_be_computed"]["restaurants"]
    assert "labor_cost_pct" not in {m["id"] for m in reg["metrics_needed"]}
    for root in (ROOT / "registry", DRAFTS.parent):
        pack = yaml.safe_load((root / "industries" / "restaurants.yaml").read_text(encoding="utf-8"))
        tile = [k for k in pack["kpis"] if k.get("spec_id") == "labor_cost_pct"]
        assert len(tile) == 1 and tile[0]["metric"] == "payroll_pct_of_sales", root
        assert tile[0]["spec_metric"] == "labor_cost_pct" and "payroll" in tile[0]["definition"].lower(), root
        assert {b["metric"] for b in pack["benchmarks"]} & {"labor_cost_pct"} == set(), root
