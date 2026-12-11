"""Synthetic sample files for Tivor's library of reading plans (packages/py/pg/recipes/templates).

    python development-and-testing/testdata/library/make_samples.py      writes every sample and its answer key

Each layout family gets a few files laid out the way common exports lay them out (different banks or programs name
and order the columns differently, put title lines above the table, or print 0.00 on the unused side), so a test
proves the family's one template reads all of them, and reads them right. Every name and figure is made up (S6).
The layouts follow public descriptions of the exports; none was checked against a real client file.

Answer keys (<file>.truth.json): the template that must be chosen, every record's date and signed amount (strings,
exact), and the opening and closing balance where the file has them. A key for a document without one signed amount
names its record fields ("fields": a ledger's date, debit and credit; a trial balance's account, debit and credit; a
register's date, invoice_no, customer and amount; each record a list in that order) and may name printed controls
("controls": a trial balance's total_debit and total_credit, a register's printed_grand_total).
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent

PARTIES = ["SYNTH TRADERS", "SYNTH AGRO SUPPLIES", "SYNTH LOGISTICS", "SYNTH PACKAGING", "SYNTH POWER BOARD",
           "SYNTH EXPORTS LLP", "SYNTH SALARY A/C", "SYNTH GST PAYMENT", "SYNTH RENT", "SYNTH CUSTOMER NORTH"]


@dataclass
class Txn:
    day: date
    text: str
    ref: str
    amount: Decimal                       # + money in, - money out
    balance: Decimal = Decimal(0)


@dataclass
class Book:
    opening: Decimal
    txns: list[Txn] = field(default_factory=list)

    @property
    def closing(self) -> Decimal:
        return self.txns[-1].balance if self.txns else self.opening


def book(seed: int, n: int = 24, start: date = date(2024, 4, 1), opening: str = "250000.00") -> Book:
    """A made-up account: n lines, amounts with paise, a running balance that never goes below zero."""
    b, bal, day = Book(Decimal(opening)), Decimal(opening), start
    for i in range(n):
        day += timedelta(days=(seed * 7 + i * 3) % 4)
        k = (seed * 31 + i * 17) % 97
        amt = Decimal(1000 + k * 731) + Decimal((seed + i * 13) % 100) / 100
        if i % 3 != 0 and bal - amt > 0:
            amt = -amt
        bal += amt
        b.txns.append(Txn(day, f"{'NEFT CR' if amt > 0 else 'NEFT DR'}-{PARTIES[(seed + i) % len(PARTIES)]}",
                          f"{(seed * 100000 + i * 7919) % 10**10:010d}", amt, bal))
    return b


def inr(v: Decimal) -> str:
    """Indian grouping, 2 decimals: 12,34,567.89."""
    sign, v = ("-" if v < 0 else ""), abs(v)
    whole, frac = f"{v:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return sign + ",".join(([head] if head else []) + groups + [tail]) + "." + frac


def usd(v: Decimal) -> str:
    """Western grouping, 2 decimals, a leading minus: -1,234.56."""
    return f"{v:,.2f}"


def truth(name: str, template: str, b: Book, *, opening: bool = True, locale: str = "IN") -> dict:
    return {"template": template, "locale": locale,
            "records": [[t.day.isoformat(), f"{t.amount:.2f}"] for t in b.txns],
            "opening_balance": f"{b.opening:.2f}" if opening else None,
            "closing_balance": f"{b.closing:.2f}"}


def write_csv(path: Path, rows: list[list]) -> None:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def write_xlsx(path: Path, rows: list[list], sheet: str = "Sheet1", merges: tuple[str, ...] = ()) -> None:
    """Decimal money is written as a number (openpyxl keeps its digits; never through float); a date as a real Excel
    date shown the way Tally prints it (1-Apr-24); `merges` are cell ranges merged after writing ("B5:C5")."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    for r in rows:
        ws.append(r)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, (date, datetime)):
                cell.number_format = "d-mmm-yy"
    for rng in merges:
        ws.merge_cells(rng)
    wb.properties.creator = "Tivor synthetic samples"
    wb.properties.created = wb.properties.modified = datetime(2024, 1, 1)   # the same bytes on every run
    wb.save(path)


