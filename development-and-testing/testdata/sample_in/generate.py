"""Indian sample for steps 6–8: "Demo Exports Pvt Ltd (synthetic)" (04 §10.6 C-T01-SYN, scoped to steps 6–8).

Everything here is made up (CLAUDE.md S6). Deterministic: the same seed always writes the same bytes.

What it exercises that the US sample (`development-and-testing/testdata/sample78`) does not: an Indian client (06 §3.5 G-IN): INR, lakh
grouping in printed amounts (`12,50,000.00`), DD-MM-YYYY dates, April–March fiscal years FY23-24 to FY25-26 plus
Q1 FY26-27 (two-digit period ids, CLAUDE.md §9.3), and Indian bank narrations (NEFT / RTGS).

G-IN's ledgers (owner decision 2026-10-17, decision 17 stage 1): the bank records are a **Tally bank book**
(`account_ledger` "Current account - bank", Dr side, with an "(as per details)" composite payment every March whose
parts carry the money), plus the **sister company's ledger** ("Sai Agro Industries", Cr side; its yearly change ties
to the bank's related-party net, X-12) and a **packing-credit loan ledger** ("Packing Credit A/c", class
`packing_credit_loan`; drawdowns and repayments go through the current account). Each ledger's class is a person's
`classification` fact (A1).

`statement/` holds the same bank records printed as a bank statement (the sample's form before 2026-10-17, now with
the packing-credit lines and with each composite's parts as separate lines), with the sales register and no ledgers.
The tests that put a bank book next to a bank statement (the bank-source question) start from it.

Left out on purpose: G-IN's reader traps (paragraphs outside tables, glued voucher numbers, a year-3035 date, stray
totals, text boxes, Word/PDF twins) test steps 1–5, which are not built; packing-credit interest charged in the PC
ledger but missed in the bank book is X-13's case, which the owner put off on 2026-10-17. The proved records are
written directly, as in the US sample (STAND-IN: no reader or extraction gate exists yet).

    python development-and-testing/testdata/sample_in/generate.py

Writes, next to this file: source/, proved/, facts.json, label_memory_seed.json, job.json, replay/, key.json (the
answer key: true metric values per fiscal year and quarter, and each ledger's yearly opening, closing, debits and
credits, worked out here in integer paise, independently of both engines); and the same set under statement/.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 20261014
JOB = {"job_id": "00000000-0000-4000-8000-0000000000a2", "job_code": "J-DEMO-IN-0001",
       "client_id": "00000000-0000-4000-8000-0000000000c2", "client_code": "C-DEMO-IN",
       "client_name": "Demo Exports Pvt Ltd (synthetic)", "country": "IN", "currency": "INR",
       "fy_start_month": 4, "is_synthetic": True}
START, END = date(2023, 4, 1), date(2026, 6, 30)
OPENING_PAISE = 12_50_000_00                     # ₹12,50,000.00

PRODUCTS = [("Turmeric powder 25kg", "bag", 2_850_00), ("Chilli flakes 10kg", "bag", 1_640_00),
            ("Cumin seed 25kg", "bag", 5_120_00)]
CUSTOMERS = [  # register name, bank narration name, days to pay
    ("Kaveri Foods Pvt Ltd", "KAVERI FOODS PVT LTD", 30),
    ("Annapurna Traders", "ANNAPURNA TRADERS", 45),
    ("Global Spice Imports LLC", "GLOBAL SPICE IMPORTS LLC", 60),
]
LENDER, RELATED = "State Bank of India", "Sai Agro Industries"
BANK_BOOK, PC = "Current account - bank", "Packing Credit A/c"
SISTER_OPENING_PAISE = 3_00_000_00               # ₹3,00,000.00 owed to the sister company (Cr) on 1 Apr 2023
PC_PAISE = 15_00_000_00                          # each year's packing-credit drawdown (May), repaid in November


def rupees(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    return f"{sign}{abs(paise) // 100}.{abs(paise) % 100:02d}"


def lakh(paise: int) -> str:
    """Printed the Indian way: last three digits, then groups of two (1,25,000.00; 12,50,000.00)."""
    sign = "-" if paise < 0 else ""
    whole, frac = str(abs(paise) // 100), abs(paise) % 100
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{whole}.{frac:02d}"


def in_date(d: date) -> str:
    return f"{d.day:02d}-{d.month:02d}-{d.year}"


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

    def add(self, d: date, desc: str, paise: int, category: str, party: str, note: str,
            group: str | None = None) -> None:
        """`desc`: the bank statement's narration. `party`, `note`: the same line in the Tally bank book (its
        counter-ledger and the voucher's narration). `group`: lines paid as one "(as per details)" voucher."""
        self.bank.append({"date": d, "desc": desc, "paise": paise, "category": category, "party": party,
                          "note": note, "group": group})

    def build(self) -> None:
        rng, n = self.rng, 1000
        for y, m in months():
            for cust, bank_name, days in CUSTOMERS:
                n += 1
                d = date(y, m, rng.randint(2, 20))
                lines = [(p, u, rng.randint(120, 320), r) for p, u, r in PRODUCTS[: rng.randint(1, 3)]]
                total = sum(q * r for _, _, q, r in lines)
                inv = {"no": f"DE/{n}", "date": d, "customer": cust, "lines": lines, "total": total}
                self.invoices.append(inv)
                pay = d + timedelta(days=days)
                if pay <= END:   # paid in full, on time: an exact match (04 §10.2b pass 1)
                    self.add(pay, f"NEFT CR {bank_name} INV {n}", total, "customer_receipts", cust, f"INV {n}")
        self.add(date(2023, 4, 3), "RTGS CR STATE BANK OF INDIA REF 4401", 40_00_000_00, "financing_in",
                 LENDER, "Term loan drawdown REF 4401")
        self.add(date(2024, 10, 7), "RTGS CR STATE BANK OF INDIA REF 4402", 25_00_000_00, "financing_in",
                 LENDER, "Term loan drawdown REF 4402")
        for y, m in months():
            mm = f"{m:02d}{y % 100}"
            self.add(date(y, m, 5), f"NEFT DR STATE BANK OF INDIA INTEREST {mm}",
                     -rng.randint(28_000_00, 52_000_00), "interest_paid", LENDER, f"Interest {mm}")
            self.add(date(y, m, 6), f"NEFT DR STATE BANK OF INDIA PRINCIPAL {mm}", -1_50_000_00,
                     "loan_principal_repaid", LENDER, f"Principal {mm}")
            self.add(date(y, m, 1), f"NEFT DR STAFF SALARY {mm}", -rng.randint(6_20_000_00, 7_10_000_00),
                     "salaries", "Staff Salary", f"Salary {mm}")
            self.add(date(y, m, 2), f"NEFT DR SUNRISE ESTATES {mm}", -1_10_000_00, "rent", "Sunrise Estates",
                     f"Rent {mm}")
            # every March the material and packing bills are paid as one "(as per details)" voucher (04 A-14)
            group = f"C{y}{m:02d}" if m == 3 else None
            self.add(date(y, m, 9), f"RTGS DR SHAKTI CHEMICALS PVT LTD INV {7700 + m}",
                     -rng.randint(9_00_000_00, 16_00_000_00), "raw_material", "Shakti Chemicals Pvt Ltd",
                     f"INV {7700 + m}", group)
            self.add(date(y, m, 9 if group else 11), f"NEFT DR PRIME PACKAGING {mm}",
                     -rng.randint(80_000_00, 1_40_000_00), "packing", "Prime Packaging", f"Bill {mm}", group)
            self.add(date(y, m, 14), f"NEFT DR SWIFT LOGISTICS {mm}", -rng.randint(60_000_00, 1_20_000_00),
                     "freight_out", "Swift Logistics", f"Freight {mm}")
            self.add(date(y, m, 20), f"NEFT DR GST PAYMENT CHALLAN {mm}", -rng.randint(1_50_000_00, 2_60_000_00),
                     "sales_tax_paid", "GST Payable", f"GST challan {mm}")   # owner answer 5b: not operating spend
            self.add(date(y, m, 28), "BANK CHARGES SMS ALERT", -rng.randint(150_00, 900_00), "bank_charges",
                     "Bank Charges", "SMS alert")
            if m in (6, 12):
                self.add(date(y, m, 15), "RTGS CR SAI AGRO INDUSTRIES REF 7001", rng.randint(3_00_000_00, 6_00_000_00),
                         "related_party_in", RELATED, "REF 7001")
                self.add(date(y, m, 25), "RTGS DR SAI AGRO INDUSTRIES REF 7002", -rng.randint(2_00_000_00, 5_00_000_00),
                         "related_party_out", RELATED, "REF 7002")
        for y in (2023, 2024, 2025, 2026):   # packing credit: drawn each May, repaid each November (fixed amounts)
            self.add(date(y, 5, 10), f"RTGS CR STATE BANK OF INDIA REF PC DRAWDOWN 55{y % 100}", PC_PAISE,
                     "financing_in", PC, f"PC drawdown REF 55{y % 100}")
            if date(y, 11, 20) <= END:
                self.add(date(y, 11, 20), f"RTGS DR STATE BANK OF INDIA REF PC REPAYMENT 56{y % 100}", -PC_PAISE,
                         "loan_principal_repaid", PC, f"PC repayment REF 56{y % 100}")
        self.bank.sort(key=lambda b: (b["date"], b["desc"]))
        bal = OPENING_PAISE
        for b in self.bank:
            bal += b["paise"]
            assert bal > 0, "the sample must never overdraw"
            b["balance"] = bal


