"""Sample data for steps 6–8: "Demo Precision Parts Inc. (synthetic)", a US contract machine shop.

Everything here is made up (CLAUDE.md S6). Deterministic: the same seed always writes the same bytes.

    python app.py sample --sample mfg      (runs this, then steps 6, 7 and 8)

Different from the first US sample (development-and-testing/testdata/sample78) on purpose:
  - an off-cycle US fiscal year, July to June (FY2024 = Jul 2023 – Jun 2024, FY2025 = Jul 2024 – Jun 2025);
  - a `classification` fact labels a name (the landlord), a route the first sample does not use;
  - an equipment loan and equipment bought with it (capital spend, not operating spend);
  - a customer deposit written after the reference ("… REF 55120 DEPOSIT ON PO 7781"): X-17 must still hold it;
  - a name nobody answers is an inflow (an equipment auction), so it ends unsorted and tagged A.

Writes, next to this file: source/, proved/, facts.json, label_memory_seed.json, job.json, replay/, key.json
(the same layout as development-and-testing/testdata/sample78; see its README).
"""

from __future__ import annotations

import csv
import io
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2] / "packages" / "py")]

from pg.labels.names import apply_aliases, assign_party_keys, extract_name, normalise  # noqa: E402
from pg.labels.registry import load_labels  # noqa: E402

SEED = 20261015
JOB = {"job_id": "00000000-0000-4000-8000-0000000000a3", "job_code": "J-DEMO-MFG-0001",
       "client_id": "00000000-0000-4000-8000-0000000000c3", "client_code": "C-DEMO-MFG",
       "client_name": "Demo Precision Parts Inc. (synthetic)", "country": "US", "currency": "USD",
       "fy_start_month": 7, "is_synthetic": True}
START, END = date(2023, 7, 1), date(2025, 6, 30)
OPENING_CENTS = 260_000_00
LOAN_RATE = (8, 100)  # 8% a year, from the equipment loan agreement (fact F-0003)

PRODUCTS = [  # (description, unit, rate in cents FY2024, FY2025)
    ("Aluminium bracket AB-200", "pc", 1850, 1890),
    ("Steel shaft SS-45", "pc", 4200, 4300),
    ("Brass fitting BF-12", "pc", 960, 990),
    ("Custom housing CH-7", "pc", 12500, 12800),
]
CUSTOMERS = [  # register name, bank names, days to pay, payment style, first invoice month
    ("Summit Auto Parts Inc", ["SUMMIT AUTO PARTS"], 45, "exact", date(2023, 7, 1)),
    ("Lakeshore Robotics LLC", ["LAKESHORE ROBOTICS", "LKSHORE ROBOTICS"], 30, "exact", date(2023, 7, 1)),
    ("Ironwood Tractor Co", ["IRONWOOD TRACTOR"], 60, "pairs", date(2023, 7, 1)),
    ("Bay Medical Devices", ["BAY MEDICAL DEVICES"], 30, "fee", date(2023, 7, 1)),
    ("Crestview Aerospace Corp", ["CRESTVIEW AEROSPACE"], 40, "exact", date(2024, 9, 1)),
]


def fy(d: date) -> int:
    """The US fiscal year a date falls in, named by the year it ends (July start)."""
    return d.year + 1 if d.month >= 7 else d.year


