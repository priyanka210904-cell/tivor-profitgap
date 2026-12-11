"""Reshape R1-1: step 1's page check is skipped only for a repeat of a checked layout with every fact printed (owner
2026-12-08). The repeat rule (`layout_checked_before`) needs the database and runs in the e2e tests."""
from services.orchestrator.intake_step import why_check

SURE = {"format": "xlsx", "kind": "bank_statement", "period_basis": "printed_range", "year_inferred": False,
        "currency_basis": "printed", "units_basis": "no_scale_note", "impossible_dates": [], "account_last4": "4521",
        "layout": "xlsx:abc"}


def test_an_exact_file_with_every_fact_printed_needs_no_page_check() -> None:
    assert why_check(SURE) is None


def test_any_doubt_keeps_the_page_check() -> None:
    for change in ({"format": "pdf"}, {"format": "docx"}, {"kind": None}, {"period_basis": "dates_in_body"},
                   {"year_inferred": True}, {"currency_basis": "client_default"}, {"impossible_dates": ["2023-02-30"]},
                   {"account_last4": None}, {"layout": None},
                   {"kind": "trial_balance"}):                       # no scale note on a TB: the page may print one
        assert why_check({**SURE, **change}) is not None, change


def test_a_printed_scale_lets_a_trial_balance_through() -> None:
    assert why_check({**SURE, "kind": "trial_balance", "units_basis": "printed"}) is None
