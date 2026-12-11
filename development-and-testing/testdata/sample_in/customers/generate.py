"""Add-on for the Indian sample: an export sales register with four more customers (plan A3, 2026-11-30: the sample's
three customers, no credit notes and no foreign-currency invoices left the radar (10a) and What's coming (10c) with
nothing to judge). Everything here is made up (CLAUDE.md S6). Deterministic: the same seed always writes the same bytes.

Kept apart from `development-and-testing/testdata/sample_in/` on purpose, as `purchases/` is: adding a file to the
sample itself would renumber its party keys and change its answer keys; a test adds this register to a job only when
it wants one. It is one more file, `F6`, in the layout of the synthetic export register (reader template
`synthetic_export_sales_register`: one amount column per currency, a TOTAL row, a "VALUE IN INR (USD @ rate)" row and
"TOTAL VALUE IN RS."), printed as CSV the way the sample prints (lakh grouping in every column, the dollar column too,
DD-MM-YYYY, April-March years).

Customers (none of them is paid through the sample's bank book: their invoices stay open):
- Harbor Foods Inc (USD): a US buyer whose monthly orders grow about 10% a quarter, so the largest customer's share
  of sales rises over the years (what rr_customer_concentration and rr_customer_concentration_rising look at);
- Pacific Grocers Ltd (USD): a steady buyer; a small credit note every November, and a large one in May 2026;
- Nilgiri Hotels Pvt Ltd (INR): a steady buyer;
- Coastal Retail LLP (INR): orders every other month; a credit note every February.
USD invoices are whole dollars, so each converts at the printed rate to exact paise. Credit notes are negative amounts
in the invoice's own currency column, numbered CN/....

    python development-and-testing/testdata/sample_in/customers/generate.py

Writes, next to this file: source/export_sales_register_FY23-24_to_FY26-27Q1.csv, proved/F6.extraction.json, and
key.json: per fiscal year, quarter, month and ALL, the register's sales in rupees (after credit notes), its credit
notes, its invoices in US dollars and their value in rupees, and each customer's net, worked out here in integer
paise, independently of both engines.
"""

from __future__ import annotations

import hashlib
import importlib.util
import random
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("sample_in_generate", HERE.parent / "generate.py")
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)

SEED = 20261130
RATE_PAISE = 83_25                    # USD @ 83.25: rupees per dollar, in paise
RATE_PRINTED = "83.25"
HARBOR, PACIFIC, NILGIRI, COASTAL = ("Harbor Foods Inc", "Pacific Grocers Ltd", "Nilgiri Hotels Pvt Ltd",
                                     "Coastal Retail LLP")
CURRENCY = {HARBOR: "USD", PACIFIC: "USD", NILGIRI: "INR", COASTAL: "INR"}
PRODUCT = {HARBOR: "Turmeric powder 25kg (export)", PACIFIC: "Chilli flakes 10kg (export)",
           NILGIRI: "Cumin seed 25kg", COASTAL: "Turmeric powder 25kg"}
FILE = "export_sales_register_FY23-24_to_FY26-27Q1.csv"