def csv_bytes(rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


def write_csv(path: Path, rows: list[list[str]]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = csv_bytes(rows)
    path.write_bytes(data)
    return data


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))


LOCALE = {"country": "IN", "decimal": ".", "grouping": "3-2", "date_order": "DMY", "fy_start": "04-01"}


def envelope(file_id: str, doc: str, doc_type: str, records: list, controls: dict, sha: str) -> dict:
    return {"schema": "pg.extraction.v1", "job_id": JOB["job_id"], "file_id": file_id, "file_sha256": sha,
            "doc": doc, "status": "extracted", "doc_type": doc_type, "currency": "INR", "minor_per_major": 100,
            "scale_printed": "units", "locale_used": LOCALE,
            "reader": {"role": "A", "route": "cells", "engine": "sample-in-standin", "engine_version": "1",
                       "recipe": None, "session_ref": None, "model_self_report": None},
            "records": records, "controls": controls,
            "coverage": {"tables_found": 1, "tables_assigned": 1, "money_tokens": len(records),
                         "money_tokens_assigned": len(records), "skipped": []},
            "flags": []}


# ---------------------------------------------------------------- the bank statement (statement/ only)

def write_statement(s: Sample, out: Path) -> tuple[dict, dict]:
    rows = [["Date", "Narration", "Amount", "Balance"], [in_date(START), "OPENING BALANCE", "", lakh(OPENING_PAISE)]]
    for b in s.bank:
        rows.append([in_date(b["date"]), b["desc"], lakh(b["paise"]), lakh(b["balance"])])
    rows.append([in_date(END), "CLOSING BALANCE", "", lakh(s.bank[-1]["balance"])])
    path = out / "source" / "bank_statement_FY23-24_to_FY26-27Q1.csv"
    data = write_csv(path, rows)
    records = [{
        "record_id": f"F1-R{i + 1:04d}", "seq": i + 1, "locator": {"kind": "csv", "line": i + 3, "field": 3},
        "printed": {"date": in_date(b["date"]), "description": b["desc"], "amount": lakh(b["paise"]),
                    "balance": lakh(b["balance"])},
        "flags": [], "date": b["date"].isoformat(), "description": b["desc"], "amount": rupees(b["paise"]),
        "group": None, "check_number": None, "balance": rupees(b["balance"])} for i, b in enumerate(s.bank)]
    env = envelope("F1", path.name, "bank_statement", records,
                   {"opening_balance": rupees(OPENING_PAISE), "closing_balance": rupees(s.bank[-1]["balance"])},
                   hashlib.sha256(data).hexdigest())
    return env, {f"F1-R{i + 1:04d}": b["category"] for i, b in enumerate(s.bank)}


