"""Step 1 gate, per file (04 step 1 "Gate: every file has a known type, period, currency and units, and the tester
agrees on each"). The tester looked at the first and last page images (route page_image); code read the text.

    checks = compare(facts, seen, date_order="MDY")    # [{check_id, pass, note}]; all pass = the file is identified

`facts` = pg.intake.identify.identify(); `seen` = the tester's intake_check.v1 submission. A value either side
cannot determine is never a pass: code's guess is checked a different way, or a person decides (N5, W1).
"""

from __future__ import annotations

import calendar
import re
from datetime import date

from pg.core.dates import parse_printed, parse_printed_yy
from pg.intake.identify import (BANK_BOOK, HEADER_KINDS, KINDS, find_kind, month_of, monthly_totals)

CANNOT = "CANNOT_DETERMINE"
KIND_WORDS = {name: name.replace("_", " ") for name, _ in KINDS} | {"bank_book": "bank book"}
# The same document said two ways: a bank book is the client's own record of a bank account; a card statement is
# a statement. Only these pairs count as agreeing; any other difference is a disagreement.
SAME_KIND = {frozenset({"bank_statement", "bank_book"})}
FINANCIAL_STATEMENTS = re.compile(r"\bfinancial statements\b|\bform 10-?k\b|\b10-?k\b", re.I)
# "not a bank statement", "rather than a ledger": the words up to the next break name a kind ruled out
NEGATED = re.compile(r"\b(?:not|never|rather than|instead of)\s+(?:an?\s+|the\s+)?[^,;.()\n—–]*", re.I)
REGISTER_WORDS = {
    "sales_register": ({"sales", "sale", "export", "exports"}, {"invoice", "invoices", "invoiced", "book", "daybook"}),
    "purchase_register": ({"purchase", "purchases", "import", "imports"}, {"bill", "bills", "invoice", "invoices",
                                                                          "book", "daybook"}),
}


def kind_of_words(words: str) -> str | None:
    """The tester's plain words as one of code's kinds (the same phrase list code uses)."""
    if not words or words.strip().upper() == CANNOT:
        return None
    text = words.strip()
    for name, plain in KIND_WORDS.items():
        if text.lower().replace("-", " ") == plain:
            return name
    if BANK_BOOK.search(text):                  # "bank book ledger ... not a bank-issued statement": named first, so
        return "bank_book"                      # the statement it is contrasted with is not read as the kind
    if FINANCIAL_STATEMENTS.search(text):
        # the set of statements (a 10-K workbook) names the annual report, even when the statements it holds are
        # listed after it (J-2026-C3A915: "Consolidated financial statements: a balance sheet and ...")
        return "annual_report"
    # A kind the tester rules out ("…, not a bank statement") is not a kind the description names.
    text = NEGATED.sub(" ", text)
    # A plain description ("Sales invoice line register: …") names a kind when it holds every word of exactly one
    # kind's name, or one kind's phrase; a description naming two kinds, or none, names no kind (never a guess).
    said = set(re.sub(r"[^a-z]+", " ", text.lower()).split())
    found = {name for name, plain in KIND_WORDS.items() if set(plain.split()) <= said}
    phrase = find_kind([(0, 1, text)])
    found |= {phrase} if phrase else set()
    if not found:
        # A list of one's own invoices in everyday words ("Export sales invoice list", "Sales invoices (export) with
        # Euro and USD values", "Sales book"): sales or export words with invoice or book words name the sales
        # register; purchase words with bill or invoice words, the purchase register. "Sales report" alone stays
        # unnamed: a report may be a summary, not one row per invoice.
        for name, (subject, document) in REGISTER_WORDS.items():
            if said & subject and said & document:
                found.add(name)
    if not found and (monthly_totals(text) or _monthly_words(text)):
        found = {"bank_statement"}              # one account's monthly totals: code reads the same from its columns
    if not found:
        # D120: a description naming no kind but the columns code reads a kind from (pg.intake.identify
        # HEADER_KINDS: invoice + customer = sales register) names that kind, as the header row does for code.
        found = {name for name, words in HEADER_KINDS
                 if all(any(w.startswith(word) for w in said) for word in words)}
    if not found and "bank" in said:
        # D120: a description of a bank's own transactions that names no other kind ("Bank account transaction
        # register", "Bank transactions export") is a bank statement; a bank book counts the same (SAME_KIND).
        found = {"bank_statement"}
    return found.pop() if len(found) == 1 else None