def invoices() -> list[dict]:
    """Each invoice or credit note: date, customer, currency, amount in minor units of its currency (cents or paise),
    and its value in paise."""
    rng = random.Random(SEED)
    out = []
    for q, (y, m) in enumerate(G.months()):
        quarter = q // 3
        # Harbor Foods: about $9,000 a month at the start, about 10% more each quarter, give or take 8%
        base = 9_000 * (110 ** quarter) // (100 ** quarter)
        out.append({"date": date(y, m, rng.randint(3, 25)), "customer": HARBOR,
                    "minor": rng.randint(base * 92 // 100, base * 108 // 100) * 100})
        out.append({"date": date(y, m, rng.randint(3, 25)), "customer": PACIFIC,
                    "minor": rng.randint(4_000, 6_000) * 100})
        out.append({"date": date(y, m, rng.randint(3, 25)), "customer": NILGIRI,
                    "minor": rng.randint(3_00_000, 5_00_000) * 100})
        if m % 2 == 0:
            out.append({"date": date(y, m, rng.randint(3, 25)), "customer": COASTAL,
                        "minor": rng.randint(2_00_000, 4_00_000) * 100})
        if m == 11:
            out.append({"date": date(y, m, 27), "customer": PACIFIC, "minor": -rng.randint(150, 400) * 100,
                        "credit_note": True})
        if m == 2:
            out.append({"date": date(y, m, 26), "customer": COASTAL, "minor": -rng.randint(30_000, 60_000) * 100,
                        "credit_note": True})
        if (y, m) == (2026, 5):
            out.append({"date": date(y, m, 28), "customer": PACIFIC, "minor": -3_200 * 100, "credit_note": True})
    out.sort(key=lambda i: (i["date"], i["customer"], i["minor"]))
    n_inv = n_cn = 2000
    for i in out:
        i["currency"] = CURRENCY[i["customer"]]
        i["paise"] = i["minor"] * RATE_PAISE // 100 if i["currency"] == "USD" else i["minor"]
        assert i["currency"] == "INR" or (i["minor"] * RATE_PAISE) % 100 == 0, "a dollar amount must convert exactly"
        if i.get("credit_note"):
            n_cn += 1
            i["no"] = f"CN/{n_cn}"
        else:
            n_inv += 1
            i["no"] = f"EX/{n_inv}"
    return out


def _usd(cents: int) -> str:
    """A dollar amount as this Indian register prints every number: lakh grouping (8,43,736.00)."""
    return G.lakh(cents)


def write(out: Path, all_inv: list[dict]) -> dict:
    rows = [["Invoice No", "Invoice Date", "Customer Name", "Description", "Value USD", "INR"]]
    records = []
    for k, i in enumerate(all_inv):
        usd = _usd(i["minor"]) if i["currency"] == "USD" else ""
        inr = G.lakh(i["minor"]) if i["currency"] == "INR" else ""
        desc = "Credit note: goods returned" if i.get("credit_note") else PRODUCT[i["customer"]]
        rows.append([i["no"], G.in_date(i["date"]), i["customer"], desc, usd, inr])
        printed_amount = usd or inr
        records.append({
            "record_id": f"F6-R{k + 1:04d}", "seq": k + 1,
            "locator": {"kind": "csv", "line": len(rows), "field": 5 if usd else 6},
            "printed": {"date": G.in_date(i["date"]), "invoice_no": i["no"], "customer": i["customer"],
                        "amount": printed_amount},
            "flags": [], "invoice_no": i["no"], "date": i["date"].isoformat(), "customer": i["customer"],
            "amount": G.rupees(i["minor"]), "currency": i["currency"], "lines": [], "units_from_text": None})
    usd_total = sum(i["minor"] for i in all_inv if i["currency"] == "USD")
    inr_total = sum(i["minor"] for i in all_inv if i["currency"] == "INR")
    usd_in_inr = usd_total * RATE_PAISE // 100
    rows.append(["", "", "", "TOTAL", _usd(usd_total), G.lakh(inr_total)])
    rows.append(["", "", "", f"VALUE IN INR (USD @ {RATE_PRINTED})", G.lakh(usd_in_inr), G.lakh(inr_total)])
    rows.append(["", "", "", "TOTAL VALUE IN RS.", "", G.lakh(usd_in_inr + inr_total)])
    path = out / "source" / FILE
    data = G.write_csv(path, rows)
    controls = {"printed_grand_total": {"INR": G.rupees(inr_total), "USD": G.rupees(usd_total)},
                "conversion": {"to": "INR", "rates": {"USD": RATE_PRINTED}, "rates_printed": {"USD": RATE_PRINTED},
                               "converted": {"INR": G.rupees(inr_total), "USD": G.rupees(usd_in_inr)},
                               "converted_total": G.rupees(usd_in_inr + inr_total)}}
    env = G.envelope("F6", path.name, "sales_register", records, controls, hashlib.sha256(data).hexdigest())
    G.dump(out / "proved" / "F6.extraction.json", env)
    return env


def _month_periods() -> dict[str, tuple[date, date]]:
    out = {}
    for y, m in G.months():
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        out[f"M{y:04d}-{m:02d}"] = (date(y, m, 1), date.fromordinal(nxt.toordinal() - 1))
    return out


def key(all_inv: list[dict]) -> dict:
    out = {}
    for period, (a, b) in {**G.periods(), **_month_periods()}.items():
        inside = [i for i in all_inv if a <= i["date"] <= b]
        if not inside:
            continue
        net: dict[str, int] = {}
        for i in inside:
            net[i["customer"]] = net.get(i["customer"], 0) + i["paise"]
        usd = [i for i in inside if i["currency"] == "USD"]
        out[period] = {"sales_net": G.rupees(sum(i["paise"] for i in inside)),
                       "invoiced": G.rupees(sum(i["paise"] for i in inside if i["paise"] >= 0)),
                       "credit_notes": G.rupees(-sum(i["paise"] for i in inside if i["paise"] < 0)),
                       "credit_note_count": str(sum(1 for i in inside if i["paise"] < 0)),
                       "usd_invoiced": G.rupees(sum(i["minor"] for i in usd)),
                       "usd_in_inr": G.rupees(sum(i["paise"] for i in usd)),
                       "net_by_customer": {k: G.rupees(v) for k, v in sorted(net.items())}}
    return out


def main(out: Path = HERE) -> None:
    all_inv = invoices()
    write(out, all_inv)
    G.dump(out / "key.json", {"note": "export sales register add-on for the Indian sample (F6); values in rupees "
                                      "(usd_invoiced in dollars), from integer paise and cents; see generate.py",
                              "rate": {"USD": RATE_PRINTED}, "periods": key(all_inv)})


if __name__ == "__main__":
    main()
