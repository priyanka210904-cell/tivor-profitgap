"""Step 1, the worker (04 step 1 "Worker: code (`intake.fingerprint`)"): what one file is, read by code.

    facts = identify(data, fmt, locale={"country": "US", "date_order": "MDY"})
    facts["kind"]            # bank_statement | credit_card_statement | general_ledger | trial_balance | ... | None
    facts["period_from"], facts["period_to"]        # ISO dates or None, with facts["period_basis"] saying how
    facts["currency"], facts["units"], facts["account_last4"]

The file is read through reader A's engine (pg.parsers.inventory_a), so intake sees exactly the printed text the
readers will use. Nothing is guessed (N5): a fact the file does not show stays None and the gate asks. The one
default is the client's own currency when the file prints amounts without any currency mark; the result says so
(`currency_basis = "client_default"`), and the tester, who looks at the page, must still agree.

No client value leaves this module except the last 4 characters of an account (04 intake_check.v1) and dates.
"""

from __future__ import annotations

import calendar
import hashlib
import re
from datetime import date, timedelta

from pg.core.dates import parse_printed, parse_printed_yy

# --- what kind of document: the first phrase that matches, in this order (title lines first) -------------------

KINDS: list[tuple[str, re.Pattern]] = [
    ("trial_balance", re.compile(r"\btrial balance\b", re.I)),
    ("general_ledger", re.compile(r"\bgeneral ledger\b|\bgl detail\b|\btransaction detail by account\b", re.I)),
    ("balance_sheet", re.compile(r"\bbalance sheet\b|\bstatement of financial position\b", re.I)),
    ("profit_and_loss", re.compile(r"\bprofit (?:and|&) loss\b|\bincome statement\b|\bstatement of operations\b"
                                   r"|\bp\s?&\s?l\b", re.I)),
    ("sales_register", re.compile(r"\bsales (?:register|journal|day ?book)\b|\binvoice register\b", re.I)),
    ("purchase_register", re.compile(r"\bpurchase (?:register|journal|day ?book)\b", re.I)),
    ("credit_card_statement", re.compile(r"\bcredit card\b|\bcard (?:statement|account)\b|\bcardmember\b"
                                         r"|\bcredit line\b|\bminimum payment due\b|\bbilling cycle\b", re.I)),
    ("account_ledger", re.compile(r"\b(?:vendor|supplier|customer|accounts payable|accounts receivable|party)"
                                  r"(?: account)? ledger\b|\bledger account\b|\bstatement of account\b", re.I)),
    ("bank_statement", re.compile(r"\b(?:checking|savings|current|business) account\b|\baccount statement\b"
                                  r"|\bbank statement\b|\bcredit union\b|\bstatement period\b"
                                  r"|\b(?:business |personal )?checking\b", re.I)),
    ("payroll_register", re.compile(r"\bpayroll (?:register|summary)\b", re.I)),
    ("check_register", re.compile(r"\bcheck register\b|\bcheque register\b", re.I)),
    ("annual_report", re.compile(r"\bform 10-?k\b|\bannual report\b|\bconsolidated (?:balance sheets?|statements of)\b",
                                 re.I)),
]
KINDS_BY_NAME = dict(KINDS)
# Tabular exports usually carry no title: their column headers say what they are (checked before the title words,
# so a word inside a transaction line, such as "bank" in a narration, never decides the kind).
HEADER_KINDS: list[tuple[str, tuple[str, ...]]] = [
    ("sales_register", ("invoice", "customer")),
    ("purchase_register", ("bill", "vendor")),
    ("purchase_register", ("bill", "supplier")),
]
# Many banks title their statement "STATEMENT OF ACCOUNT" (J-test e2e, note-dev-authors-2026-11-25): with that title
# alone and bank signs on the first page (IFSC / MICR / branch, cheque numbers, withdrawal or deposit columns), it is
# a bank statement, not a party's account ledger. A title that says "ledger" stays a ledger.
STATEMENT_OF_ACCOUNT = re.compile(r"\bstatement of account\b", re.I)
BANK_SIGNS = re.compile(r"\bifsc\b|\bmicr\b|\bbranch\b|\bcheque\b|\bchq\b|\bwithdrawals?\b|\bdeposits?\b", re.I)
BANK_LEDGER = re.compile(r"\bbank\b|\bcurrent account\b|\bsavings\b|\bchecking\b|\bo/?d\b|\bcash credit\b", re.I)
BANK_BOOK = re.compile(r"bank\s*book\b", re.I)       # Tally's printed title: "CANARA BANK Book", "CANARABANK Book"
MONTHLY_KINDS = ("bank_statement", "credit_card_statement")      # one file per month: gaps are counted per account
NOT_TRANSACTIONS = ("this file has one row of totals per month (money in, money out, opening and closing balance), "
                    "not one row per transaction, so it cannot be read: please send the transaction-level export "
                    "for the same account and months")