def dollars(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def printed(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def us_date(d: date) -> str:
    return f"{d.month:02d}/{d.day:02d}/{d.year}"


def months():
    y, m = START.year, START.month
    while date(y, m, 1) <= END:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


class Sample:
    def __init__(self) -> None:
        self.rng = random.Random(SEED)
        self.invoices: list[dict] = []
        self.bank: list[dict] = []
        self.truth_matches: dict[int, list[str]] = {}

    # ---------------- sales ----------------
    def make_invoices(self) -> None:
        n = 5001
        for y, m in months():
            for cust in CUSTOMERS:
                if date(y, m, 1) < cust[4]:
                    continue
                for day in (6, 21):
                    k = self.rng.randint(2, 3)
                    lines = []
                    for desc, unit, r24, r25 in self.rng.sample(PRODUCTS, k):
                        qty = self.rng.randint(80, 220)
                        lines.append((desc, unit, qty, r24 if fy(date(y, m, day)) == 2024 else r25))
                    total = sum(q * r for _, _, q, r in lines)
                    self.invoices.append({"no": f"PP-{n}", "date": date(y, m, day), "customer": cust[0],
                                          "lines": lines, "total": total, "credit": False})
                    n += 1
        # one credit note: Lakeshore returns 12 brackets in March 2025
        self.invoices.append({"no": "CR-0001", "date": date(2025, 3, 11), "customer": "Lakeshore Robotics LLC",
                              "lines": [("Aluminium bracket AB-200 (return)", "pc", -12, 1890)], "total": -12 * 1890,
                              "credit": True})
        self.invoices.sort(key=lambda i: (i["date"], i["no"]))

    def add(self, d: date, desc: str, cents: int, category: str, check: str | None = None) -> int:
        self.bank.append({"date": d, "desc": desc, "cents": cents, "category": category, "check": check})
        return len(self.bank) - 1

    def ref(self) -> str:
        return str(self.rng.randint(10000, 99999))

    # ---------------- bank: receipts from customers ----------------
    def make_receipts(self) -> None:
        by_cust: dict[str, list[dict]] = {}
        for inv in self.invoices:
            if not inv["credit"]:
                by_cust.setdefault(inv["customer"], []).append(inv)
        for name, bank_names, days, style, _ in CUSTOMERS:
            invs = by_cust[name]
            i = 0
            while i < len(invs):
                inv = invs[i]
                pay = inv["date"] + timedelta(days=days + self.rng.randint(0, 6))
                bank_name = bank_names[0]
                if len(bank_names) > 1 and self.rng.random() < 0.3:
                    bank_name = bank_names[1]  # an alias the fact file explains
                if style == "pairs" and i + 1 < len(invs) and invs[i + 1]["date"].month == inv["date"].month:
                    pair = [inv, invs[i + 1]]
                    pay = pair[1]["date"] + timedelta(days=days)
                    if pay <= END:
                        k = self.add(pay, f"ACH CREDIT {bank_name} REF {self.ref()}", sum(p["total"] for p in pair),
                                     "customer_receipts")
                        self.truth_matches[k] = [p["no"] for p in pair]
                    i += 2
                    continue
                i += 1
                if pay > END:
                    continue  # still unpaid at the end of the data
                if name == "Crestview Aerospace Corp" and inv["no"] == invs[3]["no"]:
                    half = inv["total"] // 2  # paid in two parts
                    for part, extra in ((half, 0), (inv["total"] - half, 12)):
                        k = self.add(pay + timedelta(days=extra), f"ACH CREDIT {bank_name} REF {self.ref()}", part,
                                     "customer_receipts")
                        self.truth_matches[k] = [inv["no"]]
                    continue
                amount = inv["total"]
                if style == "fee" and inv["total"] >= 4000_00:
                    amount -= 15_00  # the customer's bank took a wire fee (within the 0.5% tolerance)
                k = self.add(pay, f"ACH CREDIT {bank_name} REF {self.ref()}", amount, "customer_receipts")
                self.truth_matches[k] = [inv["no"]]
        # a customer deposit on a purchase order: never matched to an invoice; "deposit" comes after the reference
        self.add(date(2025, 2, 18), "ACH CREDIT SUMMIT AUTO PARTS REF 55120 DEPOSIT ON PO 7781", 18_000_00,
                 "customer_receipts")

    # ---------------- bank: everything else ----------------
    def make_other_bank(self) -> None:
        rng = self.rng
        month_rev: dict[tuple[int, int], int] = {}
        for inv in self.invoices:
            key = (inv["date"].year, inv["date"].month)
            month_rev[key] = month_rev.get(key, 0) + inv["total"]
        loan = 0
        for y, m in months():
            rev = month_rev.get((y, m), 0)
            year = fy(date(y, m, 1))
            rm_share = (48, 100) if year == 2024 else (54, 100)   # bar stock prices rose faster than part prices
            rm = rev * rm_share[0] // rm_share[1]
            for day, part in ((9, rm // 2), (23, rm - rm // 2)):
                self.add(date(y, m, day), f"ACH DEBIT MIDWEST METALS SUPPLY INV {rng.randint(2000, 9999)}", -part,
                         "raw_material")
            self.add(date(y, m, 13), f"ACH DEBIT CUTTER AND TOOL DEPOT INV {rng.randint(100, 999)}",
                     -(rev * 3 // 100), "raw_material")
            self.add(date(y, m, 19), f"ACH DEBIT ROADWAY FREIGHT LINES INV {rng.randint(100, 999)}",
                     -(rev * 3 // 100), "freight_out")
            wage = 11_000_00 if year == 2024 else 11_800_00
            for day in (15, 28):
                self.add(date(y, m, day), f"ACH DEBIT BRIGHTWAGE PAYROLL REF {self.ref()}", -wage, "labour_wages")
            check = str(2000 + (y - 2023) * 12 + m)
            self.add(date(y, m, 1), f"CHECK {check} HILLCREST INDUSTRIAL PARK", -6_500_00, "rent", check)
            self.add(date(y, m, 21), f"ACH DEBIT TRISTATE ELECTRIC COOP REF {self.ref()}",
                     -rng.randint(2_600_00, 3_400_00), "power_fuel")
            self.add(date(y, m, 28), "SERVICE CHARGE", -45_00, "bank_charges")
            self.add(date(y, m, 26), f"ONLINE TRANSFER DANA WHITFIELD REF {rng.randint(10, 99)}", -2_500_00,
                     "owner_drawings")
            if m in (1, 4, 7, 10):
                self.add(date(y, m, 10), f"ACH DEBIT NORTHFIELD MUTUAL INSURANCE REF {self.ref()}", -2_350_00,
                         "insurance")
                self.add(date(y, m, 14), f"ACH DEBIT PARKER AND LANE CPA INV {rng.randint(100, 999)}", -1_800_00,
                         "professional_fees")
                self.add(date(y, m, 30 if m != 2 else 28), f"ACH DEBIT IRS USATAXPYMT ID {rng.randint(1000, 9999)}",
                         -4_200_00, "taxes_paid")
            if m in (2, 5, 8, 11):
                self.add(date(y, m, 17), f"ACH CREDIT METRO SCRAP RECOVERY REF {self.ref()}",
                         rng.randint(900_00, 1_600_00), "side_sales")
            # equipment loan with Pine Ridge Credit Union: two drawdowns, monthly interest and principal
            if (y, m) == (2023, 9):
                self.add(date(y, m, 5), "WIRE IN PINE RIDGE CREDIT UNION ADVANCE REF 8812", 150_000_00, "financing_in")
                loan += 150_000_00
                self.add(date(y, m, 8), "WIRE OUT KESTREL MACHINE TOOLS REF 4410", -165_000_00, "capital_spend")
            if (y, m) == (2024, 11):
                self.add(date(y, m, 4), "WIRE IN PINE RIDGE CREDIT UNION ADVANCE REF 8813", 60_000_00, "financing_in")
                loan += 60_000_00
                self.add(date(y, m, 7), "WIRE OUT KESTREL MACHINE TOOLS REF 4411", -58_000_00, "capital_spend")
            if loan > 0 and (y, m) >= (2023, 10):
                interest = loan * LOAN_RATE[0] // (LOAN_RATE[1] * 12)
                self.add(date(y, m, 5), f"ACH DEBIT PINE RIDGE CREDIT UNION INTEREST REF {self.ref()}", -interest,
                         "interest_paid")
            if loan > 0 and (y, m) >= (2023, 11):
                self.add(date(y, m, 5), f"ACH DEBIT PINE RIDGE CREDIT UNION PRINCIPAL REF {self.ref()}", -3_500_00,
                         "loan_principal_repaid")
                loan -= 3_500_00
        for d, cents in ((date(2023, 10, 4), -780_00), (date(2024, 5, 22), -1_340_00), (date(2025, 1, 15), -615_00)):
            self.add(d, f"ACH DEBIT ALLIED MACHINE SERVICE INV {rng.randint(100, 999)}", cents, "repairs_maintenance")
        for d in (date(2024, 3, 12), date(2025, 4, 9)):
            self.add(d, "WIRE FEE", -30_00, "bank_charges")
        self.add(date(2023, 12, 1), "WIRE IN WHITFIELD HOLDINGS LLC REF 6601", 40_000_00, "related_party_in")
        self.add(date(2024, 10, 1), "WIRE OUT WHITFIELD HOLDINGS LLC REF 6602", -25_000_00, "related_party_out")
        self.add(date(2024, 1, 8), "ONLINE TRANSFER TO SAVINGS 4471", -30_000_00, "own_transfer_out")
        self.add(date(2024, 6, 10), "ONLINE TRANSFER FROM SAVINGS 4471", 30_000_00, "own_transfer_in")
        self.add(date(2024, 4, 22), "ACH CREDIT IRS TREAS 310 TAX REF", 8_150_00, "tax_refunds")
        self.add(date(2024, 8, 27), "ACH CREDIT OAKMONT AUCTION HOUSE REF 31907", 7_400_00, "asset_sales")

    def build(self) -> None:
        self.make_invoices()
        self.make_receipts()
        self.make_other_bank()
        order = sorted(range(len(self.bank)), key=lambda i: (self.bank[i]["date"], i))
        remap = {old: new for new, old in enumerate(order)}
        self.bank = [self.bank[i] for i in order]
        self.truth_matches = {remap[k]: v for k, v in self.truth_matches.items()}


# ---------------- writing the files ----------------

def write_csv(path: Path, rows: list[list[str]]) -> None:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue().encode("utf-8"))


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))


LOCALE = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "07-01"}


def envelope(file_id: str, doc: str, doc_type: str, records: list, controls: dict, sha: str) -> dict:
    return {"schema": "pg.extraction.v1", "job_id": JOB["job_id"], "file_id": file_id, "file_sha256": sha,
            "doc": doc, "status": "extracted", "doc_type": doc_type, "currency": "USD", "minor_per_major": 100,
            "scale_printed": "units", "locale_used": LOCALE,
            "reader": {"role": "A", "route": "cells", "engine": "sample-mfg-standin", "engine_version": "1",
                       "recipe": None, "session_ref": None, "model_self_report": None},
            "records": records, "controls": controls,
            "coverage": {"tables_found": 1, "tables_assigned": 1, "money_tokens": len(records),
                         "money_tokens_assigned": len(records), "skipped": []},
            "flags": []}


def write_all(s: Sample, out: Path) -> dict:
    import hashlib
    rows = [["Date", "Description", "Amount", "Balance"], [us_date(START), "OPENING BALANCE", "", printed(OPENING_CENTS)]]
    bal = OPENING_CENTS
    for b in s.bank:
        bal += b["cents"]
        b["balance"] = bal
        rows.append([us_date(b["date"]), b["desc"], printed(b["cents"]), printed(bal)])
    rows.append([us_date(END), "CLOSING BALANCE", "", printed(bal)])
    bank_path = out / "source" / "bank_operating_FY2024-FY2025.csv"
    write_csv(bank_path, rows)
    bank_sha = hashlib.sha256(bank_path.read_bytes()).hexdigest()
    bank_records = []
    for i, b in enumerate(s.bank):
        bank_records.append({
            "record_id": f"F1-R{i + 1:04d}", "seq": i + 1,
            "locator": {"kind": "csv", "line": i + 3, "field": 3},
            "printed": {"date": us_date(b["date"]), "description": b["desc"], "amount": printed(b["cents"]),
                        "balance": printed(b["balance"])},
            "flags": [], "date": b["date"].isoformat(), "description": b["desc"], "amount": dollars(b["cents"]),
            "group": None, "check_number": b["check"], "balance": dollars(b["balance"])})
    bank_env = envelope("F1", bank_path.name, "bank_statement", bank_records,
                        {"opening_balance": dollars(OPENING_CENTS), "closing_balance": dollars(bal)}, bank_sha)

    rows = [["Invoice No", "Date", "Customer", "Description", "Qty", "Unit", "Rate", "Line Amount", "Invoice Total"]]
    sales_records, grand, period_totals = [], 0, {}
    for k, inv in enumerate(s.invoices):
        first_line = len(rows) + 1
        printed_rec = {"date": us_date(inv["date"]), "invoice_no": inv["no"], "customer": inv["customer"],
                       "amount": printed(inv["total"])}
        lines = []
        for j, (desc, unit, qty, rate) in enumerate(inv["lines"]):
            value = qty * rate
            rows.append([inv["no"], us_date(inv["date"]), inv["customer"], desc, str(qty), unit, printed(rate),
                         printed(value), printed(inv["total"]) if j == 0 else ""])
            printed_rec[f"lines[{j}].qty"] = str(qty)
            printed_rec[f"lines[{j}].rate"] = printed(rate)
            printed_rec[f"lines[{j}].value"] = printed(value)
            lines.append({"qty": str(qty), "unit": unit, "rate": dollars(rate), "value": dollars(value),
                          "description": desc})
        grand += inv["total"]
        mkey = inv["date"].strftime("%Y-%m")
        period_totals[mkey] = period_totals.get(mkey, 0) + inv["total"]
        sales_records.append({
            "record_id": f"F2-R{k + 1:04d}", "seq": k + 1,
            "locator": {"kind": "csv", "line": first_line, "field": 9},
            "printed": printed_rec, "flags": [], "invoice_no": inv["no"], "date": inv["date"].isoformat(),
            "customer": inv["customer"], "amount": dollars(inv["total"]), "lines": lines, "units_from_text": None})
    rows.append(["GRAND TOTAL", "", "", "", "", "", "", "", printed(grand)])
    sales_path = out / "source" / "sales_register_FY2024-FY2025.csv"
    write_csv(sales_path, rows)
    sales_sha = hashlib.sha256(sales_path.read_bytes()).hexdigest()
    sales_env = envelope("F2", sales_path.name, "sales_register", sales_records,
                         {"printed_grand_total": dollars(grand),
                          "period_totals": {k: dollars(v) for k, v in sorted(period_totals.items())}}, sales_sha)

    dump(out / "proved" / "F1.extraction.json", bank_env)
    dump(out / "proved" / "F2.extraction.json", sales_env)
    return {"F1": bank_env, "F2": sales_env}


FACTS = [
    {"fact_id": "F-0001", "kind": "related_party", "subject": "related_party",
     "statement": "Whitfield Holdings LLC is the owner's family holding company (a related party).",
     "value": {"type": "text", "v": "Whitfield Holdings LLC"}},
    {"fact_id": "F-0002", "kind": "routing", "subject": "lender",
     "statement": "The equipment loan is with Pine Ridge Credit Union; drawdowns, principal and interest go through "
                  "the operating account.",
     "value": {"type": "text", "v": "Pine Ridge Credit Union"}},
    {"fact_id": "F-0003", "kind": "rate", "subject": "line_of_credit_rate",
     "statement": "The equipment loan charges 8% a year (loan agreement).",
     "value": {"type": "pct", "v": "0.08"}},
    {"fact_id": "F-0004", "kind": "alias", "subject": "LKSHORE ROBOTICS",
     "statement": "'LKSHORE ROBOTICS' on the bank statement is Lakeshore Robotics LLC.",
     "value": {"type": "text", "v": "Lakeshore Robotics LLC"}},
    {"fact_id": "F-0005", "kind": "classification", "subject": "HILLCREST INDUSTRIAL PARK",
     "statement": "Hillcrest Industrial Park is the landlord of the shop; the monthly check is rent.",
     "value": {"type": "text", "v": "rent"}},
]
for f in FACTS:
    f.update({"client_id": JOB["client_id"], "job_id": None, "scope": {"periods": ["FY2024", "FY2025"]},
              "source": {"who": "owner", "channel": "call", "date": "2026-10-15", "evidence_ref": None},
              "confidence": "owner_stated", "status": "active", "supersedes": None,
              "recorded_by": "00000000-0000-4000-8000-000000000002", "recorded_at": "2026-10-15T10:00:00Z"})

MEMORY_SEED = {  # what earlier jobs confirmed (names appear only in this fixture; the store keeps HMACs)
    "client": [("SUMMIT AUTO PARTS", "customer_receipts"), ("LAKESHORE ROBOTICS", "customer_receipts"),
               ("IRONWOOD TRACTOR", "customer_receipts"), ("BAY MEDICAL DEVICES", "customer_receipts"),
               ("MIDWEST METALS SUPPLY", "raw_material"), ("BRIGHTWAGE PAYROLL", "labour_wages")],
    "cross_client": [("ROADWAY FREIGHT LINES", "freight_out", ["client-other-03", "client-other-04"]),
                     ("TRISTATE ELECTRIC COOP", "power_fuel", ["client-other-03"])],  # one client only: not applied
}

# Recorded votes of the three fresh sessions (name only / name + amount pattern / narration lines).
VOTES = {
    "CRESTVIEW AEROSPACE": ("customer_receipts", "customer_receipts", "customer_receipts"),
    "TRISTATE ELECTRIC COOP": ("power_fuel", "power_fuel", "power_fuel"),
    "CUTTER AND TOOL DEPOT": ("raw_material", "raw_material", "repairs_maintenance"),
    "NORTHFIELD MUTUAL INSURANCE": ("insurance", "insurance", "insurance"),
    "PARKER AND LANE CPA": ("professional_fees", "professional_fees", "professional_fees"),
    "KESTREL MACHINE TOOLS": ("capital_spend", "capital_spend", "repairs_maintenance"),
    "ALLIED MACHINE SERVICE": ("repairs_maintenance", "repairs_maintenance", "repairs_maintenance"),
    "METRO SCRAP RECOVERY": ("side_sales", "customer_receipts", "side_sales"),
    "DANA WHITFIELD": ("owner_drawings", "owner_drawings", "owner_drawings"),
    "OAKMONT AUCTION HOUSE": ("CANNOT_DETERMINE", "asset_sales", "other_income"),
    # owner answer 5b-us (2026-11-27): the wording doesn't say which tax, so it is voted on and a person decides
    "IRS USATAXPYMT": ("taxes_paid", "taxes_paid", "taxes_paid"),
}
# Recorded decisions of the person on the label queue (the auction house is left unanswered on purpose).
# Parker and Lane CPA and Allied Machine Service get no question: unanimous votes below the money threshold.
ANSWERS = {"CRESTVIEW AEROSPACE": "customer_receipts", "TRISTATE ELECTRIC COOP": "power_fuel",
           "CUTTER AND TOOL DEPOT": "raw_material", "NORTHFIELD MUTUAL INSURANCE": "insurance",
           "KESTREL MACHINE TOOLS": "capital_spend",
           "METRO SCRAP RECOVERY": "side_sales", "DANA WHITFIELD": "owner_drawings", "IRS USATAXPYMT": "taxes_paid"}
UNANSWERED = "OAKMONT AUCTION HOUSE"
LATEST_FY = "FY2025"


def party_keys(envs: dict) -> tuple[dict[str, str], dict[str, str]]:
    reg = load_labels()
    aliases = {normalise(f["subject"], reg): normalise(f["value"]["v"], reg) for f in FACTS if f["kind"] == "alias"}
    names = set()
    for r in envs["F1"]["records"]:
        names.add(apply_aliases(normalise(extract_name(r["description"], reg), reg), aliases))
    for r in envs["F2"]["records"]:
        names.add(apply_aliases(normalise(r["customer"], reg), aliases))
    keys = assign_party_keys(names)
    by_printed = {}
    for r in envs["F1"]["records"]:
        nm = extract_name(r["description"], reg)
        by_printed[nm] = keys[apply_aliases(normalise(nm, reg), aliases)]
    return keys, by_printed


def replay_fixtures(envs: dict, out: Path) -> None:
    _, pk = party_keys(envs)
    for v in range(3):
        votes = [{"party_key": pk[name], "category": cats[v], "reason_quote": name}
                 for name, cats in sorted(VOTES.items(), key=lambda kv: pk[kv[0]])]
        dump(out / "replay" / f"label_vote_{v + 1}.json", {
            "task_kind": f"label_vote_{v + 1}", "note": "Recorded stand-in for a fresh AI session (synthetic).",
            "submission": {"votes": votes, "basis": "Each category follows from the counterparty name quoted.",
                           "model_self_report": "replay-fixture", "canaries_seen": []}})
    dump(out / "replay" / "label_answers.json", {
        "note": f"Recorded person decisions on the label queue (synthetic). {UNANSWERED} is left unanswered.",
        "decided_by": "00000000-0000-4000-8000-000000000002",
        "answers": [{"party_key": pk[n], "category": c, "reason": None} for n, c in sorted(ANSWERS.items())]})
    dump(out / "replay" / "label_test.json", {
        "task_kind": "label_test", "note": "Recorded stand-in for the label tester session (synthetic).",
        "submission": {"checklist": {"sample_correct": {"verdict": "ok", "note": "Every sampled label fits its descriptions."},
                                     "sensitive_classes": {"verdict": "ok", "note": "Owner drawings and related party are labelled as such."}},
                       "findings": [], "verifications": [], "verdict": "pass",
                       "basis": "Re-judged every sampled name from its raw descriptions.",
                       "model_self_report": "replay-fixture", "canaries_seen": []}})
    headline = ["after_interest_cash", "after_interest_invoiced", "revenue_invoiced", "customer_collections",
                "operating_spend", "interest_cost", "money_in", "money_out", "net_borrowing_flow", "closing_cash"]
    queries = [{"fn": "explain", "args": {"metric_id": "customer_collections", "period_id": LATEST_FY}}]
    queries += [{"fn": "recompute", "args": {"metric_id": m, "period_id": LATEST_FY}} for m in headline]
    dump(out / "replay" / "compute_test.json", {
        "task_kind": "compute_test", "note": "Recorded stand-in for the compute tester (synthetic). Query ids are "
                                             "given in call order: VQ-0001 is the first query.",
        "queries": queries,
        "submission": {"recomputations": [{"metric_id": m, "period_id": LATEST_FY, "query_ids": [f"VQ-{i + 2:04d}"],
                                           "matches_definition": "yes", "note": "Definition fits what is summed."}
                                          for i, m in enumerate(headline)],
                       "basis": "Recomputed each headline metric with its own query on the SQL path.",
                       "model_self_report": "replay-fixture", "canaries_seen": []}})


PERIODS = {"FY2024": (date(2023, 7, 1), date(2024, 6, 30)), "FY2025": (date(2024, 7, 1), date(2025, 6, 30)),
           "ALL": (START, END)}


def key(s: Sample, envs: dict, out: Path) -> None:
    """True values, worked out here in integer cents from the generator's own data."""
    reg = load_labels()
    operating = {k for k, c in reg.categories.items() if c.operating}
    variable = {k for k, c in reg.categories.items() if c.variable}
    matched_idx = set(s.truth_matches)
    metrics = {}
    for pid, (a, b) in PERIODS.items():
        bank = [(i, x) for i, x in enumerate(s.bank) if a <= x["date"] <= b]
        ins = [x for _, x in bank if x["cents"] > 0]
        outs = [x for _, x in bank if x["cents"] < 0]
        before = [x for x in s.bank if x["date"] < a]
        upto = [x for x in s.bank if x["date"] <= b]
        cat_out = lambda cats: sum(-x["cents"] for x in outs if x["category"] in cats)  # noqa: E731
        cat_in = lambda cats: sum(x["cents"] for x in ins if x["category"] in cats)  # noqa: E731
        sales = [i for i in s.invoices if a <= i["date"] <= b]
        m = {
            "money_in": sum(x["cents"] for x in ins if x["category"] != "own_transfer_in"),
            "money_out": sum(-x["cents"] for x in outs if x["category"] != "own_transfer_out"),
            "bank_in_total": sum(x["cents"] for x in ins),
            "bank_out_total": sum(-x["cents"] for x in outs),
            "opening_cash": before[-1]["balance"] if before else OPENING_CENTS,
            "closing_cash": upto[-1]["balance"],
            "customer_collections": sum(x["cents"] for i, x in bank if i in matched_idx),
            "financing_in": cat_in({"financing_in"}),
            "financing_out": cat_out({"loan_principal_repaid"}),
            "interest_cost": cat_out({"interest_paid"}),
            "related_party_in": cat_in({"related_party_in"}),
            "related_party_out": cat_out({"related_party_out"}),
            "tax_refunds": cat_in({"tax_refunds"}),
            "side_sales": cat_in({"side_sales"}),
            "operating_spend": cat_out(operating),
            "raw_material_spend": cat_out({"raw_material"}),
            "variable_spend": cat_out(variable),
            "revenue_invoiced": sum(i["total"] for i in sales),
            "invoice_count": len([i for i in sales if not i["credit"]]),
            "units_sold": sum(q for i in sales if not i["credit"] for _, _, q, _ in i["lines"]),
        }
        metrics[pid] = {k: (str(v) if k in ("invoice_count", "units_sold") else dollars(v)) for k, v in m.items()}
    rec_ids = [r["record_id"] for r in envs["F1"]["records"]]
    inv_rec = {r["invoice_no"]: r["record_id"] for r in envs["F2"]["records"]}
    reg_names = {rec_ids[i]: extract_name(x["desc"], reg) for i, x in enumerate(s.bank)}
    dump(out / "key.json", {
        "note": "Answer key, computed by the generator in integer cents. Money as dollars strings, counts as integers. "
                "`categories` is the TRUE category of every bank line; `expected_labels` is what step 7 must end with "
                "(the same, except the name nobody answers, which ends unsorted and tagged A).",
        "categories": {rec_ids[i]: x["category"] for i, x in enumerate(s.bank)},
        "expected_labels": {rid: ("unsorted_assumed" if reg_names[rid] == UNANSWERED else s.bank[i]["category"])
                            for i, rid in enumerate(rec_ids)},
        "matches": {rec_ids[i]: sorted(inv_rec[n] for n in nos) for i, nos in sorted(s.truth_matches.items())},
        "x17_held": [rec_ids[i] for i, x in enumerate(s.bank) if "DEPOSIT ON PO" in x["desc"]],
        "metrics": metrics,
        "loan_rate": "0.08",
    })


def main(out: Path = HERE) -> None:
    s = Sample()
    s.build()
    envs = write_all(s, out)
    dump(out / "facts.json", FACTS)
    dump(out / "label_memory_seed.json", {
        "client": [{"name": n, "category": c} for n, c in MEMORY_SEED["client"]],
        "cross_client": [{"name": n, "category": c, "contributing_clients": cl} for n, c, cl in MEMORY_SEED["cross_client"]]})
    dump(out / "job.json", JOB)
    replay_fixtures(envs, out)
    key(s, envs, out)
    lows = min(b["balance"] for b in s.bank)
    print(f"sample written to {out}: {len(s.bank)} bank lines, {len(s.invoices)} invoices; lowest balance {dollars(lows)}")


if __name__ == "__main__":
    main()