# ---------------------------------------------------------------- Tally ledgers (account_ledger, 04 §6.3)

def write_ledger(out: Path, file_id: str, name: str, side: str, opening: int, vouchers: list[dict],
                 doc: str) -> tuple[dict, dict[str, str]]:
    """A Tally-style ledger: line 1 prints the ledger's name, then the opening balance, the vouchers and the closing
    balance (the layout of development-and-testing/tests/steps78/ledger_fixture.py), each voucher with its narration
    in a last "Narration" column (found 2026-11-30: without it the proved records held narrations printed nowhere, and
    a lender's interest and principal payments could not be told apart). `vouchers`: dicts with date, vch, no, party, note,
    debit/credit paise (one of them 0) and optionally `parts` [(party, note, paise, category)] for an "(as per
    details)" voucher. `opening`: paise on the printed `side`. Returns the envelope and {record id: category} for the
    lines that carry money (the parts of a composite, never the composite itself)."""
    rows = [["Ledger", name], ["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit", "Narration"],
            ["", "Opening Balance", "", "", lakh(opening) if side == "Dr" else "", lakh(opening) if side == "Cr" else "",
             ""]]
    records, cats = [], {}
    sign = 1 if side == "Dr" else -1
    running, tot_d, tot_c = opening, 0, 0

    def add(dt: date, vch, no, party, note, debit, credit, category=None, composite=False, parent=None):
        seq = len(records) + 1
        rows.append([in_date(dt), party, vch, no, lakh(debit) if debit else "", lakh(credit) if credit else "", note])
        rid = f"{file_id}-R{seq:04d}"
        records.append({
            "record_id": rid, "seq": seq, "date": dt.isoformat(), "voucher_type": vch, "voucher_no": no, "ref": None,
            "party": party, "description": note, "debit": rupees(debit) if debit else None,
            "credit": rupees(credit) if credit else None, "is_composite": composite, "parent_record_id": parent,
            "flags": [], "locator": {"kind": "csv", "line": len(rows), "field": 5 if debit else 6},
            "printed": {"date": in_date(dt), "voucher_type": vch, "voucher_no": no, "party": party,
                        **({"description": note} if note else {}),
                        **({"debit": lakh(debit)} if debit else {}), **({"credit": lakh(credit)} if credit else {})}})
        if category:
            cats[rid] = category
        return rid

    for v in vouchers:
        d, c = v.get("debit", 0), v.get("credit", 0)
        if v.get("parts"):
            parent = add(v["date"], v["vch"], v["no"], "(as per details)", v["note"], d, c, composite=True)
            for party, note, paise, category in v["parts"]:
                add(v["date"], v["vch"], v["no"], party, note, paise if d else 0, paise if c else 0, category,
                    parent=parent)
        else:
            add(v["date"], v["vch"], v["no"], v["party"], v["note"], d, c, v.get("category"))
        tot_d, tot_c = tot_d + d, tot_c + c
        running += sign * (d - c)
    rows.append(["", "Closing Balance", "", "", lakh(running) if side == "Dr" else "",
                 lakh(running) if side == "Cr" else "", ""])
    data = write_csv(out / "source" / doc, rows)
    controls = {"ledger_name": {"printed": name, "locator": {"kind": "csv", "line": 1, "field": 2}},
                "balance_side_positive": side, "opening_balance": rupees(opening), "closing_balance": rupees(running),
                "total_debit": rupees(tot_d), "total_credit": rupees(tot_c)}
    return envelope(file_id, doc, "account_ledger", records, controls, hashlib.sha256(data).hexdigest()), cats