# --- dates -------------------------------------------------------------------------------------------------------

_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_TWO_DIGIT_YEAR = rf"\b\d{{1,2}}-{_MON}-\d{{2}}\b"     # Tally's "1-Apr-23": century inferred (pg.core.dates)
DATE_TOKEN = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}\b"
    rf"|\b\d{{1,2}}[ \-]{_MON}[ \-,]+\d{{4}}\b"
    rf"|{_TWO_DIGIT_YEAR}"
    rf"|\b{_MON} \d{{1,2}},? \d{{4}}\b", re.I)
TWO_DIGIT_YEAR = re.compile(_TWO_DIGIT_YEAR, re.I)
AMOUNT = re.compile(r"\d[\d,]*\.\d{2}\b")
RANGE_JOIN = re.compile(r"^\s*(?:-|–|—|to|through|thru|until)\s*$", re.I)
AS_AT = re.compile(r"\bas (?:at|of)\b", re.I)
YEAR_ENDED = re.compile(r"\b(?:year|twelve months|12 months) (?:ended|ending)\b", re.I)
MONTH_YEAR = re.compile(rf"\b({_MON})[ \-']*(\d{{4}})\b", re.I)
MONTH_ONLY = re.compile(r"^(\d{4})-(\d{1,2})$")                  # a "month" column: "2026-03"
DAY_SPAN = re.compile(rf"\b({_MON}) (\d{{1,2}})\s*(?:-|–|—|to|through)\s*({_MON}) (\d{{1,2}}),? (\d{{4}})\b", re.I)
TALLY_RANGE = re.compile(rf"\b(\d{{1,2}})-({_MON})-(\d{{2}})\s+to\s+(\d{{1,2}})-({_MON})-(\d{{2}})\b", re.I)  # 1-Apr-23 to 31-Mar-24
# A statement that prints its period on two labelled lines ("Start Date : 1 Apr 2024" / "End Date : 31 Mar 2025",
# SBI's text download): the other dates in its head (the download "Date : 2 Dec 2026", "Opening Balance as on ...")
# are not the period (J-2026-41D95A, 2026-12-02: code read 1 Apr 2024 to 2 Dec 2026).
START_LABEL = re.compile(r"^\s*(?:start(?:ing)?\s+date|from\s+date|period\s+from|statement\s+from|date\s+from)\s*[:\-]",
                         re.I)
END_LABEL = re.compile(r"^\s*(?:end(?:ing)?\s+date|to\s+date|period\s+to|statement\s+to|date\s+to)\s*[:\-]", re.I)
MONTH_SPAN = re.compile(rf"\b({_MON})\s*(?:-|–|—|to|through)\s*({_MON})[ ,]*(\d{{4}})\b", re.I)

# --- currency and units ---------------------------------------------------------------------------------------------

