"""The 36-month synthetic bank statement as a PDF, the same transactions as the CSV beside it (two versions of the
same records, CLAUDE.md §9.2 item 106). Fictional bank and company; synthetic data only (S6).

    python development-and-testing/testdata/bank36/make_pdf.py      # writes aarav_current_account_FY23-24_to_FY25-26.pdf

Laid out like an Indian bank's current-account statement: a header block on page 1 (bank, branch, customer,
account, period), the opening balance, one line per transaction (date, narration, reference, withdrawal, deposit,
balance), "Balance brought forward" at the top and "Carried forward" at the foot of every page, page numbers,
and a statement summary at the end (opening, total withdrawals and deposits with counts, closing). Amounts use
Indian digit grouping (12,34,567.89). Every printed figure comes from the CSV with exact decimals: the generator
checks that every running balance and the summary tie before it writes the file.
"""

from __future__ import annotations

import csv
import hashlib
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
SRC = HERE / "aarav_current_account_FY23-24_to_FY25-26.csv"
OUT = HERE / "aarav_current_account_FY23-24_to_FY25-26.pdf"
ROWS_PER_PAGE = 38

BANK = "Deccan Plateau Co-operative Bank Ltd. (Fictional)"
BRANCH = "Industrial Estate Branch, Peenya, Bengaluru 560058 (fictional address)"
IFSC = "DPCB0000417"
CUSTOMER = ["AARAV INDUSTRIES LTD. (FICTIONAL)", "Plot 14, Second Phase, Peenya Industrial Area",
            "Bengaluru, Karnataka 560058", "Customer ID: 88104417"]


def inr(v: Decimal | None) -> str:
    """12,34,567.89 (Indian grouping), exact."""
    if v is None:
        return ""
    sign = "-" if v < 0 else ""
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{whole}.{frac}"


