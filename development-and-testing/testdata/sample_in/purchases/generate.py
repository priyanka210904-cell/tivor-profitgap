"""Add-on for the Indian sample: a purchase register (decision 17 stage 2, part 6.3). Everything here is made up
(CLAUDE.md S6). Deterministic: the same seed always writes the same bytes.

Kept apart from `development-and-testing/testdata/sample_in/` on purpose: adding a file to the sample itself would renumber every party key
and change its answer keys; a test adds this register to a job only when it wants one. It is printed the way the
sample prints (INR, lakh grouping, DD-MM-YYYY, April-March years), as one more file `F5`.

Suppliers: two the sample's bank book pays (Shakti Chemicals and Prime Packaging, printed here in the register's own
way, so they join their bank payments through the name rules) and one it never pays (Malabar Spices Co). Every
month each supplier bills once; every September Shakti Chemicals issues a debit note (goods returned, a negative
quantity).

    python development-and-testing/testdata/sample_in/purchases/generate.py

Writes, next to this file: source/purchase_register_FY23-24_to_FY26-27Q1.csv, proved/F5.extraction.json, and
key.json: per fiscal year and quarter (and ALL), what was billed, what the debit notes took off, how many bills, the
units bought, and each supplier's net, worked out here in integer paise, independently of both engines.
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

SEED = 20261023
SUPPLIERS = [  # register name, unit, rate in paise, quantity range
    ("Shakti Chemicals Pvt Ltd", "drum", 4_500_00, (20, 60)),
    ("Prime Packaging", "bag", 13_25, (2_000, 6_000)),
    ("Malabar Spices Co", "kg", 180_00, (300, 900)),
]


def bills() -> list[dict]:
    rng = random.Random(SEED)
    out = []
    for y, m in G.months():
        for name, unit, rate, (lo, hi) in SUPPLIERS:
            out.append({"date": date(y, m, 3), "vendor": name, "unit": unit, "rate": rate, "qty": rng.randint(lo, hi)})
        if m == 9:
            out.append({"date": date(y, m, 20), "vendor": SUPPLIERS[0][0], "unit": "drum", "rate": SUPPLIERS[0][2],
                        "qty": -rng.randint(1, 5)})
    out.sort(key=lambda b: (b["date"], b["vendor"]))
    for n, b in enumerate(out, start=1):
        b["no"] = f"PB/{n:04d}"
        b["value"] = b["qty"] * b["rate"]
    return out


def write(out: Path, all_bills: list[dict]) -> dict:
    rows = [["Bill No", "Date", "Vendor", "Description", "Qty", "Unit", "Rate", "Line Amount", "Bill Total"]]
    records, grand = [], 0
    for k, b in enumerate(all_bills):
        rows.append([b["no"], G.in_date(b["date"]), b["vendor"], "Raw material", str(b["qty"]), b["unit"],
                     G.lakh(b["rate"]), G.lakh(b["value"]), G.lakh(b["value"])])
        grand += b["value"]
        records.append({
            "record_id": f"F5-R{k + 1:04d}", "seq": k + 1, "locator": {"kind": "csv", "line": len(rows), "field": 9},
            "printed": {"date": G.in_date(b["date"]), "invoice_no": b["no"], "vendor": b["vendor"],
                        "amount": G.lakh(b["value"]), "lines[0].qty": str(b["qty"]), "lines[0].rate": G.lakh(b["rate"]),
                        "lines[0].value": G.lakh(b["value"])},
            "flags": [], "invoice_no": b["no"], "date": b["date"].isoformat(), "vendor": b["vendor"],
            "amount": G.rupees(b["value"]), "units_from_text": None,
            "lines": [{"qty": str(b["qty"]), "unit": b["unit"], "rate": G.rupees(b["rate"]),
                       "value": G.rupees(b["value"]), "description": "Raw material"}]})
    rows.append(["GRAND TOTAL", "", "", "", "", "", "", "", G.lakh(grand)])
    path = out / "source" / "purchase_register_FY23-24_to_FY26-27Q1.csv"
    data = G.write_csv(path, rows)
    env = G.envelope("F5", path.name, "purchase_register", records, {"printed_grand_total": G.rupees(grand)},
                     hashlib.sha256(data).hexdigest())
    G.dump(out / "proved" / "F5.extraction.json", env)
    return env


def key(all_bills: list[dict]) -> dict:
    out = {}
    for period, (a, b) in G.periods().items():
        inside = [x for x in all_bills if a <= x["date"] <= b]
        if not inside:
            continue
        net: dict[str, int] = {}
        for x in inside:
            net[x["vendor"]] = net.get(x["vendor"], 0) + x["value"]
        out[period] = {"billed": G.rupees(sum(x["value"] for x in inside if x["value"] >= 0)),
                       "debit_notes": G.rupees(-sum(x["value"] for x in inside if x["value"] < 0)),
                       "bills": str(len(inside)), "bills_only": str(sum(1 for x in inside if x["value"] >= 0)),
                       "net": G.rupees(sum(x["value"] for x in inside)),
                       "units_in": str(sum(x["qty"] for x in inside if x["qty"] > 0)),
                       "net_by_supplier": {k: G.rupees(v) for k, v in sorted(net.items())},
                       "top_supplier_net": G.rupees(max(net.values()))}
    return out


def main(out: Path = HERE) -> None:
    all_bills = bills()
    write(out, all_bills)
    G.dump(out / "key.json", {"note": "purchase register add-on for the Indian sample; values in rupees, from "
                                      "integer paise; see generate.py", "periods": key(all_bills)})


if __name__ == "__main__":
    main()
