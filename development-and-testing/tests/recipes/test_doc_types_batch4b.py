"""Recipe rework batch 4b part 3 (2026-11-13): three doc types of 04 §6.3 a plan could not read.

- payroll_register: gross and net are money and `deductions{}` is one amount per deduction column (they were read
  as text, and a payroll period was read as money);
- ageing: a party per row and one column per bucket becomes one record per party and bucket (`wide` with explode);
- account_ledger composite rows (Tally "(as per details)"): the parent is kept with is_composite and its
  components become records with parent_record_id; A-14 checks the parent = the sum of its components.
"""

from __future__ import annotations

from pg.recipes.grammar import check_recipe
from test_reader_batch3 import IN, _checks, _csv, _plan, _read

# d3c0bf2: recipe.v1 is frozen (owner decision); `wide` and `continuation` travel in recipe_extensions, so these
# plans are checked by the grammar on the merged plan (as pg_submit_recipe does), not by recipe.v1 alone.


def _ok(plan):
    assert check_recipe(plan) == [], check_recipe(plan)
    return plan


# --- payroll ------------------------------------------------------------------------------------------------------------

def test_payroll_gross_net_and_each_deduction_are_money_and_the_period_is_text():
    rows = [["Employee", "Period", "Gross", "PF", "ESI", "TDS", "Net"],
            ["E-001", "Apr-2024", "50,000.00", "1,800.00", "375.00", "2,500.00", "45,325.00"],
            ["E-002", "Apr-2024", "32,000.00", "1,800.00", "240.00", "", "29,960.00"]]
    plan = _ok(_plan(doc_type="payroll_register", foots=[],
                     columns={"employee_ref": {"col": 1}, "period": {"col": 2}, "gross": {"col": 3}, "net": {"col": 7}},
                     wide={"header_regex": "^(PF|ESI|TDS)$", "field": "deductions", "keyed": True}))
    plan["format_fingerprint"]["header_regex"] = "^Employee,"
    inv, ext = _read(_csv(rows), "csv", plan, locale=IN)
    a, b = ext["records"]
    assert (a["employee_ref"], a["period"], a["gross"], a["net"]) == ("E-001", "Apr-2024", "50000.00", "45325.00")
    assert a["deductions"] == {"PF": "1800.00", "ESI": "375.00", "TDS": "2500.00"}
    assert b["deductions"] == {"PF": "1800.00", "ESI": "240.00"}             # a blank deduction is not one
    assert _checks(inv, ext)["A-10"]["passed"] is True


# --- ageing -------------------------------------------------------------------------------------------------------------

def test_an_ageing_row_becomes_one_record_per_party_and_bucket():
    rows = [["Party", "0-30", "31-60", "61-90", ">90", "Total"],
            ["Acme Traders", "1,000.00", "500.00", "", "250.00", "1,750.00"],
            ["Bluebird", "", "2,000.00", "", "", "2,000.00"],
            ["Grand Total", "1,000.00", "2,500.00", "", "250.00", "3,750.00"]]
    plan = _ok(_plan(doc_type="ageing", foots=[],
                     columns={"party": {"col": 1}, "total": {"col": 6, "output": False}},
                     wide={"header_regex": "^(0-30|31-60|61-90|>90)$", "field": "bucket", "explode": True},
                     row_classes=[{"class": "total", "when": {"party_regex": "^Grand Total"}},
                                  {"class": "record", "when": "default"}]))
    plan["format_fingerprint"]["header_regex"] = "^Party,"
    _, ext = _read(_csv(rows), "csv", plan, locale=IN)
    assert [(r["party"], r["bucket"], r["amount"]) for r in ext["records"]] == [
        ("Acme Traders", "0-30", "1000.00"), ("Acme Traders", "31-60", "500.00"), ("Acme Traders", ">90", "250.00"),
        ("Bluebird", "31-60", "2000.00")]


def test_a_quarter_row_of_line_items_explodes_into_statement_lines_with_their_value():
    """A financial statement keeps its figure in `value` (04 §6.3, store.FIELDS): one row per quarter with a column
    per line item becomes one line per item, its figure in `value` and nothing in `amount`. Read as `amount`, the
    lines reached step 6 with no value to lock (J-2026-844864, 2026-12-10; synthetic figures here)."""
    rows = [["Company", "Period End", "Revenue", "Net Income"],
            ["Sample Co", "Mar 2024", "1,200.00", "150.00"],
            ["Sample Co", "Jun 2024", "1,300.00", ""]]
    plan = _ok(_plan(doc_type="financial_statements", foots=[],
                     columns={"description": {"col": 1}, "period_end": {"col": 2, "format": "Mon YYYY"},
                              "statement": {"from": "description", "extract_regex": "^(Sample Co)$",
                                            "map": {"Sample Co": "income_statement"}}},
                     wide={"header_regex": "^(Revenue|Net Income)$", "field": "label", "explode": True}))
    plan["format_fingerprint"]["header_regex"] = "^Company,"
    inv, ext = _read(_csv(rows), "csv", plan, locale=IN)
    assert [(r["label"], r["value"], r["printed"]["value"]) for r in ext["records"]] == [
        ("Revenue", "1200.00", "1,200.00"), ("Net Income", "150.00", "150.00"), ("Revenue", "1300.00", "1,300.00")]
    assert all(r.get("amount") is None and "amount" not in r["printed"] for r in ext["records"])
    assert _checks(inv, ext)["A-10"]["passed"] is True


# --- composite rows -------------------------------------------------------------------------------------------------------

LEDGER = [["Date", "Particulars", "Vch Type", "Vch No", "Debit", "Credit"],
          ["01/04/2024", "(as per details)", "Payment", "11", "1,500.00", ""],
          ["", "Rent", "", "", "1,000.00", ""],
          ["", "Electricity", "", "", "500.00", ""],
          ["02/04/2024", "Acme Traders", "Receipt", "12", "", "900.00"]]


def _ledger_plan():
    plan = _plan(doc_type="account_ledger", foots=[],
                 columns={"date": {"col": 1}, "description": {"col": 2}, "voucher_type": {"col": 3},
                          "voucher_no": {"col": 4}, "debit": {"col": 5}, "credit": {"col": 6}},
                 sign={"convention": "dr_cr_columns"},
                 continuation={"when": {"field": "date", "op": "empty"}, "children": True})
    plan["format_fingerprint"]["header_regex"] = "^Date,Particulars"
    return _ok(plan)


def test_a_composite_row_keeps_its_parent_and_its_components_become_records():
    inv, ext = _read(_csv(LEDGER), "csv", _ledger_plan(), locale=IN)
    recs = {r["description"]: r for r in ext["records"]}
    parent = recs["(as per details)"]
    assert parent["is_composite"] is True
    assert [(recs[d]["parent_record_id"], recs[d]["debit"], recs[d]["is_composite"]) for d in ("Rent", "Electricity")] \
        == [(parent["record_id"], "1000.00", False), (parent["record_id"], "500.00", False)]
    assert recs["Rent"]["date"] == parent["date"]                           # a component takes its voucher's date
    assert recs["Acme Traders"]["is_composite"] is False
    assert _checks(inv, ext)["A-14"]["passed"] is True


def test_a_composite_whose_components_do_not_add_up_fails_a14():
    rows = [list(r) for r in LEDGER]
    rows[3][4] = "400.00"
    inv, ext = _read(_csv(rows), "csv", _ledger_plan(), locale=IN)
    a14 = _checks(inv, ext)["A-14"]
    assert a14["passed"] is False and a14["evidence"]["problems"]
