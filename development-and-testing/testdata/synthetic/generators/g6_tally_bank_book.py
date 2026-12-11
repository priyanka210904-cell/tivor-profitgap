"""G6: a Tally "Bank Book" (cash-credit bank account) for FY 2023-24, printed twice: as a text PDF and as a DOCX.

Synthetic data only (CLAUDE.md S6): a made-up Indian client, bank, customers and suppliers; every figure is drawn by
this script from a fixed seed. Both files print the SAME records (two versions of one record set, item 106).

Layout (Tally style):
  - every page starts with the company block (name + "Page N", two address lines, e-mail), the bank book name and
    branch, and the period line "1-Apr-23 to 31-Mar-24", then the column header
    Date | (By/To) | Particulars | Vch Type | Vch No. | Debit | Credit
  - first row "By Opening Balance" (a Cr balance: the cash-credit account starts overdrawn) in the Credit column;
  - receipts are "To ..." in Debit, payments "By ..." in Credit; a row whose date equals the row above prints no
    date (Tally's habit); long particulars wrap to a second line in the PDF (one Word cell in the DOCX);
  - at the end: an unlabelled totals row (sum of the Debit and Credit columns of the transactions), "By Closing
    Balance" in the Credit column (the account ends with a Dr balance), and an unlabelled grand-total row whose
    Debit and Credit are equal (Credit = opening + credits + closing).

No third-party library is needed: the PDF (Helvetica, text layer) and the DOCX (WordprocessingML zip) are written by
hand here. Money is Decimal throughout (N3). Run from the repo root:

    .venv/Scripts/python.exe development-and-testing/testdata/synthetic/generators/g6_tally_bank_book.py

Writes synthetic/corpus/tally_bank_book_fy2023-24.pdf and .docx, and synthetic/truth/<name>.json for each.
"""

from __future__ import annotations

import json
import os
import random
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))  # .../testdata/synthetic
STEM = "tally_bank_book_fy2023-24"
OUT_PDF = os.path.join(BASE, "corpus", f"{STEM}.pdf")
OUT_DOCX = os.path.join(BASE, "corpus", f"{STEM}.docx")
SEED = 6202324

COMPANY = "Demo Agro Foods Pvt Ltd"
ADDRESS = ["No. 7, Orchard Industrial Estate, Greenvale Road", "Greenvale Town, Synthetic District"]
EMAIL = "E-Mail : accounts@demo-agro-foods.example"
BOOK = "Lotus Valley Bank Ltd - Cash Credit A/c (Greenvale Branch)"
PERIOD = "1-Apr-23 to 31-Mar-24"
START, END = date(2023, 4, 1), date(2024, 3, 31)
OPENING_CR = Decimal("63412.75")          # invented: the account starts overdrawn (a Cr balance)

CUSTOMERS = ["Brightwater Provisions GmbH", "Aurelia Fine Foods BV", "Northgate Grocers Ltd",
             "Sunvale Imports LLC", "Palmyra Retail Stores", "Hillcrest Spice Traders",
             "Riverbend Wholesale Mart", "Coralstone Hypermarkets Pvt Ltd"]
SUPPLIERS = ["Greenfield Farm Produce Co", "Sunrise Packaging Industries", "Silverline Glass Containers",
             "Bluepeak Logistics & Freight Forwarders", "Meadowbrook Vinegar Works", "Starlit Labels & Printers"]
ROWS_PER_PAGE = 40
WRAP = 34                                   # characters of particulars per printed line (PDF)


def inr(v: Decimal) -> str:
    """Indian grouping, two decimals: 1,20,000.00 and 9,87,65,432.10."""
    s = f"{v:.2f}"
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{whole}.{frac}"


def tally_date(d: date) -> str:
    return f"{d.day}-{d.strftime('%b')}-{d.strftime('%y')}"


def paise(rng: random.Random, lo: int, hi: int, round_to: int = 1) -> Decimal:
    """A random amount between lo and hi rupees; round_to in paise (100 = whole rupees)."""
    p = rng.randint(lo * 100, hi * 100)
    return Decimal(p - p % round_to) / 100


