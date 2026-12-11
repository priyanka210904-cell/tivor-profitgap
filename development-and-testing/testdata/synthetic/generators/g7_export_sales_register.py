"""G7: an export sales register (Excel) for FY 2023-24, with invoices billed in EUR, USD or INR.

Synthetic data only (CLAUDE.md S6): a made-up Indian exporter, made-up customers and products; every figure is drawn
by this script from a fixed seed and every total is computed with Decimal (N3).

Layout (one sheet "Export Sales"):
  title rows, then the header
    Invoice No | Invoice Date | Customer Name | Description | Value Euro | Value USD | INR | No of FCL
  - an invoice is billed in exactly one currency: its amount sits in that currency's column;
  - an invoice can span several rows: continuation rows leave Invoice No / Date / Customer blank and carry another
    description line, sometimes with an amount (in the invoice's currency column);
  - dates are text "DD.MM.YYYY"; EUR and USD print with Western grouping, INR with Indian grouping;
  - footer: "TOTAL" (each currency column and the FCL count), "VALUE IN INR" (each currency total converted at the
    rate in the label, rounded to the paisa, half up) and "TOTAL VALUE IN RS." (the sum of the VALUE IN INR row).
Values are stored as numbers (no formulas, so no cached-value problems).

    .venv/Scripts/python.exe development-and-testing/testdata/synthetic/generators/g7_export_sales_register.py

Writes synthetic/corpus/export_sales_register_fy2023-24.xlsx and synthetic/truth/<name>.json.
"""

from __future__ import annotations

import json
import os
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import openpyxl
from openpyxl.styles import Alignment, Font

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))  # .../testdata/synthetic
DOC = "export_sales_register_fy2023-24.xlsx"
OUT = os.path.join(BASE, "corpus", DOC)
TRUTH = os.path.join(BASE, "truth", f"{DOC}.json")
SEED = 7202324

RATE = {"EUR": Decimal("89.35"), "USD": Decimal("82.65")}     # invented conversion rates, printed in the label
CUSTOMERS = {"EUR": ["Brightwater Provisions GmbH", "Aurelia Fine Foods BV", "Lindenhof Feinkost GmbH"],
             "USD": ["Sunvale Imports LLC", "Northgate Grocers Ltd", "Bayfront Pantry Co"],
             "INR": ["Palmyra Retail Stores", "Hillcrest Spice Traders", "Coralstone Hypermarkets Pvt Ltd"]}
PRODUCTS = ["Gherkins in brine, 720 ml jars", "Gherkins in vinegar, 3 kg drums", "Dehydrated onion flakes",
            "Mango pulp, 850 g tins", "Pickled jalapeno slices, 2 kg pouches", "Tamarind concentrate, 400 g"]
NOTES = ["Shipping terms: FOB Chennai", "Packing: 12 jars per carton", "Container: 20 ft reefer",
         "Against advance received", "Freight and insurance extra"]
COL = {"EUR": 5, "USD": 6, "INR": 7}
WESTERN = "#,##0.00"
INDIAN = '[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;##,##0.00'


