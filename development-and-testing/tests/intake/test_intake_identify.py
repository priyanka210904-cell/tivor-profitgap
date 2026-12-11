"""Step 1 intake, the code part (04 step 1; acceptance P1-1, P1-3). Checked against independent truth: the corpus
answer keys (document type, record dates), never against intake's own output."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from pg.intake.fingerprint import detect_format
from pg.intake.identify import identify, plausible
from pg.intake.compare import SAME_KIND
from pg.intake.twins import gaps, pair

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "development-and-testing" / "testdata" / "synthetic" / "corpus"
TRUTH = ROOT / "development-and-testing" / "testdata" / "synthetic" / "truth"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
READABLE = sorted(p.name for p in CORPUS.iterdir() if p.is_file() and not p.name.startswith("scanned_"))


def _truth_dates(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _truth_dates(v)
    elif isinstance(node, list):
        for v in node:
            yield from _truth_dates(v)
    elif isinstance(node, str) and ISO.match(node):
        yield node


def _facts(name: str, country: str = "US") -> dict:
    data = (CORPUS / name).read_bytes()
    return identify(data, detect_format(data, name), {"country": country})


@pytest.mark.parametrize("name", READABLE)
def test_the_kind_is_the_answer_keys_document_type(name):
    truth = json.loads((TRUTH / f"{name}.json").read_text(encoding="utf-8"))
    kind = _facts(name)["kind"]          # a bank book is a bank statement's same kind (pg.intake.compare.SAME_KIND)
    assert kind == truth["doc_type"] or frozenset({kind, truth["doc_type"]}) in SAME_KIND


@pytest.mark.parametrize("name", READABLE)
def test_the_period_covers_every_record_date_of_the_answer_key(name):
    """P1-1. A card or bank statement prints its billing period; a purchase can be dated a few days before the
    period starts (bought, then posted), so up to 7 days early is allowed there and only there."""
    facts = _facts(name)
    truth = sorted(_truth_dates(json.loads((TRUTH / f"{name}.json").read_text(encoding="utf-8"))["records"]))
    assert facts["period_from"] and facts["period_to"], facts
    start, end = date.fromisoformat(facts["period_from"]), date.fromisoformat(facts["period_to"])
    if truth:
        slack = timedelta(days=7) if facts["period_basis"] == "printed_range" else timedelta(0)
        assert start - slack <= date.fromisoformat(truth[0]) and date.fromisoformat(truth[-1]) <= end, (facts, truth[:1], truth[-1:])


def test_a_scan_is_stored_not_read():
    facts = _facts("scanned_statement_apr2024.pdf")
    assert facts["readable"] is False and "scan" in facts["problem"] and facts["kind"] is None


def test_an_impossible_date_is_reported_and_never_used_for_the_period():
    facts = _facts("sales_register_2023.xlsx")
    assert facts["impossible_dates"] == ["11/10/2203"]
    assert facts["period_to"] <= "2023-12-31"
    assert not plausible(date(2203, 11, 10)) and not plausible(date(3035, 1, 1)) and plausible(date(2023, 12, 31))


def test_an_excel_file_named_pdf_is_read_as_excel():
    """P1-3: by content, never by extension."""
    data = (CORPUS / "trial_balance_2023.xlsx").read_bytes()
    assert detect_format(data, "trial_balance_2023.pdf") == "xlsx"
    assert identify(data, detect_format(data, "x.pdf"), {"country": "US"})["kind"] == "trial_balance"


def test_only_the_last_four_characters_of_an_account_and_only_on_a_statement():
    assert _facts("meridian_card_statement_may2024.pdf")["account_last4"] == "4417"
    assert _facts("trial_balance_2023.xlsx")["account_last4"] is None        # 1000 is an account code there
    assert all(len(_facts(n)["account_last4"] or "1234") == 4 for n in READABLE)


def test_an_indian_tally_export_is_read_in_rupees_with_day_month_dates():
    path = ROOT / "development-and-testing" / "testdata" / "sample_in" / "source"
    bank = next(path.glob("bank_book_*.csv"))
    facts = identify(bank.read_bytes(), "csv", {"country": "IN"})
    assert facts["kind"] == "bank_book" and facts["currency"] == "INR"
    assert facts["period_from"].startswith("2023-04")          # Indian fiscal year: April


def test_a_tally_bank_book_printed_to_pdf_is_a_bank_book():
    from pg.intake.identify import find_kind
    lines = [(1, i, t) for i, t in enumerate(["Sample Agro Exports", "SAMPLETOWN", "CANARABANK Book",
                                               "1-Apr-23 to 31-Mar-24", "Page 1",
                                               "Date Particulars Vch Type Vch No. Debit Credit",
                                               "1-Apr-23 By Bank Charges Payment 2 9.81"], 1)]
    assert find_kind(lines) == "bank_book"
    assert find_kind([(2, 1, "CANARA BANK Book : 1-Apr-23 to 31-Mar-24 Page 2"),
                      (2, 2, "Date Particulars Vch Type Vch No. Debit Credit")]) == "bank_book"


def test_a_tester_who_describes_a_bank_book_in_full_words_agrees_with_code():
    """J-2026-97D6C2: three testers wrote this; each was read as "could not tell the kind" and the file stagnated."""
    from pg.intake.compare import kind_of_words
    for words in ("bank book ledger kept by the business in its accounts (not a bank-issued statement)",
                  "company bank book ledger (accounting software printout), not a bank-issued statement",
                  "bank book ledger from accounting software (the company's own CANARA BANK Book)"):
        assert kind_of_words(words) == "bank_book", words
    assert kind_of_words("bank statement (current account)") == "bank_statement"


TALLY_PDF_LINES = [(1, i, t) for i, t in enumerate(
    ["Sample Agro Exports", "SAMPLETOWN", "CANARABANK Book", "1-Apr-23 to 31-Mar-24", "Page 1",
     "Date Particulars Vch Type Vch No. Debit Credit",
     "1-Apr-23 By Bank Charges Payment 2 9.81",
     "4-Apr-23 To Export proceeds TT0412 USD 1200 @ 82.10 Receipt 3 98,520.00",
     "6-Apr-23 By Transfer to INR account Payment 4 1,000.00",
     "31-Mar-24 By Interest Payment 90 12.00"], 1)]


def test_a_tally_period_with_two_digit_years_is_its_printed_range_and_says_the_century_was_inferred():
    """Tally prints "1-Apr-23": the month name fixes day and month; only the century is inferred (04-PIPELINE
    "two-digit years by locale + fiscal year"), and the facts say so."""
    from pg.intake.identify import find_period, two_digit_years
    assert find_period(TALLY_PDF_LINES, "MDY") == ("2023-04-01", "2024-03-31", "printed_range_year_inferred")
    assert find_period(TALLY_PDF_LINES, "DMY") == ("2023-04-01", "2024-03-31", "printed_range_year_inferred")
    assert two_digit_years("\n".join(t for _, _, t in TALLY_PDF_LINES))
    assert not two_digit_years("April 23, 2024 - May 22, 2024")


def test_a_numeric_two_digit_year_is_still_never_read():
    from pg.core.dates import parse_printed, parse_printed_yy
    assert parse_printed_yy("1-Apr-23", "MDY") == (date(2023, 4, 1), True)
    assert parse_printed_yy("31-Mar-99", "DMY") == (date(1999, 3, 31), True)
    assert parse_printed_yy("31 Mar 2025", "DMY") == (date(2025, 3, 31), False)
    assert parse_printed_yy("12/31/23", "MDY") == (None, False)          # no month name: day and month unproven
    assert parse_printed_yy("31-Feb-23", "DMY") == (None, False)
    assert parse_printed("1-Apr-23", "DMY") is None                        # the strict reader is unchanged


def test_currencies_named_only_inside_transactions_fall_back_to_the_clients_own():
    """A foreign remittance's "USD" in one narration is not the book's currency; the tester must still agree."""
    from pg.intake.identify import find_currency
    text = "\n".join(t for _, _, t in TALLY_PDF_LINES)
    head = "\n".join(t for _, _, t in TALLY_PDF_LINES[:6])
    assert find_currency(text, "IN", head, "INR") == ("INR", "client_default")
    assert find_currency(text, "IN", head, "EUR") == (None, "mixed")      # the client's own is not among them
    assert find_currency(text + "\nAmounts in USD", "IN", head + "\nAmounts in USD", "INR") == ("USD", "printed")
    assert find_currency("Amounts in USD and INR", "IN", "Amounts in USD and INR", "INR") == (None, "mixed")


def test_a_tester_who_read_a_tally_period_as_printed_agrees():
    facts = {"kind": "bank_book", "period_from": "2023-04-01", "period_to": "2024-03-31", "currency": "INR",
             "units": "units"}
    seen = {**SEEN, "kind_seen": "Bank book", "account_seen": "CANNOT_DETERMINE", "currency_seen": "INR",
            "period_seen": {"start_printed": "1-Apr-23", "end_printed": "31-Mar-24"}}
    assert all(c["pass"] for c in compare(facts, seen, "MDY")), compare(facts, seen, "MDY")


MONTHLY_TOTALS_CSV = (
    "company_name,month,period_start,currency,unit,total_credit,total_debit,net_credit_debit,opening_balance,"
    "closing_balance,data_type\n"
    "Test Co,2023-04,2023-04-01,INR,₹ crore,126.71,98.1,28.61,250.0,278.61,SYNTHETIC\n"
    "Test Co,2023-05,2023-05-01,INR,₹ crore,130.88,99.79,31.09,278.61,309.7,SYNTHETIC\n").encode()


def test_one_accounts_monthly_totals_are_a_bank_statement_in_the_printed_scale():
    """Credit and debit totals between an opening and a closing balance; "₹ crore" sits right after a comma."""
    facts = identify(MONTHLY_TOTALS_CSV, "csv", {"country": "US"})
    assert facts["kind"] == "bank_statement"
    assert (facts["units"], facts["units_basis"]) == ("crores", "printed")
    assert (facts["currency"], facts["period_from"], facts["period_to"]) == ("INR", "2023-04-01", "2023-05-31")
    assert facts["period_basis"] == "months_in_rows"                      # the last row covers all of May


def test_a_tester_who_read_monthly_totals_and_the_last_month_as_printed_agrees():
    facts = identify(MONTHLY_TOTALS_CSV, "csv", {"country": "US"})
    seen = {**SEEN, "kind_seen": "monthly account summary spreadsheet (credits, debits, opening and closing balances)",
            "account_seen": "CANNOT_DETERMINE", "currency_seen": "INR", "units_seen": "crores",
            "period_seen": {"start_printed": "2023-04-01", "end_printed": "2023-05"}}
    assert all(c["pass"] for c in compare(facts, seen, "MDY")), compare(facts, seen, "MDY")
    early = {**seen, "period_seen": {"start_printed": "2023-04-01", "end_printed": "2023-04"}}
    assert not next(c for c in compare(facts, early, "MDY") if c["check_id"] == "period")["pass"]


def test_a_testers_words_for_monthly_totals_name_the_same_kind_as_code():
    """J-2026-11C2BC: the tester wrote this and the kind check said it could not tell the kind."""
    words = "Monthly credit and debit summary spreadsheet with balances, labelled synthetic test data"
    assert kind_of_words(words) == "bank_statement"
    assert kind_of_words("monthly sales report") is None                 # no account balances: not this kind


def test_a_testers_everyday_words_for_an_invoice_list_name_the_sales_register():
    """Sales 2025-2026.xlsx (Invoice No | Invoice Date | Customer Name | … | Value Euro | Value USD | INR): code
    read a sales register, and plain words for the same list were read as "could not tell the kind"."""
    for words in ("Export sales invoice list", "Sales invoice listing", "Export invoice list",
                  "Sales invoices (export) with Euro and USD values", "Invoice-wise export sales statement",
                  "Sales book", "Sales register (export invoices) — not a bank statement"):
        assert kind_of_words(words) == "sales_register", words
    assert kind_of_words("Purchase bills list") == "purchase_register"
    assert kind_of_words("Sales report") is None                         # may be a summary, not one row per invoice
    assert kind_of_words("Sales and purchase invoices") is None          # names two kinds: never a guess
    assert kind_of_words("bank statement, not a credit card statement") == "bank_statement"


def test_monthly_totals_are_marked_not_transactions_and_a_statement_is_not():
    assert "one row of totals per month" in identify(MONTHLY_TOTALS_CSV, "csv", {"country": "US"})["not_transactions"]
    rows = (b"Date,Description,Debit,Credit,Balance\n2023-04-03,NEFT CR TEST CO,,100.00,350.00\n"
            b"2023-04-05,RTGS DR TEST LTD,40.00,,310.00\n")
    assert identify(rows, "csv", {"country": "US"})["not_transactions"] is None


def test_the_intake_gate_sends_monthly_totals_to_a_person_at_once(monkeypatch):
    """No reading plan can read totals as transactions (step 3 fails A-10, A-11, A-13 every try), so step 1 asks a
    person now: no AI check is posted or waited for (whatever it said, the file must change), escalated at once
    (leave the file out), never retried."""
    from types import SimpleNamespace

    from services.orchestrator import intake_step

    facts = identify(MONTHLY_TOTALS_CSV, "csv", {"country": "US"})
    monkeypatch.setattr(intake_step, "identify_file", lambda conn, job_id, file_id: facts)
    monkeypatch.setattr(intake_step, "_facts", lambda job_id, file_id: facts)
    monkeypatch.setattr(intake_step, "first_last_images", lambda *a: pytest.fail("no page images for an AI check"))
    monkeypatch.setattr(intake_step, "accepted_payload", lambda *a: pytest.fail("no AI answer is waited for"))
    ctx = SimpleNamespace(conn=None, job={"id": "j1"}, step={"file_id": "f1"}, tasks=[])
    assert intake_step.IntakeStep().make_tasks(ctx) == []
    result = intake_step.IntakeStep().gate(ctx)
    assert result.outcome == "failed" and result.is_bug                 # escalated at once, no retry
    assert [c["check_id"] for c in result.checks] == ["one_transaction_per_row"]
    assert "transaction-level export" in result.checks[0]["note"]


def test_a_trial_balance_with_opening_and_closing_columns_is_still_a_trial_balance():
    data = b"Trial Balance\nAccount,Opening Balance,Debit,Credit,Closing Balance\nCash,10.00,5.00,2.00,13.00\n"
    assert identify(data, "csv", {"country": "US"})["kind"] == "trial_balance"


def test_a_rupee_sign_before_the_scale_word_is_read_and_a_word_ending_in_in_is_not():
    from pg.intake.identify import find_units
    assert find_units("Amount,₹ lakh") == ("lakhs", "printed")
    assert find_units("(₹ in crores)") == ("crores", "printed")
    assert find_units("Margin crores of rows") == ("units", "no_scale_note")


# --- across files: twins and gaps ---------------------------------------------------------------------------------

def _f(fid, fmt, kind, start, end, acct=None):
    return {"file_id": fid, "format": fmt, "kind": kind, "account_last4": acct, "period_from": start, "period_to": end}


def test_the_same_statement_as_pdf_and_excel_is_a_twin_pair():
    files = [_f("a", "pdf", "bank_statement", "2024-04-01", "2024-04-30", "5528"),
             _f("b", "xlsx", "bank_statement", "2024-04-01", "2024-04-30", "5528"),
             _f("c", "pdf", "bank_statement", "2024-05-01", "2024-05-31", "5528")]
    out = pair(files)
    assert out["pairs"] == [("a", "b")] and out["one_version"] == ["c"] and out["unsure"] == []


def test_two_candidates_or_a_partial_overlap_is_a_question_never_a_guess():
    two = [_f("a", "pdf", "bank_statement", "2024-04-01", "2024-04-30"),
           _f("b", "xlsx", "bank_statement", "2024-04-01", "2024-04-30"),
           _f("c", "csv", "bank_statement", "2024-04-01", "2024-04-30")]
    assert pair(two)["pairs"] == [] and pair(two)["unsure"]
    part = [_f("a", "pdf", "bank_statement", "2024-04-01", "2024-04-30"),
            _f("b", "xlsx", "bank_statement", "2024-04-20", "2024-05-20")]
    assert pair(part)["pairs"] == [] and pair(part)["unsure"] == [("a", ["b"])]


def test_different_accounts_or_the_same_format_never_pair():
    files = [_f("a", "pdf", "bank_statement", "2024-04-01", "2024-04-30", "1111"),
             _f("b", "xlsx", "bank_statement", "2024-04-01", "2024-04-30", "2222"),
             _f("c", "pdf", "bank_statement", "2024-04-01", "2024-04-30", "1111")]
    assert pair(files)["pairs"] == [] and pair(files)["one_version"] == ["a", "b", "c"]


def test_a_missing_month_between_statements_is_a_gap():
    """P1-2: removing one month produces a gap (a question, never a stop: the gate lists it)."""
    files = [_f("j", "pdf", "bank_statement", "2024-01-01", "2024-01-31", "5528"),
             _f("f", "pdf", "bank_statement", "2024-02-01", "2024-02-29", "5528"),
             _f("a", "pdf", "bank_statement", "2024-04-01", "2024-04-30", "5528"),
             _f("x", "pdf", "credit_card_statement", "2024-01-01", "2024-03-31", "4417")]
    assert gaps(files) == [{"kind": "bank_statement", "account_last4": "5528", "month": "2024-03"}]


# --- the gate's comparison: code's reading against the tester's (route page_image) -------------------------------

from pg.intake.compare import compare, kind_of_words   # noqa: E402
from pg.schemas import validate   # noqa: E402

SEEN = {"file_id": "f1", "kind_seen": "Credit card statement", "entity_seen": "Meridian Bank", "account_seen": "4417",
        "period_seen": {"start_printed": "April 23, 2024", "end_printed": "May 22, 2024"}, "currency_seen": "USD",
        "units_seen": "units", "locator": {"page": 1}, "basis": "page 1 header", "model_self_report": "test",
        "canaries_seen": []}


def test_a_tester_who_saw_the_same_agrees_on_every_field():
    checks = compare(_facts("meridian_card_statement_may2024.pdf"), SEEN, "MDY")
    assert [c["check_id"] for c in checks] == ["kind", "period", "currency", "units", "account"]
    assert all(c["pass"] for c in checks), checks


@pytest.mark.parametrize("field, value, check", [
    ("kind_seen", "Bank statement", "kind"),
    ("period_seen", {"start_printed": "April 1, 2024", "end_printed": "April 30, 2024"}, "period"),
    ("currency_seen", "INR", "currency"),
    ("units_seen", "thousands", "units"),
    ("account_seen", "9999", "account"),
    ("kind_seen", "CANNOT_DETERMINE", "kind"),
])
def test_any_difference_fails_that_field(field, value, check):
    checks = {c["check_id"]: c for c in compare(_facts("meridian_card_statement_may2024.pdf"), {**SEEN, field: value}, "MDY")}
    assert checks[check]["pass"] is False and all(c["pass"] for k, c in checks.items() if k != check)


def _unmarked_facts() -> dict:
    """A file that prints amounts with no currency mark: code used the client's own currency (basis client_default)."""
    return {**_facts("meridian_card_statement_may2024.pdf"), "currency": "USD", "currency_basis": "client_default"}