def date_in(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def reference(i: int, date: str, narration: str) -> str:
    """A fixed-looking reference per line (UTR, cheque or challan number), made from the line itself."""
    h = int(hashlib.sha256(f"{i}|{date}|{narration}".encode()).hexdigest(), 16)
    if narration.startswith("RTGS"):
        return f"DPCBR5{date[2:4]}{h % 10**10:010d}"
    if narration.startswith("NEFT"):
        return f"N{date[2:4]}{h % 10**11:011d}"
    if narration.startswith("IMPS"):
        return f"{h % 10**12:012d}"
    if narration.startswith("CHQ"):
        return f"CHQ {h % 10**6:06d}"
    if narration.startswith("GST"):
        return f"CIN{h % 10**11:011d}"
    return f"SC{h % 10**8:08d}"


def load():
    rows = list(csv.reader(SRC.read_text(encoding="utf-8").splitlines()))
    opening = Decimal(rows[2][4])
    txns = []
    for r in rows[4:]:
        if r[0] == "Closing Balance":
            closing = Decimal(r[4])
            break
        txns.append({"date": r[0], "narration": r[1], "dr": Decimal(r[2]) if r[2] else None,
                     "cr": Decimal(r[3]) if r[3] else None, "bal": Decimal(r[4])})
    bal = opening
    for t in txns:                                           # the file must tie before it is printed
        bal = bal - (t["dr"] or 0) + (t["cr"] or 0)
        assert bal == t["bal"], t
    assert bal == closing
    return opening, txns, closing


def main() -> None:
    pdfmetrics.registerFont(TTFont("Sans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("SansB", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))
    pdfmetrics.registerFont(TTFont("Mono", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"))
    opening, txns, closing = load()
    pages = [txns[i:i + ROWS_PER_PAGE] for i in range(0, len(txns), ROWS_PER_PAGE)]
    total = len(pages) + 1                                   # + the summary page
    W, H = A4
    c = canvas.Canvas(str(OUT), pagesize=A4, pageCompression=1)
    c.setTitle("Statement of Account - Aarav Industries Ltd. (Fictional) - SYNTHETIC TEST DATA")
    c.setAuthor(BANK)
    c.setSubject("Synthetic test data for Tivor (not a real account)")
    cols = {"date": 14 * mm, "narr": 32 * mm, "ref": 90 * mm, "dr": 138 * mm, "cr": 166 * mm, "bal": 199 * mm}

    def frame(page_no: int, table: bool = True) -> float:
        c.setFont("SansB", 11)
        c.drawString(14 * mm, H - 15 * mm, BANK)
        c.setFont("Sans", 7.5)
        c.drawString(14 * mm, H - 20 * mm, BRANCH + f"  |  IFSC {IFSC}  |  MICR 560417012")
        c.drawRightString(W - 11 * mm, H - 15 * mm, "STATEMENT OF ACCOUNT")
        c.drawRightString(W - 11 * mm, H - 20 * mm, f"Page {page_no} of {total}")
        c.setLineWidth(0.6)
        c.line(14 * mm, H - 23 * mm, W - 11 * mm, H - 23 * mm)
        y = H - 29 * mm
        if page_no == 1:
            c.setFont("SansB", 9)
            c.drawString(14 * mm, y, CUSTOMER[0])
            c.setFont("Sans", 8)
            for k, line in enumerate(CUSTOMER[1:], 1):
                c.drawString(14 * mm, y - k * 4 * mm, line)
            info = [("Account No.", "XXXXXX4417"), ("Account type", "Current Account"), ("Currency", "INR"),
                    ("Statement period", "01/04/2023 to 31/03/2026"), ("Nominee", "Registered")]
            for k, (a, b) in enumerate(info):
                c.drawString(120 * mm, y - k * 4 * mm, a)
                c.drawString(152 * mm, y - k * 4 * mm, ": " + b)
            c.setFont("SansB", 8.5)
            c.drawString(14 * mm, y - 24 * mm, "SYNTHETIC TEST DATA - fictional bank, customer and transactions")
            y -= 32 * mm
        if not table:
            return y
        c.setFont("SansB", 7.5)
        c.drawString(cols["date"], y, "Date")
        c.drawString(cols["narr"], y, "Narration")
        c.drawString(cols["ref"], y, "Chq./Ref. No.")
        c.drawRightString(cols["dr"], y, "Withdrawal (Dr)")
        c.drawRightString(cols["cr"], y, "Deposit (Cr)")
        c.drawRightString(cols["bal"], y, "Balance")
        c.line(14 * mm, y - 1.8 * mm, W - 11 * mm, y - 1.8 * mm)
        return y - 6 * mm

    def foot(page_no: int) -> None:
        c.setFont("Sans", 6.5)
        c.drawString(14 * mm, 10 * mm, "This is a computer-generated statement and does not need a signature. "
                                       "Synthetic data for testing only.")
        c.drawRightString(W - 11 * mm, 10 * mm, f"Page {page_no} of {total}")

    def row(y: float, date: str, narr: str, ref: str, dr, cr, bal, bold: bool = False) -> None:
        c.setFont("SansB" if bold else "Sans", 7.3)
        c.drawString(cols["date"], y, date)
        c.drawString(cols["narr"], y, narr)
        c.setFont("Mono", 6.3)
        c.drawString(cols["ref"], y, ref)
        c.setFont("SansB" if bold else "Sans", 7.3)
        c.drawRightString(cols["dr"], y, inr(dr))
        c.drawRightString(cols["cr"], y, inr(cr))
        c.drawRightString(cols["bal"], y, inr(bal) + (" Cr" if bal is not None else ""))

    bal = opening
    n = 0
    for p, chunk in enumerate(pages, 1):
        y = frame(p)
        if p == 1:
            row(y, "01/04/2023", "OPENING BALANCE", "", None, None, opening, bold=True)
        else:
            row(y, "", "BALANCE BROUGHT FORWARD", "", None, None, bal, bold=True)
        y -= 5.2 * mm
        for t in chunk:
            n += 1
            row(y, date_in(t["date"]), t["narration"], reference(n, t["date"], t["narration"]), t["dr"], t["cr"],
                t["bal"])
            bal = t["bal"]
            y -= 5.2 * mm
        c.line(14 * mm, y + 3 * mm, W - 11 * mm, y + 3 * mm)
        if p < len(pages):
            row(y - 1 * mm, "", "CARRIED FORWARD", "", None, None, bal, bold=True)
        else:
            row(y - 1 * mm, "31/03/2026", "CLOSING BALANCE", "", None, None, closing, bold=True)
        foot(p)
        c.showPage()

    # statement summary
    y = frame(total, table=False)
    dr = [t["dr"] for t in txns if t["dr"]]
    cr = [t["cr"] for t in txns if t["cr"]]
    assert opening - sum(dr) + sum(cr) == closing
    c.setFont("SansB", 9)
    c.drawString(14 * mm, y, "STATEMENT SUMMARY  (01/04/2023 to 31/03/2026)")
    y -= 8 * mm
    c.setFont("Sans", 8.5)
    for label, count, value in (("Opening balance", "", opening), ("Total withdrawals (Dr)", f"{len(dr)} entries", sum(dr)),
                                ("Total deposits (Cr)", f"{len(cr)} entries", sum(cr)), ("Closing balance", "", closing)):
        c.drawString(20 * mm, y, label)
        c.drawString(90 * mm, y, count)
        c.drawRightString(150 * mm, y, inr(value))
        y -= 6 * mm
    y -= 6 * mm
    c.setFont("Sans", 7.5)
    for line in ("Cr = credit balance (in your favour). Please report any discrepancy within 15 days of receipt.",
                 "Deposit insurance cover applies as per the rules of the (fictional) deposit insurance scheme.",
                 "SYNTHETIC TEST DATA: every name, number and address here is made up for testing Tivor."):
        c.drawString(14 * mm, y, line)
        y -= 4.5 * mm
    foot(total)
    c.showPage()
    c.save()
    print(f"wrote {OUT.name}: {len(txns)} transactions on {total} pages")


if __name__ == "__main__":
    main()