def bank_book_vouchers(s: Sample) -> list[dict]:
    """The bank book's vouchers: money in is a debit to the bank account (Receipt), money out a credit (Payment).
    The lines of one composite group become one "(as per details)" voucher with a part per line."""
    out, groups = [], {}
    for b in s.bank:
        vch = "Receipt" if b["paise"] > 0 else "Payment"
        side = "debit" if b["paise"] > 0 else "credit"
        if b["group"]:
            if b["group"] not in groups:
                groups[b["group"]] = {"date": b["date"], "vch": vch, "no": f"V{len(out) + 1}", "note": "",
                                      side: 0, "parts": []}
                out.append(groups[b["group"]])
            g = groups[b["group"]]
            assert g["date"] == b["date"] and side in g, "a composite voucher is one date and one side"
            g[side] += abs(b["paise"])
            g["parts"].append((b["party"], b["note"], abs(b["paise"]), b["category"]))
            continue
        out.append({"date": b["date"], "vch": vch, "no": f"V{len(out) + 1}", "party": b["party"], "note": b["note"],
                    side: abs(b["paise"]), "category": b["category"]})
    return out


def counter_vouchers(s: Sample, party: str) -> list[dict]:
    """The other side of the bank's lines with `party` in that party's own ledger: money the client received is a
    credit there, money it paid a debit."""
    return [{"date": b["date"], "vch": "Receipt" if b["paise"] > 0 else "Payment", "no": f"V{i + 1}",
             "party": BANK_BOOK, "note": b["note"], ("credit" if b["paise"] > 0 else "debit"): abs(b["paise"])}
            for i, b in enumerate(x for x in s.bank if x["party"] == party)]