def test_an_unmarked_file_passes_currency_when_the_check_cannot_see_one_and_says_whose_currency_it_is():
    """D120 (default, owner can change): the page prints no currency, so a check that cannot see one agrees with code,
    whose currency comes from the client's record and is labelled so."""
    checks = {c["check_id"]: c for c in compare(_unmarked_facts(), {**SEEN, "currency_seen": "CANNOT_DETERMINE"}, "MDY")}
    assert checks["currency"]["pass"] is True
    assert "not printed" in checks["currency"]["note"] and "client" in checks["currency"]["note"]


def test_an_unmarked_file_still_fails_when_the_check_sees_a_different_currency():
    checks = {c["check_id"]: c for c in compare(_unmarked_facts(), {**SEEN, "currency_seen": "INR"}, "MDY")}
    assert checks["currency"]["pass"] is False


@pytest.mark.parametrize("seen", ["CANNOT_DETERMINE", ""])
def test_a_printed_currency_still_needs_the_check_to_see_it(seen):
    facts = {**_facts("meridian_card_statement_may2024.pdf"), "currency": "USD", "currency_basis": "printed_code"}
    checks = {c["check_id"]: c for c in compare(facts, {**SEEN, "currency_seen": seen}, "MDY")}
    assert checks["currency"]["pass"] is False