def _monthly_words(text: str) -> bool:
    """A tester's plain words for one account's monthly totals ("Monthly credit and debit summary spreadsheet with
    balances"): code reads the same file from its month, credit, debit and balance columns (identify.monthly_totals,
    which also wants the opening and closing headers). Whether the rows are transactions is a separate check."""
    t = text.lower().replace("_", " ")
    return all(w in t for w in ("month", "credit", "debit", "balance"))


def _printed_day(printed: str | None, date_order: str, *, first: bool) -> date | None:
    """A printed date; a month printed on its own ("2026-03") is its first day as a start, its last day as an end."""
    text = (printed or "").strip()
    day, _ = parse_printed_yy(text, date_order)
    month = None if day else month_of(text)
    if month is None:
        return day
    return date(*month, 1) if first else date(*month, calendar.monthrange(*month)[1])


def _check(check_id: str, ok: bool, note: str) -> dict:
    return {"check_id": check_id, "pass": ok, "note": note}


def compare(facts: dict, seen: dict, date_order: str) -> list[dict]:
    out = []
    code_kind, tester_kind = facts.get("kind"), kind_of_words(seen.get("kind_seen", ""))
    if code_kind is None:
        out.append(_check("kind", False, "code could not tell what kind of document this is; a person picks it"))
    elif tester_kind is None:
        out.append(_check("kind", False, f"the check could not tell the kind (code read {code_kind.replace('_', ' ')})"))
    else:
        agree = tester_kind == code_kind or frozenset({tester_kind, code_kind}) in SAME_KIND
        out.append(_check("kind", agree, f"both read {code_kind.replace('_', ' ')}" if agree else
                          f"code read {code_kind.replace('_', ' ')}, the check saw {tester_kind.replace('_', ' ')}"))

    period = seen.get("period_seen") or {}
    start = _printed_day(period.get("start_printed"), date_order, first=True)
    end = _printed_day(period.get("end_printed"), date_order, first=False)
    if not facts.get("period_from") or not facts.get("period_to"):
        out.append(_check("period", False, "code could not find the period"))
    elif end is None:
        out.append(_check("period", False, "the check could not read the period's last date"))
    else:
        point = facts["period_from"] == facts["period_to"]            # "as at": one date
        ok = end.isoformat() == facts["period_to"] and (point and start in (None, end) or
                                                        start is not None and start.isoformat() == facts["period_from"])
        out.append(_check("period", ok, f"both read {facts['period_from']} to {facts['period_to']}" if ok else
                          f"code read {facts['period_from']} to {facts['period_to']}, the check saw "
                          f"{period.get('start_printed')} to {period.get('end_printed')}"))

    currency = (seen.get("currency_seen") or "").upper()
    if not facts.get("currency"):
        out.append(_check("currency", False, "code could not tell the currency"))
    elif facts.get("currency_basis") == "client_default" and currency == CANNOT:
        # D120 (default, owner can change): the file prints no currency, so code used the client's own and says so;
        # a check that cannot see one on the page agrees with that. A currency it does see must still match.
        out.append(_check("currency", True, f"not printed in the file; the client's currency ({facts['currency']}) "
                                            "is used"))
    else:
        ok = currency == facts["currency"]
        out.append(_check("currency", ok, f"both read {currency}" if ok else
                          f"code read {facts['currency']}, the check saw {currency or 'nothing'}"))

    units = seen.get("units_seen") or ""
    if facts.get("units") and facts.get("units_basis") == "no_scale_note" and units == CANNOT:
        # D120, as for currency: no units label is printed, so code reads plain units and says so; a check that
        # cannot see a label agrees. A label it does see must still match.
        out.append(_check("units", True, f"units label not printed in the file; read as {facts['units']}"))
    else:
        ok = bool(facts.get("units")) and units == facts["units"]
        out.append(_check("units", ok, f"both read {units}" if ok else
                          f"code read {facts.get('units') or 'nothing'}, the check saw {units or 'nothing'}"))

    acct = seen.get("account_seen") or CANNOT
    if facts.get("account_last4") and acct != CANNOT:          # an account both sides read must be the same one
        ok = acct == facts["account_last4"]
        out.append(_check("account", ok, "the same account" if ok else "a different account"))
    return out