CURRENCY_MARKS = [("INR", re.compile(r"₹|\bINR\b|\bRs\.?(?=\s?\d)|\bRupees\b", re.I)),
                  ("USD", re.compile(r"\bUSD\b|US\$|\bU\.S\. dollars\b", re.I)),
                  ("EUR", re.compile(r"€|\bEUR\b")),
                  ("GBP", re.compile(r"£|\bGBP\b"))]
DOLLAR = re.compile(r"\$\s?\d")
# "in lakhs", "in ₹ lakh", "₹ in lakhs", "(Rs. in Crores)", "in INR crore": a currency sign or code may stand between
# "in" and the unit, or before "in" (₹ is not a word character, so it cannot follow a \b).
_SCALE = r"(?:\bin\s+(?:(?:₹|\brs\.?|\binr)\s*)?|₹\s*(?:in\s+)?|\brs\.?\s*(?:in\s+)?){unit}\b"
UNITS = [("crores", re.compile(_SCALE.format(unit=r"crores?") + r"|\(\s*(?:₹|rs\.?)?\s*in\s*crores?\s*\)", re.I)),
         ("lakhs", re.compile(_SCALE.format(unit=r"lakhs?") + r"|\(\s*(?:₹|rs\.?)?\s*in\s*lakhs?\s*\)", re.I)),
         ("millions", re.compile(r"\bin millions\b|\(\s*(?:\$|[A-Z]{3})?\s*millions?\s*\)|\$\s?m\b|\bUSD m\b", re.I)),
         ("thousands", re.compile(r"\bin thousands\b|\(\s*\$?\s*000s?\s*\)|\(\s*in\s*000s?\s*\)|\$\s?000s?\b"
                                  r"|\bthousands of\b|\(\s*(?:\$|[A-Z]{3})?\s*thousands?\s*\)", re.I))]   # "USD (thousands)"
# An account number is only read on a statement, and only where it is labelled as one ("Account # XXXX 4417",
# "account ending in 4417"): on a ledger or a trial balance a 4-digit number is an account code, not an account.
ACCOUNT = re.compile(r"\b(?:account|acct|a/c|card)\s*(?:number|no\.?|#|ending(?:\s+in)?)\s*[:#]?\s*"
                     r"(?:[x*•·]{2,}[\s\-]*)*(?:\d[\s\-]?)*?(\d{4})\b", re.I)
DEFAULT_CURRENCY = {"US": "USD", "IN": "INR"}
DEFAULT_ORDER = {"US": "MDY", "IN": "DMY"}


def _lines(inv: dict) -> list[tuple[int, int, str]]:
    """(page or 0, line, text) in reading order: the cells of one row joined by spaces."""
    out = []
    for r in inv["rows"]:
        cells = [inv["cells"][c] for c in r["cells"] if c]
        if not cells:
            continue
        loc = cells[0]["locator"]
        out.append((int(loc.get("page") or 0), int(loc.get("line") or r.get("line") or 0),
                    " ".join(c["printed_text"] for c in cells)))
    return out


