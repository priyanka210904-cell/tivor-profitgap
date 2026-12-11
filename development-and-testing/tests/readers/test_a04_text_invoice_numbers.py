"""A-04 (layer a): a duplicate invoice number blocks, whatever the number looks like. "INV-1001" was skipped because only
all-digit numbers were compared, so a reading plan that made every invoice LINE its own record passed steps 3 and 5
(J-2026-C5111D, 2026-11-12: matching, customer collections and step 7 all read lines as invoices)."""

from pg.checks.layer_a import _sequence


def _recs(*nos):
    return [{"record_id": f"R{k:04d}", "invoice_no": n} for k, n in enumerate(nos, start=1)]


def test_a_repeated_text_invoice_number_blocks():
    out = _sequence(_recs("INV-1001", "INV-1001", "INV-1003"))
    assert out["passed"] is False and out["evidence"]["duplicates"] == {"INV-1001": ["R0001", "R0002"]}


def test_text_numbers_with_no_repeat_pass_and_their_gaps_are_listed():
    out = _sequence(_recs("INV-1001", "INV-1003", "INV-1004"))
    assert out["passed"] is True and out["evidence"]["gaps_to_ask_about"] == ["INV-1002"]


def test_all_digit_numbers_work_as_before():
    out = _sequence(_recs("101", "102", "102"))
    assert out["passed"] is False and out["evidence"]["duplicates"] == {"102": ["R0002", "R0003"]}