# ---------------------------------------------------------------- the sales register (both sets)

def write_sales(s: Sample, out: Path) -> dict:
    rows = [["Invoice No", "Date", "Customer", "Description", "Qty", "Unit", "Rate", "Line Amount", "Invoice Total"]]
    sales_records, grand = [], 0
    for k, inv in enumerate(s.invoices):
        first_line = len(rows) + 1
        printed_rec = {"date": in_date(inv["date"]), "invoice_no": inv["no"], "customer": inv["customer"],
                       "amount": lakh(inv["total"])}
        lines = []
        for j, (desc, unit, qty, rate) in enumerate(inv["lines"]):
            rows.append([inv["no"], in_date(inv["date"]), inv["customer"], desc, str(qty), unit, lakh(rate),
                         lakh(qty * rate), lakh(inv["total"]) if j == 0 else ""])
            printed_rec.update({f"lines[{j}].qty": str(qty), f"lines[{j}].rate": lakh(rate),
                                f"lines[{j}].value": lakh(qty * rate)})
            lines.append({"qty": str(qty), "unit": unit, "rate": rupees(rate), "value": rupees(qty * rate),
                          "description": desc})
        grand += inv["total"]
        sales_records.append({
            "record_id": f"F2-R{k + 1:04d}", "seq": k + 1, "locator": {"kind": "csv", "line": first_line, "field": 9},
            "printed": printed_rec, "flags": [], "invoice_no": inv["no"], "date": inv["date"].isoformat(),
            "customer": inv["customer"], "amount": rupees(inv["total"]), "lines": lines, "units_from_text": None})
    rows.append(["GRAND TOTAL", "", "", "", "", "", "", "", lakh(grand)])
    path = out / "source" / "sales_register_FY23-24_to_FY26-27Q1.csv"
    data = write_csv(path, rows)
    return envelope("F2", path.name, "sales_register", sales_records, {"printed_grand_total": rupees(grand)},
                    hashlib.sha256(data).hexdigest())


def write_book_set(s: Sample, out: Path) -> tuple[dict[str, dict], dict[str, str]]:
    """The main set: the bank book F1, the sales register F2, the sister company's ledger F3, the PC ledger F4."""
    f1, cats = write_ledger(out, "F1", BANK_BOOK, "Dr", OPENING_PAISE, bank_book_vouchers(s),
                            "bank_book_FY23-24_to_FY26-27Q1.csv")
    f3, _ = write_ledger(out, "F3", RELATED, "Cr", SISTER_OPENING_PAISE, counter_vouchers(s, RELATED),
                         "ledger_sai_agro_industries_FY23-24_to_FY26-27Q1.csv")
    f4, _ = write_ledger(out, "F4", PC, "Cr", 0, counter_vouchers(s, PC), "ledger_packing_credit_FY23-24_to_FY26-27Q1.csv")
    return {"F1": f1, "F2": write_sales(s, out), "F3": f3, "F4": f4}, cats


