"""Decision 17, stage 1, at step 6: account ledgers (04 §6.3 `account_ledger`, e.g. a Tally bank book).

Owner rule, 2026-10-16: "The reader records the ledger's printed name from its header with its exact place in the file
(checked at step 6, like the A2 date), and a person confirms its class with a classification fact (like A1)."
So step 6 refuses a ledger with no printed name or no printed Dr/Cr side (its lines cannot be signed without it), and
G6 re-reads the printed name in the original. G6 also re-checks the printed controls 04 §6.3 states for this type
(as it does for trial balances): total debit and credit, opening to closing on the printed side, and a composite
"(as per details)" voucher equal to its parts (04 A-14).

The job is the pack's Indian synthetic sample (06 §3.5 G-IN). Made-up data only (S6); expected results come from the
ledgers the tests write.
"""

import pytest

import ledger_fixture as LF

BANK = [
    {"date": "02-04-2024", "vch": "Receipt", "no": "1", "party": "Kaveri Foods Pvt Ltd", "debit": "835050.00"},
    {"date": "05-04-2024", "vch": "Payment", "no": "2", "party": "Sunrise Estates", "credit": "110000.00"},
    {"date": "09-04-2024", "vch": "Payment", "no": "3", "credit": "41200.00", "description": "purchases April",
     "parts": [("Shakti Chemicals Pvt Ltd", "chemicals", "20500.00"), ("Prime Packaging", "cartons", "20700.00")]},
    {"date": "12-04-2024", "vch": "Contra", "no": "4", "party": "Cash", "credit": "15000.00"},
]


def _bank(**kw):
    args = dict(name="Current account - bank", opening="1250000.00", side="Dr")
    args.update(kw)
    return LF.account_ledger("F5", lines=BANK, **args)


def _step6(tmp_path, ledger):
    _, _, r6 = LF.job_with_files(tmp_path, [ledger])
    return r6


def test_a_ledger_with_its_printed_name_and_side_is_locked(tmp_path):
    r6 = _step6(tmp_path, _bank())
    assert r6["status"] == "passed", r6["problems"]


def test_a_ledger_that_prints_no_name_is_refused(tmp_path):
    r6 = _step6(tmp_path, _bank(name=None))
    assert r6["status"] == "escalated" and any("ledger_name" in p for p in r6["problems"]), r6["problems"]


@pytest.mark.parametrize("side", [None, "Debit", ""])
def test_a_ledger_without_a_printed_dr_or_cr_side_is_refused(tmp_path, side):
    led = _bank()
    if side is None:
        del led["envelope"]["controls"]["balance_side_positive"]
    else:
        led["envelope"]["controls"]["balance_side_positive"] = side
    r6 = _step6(tmp_path, led)
    assert r6["status"] == "escalated" and any("balance_side_positive" in p for p in r6["problems"]), r6["problems"]


def test_a_printed_name_the_original_does_not_show_fails_the_trace(tmp_path):
    led = _bank()
    led["envelope"]["controls"]["ledger_name"]["printed"] = "Packing credit A/c"   # the CSV says "Current account - bank"
    r6 = _step6(tmp_path, led)
    assert r6["status"] == "escalated"
    assert any("ledger_name" in p and "original" in p for p in r6["problems"]), r6["problems"]


@pytest.mark.parametrize("control,value,word", [
    ("total_debit", "835050.01", "total_debit"),
    ("total_credit", "166200.01", "total_credit"),   # the real credits are 1,66,200.00
    ("closing_balance", "1918850.01", "closing"),
])
def test_g6_rechecks_the_printed_controls(tmp_path, control, value, word):
    led = _bank()
    led["envelope"]["controls"][control] = value
    r6 = _step6(tmp_path, led)
    assert r6["status"] == "escalated" and any(word in p for p in r6["problems"]), r6["problems"]


def test_a_composite_voucher_must_equal_its_parts(tmp_path):
    led = _bank()
    part = next(r for r in led["envelope"]["records"] if r["parent_record_id"])
    part["credit"] = "20500.01"                               # parts now add to 41,200.01, the voucher prints 41,200.00
    part["printed"]["credit"] = LF.printed("20500.01")
    r6 = _step6(tmp_path, led)
    assert r6["status"] == "escalated" and any("as per details" in p or "composite" in p for p in r6["problems"]), \
        r6["problems"]


def test_a_cr_side_ledger_runs_its_balance_the_other_way(tmp_path):
    loan = LF.account_ledger("F6", "Packing credit loan A/c", [
        {"date": "03-04-2024", "vch": "Receipt", "no": "7", "party": "Current account - bank", "debit": "200000.00"},
        {"date": "15-04-2024", "vch": "Journal", "no": "8", "party": "PC interest", "credit": "12500.00"},
    ], opening="2500000.00", side="Cr")
    assert loan["envelope"]["controls"]["closing_balance"] == "2312500.00"     # 25,00,000 - 2,00,000 + 12,500
    r6 = _step6(tmp_path, loan)
    assert r6["status"] == "passed", r6["problems"]
