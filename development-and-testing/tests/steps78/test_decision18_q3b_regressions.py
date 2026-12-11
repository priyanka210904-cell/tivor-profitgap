"""Regression tests for the owner's decision record of 2026-10-16 on spec question Q3b
(build/reports/spec-c7-29-ai-proposed-matches.md §7.2 item 4, §11 Q3b; build/DECISIONS.md):

Decision 2 (part payments): "The first build must not automatically reopen or re-match a part payment solely because a
subsequently identified deduction would make the payment equal to the invoice amount. Existing part-payment behavior
and D3's approved scope remain unchanged." The part-payment behaviour exists today (04 §10.2b pass 3; CONTRACT.md §4),
so its regression tests run now, on BOTH engines, which must agree byte for byte.

Decision 1 (applying a person's choice): "the selection must be recorded and locked. Step 8 must then be rerun with the
selection respected, followed by a second AI round for eligible unmatched payments and question generation for cases
that remain unresolved." Its first two tests run on engine contract v8 (8a.1, 2026-10-22: ambiguous payments are left
unmatched, owner decision Q16; a person's choice is a pinned match). The other two need the database and the job
engine (the answers applied before step 10, 02 §9.2) and run in development-and-testing/tests/mcp/test_match_answers_engine.py.

Expected values come from the amounts the tests write (synthetic only, S6), never from an engine.
"""

from test_matching_rule import _run



# ---------------------------------------------------------------- decision 2: part payments are never reopened

def test_a_later_credit_note_never_reopens_a_part_payment(tmp_path):
    # invoice 1,000.00; payment 990.00 is 1% short (beyond the 0.5% tolerance): a part payment, 10.00 stays open.
    # A credit note for exactly the 10.00 arrives later: it would make the payment equal the invoice, and still the
    # part payment stands, the 10.00 stays open, and nothing is netted.
    by, unmatched, opens, metrics = _run(tmp_path, [(0, "P1", 100_000), (40, "P1", -1_000)], [(30, "P1", 99_000)])
    assert by["F1-R0001"]["pass"] == "partial" and by["F1-R0001"]["invoice_ids"] == ["F2-R0001"]
    assert by["F1-R0001"]["difference"] == "0.000000"
    assert opens == {"F2-R0001": "10.000000"}                    # the credit note is not an invoice to pay
    assert unmatched == []
    assert metrics[("revenue_invoiced", "FY2022")] == "990.000000"   # the credit note counts in revenue only


def test_another_receipt_may_still_pay_what_a_part_payment_left_open(tmp_path):
    # Decision 2 keeps existing behaviour: the open 10.00 is offered to other receipts; the part payment is untouched.
    # Every receipt goes through pass 1, then pass 2, then pass 3 (CONTRACT.md §4): in pass 1 the invoice is still
    # fully open (1,000.00), so the 10.00 is not exact there; in pass 3 it pays the 10.00 left open, as a part payment.
    by, unmatched, opens, _ = _run(tmp_path, [(0, "P1", 100_000)], [(30, "P1", 99_000), (50, "P1", 1_000)])
    assert (by["F1-R0001"]["pass"], by["F1-R0001"]["invoice_ids"]) == ("partial", ["F2-R0001"])
    assert (by["F1-R0002"]["pass"], by["F1-R0002"]["invoice_ids"]) == ("partial", ["F2-R0001"])
    assert opens == {} and unmatched == []


def test_a_part_payment_is_not_turned_into_a_tolerance_match_by_a_later_record(tmp_path):
    # 994.99 is just beyond -0.5% of 1,000.00, so it is a part payment; a later 5.01 receipt of the same party pays
    # the open 5.01 (also in pass 3), and the first payment stays a part payment, never re-matched as a 0.5% match.
    by, _, opens, _ = _run(tmp_path, [(0, "P1", 100_000)], [(30, "P1", 99_499), (60, "P1", 501)])
    assert (by["F1-R0001"]["pass"], by["F1-R0001"]["difference"]) == ("partial", "0.000000")
    assert by["F1-R0002"]["pass"] == "partial"
    assert opens == {}


# ---------------------------------------------------------------- decision 1: a person's choice

AMBIGUOUS = ([(0, "P1", 10_000), (1, "P1", 20_000), (2, "P1", 30_000)],     # A 100.00, B 200.00, C 300.00
             [(10, "P1", 30_000), (20, "P1", 30_000)])                      # R1 300.00, R2 300.00


def test_an_ambiguous_payment_is_reported_with_its_alternative(tmp_path):
    """R1 = 300.00 is paid exactly by C alone or by A + B. Owner decision Q16 (2026-10-22, "leave it unmatched")
    replaces this test's first expectation ("code takes C"): neither engine matches R1; both report it as ambiguous with
    both sets, C first (fewest invoices first), and it becomes a question for a person (D3). With every invoice still
    open, R2 = 300.00 is ambiguous too."""
    from test_contract_v8 import _engines
    m = _engines(tmp_path, *AMBIGUOUS)["matching"]
    assert m["matches"] == [] and m["unmatched_receipts"] == ["F1-R0001", "F1-R0002"]
    assert [(a["receipt_id"], a["combinations"]) for a in m["ambiguous_receipts"]] ==         [("F1-R0001", [["F2-R0003"], ["F2-R0001", "F2-R0002"]]), ("F1-R0002", [["F2-R0003"], ["F2-R0001", "F2-R0002"]])]


def test_a_persons_choice_is_respected_on_the_rerun_and_changes_later_matches(tmp_path):
    """The person chooses A + B for R1. Step 8 runs again with that choice (contract v8 `pinned_matches`): R1 -> [A, B],
    and R2 = 300.00 now pays C exactly. Both engines agree byte for byte. (The new model version and the stale later
    steps are sub-step 8a's wiring, 8a.7.)"""
    from test_contract_v8 import _engines
    pins = [{"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0001", "F2-R0002"], "pass": "exact"}]
    m = _engines(tmp_path, *AMBIGUOUS, pinned=pins)["matching"]
    by = {x["receipt_id"]: (x["invoice_ids"], x["source"]) for x in m["matches"]}
    assert by == {"F1-R0001": (["F2-R0001", "F2-R0002"], "answer"), "F1-R0002": (["F2-R0003"], "code")}
    assert m["ambiguous_receipts"] == []


# The rest of decision 1 (the choice recorded, locked and audited; the second 8a round over payments left unmatched)
# needs the database and the job engine, so it runs in development-and-testing/tests/mcp/test_match_answers_engine.py:
# test_a_recorded_choice_is_locked_and_audited, test_after_the_rerun_a_second_ai_round_covers_only_payments_left_unmatched.