def _fact(fid, kind, subject, statement, v, vtype="text"):
    return {"fact_id": fid, "kind": kind, "subject": subject, "statement": statement, "value": {"type": vtype, "v": v},
            "client_id": JOB["client_id"], "job_id": None, "scope": {"periods": ["FY23-24", "FY24-25", "FY25-26", "FY26-27"]},
            "source": {"who": "owner", "channel": "call", "date": "2026-10-14", "evidence_ref": None},
            "confidence": "owner_stated", "status": "active", "supersedes": None,
            "recorded_by": "00000000-0000-4000-8000-000000000002", "recorded_at": "2026-10-14T10:00:00Z"}


FACTS = [
    _fact("F-0101", "related_party", "related_party", "Sai Agro Industries is the owner's sister company.", RELATED),
    _fact("F-0102", "routing", "lender", "The term loan is with State Bank of India; drawdowns, principal and interest "
                                         "go through the current account.", LENDER),
    _fact("F-0103", "rate", "term_loan_rate", "The term loan charges 10.5% a year (sanction letter).", "0.105"),
]
LEDGER_FACTS = [   # the bank book's set only (owner decision 2026-10-17; A1: a person confirms each ledger's class)
    _fact("F-0104", "routing", "lender", "The packing-credit loan from State Bank of India is booked to the ledger "
                                         "Packing Credit A/c; drawdowns and repayments go through the current account.",
          PC),
    _fact("F-0105", "classification", BANK_BOOK, "Current account - bank is the company's current account.", "bank",
          "enum"),
    _fact("F-0106", "classification", RELATED, "Sai Agro Industries is the sister company's running account.",
          "other_liabilities", "enum"),
    _fact("F-0107", "classification", PC, "Packing Credit A/c is the export packing-credit loan.",
          "packing_credit_loan", "enum"),
]
MEMORY_SEED = {  # names confirmed on an earlier job of this client (names are hashed on load, never stored)
    "client": [("Kaveri Foods Pvt Ltd", "customer_receipts"), ("Annapurna Traders", "customer_receipts"),
               ("Global Spice Imports LLC", "customer_receipts"), ("Shakti Chemicals Pvt Ltd", "raw_material"),
               ("Prime Packaging", "packing"), ("Swift Logistics", "freight_out"), ("Staff Salary", "salaries"),
               ("Sunrise Estates", "rent")],
    "cross_client": [],
}
HEADLINE = ["after_interest_cash", "after_interest_invoiced", "revenue_invoiced", "customer_collections",
            "operating_spend", "interest_cost", "money_in", "money_out", "net_borrowing_flow", "closing_cash"]
LATEST_FY = "FY26-27"


