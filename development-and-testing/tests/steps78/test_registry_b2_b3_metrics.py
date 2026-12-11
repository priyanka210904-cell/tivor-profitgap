"""The owner-approved B1, B2 and B3 metrics (contract-v34 proposal, approved 2026-11-14; contracts v35, v36) as they stand in the
product registry, run by both engines on the synthetic sample_v34 job. Every expected value is worked out by hand from
development-and-testing/testdata/sample_v34/build.py (independent of both engines); the engines must also agree byte
for byte."""

import shutil
import sys
from pathlib import Path

import pytest

from pg.compute.inputs import load_inputs
from pg.core import canonical
from pg.core.registry import REGISTRY_DIR

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "golden"))
import v34_support as V  # noqa: E402

WANT = {   # hand-worked: F5 receivables as at 2023-12-31 (Customer One 0-30 1000.00, Over 90 250.00; Customer Five
           # 31-60 400.00), F6 payables (420.00), G1-G3 dated 2023-06-30; payroll gross 14200.00, overtime 450.50
    "receivables_open@FY2023": "1650.000000",
    "receivables_over_90@FY2023": "250.000000",
    "receivables_over_90_share@FY2023": "0.1515151515",
    "payables_open@FY2023": "420.000000",
    "export_receivables_open@FY2023": "1250.000000",          # Customer One is export
    "export_receivables_overdue@FY2023": "250.000000",        # terms 30: Over 90 yes, 0-30 no
    "receivables_open@FY2023Q2": "500.000000",                # G1 only: dated on Q2's last day
    "payroll_cost_from_register@FY2023": "14200.000000",
    "payroll_cost@FY2023": "14200.000000",                    # the register covers the year: its figure
    "pay_run_count@FY2023": "2",
    "overtime_share@FY2023": "0.0317253521",
    # B1 (v36): F2 prints revenue 50000.00, cash 1000.00 -> 4000.25, operating 4200.50, financing -1200.25 at
    # 2023-12-31; G4 prints total_liabilities 10.00 (and total_assets, also printed by F2)
    "fs_revenue@FY2023": "50000.000000",
    "fs_net_income@FY2023": "20000.000000",
    "fs_total_liabilities@FY2023": "10.000000",
    "fs_cash_beginning@FY2023": "1000.000000",
    "fs_cash_ending@FY2023": "4000.250000",
    "net_cash_flow_ex_borrowing@FY2023": "4200.500000",       # 4000.25 - 1000.00 - (-1200.25)
    "cash_flow_before_debt_service@FY2023": "4200.500000",
}
NOT_MEASURABLE = {
    "receivables_open@FY2023Q3": "source_missing",             # no list dated 2023-09-30
    "payables_open@FY2023Q2": "more_than_one_ageing",          # G2 and G3, never added
    "fs_total_assets@FY2023": "more_than_one_statement",       # F2 and G4, never added
    "fs_total_equity@FY2023": "source_missing",                # printed only at 2022-12-31
    "fs_revenue@FY2023Q1": "annual_figure_only",
    "fs_revenue@ALL": "annual_figure_only",
}


@pytest.fixture(scope="module")
def payloads(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("b2b3")
    job_dir = V._builder().build(tmp / "job")
    reg = tmp / "registry"
    shutil.copytree(REGISTRY_DIR, reg)          # the product registry, unchanged
    from pg.compute_py import engine as e1
    from pg.compute_sql import engine as e2
    return [e(load_inputs(job_dir, registry_dir=reg)) for e in (e1.run, e2.run)]


def test_both_engines_give_the_hand_worked_values(payloads):
    for payload in payloads:
        got = {f"{m['id']}@{m['period']}": m for m in payload["metrics"]}
        for k, v in WANT.items():
            assert (got[k]["status"], got[k]["value"]) == ("ok", v), (k, got[k])
        for k, reason in NOT_MEASURABLE.items():
            assert (got[k]["status"], got[k]["reason"]) == ("not_measurable", reason), (k, got[k])


def test_the_engines_agree_byte_for_byte(payloads):
    assert canonical.dumps(payloads[0]) == canonical.dumps(payloads[1])