def build():
    rng = random.Random(SEED)
    tx = []   # dicts: date, side ('Dr' receipt / 'Cr' payment), particulars, vch_type, amount
    days = [START + timedelta(d) for d in range((END - START).days + 1)]

    def on(d, side, text, vtype, amount):
        tx.append({"date": d, "side": side, "particulars": text, "vch_type": vtype, "amount": amount})

    for m in range(12):
        month_days = [d for d in days if (d.month - 4) % 12 == m]
        # receipts: customers and export realisations
        for _ in range(3):
            c = rng.choice(CUSTOMERS)
            text = (f"Receipt from {c} (Advance against export order)" if rng.random() < 0.25
                    else f"Receipt from {c}")
            on(rng.choice(month_days), "Dr", text, "Receipt", paise(rng, 60000, 520000, 100))
        if rng.random() < 0.5:
            on(rng.choice(month_days), "Dr", "Cash deposited", "Contra", paise(rng, 15000, 90000, 100))
        # payments
        for _ in range(2):
            s = rng.choice(SUPPLIERS)
            on(rng.choice(month_days), "Cr", s, "Payment", paise(rng, 25000, 310000))
        on(month_days[-1], "Cr", "Salary & Wages Payable", "Payment", paise(rng, 180000, 260000, 100))
        on(rng.choice(month_days[5:20]), "Cr", "Electricity Charges - Factory", "Payment", paise(rng, 21000, 48000))
        on(month_days[-1], "Cr", "Interest on Cash Credit A/c", "Payment", paise(rng, 1500, 9500))
        if rng.random() < 0.8:
            on(rng.choice(month_days), "Cr", "Bank Charges", "Payment", paise(rng, 5, 75))
    tx.sort(key=lambda t: (t["date"], 0 if t["side"] == "Dr" else 1))
    counters: dict[str, int] = {}
    for t in tx:
        counters[t["vch_type"]] = counters.get(t["vch_type"], 0) + 1
        t["vch_no"] = str(counters[t["vch_type"]])
    total_dr = sum((t["amount"] for t in tx if t["side"] == "Dr"), Decimal(0))
    total_cr = sum((t["amount"] for t in tx if t["side"] == "Cr"), Decimal(0))
    closing_dr = total_dr - total_cr - OPENING_CR      # Dr-positive: -opening + receipts - payments
    return tx, total_dr, total_cr, closing_dr


def wrap(text: str) -> list[str]:
    lines, cur = [], ""
    for word in text.split(" "):
        if cur and len(cur) + 1 + len(word) > WRAP:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}" if cur else word
    return lines + [cur]


def printed_rows(tx, total_dr, total_cr, closing_dr):
    """The rows as printed: (date, by_to, particulars lines, vch_type, vch_no, debit, credit, kind)."""
    rows = [{"date": tally_date(START), "by_to": "By", "part": ["Opening Balance"], "vt": "", "vn": "",
             "dr": "", "cr": inr(OPENING_CR), "kind": "opening"}]
    prev = START
    for t in tx:
        rows.append({"date": "" if t["date"] == prev else tally_date(t["date"]),
                     "by_to": "To" if t["side"] == "Dr" else "By", "part": wrap(t["particulars"]),
                     "vt": t["vch_type"], "vn": t["vch_no"],
                     "dr": inr(t["amount"]) if t["side"] == "Dr" else "",
                     "cr": inr(t["amount"]) if t["side"] == "Cr" else "", "kind": "txn"})
        prev = t["date"]
    rows.append({"date": "", "by_to": "", "part": [""], "vt": "", "vn": "", "dr": inr(total_dr),
                 "cr": inr(total_cr), "kind": "total"})
    rows.append({"date": "", "by_to": "By", "part": ["Closing Balance"], "vt": "", "vn": "", "dr": "",
                 "cr": inr(closing_dr), "kind": "closing"})
    grand = OPENING_CR + total_cr + closing_dr
    assert grand == total_dr
    rows.append({"date": "", "by_to": "", "part": [""], "vt": "", "vn": "", "dr": inr(total_dr), "cr": inr(grand),
                 "kind": "grand"})
    return rows


def pages_of(rows):
    """Rows split into pages of at most ROWS_PER_PAGE printed lines; a wrapped row never splits, and the last
    four rows (last transaction, totals, closing, grand total) stay together."""
    pages, cur, used = [], [], 0
    for i, r in enumerate(rows):
        n = len(r["part"])
        if used + n > ROWS_PER_PAGE and cur and r["kind"] not in ("total", "closing", "grand"):
            pages.append(cur)
            cur, used = [], 0
        cur.append(r)
        used += n
    pages.append(cur)
    return pages


# ---------------------------------------------------------------- PDF (hand-written, Helvetica, text layer)
# Advance widths (1/1000 em) of the characters that are right-aligned (Adobe Helvetica / Helvetica-Bold AFM).
W_REG = {**{d: 556 for d in "0123456789"}, ",": 278, ".": 278, " ": 278, "P": 667, "a": 556, "g": 556, "e": 556}
W_BOLD = {**{d: 556 for d in "0123456789"}, ",": 278, ".": 278, " ": 278, "D": 722, "e": 556, "b": 611, "i": 278,
          "t": 333, "C": 722, "r": 389, "d": 611, "P": 667, "a": 556, "g": 611}