def replay_fixtures(out: Path, lender: str, key: str) -> None:
    """Every name is labelled by a rule, a fact or memory except the lender: its "PC repayment" lines don't say
    PRINCIPAL, so they are voted on and a person decides (owner answer 5c, 2026-11-27). Votes and the answer name
    the payee as printed (`party_name`): party keys are assigned per job, and tests add files to this sample, so step 7
    finds the key by the name. `key` is the lender's key in this sample as written (sorted names), for readers of
    the file itself."""
    named = {"party_name": lender, "party_key": key, "category": "loan_principal_repaid"}
    for v in range(1, 4):
        dump(out / "replay" / f"label_vote_{v}.json", {
            "task_kind": f"label_vote_{v}", "note": "Recorded stand-in (synthetic). Only the lender needs a vote here.",
            "submission": {"votes": [dict(named, reason_quote=lender)],
                           "basis": "The repayment lines go to the lender named.", "model_self_report": "replay-fixture",
                           "canaries_seen": []}})
    dump(out / "replay" / "label_answers.json", {"note": "The person's answer on the lender's unclear lines (synthetic).",
                                                 "decided_by": "00000000-0000-4000-8000-000000000002",
                                                 "answers": [dict(named, reason=None)]})
    dump(out / "replay" / "label_test.json", {
        "task_kind": "label_test", "note": "Recorded stand-in for the label tester session (synthetic).",
        "submission": {"checklist": {"sample_correct": {"verdict": "ok", "note": "Every sampled label fits its descriptions."},
                                     "sensitive_classes": {"verdict": "ok", "note": "The sister company is labelled as a related party."}},
                       "findings": [], "verifications": [], "verdict": "pass",
                       "basis": "Re-judged every sampled name from its raw descriptions.",
                       "model_self_report": "replay-fixture", "canaries_seen": []}})
    queries = [{"fn": "explain", "args": {"metric_id": "customer_collections", "period_id": LATEST_FY}}]
    queries += [{"fn": "recompute", "args": {"metric_id": m, "period_id": LATEST_FY}} for m in HEADLINE]
    dump(out / "replay" / "compute_test.json", {
        "task_kind": "compute_test", "note": "Recorded stand-in for the compute tester (synthetic).",
        "queries": queries,
        "submission": {"recomputations": [{"metric_id": m, "period_id": LATEST_FY, "query_ids": [f"VQ-{i + 2:04d}"],
                                           "matches_definition": "yes", "note": "Definition fits what is summed."}
                                          for i, m in enumerate(HEADLINE)],
                       "basis": "Recomputed each headline metric with its own query on the SQL path.",
                       "model_self_report": "replay-fixture", "canaries_seen": []}})


def periods() -> dict[str, tuple[date, date]]:
    """Fiscal years April–March and their quarters, written out by hand (not from pg.core.periods)."""
    out = {}
    for sy in (2023, 2024, 2025, 2026):
        fy = f"FY{sy % 100:02d}-{(sy + 1) % 100:02d}"
        out[fy] = (date(sy, 4, 1), date(sy + 1, 3, 31))
        q_bounds = [(date(sy, 4, 1), date(sy, 6, 30)), (date(sy, 7, 1), date(sy, 9, 30)),
                    (date(sy, 10, 1), date(sy, 12, 31)), (date(sy + 1, 1, 1), date(sy + 1, 3, 31))]
        for q, (a, b) in enumerate(q_bounds, start=1):
            if a <= END:                                 # quarters after the files end have no figures
                out[f"{fy}Q{q}"] = (a, b)
    out["ALL"] = (START, END)
    return out


def metrics_key(s: Sample) -> dict:
    """True metric values, worked out here in integer paise from the generator's own data."""
    operating = {"raw_material", "packing", "freight_out", "salaries", "rent", "taxes_paid", "bank_charges"}
    metrics = {}
    for pid, (a, b) in periods().items():
        ins = [x for x in s.bank if a <= x["date"] <= b and x["paise"] > 0]
        outs = [x for x in s.bank if a <= x["date"] <= b and x["paise"] < 0]
        before = [x for x in s.bank if x["date"] < a]
        upto = [x for x in s.bank if x["date"] <= b]
        sales = [i for i in s.invoices if a <= i["date"] <= b]
        cin = lambda cats: sum(x["paise"] for x in ins if x["category"] in cats)  # noqa: E731
        cout = lambda cats: sum(-x["paise"] for x in outs if x["category"] in cats)  # noqa: E731
        m = {"money_in": sum(x["paise"] for x in ins), "money_out": sum(-x["paise"] for x in outs),
             "bank_in_total": sum(x["paise"] for x in ins), "bank_out_total": sum(-x["paise"] for x in outs),
             "opening_cash": before[-1]["balance"] if before else OPENING_PAISE, "closing_cash": upto[-1]["balance"],
             "customer_receipts_total": cin({"customer_receipts"}),
             "customer_collections": cin({"customer_receipts"}),     # every receipt pays one invoice exactly
             "financing_in": cin({"financing_in"}), "financing_out": cout({"loan_principal_repaid"}),
             "interest_cost": cout({"interest_paid"}), "related_party_in": cin({"related_party_in"}),
             "related_party_out": cout({"related_party_out"}), "operating_spend": cout(operating),
             "raw_material_spend": cout({"raw_material"}),
             "revenue_invoiced": sum(i["total"] for i in sales), "invoice_count": len(sales),
             "units_sold": sum(q for i in sales for _, _, q, _ in i["lines"])}
        metrics[pid] = {k: (str(v) if k in ("invoice_count", "units_sold") else rupees(v)) for k, v in m.items()}
    return metrics


