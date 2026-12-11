"""Owner decision of 2026-11-16 (contract-v34 proposal, the seven points confirmed). Points 1 (two ageing lists never
added) and 3 (overdue = past the customer's terms) are proved in both engines by test_registry_b2_b3_metrics and the
sample_v34 key (more_than_one_ageing, past_terms). This file proves the others with the product registry, both engines,
on variants of the synthetic sample_v34 job; every expected value is worked out by hand from its build.py."""

import shutil
import sys
from pathlib import Path

import yaml

from pg.compute.fs_totals import read as read_fs_totals
from pg.compute.inputs import load_inputs
from pg.core import canonical
from pg.core.registry import REGISTRY_DIR

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "golden"))
import v34_support as V  # noqa: E402

RAW = yaml.safe_load((REGISTRY_DIR / "metrics.yaml").read_text(encoding="utf-8"))
METRICS = {m["id"]: m for m in RAW["metrics"]}


def _run(tmp, change=None):
    """Both engines' payloads (and engine 1's provenance) on the sample, with the product registry."""
    mod = V._builder()
    if change:
        change(mod.FILES)
    job_dir = mod.build(tmp / "job")
    reg = tmp / "registry"
    shutil.copytree(REGISTRY_DIR, reg)
    from pg.compute_py import engine as e1
    from pg.compute_sql import engine as e2
    p1, prov = e1.run_with_provenance(load_inputs(job_dir, registry_dir=reg))
    p2 = e2.run(load_inputs(job_dir, registry_dir=reg))
    assert canonical.dumps(p1) == canonical.dumps(p2)           # the engines agree byte for byte
    return {f"{m['id']}@{m['period']}": m for m in p1["metrics"]}, prov


def _f(files, fid):
    return next(f for f in files if f[0] == fid)


# 2. export_receivables_aged stays blocked; over 90 days is never used instead
def test_2_export_receivables_aged_is_blocked_and_not_built():
    assert "export_receivables_aged" not in METRICS
    [entry] = [x for x in RAW["metrics_needed"] if x["id"] == "export_receivables_aged"]
    assert entry["status"] == "blocked" and "6-month" in entry["note"]


# 4. receivables open comes exclusively from ageing lists
def test_4_receivables_figures_read_only_ageing_lists():
    for mid in ("receivables_open", "receivables_over_90", "export_receivables_open", "export_receivables_overdue",
                "payables_open"):
        m = METRICS[mid]
        assert m["sources_required"] == ["ageing"], mid
        assert "doc_type = ageing" in m["formula"] and "doc_type =" not in m["formula"].replace("doc_type = ageing", ""), mid


# 5. payroll cost: two separate helper figures, register and bank, with source provenance
def test_5_payroll_cost_uses_the_register_and_its_figure_names_the_register_lines(tmp_path):
    got, prov = _run(tmp_path)
    assert got["payroll_cost@FY2023"]["value"] == got["payroll_cost_from_register@FY2023"]["value"] == "14200.000000"
    assert sorted(prov[("payroll_cost_from_register", "FY2023")]) == ["F4-R0001", "F4-R0002", "F4-R0003"]
    assert got["payroll_cost_from_bank@FY2023"]["value"] == "0.000000"   # no bank line is salaries or wages


def test_5_without_a_payroll_register_payroll_cost_is_the_bank_figure(tmp_path):
    got, _ = _run(tmp_path, change=lambda files: files.remove(_f(files, "F4")))
    assert got["payroll_cost_from_register@FY2023"]["status"] == "not_measurable"
    assert got["payroll_cost_from_register@FY2023"]["reason"] == "source_missing"
    assert got["payroll_cost@FY2023"]["value"] == got["payroll_cost_from_bank@FY2023"]["value"] == "0.000000"


# 6. a 52/53-week year end (not the fiscal year's last day) is not measurable; 7. an unattributed total is not used
def _52_week_and_flat(files):
    controls = _f(files, "F2")[2]
    controls["revenue"] = {"2023-12-30": "50000.00"}     # a 52/53-week year ending a day early
    controls["net_income"] = "20000.00"                  # printed once with no year attached


def test_6_a_52_53_week_year_end_is_not_measurable(tmp_path):
    got, _ = _run(tmp_path, change=_52_week_and_flat)
    assert (got["fs_revenue@FY2023"]["status"], got["fs_revenue@FY2023"]["reason"]) == ("not_measurable", "source_missing")


def test_7_a_total_with_no_year_is_not_used(tmp_path):
    got, _ = _run(tmp_path, change=_52_week_and_flat)
    assert (got["fs_net_income@FY2023"]["status"], got["fs_net_income@FY2023"]["reason"]) == ("not_measurable", "source_missing")
    manifest = {"files": [{"file_id": "F2", "doc_type": "financial_statements",
                           "controls": {"net_income": "20000.00", "revenue": {"2023-12-31": "50000.00"}}}]}
    assert read_fs_totals(manifest, {"F2"}) == {"revenue": {"2023-12-31": {"F2": "50000.00"}}}
