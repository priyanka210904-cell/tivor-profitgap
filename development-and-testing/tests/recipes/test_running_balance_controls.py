"""A bank export that prints only a running Balance column (no "Opening Balance" or "Closing Balance" line) takes its
two balances from that column (owner decision 2026-12-01, recipe templates batch 1).

- closing_balance = the last record's printed balance, at its own cell (printed: the AI pass checks it as usual);
- opening_balance = the first record's printed balance minus its amount: exact arithmetic, never printed, so it is
  marked derived (controls._derived), flagged `balance_from_running_column`, and left out of the values the AI pass
  checks against the page;
- only when every record prints a balance and the balance chain holds on every row; otherwise nothing is worked out
  and the file is refused by A-02, the break shown (no plug, N6; A-11 asks only for balances the file prints);
- a balance the file prints on a line of its own always wins.

Synthetic data only (S6).
"""

from __future__ import annotations

import hashlib

from pg.checks import layer_a
from pg.checks.layer_d import control_ids
from pg.parsers import inventory_a, read_a

IN = {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY", "fy_start": "04-01"}
HEADER = "^Date,Narration,Withdrawal,Deposit,Balance$"

EXPORT = """Date,Narration,Withdrawal,Deposit,Balance
01/04/2024,NEFT IN SYNTH CUSTOMER ONE,,"10,000.00","1,10,000.00"
03/04/2024,RTGS OUT SYNTH SUPPLIER,"25,000.50",,"84,999.50"
09/04/2024,UPI SYNTH SHOP,"1,999.50",,"83,000.00"
15/04/2024,NEFT IN SYNTH CUSTOMER TWO,,"7,000.00","90,000.00"
"""

PLAN = {"schema": "pg.recipe.v1", "recipe_id": "R-running", "version": 1, "format": "csv", "doc_type": "bank_statement",
        "format_fingerprint": {"producer": "synthetic transactions-only export", "doc_type": "bank_statement",
                               "header_regex": HEADER},
        "regions": [{"id": "all", "where": {"sheet": "csv", "range": "used"}, "header_row_regex": HEADER}],
        "columns": {"date": {"col": 1, "format": "DD/MM/YYYY"}, "description": {"col": 2}, "amount_out": {"col": 3},
                    "amount_in": {"col": 4}, "balance": {"col": 5}},
        "sign": {"convention": "in_out_columns"}, "scale": {"default": "units"},
        "row_classes": [{"class": "record", "when": "default"}]}


def _read(text: str, plan: dict = PLAN):
    data = text.encode("utf-8")
    sha = hashlib.sha256(data).hexdigest()
    inv = inventory_a(data, "csv", sha, plan)
    ctx = {"job_id": "t", "file_id": "f", "file_sha256": sha, "doc": "x.csv", "format": "csv", "currency": "INR",
           "locale": IN}
    return inv, read_a(inv, plan, ctx)


def _failed(ext, inv) -> dict:
    return {c["check_id"]: c["evidence"] for c in layer_a.run(ext, inv)["checks"] if c["passed"] is False}


def test_the_two_balances_come_from_the_running_balance_column():
    inv, ext = _read(EXPORT)
    assert ext["status"] == "extracted"
    assert ext["controls"]["closing_balance"] == "90000.00"                 # the last line's printed balance
    assert ext["controls"]["opening_balance"] == "100000.00"                # 1,10,000.00 - 10,000.00
    last = ext["records"][-1]["cells"]["balance"]
    assert ext["controls"]["_cells"]["closing_balance"] == last             # printed: at its own cell
    assert "opening_balance" not in ext["controls"]["_cells"]               # not printed anywhere
    assert "opening_balance" in ext["controls"]["_derived"]
    assert [f for f in ext["flags"] if f["code"] == "balance_from_running_column"]
    assert _failed(ext, inv) == {}                                          # A-11, A-02, A-03 ... all pass


def test_the_ai_pass_checks_the_printed_closing_balance_but_not_the_worked_out_opening():
    _, ext = _read(EXPORT)
    ids = control_ids(ext)
    assert "controls.closing_balance" in ids
    assert "controls.opening_balance" not in ids


def test_a_broken_chain_is_never_turned_into_balances():
    broken = EXPORT.replace('"83,000.00"', '"83,100.00"')                    # one printed balance does not follow
    inv, ext = _read(broken)
    assert "opening_balance" not in ext["controls"] and "closing_balance" not in ext["controls"]
    failed = _failed(ext, inv)
    # refused, the break shown (no plug). A-11 no longer fails here: the file prints no opening or closing line, so
    # neither balance is required of it (owner, 2026-12-01, G-US run 3); A-02 alone refuses the file.
    assert "A-02" in failed and "A-11" not in failed


def test_a_line_with_no_balance_means_no_balances_are_worked_out():
    gap = EXPORT.replace(',"84,999.50"', ",")
    inv, ext = _read(gap)
    assert "opening_balance" not in ext["controls"] and "closing_balance" not in ext["controls"]
    # nothing is worked out, and nothing is required: the file prints no balance line (owner, 2026-12-01, G-US run 3),
    # so it is `no_printed_total` and cannot reach "Fully checked"
    assert "A-11" not in _failed(ext, inv)
    assert layer_a.not_printed("bank_statement", ext["controls"], inv) == ["opening_balance", "closing_balance"]


PRINTED = EXPORT.replace("Date,Narration", "Opening Balance,,,,\"1,00,000.00\"\nDate,Narration", 1) \
    + "Closing Balance,,,,\"90,000.00\"\n"


def test_balances_printed_on_their_own_lines_win():
    plan = {**PLAN, "row_classes": [{"class": "not_a_record", "when": {"date_regex": "^(Opening|Closing) Balance$"}},
                                    {"class": "record", "when": "default"}],
            "controls": {"opening_balance": {"label_regex": "^Opening Balance$"},
                         "closing_balance": {"label_regex": "^Closing Balance$"}}}
    inv, ext = _read(PRINTED, plan)
    assert ext["controls"]["opening_balance"] == "100000.00"
    assert "_derived" not in ext["controls"]
    assert not [f for f in ext["flags"] if f["code"] == "balance_from_running_column"]
    assert _failed(ext, inv) == {}


# ---- a zero printed on the other side (batch 3) -------------------------------------------------------------------
# Many exports print 0.00 in the column a line does not use. That is "nothing on this side", exactly: the amount is
# the other side's. Two non-zero sides stay a sign_mismatch (never picked).

ZEROS = """Date,Narration,Withdrawal,Deposit,Balance
01/04/2024,NEFT IN SYNTH CUSTOMER ONE,0.00,"10,000.00","1,10,000.00"
03/04/2024,RTGS OUT SYNTH SUPPLIER,"25,000.50",0.00,"84,999.50"
"""


def test_a_zero_on_the_other_side_is_nothing_on_that_side():
    inv, ext = _read(ZEROS)
    assert [r["amount"] for r in ext["records"]] == ["10000.00", "-25000.50"]
    assert not any("sign_mismatch" in r["flags"] for r in ext["records"])
    assert _failed(ext, inv) == {}


def test_two_non_zero_sides_are_still_a_sign_mismatch():
    both = ZEROS.replace('0.00,"10,000.00"', '"5.00","10,000.00"')
    _, ext = _read(both)
    assert ext["records"][0]["amount"] is None and "sign_mismatch" in ext["records"][0]["flags"]


def test_a_debit_credit_statement_with_zeros_reads_the_same():
    plan = {**PLAN, "columns": {"date": {"col": 1, "format": "DD/MM/YYYY"}, "description": {"col": 2},
                                "debit": {"col": 3}, "credit": {"col": 4}, "balance": {"col": 5}},
            "sign": {"convention": "dr_cr_columns"}}
    inv, ext = _read(ZEROS, plan)
    assert [r["amount"] for r in ext["records"]] == ["10000.00", "-25000.50"]
    assert _failed(ext, inv) == {}


# ---- a column read only to be set aside may be missing (batch 3) --------------------------------------------------

def test_a_set_aside_column_the_file_does_not_have_is_simply_not_read():
    plan = {**PLAN, "columns": {**{k: {"col": {"header_regex": f"(?i)^{k_hdr}$"}} for k, k_hdr in
                                   (("date", "date"), ("description", "narration"), ("amount_out", "withdrawal"),
                                    ("amount_in", "deposit"), ("balance", "balance"))},
                                "serial": {"col": {"header_regex": "(?i)^s\.? ?no\.?$"}, "output": False}}}
    inv, ext = _read(EXPORT, plan)
    assert ext["status"] == "extracted" and len(ext["records"]) == 4
    assert _failed(ext, inv) == {}


def test_a_record_field_whose_header_is_missing_still_stops_the_reading():
    plan = {**PLAN, "columns": {**PLAN["columns"], "balance": {"col": {"header_regex": "(?i)^running total$"}}}}
    try:
        _read(EXPORT, plan)
    except ValueError as err:
        assert "matched 0 columns" in str(err)
    else:
        raise AssertionError("a missing record column must not be skipped")