def ledgers_key(s: Sample) -> dict:
    """Each ledger's figures per fiscal year on its printed side (contract v6 §7 `ledgers`), from the bank lines."""
    def per_fy(lines, opening, sign, dr_of):
        out = {}
        for pid, (a, b) in periods().items():
            if pid == "ALL" or "Q" in pid:
                continue
            inside = [x for x in lines if a <= x["date"] <= b]
            move = lambda xs: sum(dr_of(x) for x in xs)   # debits minus credits  # noqa: E731
            out[pid] = {"opening": rupees(opening + sign * move([x for x in lines if x["date"] < a])),
                        "closing": rupees(opening + sign * move([x for x in lines if x["date"] <= b])),
                        "debits": rupees(sum(dr_of(x) for x in inside if dr_of(x) > 0)),
                        "credits": rupees(sum(-dr_of(x) for x in inside if dr_of(x) < 0))}
        return out
    # the bank book: money in is a debit; the other ledgers: money in from them is a credit there
    return {"F1": {"name": BANK_BOOK, "side": "Dr", "account_class": "bank",
                   "periods": per_fy(s.bank, OPENING_PAISE, 1, lambda x: x["paise"])},
            "F3": {"name": RELATED, "side": "Cr", "account_class": "other_liabilities",
                   "periods": per_fy([x for x in s.bank if x["party"] == RELATED], SISTER_OPENING_PAISE, -1,
                                     lambda x: -x["paise"])},
            "F4": {"name": PC, "side": "Cr", "account_class": "packing_credit_loan",
                   "periods": per_fy([x for x in s.bank if x["party"] == PC], 0, -1, lambda x: -x["paise"])}}


def write_set(out: Path, envs: dict[str, dict], facts: list[dict], key: dict, lender: tuple[str, str]) -> None:
    for fid, env in envs.items():
        dump(out / "proved" / f"{fid}.extraction.json", env)
    dump(out / "facts.json", facts)
    dump(out / "label_memory_seed.json", {"client": [{"name": n, "category": c} for n, c in MEMORY_SEED["client"]],
                                          "cross_client": MEMORY_SEED["cross_client"]})
    dump(out / "job.json", JOB)
    replay_fixtures(out, *lender)
    dump(out / "key.json", key)


def main(out: Path = HERE) -> None:
    s = Sample()
    s.build()
    metrics = metrics_key(s)
    note = ("Answer key, computed by the generator in integer paise. Money in rupees, counts as integers. Periods are "
            "April–March fiscal years and their quarters.")
    envs, cats = write_book_set(s, out)
    write_set(out, envs, FACTS + LEDGER_FACTS, {
        "note": note + " `ledgers`: each ledger's opening, closing, debits and credits per fiscal year, on its printed "
                       "side. `categories`: the bank book's money lines (composite parts, never the composite).",
        "categories": cats, "metrics": metrics, "ledgers": ledgers_key(s), "headline_period": LATEST_FY}, (PC, "PK-0006"))
    st = out / "statement"
    st_env, st_cats = write_statement(s, st)
    write_set(st, {"F1": st_env, "F2": write_sales(s, st)}, FACTS, {
        "note": note + " The bank statement version of the same bank lines (no ledgers).",
        "categories": st_cats, "metrics": metrics, "headline_period": LATEST_FY}, ("STATE BANK OF INDIA", "PK-0010"))
    print(f"Indian sample written to {out}: {len(s.bank)} bank lines, {len(s.invoices)} invoices; "
          f"statement version in {st}")


if __name__ == "__main__":
    main()