def test_an_unmarked_file_with_no_answer_at_all_still_fails():
    checks = {c["check_id"]: c for c in compare(_unmarked_facts(), {**SEEN, "currency_seen": ""}, "MDY")}
    assert checks["currency"]["pass"] is False


def test_no_printed_units_label_passes_when_the_check_cannot_see_one():
    """D120 (as for currency): no "in thousands" or other label is printed, so code reads plain units and says so;
    a check that cannot see a label agrees. A label the check does see must still match."""
    facts = {**_facts("meridian_card_statement_may2024.pdf"), "units": "units", "units_basis": "no_scale_note"}
    ok = {c["check_id"]: c for c in compare(facts, {**SEEN, "units_seen": "CANNOT_DETERMINE"}, "MDY")}
    assert ok["units"]["pass"] is True and "not printed" in ok["units"]["note"]
    bad = {c["check_id"]: c for c in compare(facts, {**SEEN, "units_seen": "thousands"}, "MDY")}
    assert bad["units"]["pass"] is False
    printed = {**facts, "units_basis": "printed_note"}
    assert {c["check_id"]: c for c in compare(printed, {**SEEN, "units_seen": "CANNOT_DETERMINE"}, "MDY")}["units"]["pass"] is False


@pytest.mark.parametrize("words, kind", [
    ("Sales invoice line register: invoice lines by customer, ending in a grand total row", "sales_register"),
    ("sales register", "sales_register"),
    ("Bank statement of a checking account", "bank_statement"),
    ("Trial balance as at year end", "trial_balance"),
    ("Bank account transaction register: date, description, amount and balance columns", "bank_statement"),
    ("Bank transactions export", "bank_statement"),
    ("A spreadsheet of sales invoice lines (invoice number, date, customer, item, quantity, rate, line amount, "
     "invoice total). The last line is a grand total.", "sales_register"),
    ("Vendor bills listed one per line", "purchase_register"),
    ("Bank statement showing customer invoice payments", "bank_statement"),
])
def test_a_plain_description_naming_one_kind_maps_to_it(words, kind):
    assert kind_of_words(words) == kind