# ---- family 1: bank export, money out and money in in two columns, running balance on every line ------------------

def bank_in_out() -> dict[str, tuple[list[list], dict, str]]:
    out = {}
    # (a) "Date | Narration | Chq./Ref.No. | Value Dt | Withdrawal Amt. | Deposit Amt. | Closing Balance", title lines
    #     above, blank on the unused side, dates dd/mm/yy, amounts as numbers (xlsx)
    b = book(1)
    rows = [["SYNTH BANK LTD"], ["Statement of account"], ["Account : XXXXXXXX4321"], [],
            ["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]]
    rows += [[t.day.strftime("%d/%m/%y"), t.text, t.ref, t.day.strftime("%d/%m/%y"),
              -t.amount if t.amount < 0 else None, t.amount if t.amount > 0 else None, t.balance]
             for t in b.txns]
    out["in_out_a.xlsx"] = (rows, truth("in_out_a.xlsx", "generic_bank_in_out_balance_xlsx", b, opening=True), "xlsx")
    # (b) "S No. | Value Date | Transaction Date | Cheque Number | Transaction Remarks | Withdrawal Amount (INR ) |
    #     Deposit Amount (INR ) | Balance (INR )", 0.00 printed on the unused side, dates dd/mm/yyyy
    b = book(2)
    rows = [["Detailed statement"], ["Transactions list - SYNTH ACCOUNT"], [],
            ["S No.", "Value Date", "Transaction Date", "Cheque Number", "Transaction Remarks",
             "Withdrawal Amount (INR )", "Deposit Amount (INR )", "Balance (INR )"]]
    rows += [[i + 1, t.day.strftime("%d/%m/%Y"), t.day.strftime("%d/%m/%Y"), "-", t.text,
              -t.amount if t.amount < 0 else Decimal("0.00"), t.amount if t.amount > 0 else Decimal("0.00"), t.balance]
             for i, t in enumerate(b.txns)]
    out["in_out_b.xlsx"] = (rows, truth("in_out_b.xlsx", "generic_bank_in_out_balance_xlsx", b), "xlsx")
    # (c) "Txn Date | Value Date | Description | Ref No./Cheque No. | Debit | Credit | Balance", text amounts with
    #     Indian grouping, dates "1 Apr 2024"
    b = book(3)
    rows = [["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit", "Credit", "Balance"]]
    rows += [[t.day.strftime("%d %b %Y").lstrip("0"), t.day.strftime("%d %b %Y").lstrip("0"), t.text, t.ref,
              inr(-t.amount) if t.amount < 0 else "", inr(t.amount) if t.amount > 0 else "", inr(t.balance)]
             for t in b.txns]
    out["in_out_c.xlsx"] = (rows, truth("in_out_c.xlsx", "generic_bank_in_out_balance_xlsx", b), "xlsx")
    # (d) the same as a CSV download
    b = book(4)
    rows = [["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]]
    rows += [[t.day.strftime("%d/%m/%y"), t.text, t.ref, t.day.strftime("%d/%m/%y"),
              inr(-t.amount) if t.amount < 0 else "", inr(t.amount) if t.amount > 0 else "", inr(t.balance)]
             for t in b.txns]
    out["in_out_d.csv"] = (rows, truth("in_out_d.csv", "generic_bank_in_out_balance_csv", b), "csv")
    return out


# ---- family 2: bank export, one signed Amount column, running balance on every line (oldest line first) -----------

def bank_signed() -> dict[str, tuple[list[list], dict, str]]:
    out = {}
    us = dict(start=date(2024, 1, 2), opening="18500.00")
    # (a) "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #" (a checking-account CSV download)
    b = book(5, **us)
    rows = [["Details", "Posting Date", "Description", "Amount", "Type", "Balance", "Check or Slip #"]]
    rows += [["CREDIT" if t.amount > 0 else "DEBIT", t.day.strftime("%m/%d/%Y"), t.text.replace("NEFT", "ACH"),
              f"{t.amount:.2f}", "ACH_CREDIT" if t.amount > 0 else "ACH_DEBIT", f"{t.balance:.2f}",
              str(1000 + i) if i % 5 == 4 else ""] for i, t in enumerate(b.txns)]
    out["signed_a.csv"] = (rows, truth("signed_a.csv", "generic_bank_signed_amount_balance_csv", b, locale="US"), "csv")
    # (b) a summary block above the table, then "Date,Description,Amount,Running Bal." whose first line is the
    #     beginning balance with no amount
    b = book(6, **us)
    first, last = b.txns[0].day, b.txns[-1].day
    rows = [["Description", "", "Summary Amt."],
            [f"Beginning balance as of {first.strftime('%m/%d/%Y')}", "", usd(b.opening)],
            ["Total credits", "", usd(sum((t.amount for t in b.txns if t.amount > 0), Decimal(0)))],
            ["Total debits", "", usd(sum((t.amount for t in b.txns if t.amount < 0), Decimal(0)))],
            [f"Ending balance as of {last.strftime('%m/%d/%Y')}", "", usd(b.closing)], [],
            ["Date", "Description", "Amount", "Running Bal."],
            [first.strftime("%m/%d/%Y"), f"Beginning balance as of {first.strftime('%m/%d/%Y')}", "", usd(b.opening)]]
    rows += [[t.day.strftime("%m/%d/%Y"), t.text.replace("NEFT", "ONLINE"), usd(t.amount), usd(t.balance)]
             for t in b.txns]
    out["signed_b.csv"] = (rows, truth("signed_b.csv", "generic_bank_signed_amount_balance_csv", b, locale="US"), "csv")
    # (c) a workbook: title lines, then "Transaction Date | Description | Amount | Balance", numbers as numbers
    b = book(7, **us)
    rows = [["SYNTH COMMUNITY BANK"], ["Account activity - checking ...7788"], [],
            ["Transaction Date", "Description", "Amount", "Balance"]]
    rows += [[t.day.strftime("%m/%d/%Y"), t.text.replace("NEFT", "POS"), t.amount, t.balance] for t in b.txns]
    out["signed_c.xlsx"] = (rows, truth("signed_c.xlsx", "generic_bank_signed_amount_balance_xlsx", b, locale="US"),
                            "xlsx")
    return out


# ---- Tally Prime reports exported to Excel -------------------------------------------------------------------------
# Laid out after public descriptions of Tally Prime's Ledger Vouchers, Trial Balance and Sales Register reports as
# exported to Excel: a few title lines (company, report or ledger name, period), one header row, the lines, and the
# report's own total lines. Not yet checked against a real client export.

def dmy(d: date) -> str:
    """Tally's printed date: 1-Apr-24."""
    return f"{d.day}-{d.strftime('%b')}-{d.strftime('%y')}"


def ledger_truth(template: str, b: Book) -> dict:
    """A bank book kept Dr-positive: money in on the Debit side, money out on the Credit side (0 on the blank side)."""
    return {"template": template, "locale": "IN", "fields": ["date", "debit", "credit"],
            "records": [[t.day.isoformat(), f"{t.amount:.2f}" if t.amount > 0 else "0",
                         f"{-t.amount:.2f}" if t.amount < 0 else "0"] for t in b.txns],
            "opening_balance": f"{b.opening:.2f}", "closing_balance": f"{b.closing:.2f}"}


def vouchers(b: Book) -> list[tuple[Txn, str, str, str]]:
    """(line, other ledger, voucher type, voucher number): Receipts and Payments each numbered from 1."""
    n = {"Receipt": 0, "Payment": 0}
    out = []
    for i, t in enumerate(b.txns):
        vt = "Receipt" if t.amount > 0 else "Payment"
        n[vt] += 1
        out.append((t, PARTIES[(i * 3 + len(b.txns)) % len(PARTIES)], vt, str(n[vt])))
    return out


def sides(b: Book) -> tuple[Decimal, Decimal]:
    """The vouchers' Debit and Credit column totals (the opening balance not included)."""
    return (sum((t.amount for t in b.txns if t.amount > 0), Decimal(0)),
            sum((-t.amount for t in b.txns if t.amount < 0), Decimal(0)))


def tally_bank_book() -> dict[str, tuple]:
    out = {}
    tpl = "generic_tally_bank_book_xlsx"
    # (a) Ledger Vouchers: company, address, ledger name, report name, period; "Vch Type | Vch No."; real Excel
    #     dates; the opening balance line without a date; "Current Total" (the vouchers only), then "Closing Balance"
    b = book(11, opening="425000.00")
    dr, cr = sides(b)
    rows = [["SYNTH AGRO PRIVATE LIMITED"], ["12, Synth Industrial Estate, Pune"], ["SYNTH NATIONAL BANK A/c"],
            ["Ledger Account"], ["1-Apr-24 to 31-Mar-25"],
            ["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"],
            [None, "Opening Balance", None, None, b.opening, None]]
    rows += [[t.day, party, vt, no, t.amount if t.amount > 0 else None, -t.amount if t.amount < 0 else None]
             for t, party, vt, no in vouchers(b)]
    rows += [[None, "Current Total", None, None, dr, cr], [None, "Closing Balance", None, None, b.closing, None]]
    out["tally_bank_book_a.xlsx"] = (rows, ledger_truth(tpl, b), "xlsx")
    # (b) "Voucher Type | Voucher No."; dates printed as text (1-Apr-24); the opening balance line dated; a "Total"
    #     line that includes the opening balance, as Tally's printed ledger totals do
    b = book(12, opening="180500.50")
    dr, cr = sides(b)
    rows = [["SYNTH TEXTILES LLP"], ["SYNTH CO-OPERATIVE BANK LTD"], ["1-Apr-24 to 31-Mar-25"],
            ["Date", "Particulars", "Voucher Type", "Voucher No.", "Debit", "Credit"],
            ["1-Apr-24", "Opening Balance", None, None, b.opening, None]]
    rows += [[dmy(t.day), party, vt, no, t.amount if t.amount > 0 else None, -t.amount if t.amount < 0 else None]
             for t, party, vt, no in vouchers(b)]
    rows += [[None, "Total", None, None, b.opening + dr, cr], [None, "Closing Balance", None, None, b.closing, None]]
    out["tally_bank_book_b.xlsx"] = (rows, ledger_truth(tpl, b), "xlsx")
    # (c) amounts printed as text with Indian grouping, dates DD/MM/YYYY, an earlier year
    b = book(13, start=date(2023, 4, 1), opening="95250.75")
    dr, cr = sides(b)
    rows = [["SYNTH FOODS PRIVATE LIMITED"], ["SYNTH UNION BANK CURRENT ACCOUNT"], ["Ledger Account"],
            ["1-Apr-23 to 31-Mar-24"],
            ["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"],
            [None, "Opening Balance", None, None, inr(b.opening), None]]
    rows += [[t.day.strftime("%d/%m/%Y"), party, vt, no, inr(t.amount) if t.amount > 0 else None,
              inr(-t.amount) if t.amount < 0 else None] for t, party, vt, no in vouchers(b)]
    rows += [[None, "Current Total", None, None, inr(dr), inr(cr)],
             [None, "Closing Balance", None, None, inr(b.closing), None]]
    out["tally_bank_book_c.xlsx"] = (rows, ledger_truth(tpl, b), "xlsx")
    return out


TB_GROUPS = [("Capital Account", "Cr"), ("Loans (Liability)", "Cr"), ("Current Liabilities", "Cr"),
             ("Fixed Assets", "Dr"), ("Investments", "Dr"), ("Current Assets", "Dr"), ("Sales Accounts", "Cr"),
             ("Purchase Accounts", "Dr"), ("Direct Expenses", "Dr"), ("Indirect Expenses", "Dr"),
             ("Indirect Incomes", "Cr")]


def trial_balance(seed: int) -> list[tuple[str, Decimal, Decimal]]:
    """(group, debit, credit), condensed (groups only). Made up so that debits = credits: the capital account is
    chosen last as what the other groups leave (a made-up file, not a reading; no reader balances anything)."""
    lines = []
    for i, (name, side) in enumerate(TB_GROUPS[1:], 1):
        v = Decimal(50000 + ((seed * 37 + i * 53) % 89) * 12345) + Decimal((seed * 7 + i * 11) % 100) / 100
        v += Decimal(300000) if side == "Dr" else Decimal(0)        # assets and costs outweigh the other credits
        lines.append((name, v if side == "Dr" else Decimal(0), v if side == "Cr" else Decimal(0)))
    cap = sum(x[1] for x in lines) - sum(x[2] for x in lines)
    assert cap > 0, "the made-up groups must leave a credit capital"
    return [("Capital Account", Decimal(0), cap)] + lines


def tb_truth(lines) -> dict:
    return {"template": "generic_tally_trial_balance_xlsx", "locale": "IN", "fields": ["account", "debit", "credit"],
            "records": [[n, f"{d:.2f}" if d else "0", f"{c:.2f}" if c else "0"] for n, d, c in lines],
            "controls": {"total_debit": f"{sum(x[1] for x in lines):.2f}",
                         "total_credit": f"{sum(x[2] for x in lines):.2f}"}}


def tally_trial_balance() -> dict[str, tuple]:
    out = {}
    # (a) company, report name, period; "Particulars | Debit | Credit"; amounts as numbers; "Grand Total"
    t = trial_balance(1)
    rows = [["SYNTH AGRO PRIVATE LIMITED"], ["Trial Balance"], ["1-Apr-24 to 31-Mar-25"],
            ["Particulars", "Debit", "Credit"]]
    rows += [[n, d or None, c or None] for n, d, c in t]
    rows += [["Grand Total", sum(x[1] for x in t), sum(x[2] for x in t)]]
    out["tally_tb_a.xlsx"] = (rows, tb_truth(t), "xlsx")
    # (b) "Particulars | Closing Balance", "Closing Balance" merged over two columns, then "Debit | Credit" on the
    #     line below (a two-line column heading); company and address, an "as at" line
    t = trial_balance(2)
    rows = [["SYNTH TEXTILES LLP"], ["Plot 4, Synth Textile Park, Surat"], ["Trial Balance"], ["as at 31-Mar-25"],
            ["Particulars", "Closing Balance", None], [None, "Debit", "Credit"]]
    rows += [[n, d or None, c or None] for n, d, c in t]
    rows += [["Grand Total", sum(x[1] for x in t), sum(x[2] for x in t)]]
    out["tally_tb_b.xlsx"] = (rows, tb_truth(t), "xlsx", ("B5:C5",))
    # (c) amounts printed as text with Indian grouping, an earlier year
    t = trial_balance(3)
    rows = [["SYNTH FOODS PRIVATE LIMITED"], ["Trial Balance"], ["1-Apr-23 to 31-Mar-24"],
            ["Particulars", "Debit", "Credit"]]
    rows += [[n, inr(d) if d else None, inr(c) if c else None] for n, d, c in t]
    rows += [["Grand Total", inr(sum(x[1] for x in t)), inr(sum(x[2] for x in t))]]
    out["tally_tb_c.xlsx"] = (rows, tb_truth(t), "xlsx")
    return out


CUSTOMERS = ["SYNTH TRADERS", "SYNTH CUSTOMER NORTH", "SYNTH RETAIL MART", "SYNTH DISTRIBUTORS", "SYNTH EXPORTS LLP",
             "SYNTH WHOLESALE CO"]


def sales(seed: int, n: int = 18, start: date = date(2024, 4, 1)) -> list[tuple[date, str, str, Decimal, Decimal]]:
    """(date, customer, invoice number, taxable value, gross total = value + 18% GST rounded half up to the paisa)."""
    out, day = [], start
    fy = f"{start:%y}-{(start.year + 1) % 100:02d}"
    for i in range(n):
        day += timedelta(days=(seed * 5 + i * 7) % 6)
        value = Decimal(2500 + ((seed * 41 + i * 29) % 83) * 977) + Decimal((seed * 3 + i * 17) % 100) / 100
        gross = value + (value * Decimal("0.18")).quantize(Decimal("0.01"), "ROUND_HALF_UP")
        out.append((day, CUSTOMERS[(seed + i * 5) % len(CUSTOMERS)], f"SI/{fy}/{i + 1:03d}", value, gross))
    return out


def sr_truth(lines) -> dict:
    return {"template": "generic_tally_sales_register_xlsx", "locale": "IN",
            "fields": ["date", "invoice_no", "customer", "amount"],
            "records": [[d.isoformat(), no, c, f"{g:.2f}"] for d, c, no, _, g in lines],
            "controls": {"printed_grand_total": f"{sum(x[4] for x in lines):.2f}"}}


def tally_sales_register() -> dict[str, tuple]:
    out = {}
    # (a) company, report name, period; "Date | Particulars | Voucher Type | Voucher No. | Gross Total"; real Excel
    #     dates; amounts as numbers; "Grand Total"
    s = sales(1)
    rows = [["SYNTH AGRO PRIVATE LIMITED"], ["Sales Register"], ["1-Apr-24 to 31-Mar-25"],
            ["Date", "Particulars", "Voucher Type", "Voucher No.", "Gross Total"]]
    rows += [[d, c, "Sales", no, g] for d, c, no, _, g in s]
    rows += [[None, "Grand Total", None, None, sum(x[4] for x in s)]]
    out["tally_sales_a.xlsx"] = (rows, sr_truth(s), "xlsx")
    # (b) adds "GSTIN/UIN" and "Value" (the taxable value, set aside: the record's amount is the Gross Total);
    #     dates printed as text (1-Apr-24); "GST Sales" vouchers; the Grand Total line prints both totals
    s = sales(2)
    rows = [["SYNTH TEXTILES LLP"], ["Plot 4, Synth Textile Park, Surat"], ["Sales Register"],
            ["1-Apr-24 to 31-Mar-25"],
            ["Date", "Particulars", "Voucher Type", "Voucher No.", "GSTIN/UIN", "Value", "Gross Total"]]
    rows += [[dmy(d), c, "GST Sales", no, f"27AAAAA{1000 + i:04d}A1Z{i % 10}", v, g]
             for i, (d, c, no, v, g) in enumerate(s)]
    rows += [[None, "Grand Total", None, None, None, sum(x[3] for x in s), sum(x[4] for x in s)]]
    out["tally_sales_b.xlsx"] = (rows, sr_truth(s), "xlsx")
    # (c) amounts printed as text with Indian grouping, dates DD/MM/YYYY, an earlier year
    s = sales(3, start=date(2023, 4, 1))
    rows = [["SYNTH FOODS PRIVATE LIMITED"], ["Sales Register"], ["1-Apr-23 to 31-Mar-24"],
            ["Date", "Particulars", "Voucher Type", "Voucher No.", "Gross Total"]]
    rows += [[d.strftime("%d/%m/%Y"), c, "Sales", no, inr(g)] for d, c, no, _, g in s]
    rows += [[None, "Grand Total", None, None, inr(sum(x[4] for x in s))]]
    out["tally_sales_c.xlsx"] = (rows, sr_truth(s), "xlsx")
    return out


FAMILIES = {"bank_in_out": bank_in_out, "bank_signed": bank_signed, "tally_bank_book": tally_bank_book,
            "tally_trial_balance": tally_trial_balance, "tally_sales_register": tally_sales_register}


def main() -> None:
    for family, make in FAMILIES.items():
        folder = HERE / family
        folder.mkdir(exist_ok=True)
        for name, (rows, key, fmt, *merges) in make().items():
            if fmt == "xlsx":
                write_xlsx(folder / name, rows, merges=merges[0] if merges else ())
            else:
                write_csv(folder / name, rows)
            (folder / f"{name}.truth.json").write_text(json.dumps(key, indent=1) + "\n", encoding="utf-8")
            print(f"{family}/{name}: {len(key['records'])} records")


if __name__ == "__main__":
    main()