def _month_last(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def monthly_totals(text: str) -> bool:
    """One account's totals per month between an opening and a closing balance: the column headers
    ("month, total_credit, total_debit, opening_balance, closing_balance") or a tester's words for them. A bank
    statement in monthly totals; a trial balance's title wins first (find_kind) and it has no month column."""
    t = text.lower().replace("_", " ")
    return all(w in t for w in ("month", "opening", "closing", "balance", "credit", "debit"))


def month_of(printed: str) -> tuple[int, int] | None:
    """(year, month) of a month printed on its own: "2026-03", "Mar 2026", "March-2026". Never a full date."""
    text = (printed or "").strip()
    m = MONTH_ONLY.match(text)
    if m:
        return (int(m.group(1)), int(m.group(2))) if 1 <= int(m.group(2)) <= 12 else None
    m = MONTH_YEAR.fullmatch(text)
    return (int(m.group(2)), _month_no(m.group(1))) if m else None


def _month_no(word: str) -> int:
    return ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec").index(word[:3].lower()) + 1


def _dates(text: str, order: str) -> list[tuple[date, int, int]]:
    out = []
    for m in DATE_TOKEN.finditer(text):
        d, _ = parse_printed_yy(m.group(0).replace(".", "/") if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", m.group(0))
                                else m.group(0).rstrip(","), order)
        if d is not None:
            out.append((d, m.start(), m.end()))
    return out


DUE_HEADER = re.compile(r"\bdue\b|due[_ ]?date|\bexpir|valid (?:till|until)", re.I)


def _due_columns(inv: dict) -> set[tuple]:
    """(sheet, column) of the columns headed as a due or expiry date in each sheet's header row (the first row with
    at least three cells). Their dates say when money falls due, not the period of the records: J-2026-AFE04F's
    sales register ends with invoices of 31 Mar 2026 but due dates to 30 Apr 2026."""
    out, seen = set(), set()
    for row in inv["rows"]:
        sheet = row.get("sheet")
        cells = [inv["cells"][c] for c in row["cells"] if c]
        if sheet in seen or len(cells) < 3:
            continue
        seen.add(sheet)
        out |= {(sheet, c["locator"].get("field")) for c in cells if DUE_HEADER.search(c["printed_text"].replace("_", " "))}
    return out


FY_LABEL = re.compile(r"\bFY\s?(\d{4})(?:\s*[-–/]\s*(\d{2}|\d{4}))?\b", re.I)


def _fiscal_year(m: re.Match, start_month: int) -> tuple[date, date] | None:
    """The dates of one printed fiscal-year label, given the client's fiscal-year start month (§9.3): "FY 2022-23" starts
    in 2022; "FY2025" is the year ending in 2025. A two-year label with a January start is a contradiction: None."""
    first, second = int(m.group(1)), m.group(2)
    if second is not None:
        if start_month == 1 or int(second) % 100 != (first + 1) % 100:
            return None
        start = date(first, start_month, 1)
    else:
        start = date(first, 1, 1) if start_month == 1 else date(first - 1, start_month, 1)
    return start, date(start.year + 1, start.month, 1) - timedelta(days=1)


def find_period(lines: list[tuple[int, int, str]], order: str,
                body_dates: list[date] | None = None,
                fy_start_month: int | None = None) -> tuple[str | None, str | None, str]:
    """(from, to, basis). Printed statements win over the dates found in the body (04 step 1 "period from headers
    and dates"). Basis: printed_range | as_at | year_ended | month_span | months_in_columns | dates_in_body | none."""
    head = [t for p, _, t in lines if p <= 1][:60] or [t for _, _, t in lines][:60]
    for text in head:                                          # 1. "Apr 1, 2024 - Apr 30, 2024" on one line
        ds = _dates(text, order)
        for (a, a_start, a_end), (b, b_start, b_end) in zip(ds, ds[1:]):
            if a <= b and RANGE_JOIN.match(text[a_end:b_start]):
                inferred = re.search(_TWO_DIGIT_YEAR, text[a_start:b_end], re.I)   # "1-Apr-23 to 31-Mar-24": 20yy
                return a.isoformat(), b.isoformat(), "printed_range_year_inferred" if inferred else "printed_range"
    for text in head:                                          # 1b. "April 23 - May 22, 2024" (one year printed)
        m = DAY_SPAN.search(text)
        if m:
            y = int(m.group(5))
            a, b = _month_no(m.group(1)), _month_no(m.group(3))
            try:
                end = date(y, b, int(m.group(4)))
                start = date(y - 1 if a > b else y, a, int(m.group(2)))
            except ValueError:
                start = end = None
            if start and start <= end:
                return start.isoformat(), end.isoformat(), "printed_range"
    for text in head:                                          # 1c. Tally's "1-Apr-23 to 31-Mar-24": a two-digit
        m = TALLY_RANGE.search(text)                           #     year cannot prove its century, so 20yy is used
        if m:                                                  #     only for a plausible forward range, and the
            try:                                               #     basis says the century was inferred
                start = date(2000 + int(m.group(3)), _month_no(m.group(2)), int(m.group(1)))
                end = date(2000 + int(m.group(6)), _month_no(m.group(5)), int(m.group(4)))
            except ValueError:
                continue
            if start <= end and plausible(start) and plausible(end):
                return start.isoformat(), end.isoformat(), "printed_range_year_inferred"
    start = end = None                                         # 1d. "Start Date : 1 Apr 2024" and "End Date :
    for text in head:                                          #     31 Mar 2025" on two labelled lines
        ds = _dates(text, order)
        if ds and start is None and START_LABEL.match(text):
            start = ds[0][0]
        elif ds and end is None and END_LABEL.match(text):
            end = ds[0][0]
    if start and end and start <= end:
        return start.isoformat(), end.isoformat(), "printed_range"
    for text in head:                                          # 2. "For the year ended December 31, 2023"
        ds = _dates(text, order)
        if ds and YEAR_ENDED.search(text):
            end = ds[0][0]
            start = (end.replace(year=end.year - 1) + timedelta(days=1)) if not (end.month == 2 and end.day == 29) \
                else date(end.year - 1, 3, 1)
            return start.isoformat(), end.isoformat(), "year_ended"
    for text in head:                                          # 3. "January - December 2023"
        m = MONTH_SPAN.search(text)
        if m:
            y = int(m.group(3))
            a, b = _month_no(m.group(1)), _month_no(m.group(2))
            if a <= b:
                return date(y, a, 1).isoformat(), _month_last(y, b).isoformat(), "month_span"
    for text in head:                                          # 4. "As at 31 December 2023" (a point in time)
        ds = _dates(text, order)
        if ds and AS_AT.search(text):
            return ds[0][0].isoformat(), ds[0][0].isoformat(), "as_at"
    months = set()                                             # 5. "Jan 2023 … Dec 2023" as column headers: at
    for text in head:                                          #    least three months on one line, so a total line
        row = {(int(m.group(2)), _month_no(m.group(1))) for m in MONTH_YEAR.finditer(text)}   # ("Total January
        if len(row) >= 3:                                                                       # 2023") is not one
            months |= row
    if months:
        lo, hi = min(months), max(months)
        return date(lo[0], lo[1], 1).isoformat(), _month_last(*hi).isoformat(), "months_in_columns"
    if fy_start_month:                                         # 5b. "FY 2022-23 FY 2023-24" as column headers:
        years = []                                             #     at least two labels on one line, read with the
        for text in head:                                      #     client's fiscal-year start; without it, nothing
            found = [_fiscal_year(m, int(fy_start_month)) for m in FY_LABEL.finditer(text)]
            if len(found) >= 2 and all(found):
                years += found
        if years:
            return min(a for a, _ in years).isoformat(), max(b for _, b in years).isoformat(), "fiscal_years_in_columns"
    body = [d for d in (body_dates or []) if plausible(d)]    # 6. the dates the reader found in the body
    if body:
        return min(body).isoformat(), max(body).isoformat(), "dates_in_body"
    return None, None, "none"


def plausible(d: date, today: date | None = None) -> bool:
    """A real date of a client's books: not before 1990 and not more than a year ahead (year 3035 is a typo)."""
    return date(1990, 1, 1) <= d <= (today or date.today()) + timedelta(days=366)


def _header_cells(inv: dict) -> list[list[str]]:
    """The first rows of the file as lists of lower-case cell texts."""
    out = []
    for r in inv["rows"][:12]:
        out.append([inv["cells"][c]["printed_text"].strip().lower() for c in r["cells"] if c])
    return out


def _month_column(inv: dict) -> set[tuple[int, int]]:
    """The (year, month) values under a column headed "month" in the first rows; empty when there is none."""
    texts = [[inv["cells"][c]["printed_text"].strip() if c else "" for c in r["cells"]] for r in inv["rows"]]
    for i, row in enumerate(texts[:12]):
        if "month" in (t.lower() for t in row):
            col = [t.lower() for t in row].index("month")
            return {m for r in texts[i + 1:] if len(r) > col for m in [month_of(r[col])] if m}
    return set()


def find_kind(lines: list[tuple[int, int, str]], header_rows: list[list[str]] | None = None) -> str | None:
    rows = header_rows or []
    if rows and rows[0][:1] == ["ledger"] and any("vch type" in cell for row in rows[1:4] for cell in row):
        name = " ".join(rows[0][1:])                           # a Tally ledger export: "Ledger, <ledger name>"
        return "bank_book" if BANK_LEDGER.search(name) else "account_ledger"
    head = [t for _, _, t in lines]
    tally = next((i for i, row in enumerate(rows) if any("vch type" in c for c in row)
                  and any("debit" in c for c in row) and any("credit" in c for c in row)), None)
    if tally:                                                  # a Tally ledger printed to PDF or Word: the ledger's
        title = " ".join(" ".join(row) for row in rows[:tally])   # name is in the lines above the column headers
        return "bank_book" if BANK_LEDGER.search(title) or BANK_BOOK.search(title) else "account_ledger"
    if any(BANK_BOOK.search(t) for t in head[:15]) and any("vch type" in t.lower() for t in head[:15]):
        return "bank_book"                                     # a Tally bank book printed to PDF or Word
    header = next((row for row in rows if len(row) >= 3), [])  # the first row that looks like column headers
    joined = " ".join(header)
    for name, words in HEADER_KINDS:
        if header and all(w in joined for w in words):
            return name
    for name, pattern in KINDS:                                 # title words at the top of the file come next
        if any(pattern.search(t) for t in head[:15]):
            if name == "account_ledger" and _bank_statement_of_account(head, joined):
                return "bank_statement"
            return name
    if "date" in header and "balance" in header and ({"description", "narration", "particulars"} & set(header)) \
            and ("amount" in header or {"debit", "credit"} <= set(header) or {"withdrawals", "deposits"} <= set(header)):
        return "bank_statement"                                 # bank columns, with no title saying otherwise
    if header and "month" in header and monthly_totals(joined):
        return "bank_statement"
    for name, pattern in KINDS:
        if any(pattern.search(t) for t in head[15:40]):
            return name
    return None


def _bank_statement_of_account(head: list[str], header: str) -> bool:
    """The ledger match came only from the title "statement of account", and the first lines show a bank's signs."""
    hits = [t for t in head[:15] if KINDS_BY_NAME["account_ledger"].search(t)]
    if not hits or any(re.search(r"ledger\b", t, re.I) for t in hits) or \
            not all(STATEMENT_OF_ACCOUNT.search(t) for t in hits):
        return False
    return bool(BANK_SIGNS.search(header) or any(BANK_SIGNS.search(t) for t in head[:40]))


def two_digit_years(text: str) -> bool:
    """True when the file prints Tally-style dates ("1-Apr-23") whose century was inferred."""
    return bool(TWO_DIGIT_YEAR.search(text))


def head_text(lines: list[tuple[int, int, str]]) -> str:
    """The title area: first-page lines before the first dated line with an amount (the first transaction)."""
    out = []
    for p, _, t in lines[:40]:
        if p > 1 or (DATE_TOKEN.match(t.strip()) and AMOUNT.search(t)):
            break
        out.append(t)
    return "\n".join(out)


def find_currency(text: str, country: str | None, head: str | None = None,
                  client_currency: str | None = None) -> tuple[str | None, str]:
    """The title area decides first. Codes printed only inside transactions (a foreign remittance's "USD 1200 @
    82.10") are not the file's currency: when they name two currencies and one is the client's own, that one is
    used as `client_default` (the tester, who looks at the page, must still agree); otherwise a person says which."""
    in_head = {code for code, pattern in CURRENCY_MARKS if head and pattern.search(head)}
    if len(in_head) > 1:
        return None, "mixed"
    if in_head:
        return in_head.pop(), "printed"
    found = [code for code, pattern in CURRENCY_MARKS if pattern.search(text)]
    if len(set(found)) == 1 and _only_remittances(found[0], dict(CURRENCY_MARKS)[found[0]], text):
        found = []          # the one code printed is a converted foreign amount: the client's currency is used below
    if len(set(found)) > 1:
        if client_currency in found:
            return client_currency, "client_default"
        return None, "mixed"                                    # two currencies printed: a person says which
    if found:
        return found[0], "printed"
    if DOLLAR.search(text):
        return ("USD", "printed") if country != "IN" else (None, "dollar_sign_in_india")
    if country in DEFAULT_CURRENCY:
        return DEFAULT_CURRENCY[country], "client_default"
    return None, "none"


def _only_remittances(code: str, pattern, text: str) -> bool:
    """True when every place a currency is printed is a converted foreign amount ("USD 3000 @ 83.4025"): that is a
    transaction's own currency, not the file's. J-2026-1E06F9: one forex receipt in a rupee bank book made it USD."""
    remit = re.compile(rf"\b{re.escape(code)}\s*[\d,]+(?:\.\d+)?\s*@\s*[\d,]*\.?\d+")
    return len(remit.findall(text)) >= len(pattern.findall(text))


def find_units(text: str) -> tuple[str, str]:
    for name, pattern in UNITS:
        if pattern.search(text):
            return name, "printed"
    return "units", "no_scale_note"


def find_account(lines: list[tuple[int, int, str]]) -> str | None:
    for _, _, text in lines[:60]:
        m = ACCOUNT.search(text)
        if m:
            return m.group(1)
    return None


def _structured_facts(data: bytes, fmt: str, facts: dict) -> dict:
    """Tally XML, OFX and XBRL say what they are: the kind is the file's own statement type, the period its own dates
    (OFX DTSTART/DTEND, XBRL context dates, Tally voucher dates), the currency its own code (OFX CURDEF)."""
    from pg.parsers import PROBE_CTX, read_structured_a
    _, ext = read_structured_a(data, fmt, hashlib.sha256(data).hexdigest(), {**PROBE_CTX, "format": fmt})
    if ext["status"] != "extracted":
        facts["problem"] = next((f["detail"] for f in ext["flags"] if f.get("detail")), "the file could not be read")
        return facts
    facts["readable"], facts["text_layer"], facts["kind"] = True, True, ext["doc_type"]
    controls = ext["controls"]
    if controls.get("period_start") and controls.get("period_end"):
        facts["period_from"], facts["period_to"], facts["period_basis"] = (controls["period_start"],
                                                                           controls["period_end"], "printed_range")
    else:
        dates = sorted(d for r in ext["records"] for d in (r.get("date"), r.get("period_start"), r.get("period_end"))
                       if d)
        if dates:
            facts["period_from"], facts["period_to"], facts["period_basis"] = dates[0], dates[-1], "dates_in_body"
    if controls.get("currency_printed"):
        facts["currency"], facts["currency_basis"] = controls["currency_printed"], "printed_code"
    if controls.get("account"):
        facts["account_last4"] = str(controls["account"])[-4:]
    facts["impossible_dates"] = sorted({d for r in ext["records"] for d in [r.get("date")]
                                        if d and not plausible(date.fromisoformat(d))})[:10]
    return facts


def identify(data: bytes, fmt: str, locale: dict | None = None) -> dict:
    """The facts code can prove about one file. `fmt` is the content-detected format (pg.intake.fingerprint)."""
    from pg.parsers import inventory_a

    locale = locale or {}
    country = (locale.get("country") or "").upper() or None
    order = locale.get("date_order") or DEFAULT_ORDER.get(country or "", "YMD")
    facts = {"format": fmt, "kind": None, "period_from": None, "period_to": None, "period_basis": "none",
             "currency": None, "currency_basis": "none", "units": None, "units_basis": "none", "account_last4": None,
             "text_layer": None, "readable": False, "problem": None, "impossible_dates": [], "year_inferred": False,
             "not_transactions": None}
    from pg.parsers.structured import STRUCTURED
    try:
        if fmt in STRUCTURED:
            return _structured_facts(data, fmt, facts)
        inv = inventory_a(data, fmt, hashlib.sha256(data).hexdigest())
        if inv is None and fmt == "doc":     # engine A (POI) not installed: intake facts from docexact (engine B);
            from pg.parsers_b import inventory_b   # reading still needs both engines (pg.parsers.doc_a)
            inv = inventory_b(data, fmt, hashlib.sha256(data).hexdigest())
    except Exception as err:                                    # damaged, locked or over a size limit: a person looks
        facts["problem"] = f"cannot open the file ({type(err).__name__})"
        return facts
    if inv is None:
        facts["problem"] = f"no reader for {fmt} files yet"
        return facts
    lines = _lines(inv)
    if not lines:
        scan = any(f["code"] == "cannot_extract_no_text_layer" for f in inv.get("flags", []))
        facts["text_layer"] = not scan
        facts["problem"] = "no printed text (a scan): stored, not read" if scan else "the file is empty"
        return facts
    text = "\n".join(t for _, _, t in lines)
    facts["readable"] = True
    facts["text_layer"] = True
    header_rows = _header_cells(inv)
    facts["kind"] = find_kind(lines, header_rows)
    header = next((row for row in header_rows if len(row) >= 3), [])
    if "month" in header and monthly_totals(" ".join(header)):   # totals per month, not one transaction per row:
        facts["not_transactions"] = NOT_TRANSACTIONS             # no reading plan can read it (step 1 asks a person)
    due = _due_columns(inv)          # a payment's due date is not part of the period the records cover
    dated = [(c["printed_text"], parse_printed(c["printed_text"].strip(), order))
             for c in inv["cells"].values() if c.get("kind") == "date"
             and (c["locator"].get("sheet"), c["locator"].get("field")) not in due]
    facts["impossible_dates"] = sorted({p for p, d in dated if d is not None and not plausible(d)})[:10]
    body = [d for _, d in dated if d is not None]
    if not body:                                                # the engine marks no date cells (e.g. a PDF): the
        printed = [(m, d) for _, _, t in lines for d, a, b in _dates(t, order) for m in [t[a:b]]]   # printed dates
        body = [d for _, d in printed]
        facts["impossible_dates"] = sorted({m for m, d in printed if not plausible(d)})[:10]
    facts["period_from"], facts["period_to"], facts["period_basis"] = find_period(lines, order, body, locale.get("fy_start_month"))
    if facts["period_basis"] == "dates_in_body":         # one row per month: the last row covers its whole month,
        months = _month_column(inv)                      # not just the 1st day printed beside it
        if months:
            lo, hi = min(months), max(months)
            facts["period_from"], facts["period_to"] = date(*lo, 1).isoformat(), _month_last(*hi).isoformat()
            facts["period_basis"] = "months_in_rows"
    facts["year_inferred"] = two_digit_years(text)
    facts["currency"], facts["currency_basis"] = find_currency(text, country, head_text(lines), locale.get("currency"))
    if facts["currency_basis"] == "mixed" and facts["kind"] in ("sales_register", "purchase_register"):
        # an export register printing each invoice in several currency COLUMNS ("Value Euro | Value USD | INR", D115),
        # not a title naming two currencies: the client's own column is the book's currency
        cols = {code for cell in header for code, pattern in CURRENCY_MARKS + [("EUR", re.compile(r"\beuro?s?\b"))]
                if re.search(pattern.pattern, cell, re.I)}
        if locale.get("currency") in cols:
            facts["currency"], facts["currency_basis"] = locale["currency"], "client_default"
    facts["units"], facts["units_basis"] = find_units(text)
    facts["account_last4"] = find_account(lines) if facts["kind"] in MONTHLY_KINDS else None
    return facts