@pytest.mark.parametrize("words", ["CANNOT_DETERMINE", "A list of transactions", "a sales register and a bank statement",
                                   "Credit card statement from the bank"])
def test_a_description_naming_no_kind_or_two_kinds_is_not_a_kind(words):
    assert kind_of_words(words) is None


def test_what_code_could_not_find_is_never_a_pass():
    checks = compare({"kind": None, "period_from": None, "period_to": None, "currency": None, "units": "units"},
                     SEEN, "MDY")
    assert {c["check_id"] for c in checks if not c["pass"]} == {"kind", "period", "currency"}


def test_an_as_at_document_agrees_on_its_one_date():
    seen = {**SEEN, "kind_seen": "Trial balance", "account_seen": "CANNOT_DETERMINE",
            "period_seen": {"start_printed": "CANNOT_DETERMINE", "end_printed": "31 December 2023"}}
    assert all(c["pass"] for c in compare(_facts("trial_balance_2023.xlsx"), seen, "MDY"))


def test_the_testers_words_map_to_codes_kinds():
    assert kind_of_words("general ledger") == "general_ledger"
    assert kind_of_words("Profit and Loss by Month") == "profit_and_loss"
    assert kind_of_words("CANNOT_DETERMINE") is None


def test_the_submission_schema_takes_a_good_check_and_refuses_a_full_account_number():
    assert validate("ai/intake_check.v1", SEEN) == []
    assert validate("ai/intake_check.v1", {**SEEN, "account_seen": "123456784417"})
    assert validate("ai/intake_check.v1", {**SEEN, "locator": {"page": "1"}})            # pages are integers (item 97)


