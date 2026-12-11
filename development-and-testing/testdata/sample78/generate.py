"""Sample data for steps 6–8: "Demo Supplies Inc. (synthetic)", the demo client in services/api/mock.py.

Everything here is made up (CLAUDE.md S6). Deterministic: the same seed always writes the same bytes.

    python app.py sample          (runs this, then steps 6, 7 and 8)

Writes, next to this file:
  source/     the client's files as CSV (what the platform would store at upload)
  proved/     the step-5 output per file (pg.extraction.v1), i.e. what reader A produced and step 5 proved.
              STAND-IN: no reader or extraction gate exists yet, so the generator writes it directly.
  facts.json  the client fact file (04 §8)
  label_memory_seed.json   labels confirmed on an earlier job (per client) and on other clients (cross-client)
  replay/     recorded submissions standing in for the AI sessions and the person (06 §5.2 replay fixtures)
  key.json    the answer key: true category of every bank line, true invoice matches, and true metric
              values per fiscal year, computed here in integer cents, independently of both engines.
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

SEED = 20261001  # 06 §3.5 generator seed
JOB = {"job_id": "00000000-0000-4000-8000-0000000000a1", "job_code": "J-DEMO-0001",
       "client_id": "00000000-0000-4000-8000-0000000000c1", "client_code": "C-DEMO",
       "client_name": "Demo Supplies Inc. (synthetic)", "country": "US", "currency": "USD",
       "fy_start_month": 1, "is_synthetic": True}
START, END = date(2022, 1, 1), date(2023, 12, 31)
OPENING_CENTS = 85_000_00
LOC_RATE = (7, 100)  # 7% a year, from the sanction letter (fact F-0003)

PRODUCTS = [  # (description, unit, rate in cents FY2022, FY2023)
    ("Olive oil 6x1L", "case", 4800, 4950),
    ("Canned tomatoes 24x400g", "case", 2100, 2160),
    ("Pasta 20x500g", "case", 1650, 1700),
    ("Rice 10kg", "bag", 1900, 1950),
]
CUSTOMERS = [  # register name, bank names, days to pay, payment style, first invoice month
    ("Northwind Grocers LLC", ["NORTHWIND GROCERS", "NWIND GROCERS"], 35, "exact", date(2022, 1, 1)),
    ("Bluebird Market", ["BLUEBIRD MARKET"], 40, "exact", date(2022, 1, 1)),
    ("Cedar Lane Foods Inc", ["CEDAR LANE FOODS"], 45, "pairs", date(2022, 1, 1)),
    ("Maple Street Cafe", ["MAPLE STREET CAFE"], 30, "fee", date(2022, 1, 1)),
    ("Harbor Deli Co", ["HARBOR DELI CO"], 30, "exact", date(2023, 2, 1)),
]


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
        self.invoices: list[dict] = []     # {no, date, customer, lines[(desc, unit, qty, rate)], total, credit}
        self.bank: list[dict] = []         # {date, desc, cents, category, check}
        self.truth_matches: dict[int, list[str]] = {}  # index in self.bank -> invoice numbers

    # ---------------- sales ----------------
    def make_invoices(self) -> None:
        n = 1001
        for y, m in months():
            for cust in CUSTOMERS:
                if date(y, m, 1) < cust[4]:
                    continue
                for day in (5, 20):
                    k = self.rng.randint(2, 4)
                    lines = []
                    for desc, unit, r22, r23 in self.rng.sample(PRODUCTS, k):
                        qty = self.rng.randint(40, 120)
                        lines.append((desc, unit, qty, r22 if y == 2022 else r23))
                    total = sum(q * r for _, _, q, r in lines)
                    self.invoices.append({"no": f"INV-{n}", "date": date(y, m, day), "customer": cust[0],
                                          "lines": lines, "total": total, "credit": False})
                    n += 1
        # one credit note: Bluebird returns 5 cases of pasta in June 2023
        self.invoices.append({"no": "CN-0001", "date": date(2023, 6, 14), "customer": "Bluebird Market",
                              "lines": [("Pasta 20x500g (return)", "case", -5, 1700)], "total": -5 * 1700,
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
                if name == "Harbor Deli Co" and inv["no"] == invs[5]["no"]:
                    half = inv["total"] // 2  # paid in two parts
                    for part, extra in ((half, 0), (inv["total"] - half, 15)):
                        k = self.add(pay + timedelta(days=extra), f"ACH CREDIT {bank_name} REF {self.ref()}", part,
                                     "customer_receipts")
                        self.truth_matches[k] = [inv["no"]]
                    continue
                amount = inv["total"]
                if style == "fee" and inv["total"] >= 4000_00:
                    amount -= 15_00  # the customer's bank took a wire fee (within the 0.5% tolerance)
                k = self.add(pay, f"ACH CREDIT {bank_name} REF {self.ref()}", amount, "customer_receipts")
                self.truth_matches[k] = [inv["no"]]
        # a customer advance: booked by name as a customer, never matched to an invoice (X-17 "advance")
        self.add(date(2023, 9, 12), "ACH CREDIT BLUEBIRD MARKET ADVANCE REF 40112", 5_000_00, "customer_receipts")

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
            rm_share = (55, 100) if y == 2022 else (62, 100)   # material prices rose faster than sales prices
            fr_share = (5, 100) if y == 2022 else (6, 100)
            rm = rev * rm_share[0] // rm_share[1]
            for day, part in ((8, rm // 2), (22, rm - rm // 2)):
                self.add(date(y, m, day), f"ACH DEBIT VALLEY PRODUCE SUPPLY INV {rng.randint(2000, 9999)}", -part,
                         "raw_material")
            self.add(date(y, m, 12), f"ACH DEBIT GRANITE PACKAGING INV {rng.randint(100, 999)}", -(rev * 4 // 100),
                     "packing")
            self.add(date(y, m, 18), f"ACH DEBIT REDLINE FREIGHT INV {rng.randint(100, 999)}",
                     -(rev * fr_share[0] // fr_share[1]), "freight_out")
            pay = 4_200_00 if y == 2022 else 4_400_00
            for day in (15, 28):
                self.add(date(y, m, day), f"ACH DEBIT PAYSTREAM PAYROLL REF {self.ref()}", -pay, "salaries")
            check = str(1000 + (y - 2022) * 12 + m)
            self.add(date(y, m, 1), f"CHECK {check} OAKRIDGE PROPERTIES", -3_200_00, "rent", check)
            self.add(date(y, m, 20), f"ACH DEBIT SUMMIT POWER & LIGHT REF {self.ref()}",
                     -rng.randint(1_400_00, 1_800_00), "power_fuel")
            self.add(date(y, m, 28), "SERVICE CHARGE", -35_00, "bank_charges")
            self.add(date(y, m, 25), f"ONLINE TRANSFER JORDAN RIVERS REF {rng.randint(10, 99)}", -1_500_00,
                     "owner_drawings")
            if m in (1, 4, 7, 10):
                self.add(date(y, m, 10), f"ACH DEBIT LAKESIDE INSURANCE REF {self.ref()}", -1_150_00, "insurance")
                self.add(date(y, m, 14), f"ACH DEBIT BRIGHTLINE ACCOUNTING INV {rng.randint(100, 999)}", -950_00,
                         "professional_fees")
                self.add(date(y, m, 30 if m != 2 else 28), f"ACH DEBIT OHIO DEPT OF TAXATION ID {rng.randint(1000, 9999)}",
                         -900_00, "taxes_paid")
            if m in (3, 6, 9, 12):
                self.add(date(y, m, 16), f"ACH CREDIT GREENLEAF RECYCLING REF {self.ref()}",
                         rng.randint(420_00, 780_00), "side_sales")
            # line of credit with First Harbor Bank: drawdowns, monthly principal and interest
            if (y, m) == (2022, 3):
                self.add(date(y, m, 15), "WIRE IN FIRST HARBOR BANK ADVANCE REF 7781", 120_000_00, "financing_in")
                loan += 120_000_00
            if (y, m) == (2023, 4):
                self.add(date(y, m, 10), "WIRE IN FIRST HARBOR BANK ADVANCE REF 7781", 80_000_00, "financing_in")
                loan += 80_000_00
            if loan > 0 and (y, m) >= (2022, 4):
                interest = loan * LOC_RATE[0] // (LOC_RATE[1] * 12)
                self.add(date(y, m, 5), f"ACH DEBIT FIRST HARBOR BANK INTEREST REF {self.ref()}", -interest,
                         "interest_paid")
            if loan > 0 and (y, m) >= (2022, 5):
                self.add(date(y, m, 5), f"ACH DEBIT FIRST HARBOR BANK PRINCIPAL REF {self.ref()}", -4_000_00,
                         "loan_principal_repaid")
                loan -= 4_000_00
        for d, cents in ((date(2022, 2, 9), -640_00), (date(2022, 10, 3), -1_210_00), (date(2023, 7, 21), -730_00)):
            self.add(d, f"ACH DEBIT FIXIT MECHANICAL INV {rng.randint(100, 999)}", cents, "repairs_maintenance")
        self.add(date(2022, 7, 1), "WIRE IN DEMO HOLDINGS LLC REF 3301", 50_000_00, "related_party_in")
        self.add(date(2023, 3, 1), "WIRE OUT DEMO HOLDINGS LLC REF 3302", -20_000_00, "related_party_out")
        self.add(date(2022, 6, 3), "ONLINE TRANSFER TO SAVINGS 9917", -10_000_00, "own_transfer_out")
        self.add(date(2022, 11, 7), "ONLINE TRANSFER FROM SAVINGS 9917", 10_000_00, "own_transfer_in")
        self.add(date(2022, 5, 20), "ACH CREDIT IRS TREAS 310 TAX REF", 6_240_00, "tax_refunds")
        self.add(date(2023, 8, 18), "ACH CREDIT STATE OF OHIO GRANT PROGRAM REF 90017", 25_000_00, "government_receipts")
        self.add(date(2022, 8, 11), "ACH CREDIT RIVERBEND TRADERS REF 61200", 650_00, "other_income")
        self.add(date(2023, 11, 2), "ACH CREDIT RIVERBEND TRADERS REF 61201", 820_00, "other_income")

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


LOCALE = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"}


def envelope(file_id: str, doc: str, doc_type: str, records: list, controls: dict, sha: str) -> dict:
    return {"schema": "pg.extraction.v1", "job_id": JOB["job_id"], "file_id": file_id, "file_sha256": sha,
            "doc": doc, "status": "extracted", "doc_type": doc_type, "currency": "USD", "minor_per_major": 100,
            "scale_printed": "units", "locale_used": LOCALE,
            "reader": {"role": "A", "route": "cells", "engine": "sample78-standin", "engine_version": "1",
                       "recipe": None, "session_ref": None, "model_self_report": None},
            "records": records, "controls": controls,
            "coverage": {"tables_found": 1, "tables_assigned": 1, "money_tokens": len(records),
                         "money_tokens_assigned": len(records), "skipped": []},
            "flags": []}


def write_all(s: Sample, out: Path) -> dict:
    import hashlib
    # ---- bank statement CSV + proved records (file F1) ----
    rows = [["Date", "Description", "Amount", "Balance"], [us_date(START), "OPENING BALANCE", "", printed(OPENING_CENTS)]]
    bal = OPENING_CENTS
    for b in s.bank:
        bal += b["cents"]
        b["balance"] = bal
        rows.append([us_date(b["date"]), b["desc"], printed(b["cents"]), printed(bal)])
    rows.append([us_date(END), "CLOSING BALANCE", "", printed(bal)])
    bank_path = out / "source" / "bank_checking_FY2022-FY2023.csv"
    write_csv(bank_path, rows)
    bank_sha = hashlib.sha256(bank_path.read_bytes()).hexdigest()
    bank_records = []
    for i, b in enumerate(s.bank):
        line = i + 3  # header is line 1, opening balance line 2
        bank_records.append({
            "record_id": f"F1-R{i + 1:04d}", "seq": i + 1,
            "locator": {"kind": "csv", "line": line, "field": 3},
            "printed": {"date": us_date(b["date"]), "description": b["desc"], "amount": printed(b["cents"]),
                        "balance": printed(b["balance"])},
            "flags": [], "date": b["date"].isoformat(), "description": b["desc"], "amount": dollars(b["cents"]),
            "group": None, "check_number": b["check"], "balance": dollars(b["balance"])})
    bank_env = envelope("F1", bank_path.name, "bank_statement", bank_records,
                        {"opening_balance": dollars(OPENING_CENTS), "closing_balance": dollars(bal)}, bank_sha)

    # ---- sales register CSV + proved records (file F2) ----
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
    sales_path = out / "source" / "sales_register_FY2022-FY2023.csv"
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
     "statement": "Demo Holdings LLC is the owner's other company (a related party).",
     "value": {"type": "text", "v": "Demo Holdings LLC"}},
    {"fact_id": "F-0002", "kind": "routing", "subject": "lender",
     "statement": "The line of credit is with First Harbor Bank; drawdowns, principal and interest go through the checking account.",
     "value": {"type": "text", "v": "First Harbor Bank"}},
    {"fact_id": "F-0003", "kind": "rate", "subject": "line_of_credit_rate",
     "statement": "The line of credit charges 7% a year (sanction letter).",
     "value": {"type": "pct", "v": "0.07"}},
    {"fact_id": "F-0004", "kind": "alias", "subject": "NWIND GROCERS",
     "statement": "'NWIND GROCERS' on the bank statement is Northwind Grocers LLC.",
     "value": {"type": "text", "v": "Northwind Grocers LLC"}},
]
for f in FACTS:
    f.update({"client_id": JOB["client_id"], "job_id": None, "scope": {"periods": ["FY2022", "FY2023"]},
              "source": {"who": "owner", "channel": "call", "date": "2026-10-01", "evidence_ref": None},
              "confidence": "owner_stated", "status": "active", "supersedes": None,
              "recorded_by": "00000000-0000-4000-8000-000000000002", "recorded_at": "2026-10-01T10:00:00Z"})

MEMORY_SEED = {  # what earlier jobs confirmed (names appear only in this fixture; the store keeps HMACs)
    "client": [("NORTHWIND GROCERS", "customer_receipts"), ("BLUEBIRD MARKET", "customer_receipts"),
               ("CEDAR LANE FOODS", "customer_receipts"), ("MAPLE STREET CAFE", "customer_receipts"),
               ("VALLEY PRODUCE SUPPLY", "raw_material"), ("GRANITE PACKAGING", "packing"),
               ("REDLINE FREIGHT", "freight_out"), ("OAKRIDGE PROPERTIES", "rent"),
               ("PAYSTREAM PAYROLL", "salaries")],
    "cross_client": [("SUMMIT POWER & LIGHT", "power_fuel", ["client-other-01", "client-other-02"]),
                     ("LAKESIDE INSURANCE", "insurance", ["client-other-01"])],  # one client only: not applied
}

# Recorded votes of the three fresh sessions (name only / name + amount pattern / narration lines).
VOTES = {
    "HARBOR DELI CO": ("customer_receipts", "customer_receipts", "customer_receipts"),
    "LAKESIDE INSURANCE": ("insurance", "insurance", "insurance"),
    "BRIGHTLINE ACCOUNTING": ("professional_fees", "professional_fees", "professional_fees"),
    "FIXIT MECHANICAL": ("repairs_maintenance", "repairs_maintenance", "capital_spend"),
    "STATE OF OHIO GRANT PROGRAM": ("government_receipts", "government_receipts", "customer_receipts"),
    "GREENLEAF RECYCLING": ("side_sales", "customer_receipts", "CANNOT_DETERMINE"),
    "JORDAN RIVERS": ("owner_drawings", "owner_drawings", "owner_drawings"),
    "RIVERBEND TRADERS": ("CANNOT_DETERMINE", "other_income", "CANNOT_DETERMINE"),
    # owner answer 5b-us (2026-11-27): the wording doesn't say which tax, so it is voted on and a person decides
    "OHIO DEPT OF TAXATION": ("taxes_paid", "taxes_paid", "taxes_paid"),
}
# Recorded decisions of the person on the label queue (Riverbend is left unanswered on purpose).
ANSWERS = {"HARBOR DELI CO": "customer_receipts", "STATE OF OHIO GRANT PROGRAM": "government_receipts",
           "GREENLEAF RECYCLING": "side_sales", "JORDAN RIVERS": "owner_drawings",
           "FIXIT MECHANICAL": "repairs_maintenance", "LAKESIDE INSURANCE": "insurance",
           "BRIGHTLINE ACCOUNTING": "professional_fees", "OHIO DEPT OF TAXATION": "taxes_paid"}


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
        "note": "Recorded person decisions on the label queue (synthetic). Riverbend is left unanswered.",
        "decided_by": "00000000-0000-4000-8000-000000000002",
        "answers": [{"party_key": pk[n], "category": c, "reason": None} for n, c in sorted(ANSWERS.items())]})
    dump(out / "replay" / "label_test.json", {
        "task_kind": "label_test", "note": "Recorded stand-in for the label tester session (synthetic).",
        "submission": {"checklist": {"sample_correct": {"verdict": "ok", "note": "Every sampled label fits its descriptions."},
                                     "sensitive_classes": {"verdict": "ok", "note": "Owner drawings, grant and related party are labelled as such."}},
                       "findings": [], "verifications": [], "verdict": "pass",
                       "basis": "Re-judged every sampled name from its raw descriptions.",
                       "model_self_report": "replay-fixture", "canaries_seen": []}})
    headline = ["after_interest_cash", "after_interest_invoiced", "revenue_invoiced", "customer_collections",
                "operating_spend", "interest_cost", "money_in", "money_out", "net_borrowing_flow", "closing_cash"]
    queries = [{"fn": "explain", "args": {"metric_id": "customer_collections", "period_id": "FY2023"}}]
    queries += [{"fn": "recompute", "args": {"metric_id": m, "period_id": "FY2023"}} for m in headline]
    dump(out / "replay" / "compute_test.json", {
        "task_kind": "compute_test", "note": "Recorded stand-in for the compute tester (synthetic). Query ids are "
                                             "given in call order: VQ-0001 is the first query.",
        "queries": queries,
        "submission": {"recomputations": [{"metric_id": m, "period_id": "FY2023", "query_ids": [f"VQ-{i + 2:04d}"],
                                           "matches_definition": "yes", "note": "Definition fits what is summed."}
                                          for i, m in enumerate(headline)],
                       "basis": "Recomputed each headline metric with its own query on the SQL path.",
                       "model_self_report": "replay-fixture", "canaries_seen": []}})


def key(s: Sample, envs: dict, out: Path) -> None:
    """True values, worked out here in integer cents from the generator's own data."""
    reg = load_labels()
    operating = {k for k, c in reg.categories.items() if c.operating}
    variable = {k for k, c in reg.categories.items() if c.variable}
    inv_by_no = {i["no"]: i for i in s.invoices}
    matched_idx = set(s.truth_matches)
    periods = {"FY2022": (date(2022, 1, 1), date(2022, 12, 31)), "FY2023": (date(2023, 1, 1), date(2023, 12, 31)),
               "ALL": (START, END)}
    metrics = {}
    for pid, (a, b) in periods.items():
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
            "customer_receipts_total": cat_in({"customer_receipts"}),
            "customer_collections": sum(x["cents"] for i, x in bank if i in matched_idx),
            "financing_in": cat_in({"financing_in"}),
            "financing_out": cat_out({"loan_principal_repaid"}),
            "interest_cost": cat_out({"interest_paid"}),
            "related_party_in": cat_in({"related_party_in"}),
            "related_party_out": cat_out({"related_party_out"}),
            "government_receipts": cat_in({"government_receipts"}),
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
    dump(out / "key.json", {
        "note": "Answer key, computed by the generator in integer cents. Money as dollars strings, counts as integers.",
        "categories": {rec_ids[i]: x["category"] for i, x in enumerate(s.bank)},
        "matches": {rec_ids[i]: sorted(inv_rec[n] for n in nos) for i, nos in sorted(s.truth_matches.items())},
        "metrics": metrics,
        "loc_rate": "0.07",
    })
    assert all(inv_by_no[n] for nos in s.truth_matches.values() for n in nos)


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