SIZE = Decimal("8.5")
X = {"date": 36, "by_to": 92, "part": 116, "vt": 318, "vn": 372, "dr_right": 486, "cr_right": 560}


def _w(text: str, bold: bool) -> Decimal:
    table = W_BOLD if bold else W_REG
    return Decimal(sum(table[c] for c in text)) * SIZE / 1000


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(pages, path):
    streams = []
    n_pages = len(pages)
    for pno, page in enumerate(pages, 1):
        ops = []

        def text(x, y, s, bold=False, size=SIZE):
            if s:
                ops.append(f"BT /{'F2' if bold else 'F1'} {size} Tf {x} {y} Td ({_esc(s)}) Tj ET")

        def right(xr, y, s, bold=False):
            if s:
                text((Decimal(xr) - _w(s, bold)).quantize(Decimal("0.01")), y, s, bold)

        y = 800
        text(220, y, COMPANY, bold=True, size=Decimal("11"))
        right(X["cr_right"], y, f"Page {pno}")
        for line in ADDRESS + [EMAIL, BOOK, PERIOD]:
            y -= 13
            text(150, y, line)
        y -= 20
        for key, label in (("date", "Date"), ("part", "Particulars"), ("vt", "Vch Type"), ("vn", "Vch No.")):
            text(X[key], y, label, bold=True)
        right(X["dr_right"], y, "Debit", bold=True)
        right(X["cr_right"], y, "Credit", bold=True)
        ops.append(f"0.5 w 36 {y - 4} m 560 {y - 4} l S")
        y -= 16
        for r in page:
            if r["kind"] == "total":
                ops.append(f"0.5 w 410 {y + 9} m 560 {y + 9} l S")
            text(X["date"], y, r["date"])
            text(X["by_to"], y, r["by_to"])
            text(X["vt"], y, r["vt"])
            text(X["vn"], y, r["vn"])
            bold = r["kind"] in ("total", "grand")
            right(X["dr_right"], y, r["dr"], bold)
            right(X["cr_right"], y, r["cr"], bold)
            for k, line in enumerate(r["part"]):
                text(X["part"], y - 11 * k, line)
            y -= 11 * len(r["part"])
        streams.append("\n".join(ops).encode("latin-1"))
    objs = []  # 1 catalog, 2 pages, 3 F1, 4 F2, then (page, content) pairs
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(n_pages))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    for i, s in enumerate(streams):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R "
                    f"/F2 4 0 R >> >> /Contents {6 + 2 * i} 0 R >>".encode())
        objs.append(f"<< /Length {len(s)} >>\nstream\n".encode() + s + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for k, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{k} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    with open(path, "wb") as fh:
        fh.write(out)


# ---------------------------------------------------------------- DOCX (hand-written WordprocessingML)
NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
WIDTHS = [900, 420, 3400, 1000, 700, 1500, 1500]  # twentieths of a point


def _run(text: str, bold=False, size=17) -> str:
    rpr = f"<w:rPr>{'<w:b/>' if bold else ''}<w:sz w:val=\"{size}\"/></w:rPr>"
    return f'<w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>' if text else ""


def _para(text: str, bold=False, size=17, align=None) -> str:
    ppr = f'<w:pPr><w:spacing w:after="0"/>{f"<w:jc w:val=\"{align}\"/>" if align else ""}</w:pPr>'
    return f"<w:p>{ppr}{_run(text, bold, size)}</w:p>"


def _cell(text: str, width: int, bold=False, align=None) -> str:
    return (f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/></w:tcPr>{_para(text, bold, 17, align)}</w:tc>')


def _row(values, bold=False) -> str:
    aligns = [None, None, None, None, None, "right", "right"]
    return "<w:tr>" + "".join(_cell(v, w, bold, a) for v, w, a in zip(values, WIDTHS, aligns)) + "</w:tr>"


def write_docx(pages, path):
    body = []
    for pno, page in enumerate(pages, 1):
        if pno > 1:
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        body.append(_para(COMPANY, bold=True, size=22, align="center"))
        body.append(_para(f"Page {pno}", align="right"))
        for line in ADDRESS + [EMAIL, BOOK, PERIOD]:
            body.append(_para(line, align="center"))
        rows = [_row(["Date", "", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"], bold=True)]
        for r in page:
            rows.append(_row([r["date"], r["by_to"], " ".join(r["part"]).strip(), r["vt"], r["vn"], r["dr"], r["cr"]],
                             bold=r["kind"] in ("total", "grand")))
        grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in WIDTHS)
        borders = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                          for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
        body.append(f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{borders}</w:tblBorders>'
                    f"</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{''.join(rows)}</w:tbl>")
    body.append('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="720" w:right="720" w:bottom="720" '
                'w:left="720" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {NS}><w:body>'
                + "".join(body) + "</w:body></w:document>")
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                     'officedocument.wordprocessingml.document.main+xml"/>'
                     '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.'
                     'core-properties+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/'
            'core-properties" Target="docProps/core.xml"/></Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Bank Book (synthetic)</dc:title>'
            '<dc:creator>synthetic generator g6</dc:creator></cp:coreProperties>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", content_types), ("_rels/.rels", rels),
                           ("word/document.xml", document), ("word/_rels/document.xml.rels", doc_rels),
                           ("docProps/core.xml", core)):
            zi = zipfile.ZipInfo(name, date_time=(2024, 4, 1, 0, 0, 0))  # fixed time: same bytes on every run
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data)


# ---------------------------------------------------------------- answer key
def truth(doc, tx, total_dr, total_cr, closing_dr, n_pages):
    recs = [{"date": t["date"].isoformat(), "date_printed": t["printed_date"], "description": t["particulars"],
             "voucher_type": t["vch_type"], "voucher_no": t["vch_no"],
             "amount": f"{t['amount'] if t['side'] == 'Dr' else -t['amount']:.2f}",
             "debit": inr(t["amount"]) if t["side"] == "Dr" else "",
             "credit": inr(t["amount"]) if t["side"] == "Cr" else ""} for t in tx]
    return {
        "doc": doc, "status": "extracted", "doc_type": "bank_statement", "currency": "INR",
        "sign_convention": "amount = Debit (money into the bank account) minus Credit (money out); balances Dr +",
        "records": recs,
        "controls": {"opening_balance": f"{-OPENING_CR:.2f}", "opening_printed": f"{inr(OPENING_CR)} (Credit column = Cr)",
                     "closing_balance": f"{closing_dr:.2f}", "closing_printed": f"{inr(closing_dr)} (Credit column = Dr)",
                     "total_debit": f"{total_dr:.2f}", "total_credit": f"{total_cr:.2f}",
                     "grand_total_debit": f"{total_dr:.2f}", "grand_total_credit": f"{OPENING_CR + total_cr + closing_dr:.2f}",
                     "pages": n_pages},
        "expected_flags": [
            "Rows with a blank date carry the date of the row above (Tally prints a date once per day).",
            "Particulars that wrap to a second line in the PDF are one record; the DOCX prints them in one cell.",
            "The page-top block (company, address, e-mail, bank book, period, Page N) repeats on every page and is "
            "not a record.",
            "Opening Balance (Cr, in the Credit column), the totals row, Closing Balance and the grand-total row are "
            "not records.",
            "Voucher numbers restart per voucher type (Receipt, Payment, Contra): one series per type.",
        ],
    }


def main():
    tx, total_dr, total_cr, closing_dr = build()
    assert closing_dr > 0, "the account must end with a Dr balance"
    prev = None
    for t in tx:
        t["printed_date"] = "" if t["date"] == prev else tally_date(t["date"])
        prev = t["date"]
    rows = printed_rows(tx, total_dr, total_cr, closing_dr)
    pages = pages_of(rows)
    write_pdf(pages, OUT_PDF)
    write_docx(pages, OUT_DOCX)
    # identities, all exact
    assert -OPENING_CR + total_dr - total_cr == closing_dr
    assert OPENING_CR + total_cr + closing_dr == total_dr
    for doc in (os.path.basename(OUT_PDF), os.path.basename(OUT_DOCX)):
        with open(os.path.join(BASE, "truth", f"{doc}.json"), "w", encoding="utf-8") as fh:
            json.dump(truth(doc, tx, total_dr, total_cr, closing_dr, len(pages)), fh, indent=1)
    blank = sum(1 for t in tx if not t["printed_date"])
    wrapped = sum(1 for t in tx if len(wrap(t["particulars"])) > 1)
    print(f"transactions {len(tx)} pages {len(pages)} blank-date rows {blank} wrapped {wrapped}")
    print(f"opening Cr {inr(OPENING_CR)} debit {inr(total_dr)} credit {inr(total_cr)} closing Dr {inr(closing_dr)}")


if __name__ == "__main__":
    main()