def test_an_account_sent_as_a_number_or_in_quote_marks_is_the_same_four_characters():
    """A chat client may turn "4417" into the JSON number 4417; the schema wants text (refused twice = try used)."""
    from services.mcp.tools.submit import account_text
    assert account_text(4417) == "4417" and account_text(417) == "0417"
    assert account_text('"4417"') == "4417" and account_text("'AB12'") == "AB12"
    assert account_text("4417") == "4417" and account_text("CANNOT_DETERMINE") == "CANNOT_DETERMINE"
    assert account_text(123456) == 123456 and account_text(True) is True      # left for the schema to refuse


# --- a Tally bank book printed to PDF or Word (synthetic, generator g6) ------------------------------------------

@pytest.mark.parametrize("name", ["tally_bank_book_fy2023-24.pdf", "tally_bank_book_fy2023-24.docx"])
def test_a_tally_bank_book_printed_to_pdf_or_word_is_a_bank_book_for_its_printed_year(name):
    """Tally prints "Date, Particulars, Vch Type, Vch No., Debit, Credit" under the bank ledger's name and a period
    "1-Apr-23 to 31-Mar-24". The two-digit years are read as 20yy only because the range is a plausible year of
    books, and the basis says the century was inferred."""
    facts = _facts(name, "IN")
    assert facts["kind"] == "bank_book" and facts["currency"] == "INR"
    assert (facts["period_from"], facts["period_to"], facts["period_basis"]) == \
        ("2023-04-01", "2024-03-31", "printed_range_year_inferred")


