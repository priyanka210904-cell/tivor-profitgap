"""B1 (owner 2026-11-14): a financial-statements line whose `statement` is not one of the three codes of 04 §6.3 fails
step 5's check A-11 (where retries exist), instead of passing reading and stopping both engines at step 8. The cash-flow
section totals are controls of the type (04 §6.3 "cash-flow section totals")."""

import sys
from pathlib import Path

from pg.checks import layer_a
from pg.recipes.grammar import DOC_TYPE_CONTROLS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "steps78"))
from test_efm_record_fields import _envelope  # noqa: E402


def _a11(codes):
    env = _envelope("financial_statements", n_records=len(codes))
    for rec, code in zip(env["records"], codes):
        rec["statement"] = rec["printed"]["statement"] = code
    env.setdefault("scale_printed", "units")
    env.setdefault("flags", [])
    return layer_a._flags_and_controls(env)          # A-11 (it does not use the cell inventory)


def test_the_three_codes_pass_a11():
    check = _a11(["balance_sheet", "income_statement", "cash_flow"])
    assert not [p for p in check["evidence"]["problems"] if "statement" in p], check


def test_a_printed_heading_instead_of_a_code_fails_a11():
    check = _a11(["Consolidated Balance Sheets", "income_statement"])
    assert check["passed"] is False
    assert any("statement 'Consolidated Balance Sheets'" in p for p in check["evidence"]["problems"])


def test_cash_flow_section_totals_are_controls_of_the_type():
    assert {"net_cash_operating", "net_cash_investing", "net_cash_financing"} <= DOC_TYPE_CONTROLS["financial_statements"]