def ddmmyyyy(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def amount(rng: random.Random, cur: str) -> Decimal:
    lo, hi = {"EUR": (4000, 38000), "USD": (5000, 42000), "INR": (180000, 2400000)}[cur]
    p = rng.randint(lo * 100, hi * 100)
    return Decimal(p - p % 5) / 100


def build():
    rng = random.Random(SEED)
    invoices, d, n = [], date(2023, 4, 3), 0
    while d <= date(2024, 3, 28):
        n += 1
        cur = rng.choices(["EUR", "USD", "INR"], weights=[4, 4, 3])[0]
        lines = []
        for k in range(rng.choice([1, 1, 2, 2, 3])):
            if k == 0 or rng.random() < 0.6:
                lines.append({"description": rng.choice(PRODUCTS), "amount": amount(rng, cur)})
            else:
                lines.append({"description": rng.choice(NOTES), "amount": None})
        invoices.append({"invoice_no": f"DAF/EXP/{n:03d}/23-24", "date": d, "customer": rng.choice(CUSTOMERS[cur]),
                         "currency": cur, "fcl": rng.randint(1, 3) if cur != "INR" else 1, "lines": lines,
                         "total": sum((ln["amount"] for ln in lines if ln["amount"] is not None), Decimal(0))})
        d += timedelta(days=rng.randint(4, 12))
    return invoices


def main():
    invoices = build()
    totals = {c: sum((i["total"] for i in invoices if i["currency"] == c), Decimal(0)) for c in COL}
    fcl = sum(i["fcl"] for i in invoices)
    conv = {c: (totals[c] * RATE[c]).quantize(Decimal("0.01"), ROUND_HALF_UP) for c in RATE}
    conv["INR"] = totals["INR"]
    grand = conv["EUR"] + conv["USD"] + conv["INR"]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Export Sales"
    ws["A1"] = "Demo Agro Foods Pvt Ltd"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = "EXPORT SALES REGISTER - 1-Apr-2023 to 31-Mar-2024"
    header = ["Invoice No", "Invoice Date", "Customer Name", "Description", "Value Euro", "Value USD", "INR",
              "No of FCL"]
    for j, h in enumerate(header, 1):
        ws.cell(4, j, h).font = Font(bold=True)
    r = 5

    def put_money(row, col_cur, v, fmt, bold=False):
        c = ws.cell(row, COL[col_cur], v)      # a Decimal: openpyxl writes its exact digits
        c.number_format = fmt
        c.font = Font(bold=bold)

    for inv in invoices:
        for k, ln in enumerate(inv["lines"]):
            if k == 0:
                ws.cell(r, 1, inv["invoice_no"])
                ws.cell(r, 2, ddmmyyyy(inv["date"])).alignment = Alignment(horizontal="right")
                ws.cell(r, 3, inv["customer"])
                ws.cell(r, 8, inv["fcl"])
            ws.cell(r, 4, ln["description"])
            if ln["amount"] is not None:
                put_money(r, inv["currency"], ln["amount"], INDIAN if inv["currency"] == "INR" else WESTERN)
            r += 1
    r += 1
    ws.cell(r, 4, "TOTAL").font = Font(bold=True)
    for c in COL:
        put_money(r, c, totals[c], INDIAN if c == "INR" else WESTERN, bold=True)
    ws.cell(r, 8, fcl).font = Font(bold=True)
    r += 1
    ws.cell(r, 4, f"VALUE IN INR (EUR @ {RATE['EUR']}, USD @ {RATE['USD']})").font = Font(bold=True)
    for c in COL:  # converted values are rupees: Indian grouping
        put_money(r, c, conv[c], INDIAN, bold=True)
    r += 1
    ws.cell(r, 4, "TOTAL VALUE IN RS.").font = Font(bold=True)
    put_money(r, "INR", grand, INDIAN, bold=True)
    for col, w in zip("ABCDEFGH", (22, 13, 30, 40, 14, 14, 16, 10)):
        ws.column_dimensions[col].width = w
    wb.save(OUT)

    truth = {
        "doc": DOC, "status": "extracted", "doc_type": "sales_register", "currency_note":
            "invoices are billed in EUR, USD or INR; amounts below are in the invoice's own currency",
        "records": [{"invoice_no": i["invoice_no"], "date": i["date"].isoformat(), "date_printed": ddmmyyyy(i["date"]),
                     "customer": i["customer"], "currency": i["currency"], "amount": f"{i['total']:.2f}",
                     "fcl": i["fcl"], "rows": len(i["lines"]),
                     "lines": [{"description": ln["description"],
                                "amount": None if ln["amount"] is None else f"{ln['amount']:.2f}"} for ln in i["lines"]]}
                    for i in invoices],
        "controls": {"total_eur": f"{totals['EUR']:.2f}", "total_usd": f"{totals['USD']:.2f}",
                     "total_inr": f"{totals['INR']:.2f}", "total_fcl": fcl,
                     "rate_eur": str(RATE["EUR"]), "rate_usd": str(RATE["USD"]),
                     "value_in_inr_eur": f"{conv['EUR']:.2f}", "value_in_inr_usd": f"{conv['USD']:.2f}",
                     "value_in_inr_inr": f"{conv['INR']:.2f}", "total_value_in_rs": f"{grand:.2f}"},
        "expected_flags": [
            "Continuation rows (blank Invoice No, Date and Customer) belong to the invoice above; their amounts add "
            "to that invoice.",
            "Each invoice's amount is in one currency column only; the VALUE IN INR row converts each currency total "
            "at the printed rate (rounded half up to the paisa); TOTAL VALUE IN RS. is the sum of that row.",
        ],
    }
    with open(TRUTH, "w", encoding="utf-8") as fh:
        json.dump(truth, fh, indent=1)
    by = {c: sum(1 for i in invoices if i["currency"] == c) for c in COL}
    print(f"invoices {len(invoices)} {by} rows {sum(len(i['lines']) for i in invoices)}")
    print(f"totals {totals} fcl {fcl} conv {conv} grand {grand}")


if __name__ == "__main__":
    main()