def test_the_same_tally_bank_book_as_pdf_and_word_is_a_twin_pair():
    files = [{"file_id": n.rsplit(".", 1)[1], **_facts(n, "IN")}
             for n in ("tally_bank_book_fy2023-24.pdf", "tally_bank_book_fy2023-24.docx")]
    assert [set(p) for p in pair(files)["pairs"]] == [{"pdf", "docx"}]


def test_a_two_digit_year_range_that_runs_backwards_is_not_a_period():
    from pg.intake.identify import find_period
    assert find_period([(1, 1, "1-Apr-24 to 31-Mar-23")], "DMY")[2] != "printed_range_year_inferred"


def test_due_dates_are_not_part_of_the_period(tmp_path):
    """J-2026-AFE04F: a sales register's invoices end on 31 Mar 2026, its due dates on 30 Apr 2026; the period is the
    invoices', so the intake check (which reads the invoice dates) agrees."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Invoice_No", "Invoice_Date", "Due_Date", "Customer_Name", "Taxable_Value"])
    ws.append(["S-1", date(2025, 4, 1), date(2025, 5, 1), "Test Buyer (synthetic)", 100])
    ws.append(["S-2", date(2026, 3, 31), date(2026, 4, 30), "Test Buyer (synthetic)", 200])
    path = tmp_path / "sales.xlsx"
    wb.save(path)
    facts = identify(path.read_bytes(), "xlsx", {"country": "IN", "date_order": "DMY"})
    assert (facts["period_from"], facts["period_to"]) == ("2025-04-01", "2026-03-31")


def test_an_export_register_with_several_currency_columns_is_in_the_clients_currency(tmp_path):
    """An export sales register printing each invoice in EUR, USD and INR columns (D115): code could not tell the
    currency and step 1 failed. The client's own currency is one of the columns, so it is used (client_default)."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Invoice No", "Invoice Date", "Customer Name", "Description", "Value Euro", "Value USD", "INR"])
    ws.append([1, "18.04.2025", "Test Buyer SAS (synthetic)", "Test goods", 1000, None, 95000])
    ws.append([2, "20.03.2026", "Test Buyer SL (synthetic)", "Test goods", None, 1200, 101000])
    path = tmp_path / "export_sales.xlsx"
    wb.save(path)
    facts = identify(path.read_bytes(), "xlsx", {"country": "IN", "currency": "INR", "date_order": "DMY"})
    assert (facts["currency"], facts["currency_basis"]) == ("INR", "client_default")
    other = identify(path.read_bytes(), "xlsx", {"country": "US", "currency": "USD", "date_order": "MDY"})
    assert other["currency"] == "USD"                                  # still the client's own, never a guess


# J-2026-C3A915, 2026-11-13: a 10-K statements workbook. The check described it as "Consolidated financial statements:
# a balance sheet and a cash flow statement" (the first and last sheets); "balance sheet" was matched and the kind
# disagreed with code's "annual report". A description naming the set of financial statements names the set.
@pytest.mark.parametrize("words", ["Consolidated financial statements: a balance sheet and a cash flow statement",
                                   "Financial statements (10-K)", "Form 10-K financial statements workbook",
                                   "Annual report: consolidated balance sheets and statements of cash flows"])
def test_a_description_of_the_financial_statements_names_the_annual_report(words):
    assert kind_of_words(words) == "annual_report"


def test_a_balance_sheet_alone_is_still_a_balance_sheet():
    assert kind_of_words("Balance sheet as at March 31, 2024") == "balance_sheet"
