"""Made-up trial balances and general ledgers for the decision-17 tests (owner decisions A1-A3, 2026-10-16).

The job is the Indian synthetic sample `development-and-testing/testdata/sample_in` (06 §3.5 G-IN, the pack's consent-free Indian set; owner
choice 2026-10-16: steps 7 and 8 run on the pack's Indian data, not the US sample), in its bank-statement version
`development-and-testing/testdata/sample_in/statement` (no ledgers; owner decision 2026-10-17 made the main set a Tally bank book with the
sister-company and packing-credit ledgers, so the tests here add the ledgers they test). G-IN has no trial balance, so
the trial balances here are added to it, printed the way that sample prints: INR, lakh grouping (`2,25,66,956.96`),
DD-MM-YYYY dates, April-March fiscal years. Synthetic data only (S6).

Each builder writes a real CSV original and the matching proved extraction (pg.extraction.v1), so step 6 can
re-read every value at its locator.

    tb = trial_balance("F3", [("Current account - bank", "1000", "22566956.96", "0.00"), ...], as_at="31-03-2025")
    gl = general_ledger("F4", [("4000 Sales", "31-03-2025", "Sales", "9", "Kaveri Foods", "", "-500.00", "-500.00")])
    job_dir, job, r6 = job_with_files(tmp_path, [tb, gl], extra_facts=[classification("F-0100", "Sales", "revenue")])
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from decimal import Decimal
from pathlib import Path

from pg.core.dates import parse_printed
from pg.freeze.step6 import run_step6
from scripts import sample_steps as S

SAMPLE = S.SAMPLES["in"] / "statement"   # the bank-statement version of G-IN (no ledgers): the tests add their own
JOB = json.loads((SAMPLE / "job.json").read_text(encoding="utf-8"))
LOCALE = json.loads((SAMPLE / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))["locale_used"]
PERSON = "00000000-0000-4000-8000-000000000002"


def printed(amount: str) -> str:
    """Indian printing of a decimal string, as the sample's own files print it: lakh grouping, two places."""
    d = Decimal(amount)
    whole, cents = f"{abs(d):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return f"{'-' if d < 0 else ''}{','.join(groups + [tail])}.{cents}"


def iso(printed_date: str) -> str:
    """The ISO date of a date printed in the sample's own order (DD-MM-YYYY)."""
    d = parse_printed(printed_date, LOCALE["date_order"])
    assert d is not None, printed_date
    return d.isoformat()


def _csv(rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


def _envelope(file_id: str, doc: str, doc_type: str, data: bytes, records: list[dict], controls: dict) -> dict:
    return {"schema": "pg.extraction.v1", "job_id": JOB["job_id"], "file_id": file_id,
            "file_sha256": hashlib.sha256(data).hexdigest(), "doc": doc, "status": "extracted", "doc_type": doc_type,
            "currency": JOB["currency"], "minor_per_major": 100, "scale_printed": "units", "locale_used": dict(LOCALE),
            "reader": {"role": "A", "route": "cells", "engine": "ledger-fixture", "engine_version": "1",
                       "recipe": None, "session_ref": None, "model_self_report": None},
            "records": records, "controls": controls, "flags": [],
            "coverage": {"tables_found": 1, "tables_assigned": 1, "money_tokens": 0, "money_tokens_assigned": 0,
                         "skipped": []}}


def trial_balance(file_id: str, accounts: list[tuple[str, str, str, str]], *, as_at: str | None = None,
                  as_at_value: str | None = None, doc: str | None = None) -> dict:
    """`accounts`: (account, code, debit, credit) as decimal strings ("0.00" for a blank side).
    `as_at`: the printed "as at" date on line 1 (DD-MM-YYYY), or None for a trial balance that prints no date.
    `as_at_value`: the ISO date the reader recorded for it (defaults to the right reading of `as_at`)."""
    rows: list[list[str]] = []
    if as_at is not None:
        rows.append(["Trial balance as at", as_at])
    rows.append(["Account", "Code", "Debit", "Credit"])
    records = []
    for n, (account, code, debit, credit) in enumerate(accounts, start=1):
        rows.append([account, code, printed(debit), printed(credit)])
        records.append({"record_id": f"{file_id}-R{n:04d}", "seq": n, "account": account, "code": code,
                        "debit": debit, "credit": credit, "flags": [],
                        "locator": {"kind": "csv", "line": len(rows), "field": 3},
                        "printed": {"account": account, "code": code, "debit": printed(debit),
                                    "credit": printed(credit)}})
    total_d = sum((Decimal(a[2]) for a in accounts), Decimal(0))
    total_c = sum((Decimal(a[3]) for a in accounts), Decimal(0))
    rows.append(["Total", "", printed(str(total_d)), printed(str(total_c))])
    controls: dict = {"total_debit": f"{total_d:.2f}", "total_credit": f"{total_c:.2f}"}
    if as_at is not None:
        controls["as_at"] = {"printed": as_at, "value": as_at_value or iso(as_at),
                             "locator": {"kind": "csv", "line": 1, "field": 2}}
    doc = doc or f"trial_balance_{file_id}.csv"
    data = _csv(rows)
    return {"envelope": _envelope(file_id, doc, "trial_balance", data, records, controls), "bytes": data}


def general_ledger(file_id: str, lines: list[tuple[str, str, str, str, str, str, str, str]],
                   doc: str | None = None) -> dict:
    """`lines`: (account, date DD-MM-YYYY, type, num, name, memo, amount, balance) with decimal-string amounts."""
    rows: list[list[str]] = [["Account", "Date", "Type", "Num", "Name", "Memo", "Amount", "Balance"]]
    records = []
    for n, (account, dt, typ, num, name, memo, amount, balance) in enumerate(lines, start=1):
        rows.append([account, dt, typ, num, name, memo, printed(amount), printed(balance)])
        records.append({"record_id": f"{file_id}-R{n:04d}", "seq": n, "account": account, "date": iso(dt),
                        "type": typ, "num": num, "name": name, "memo": memo, "amount": amount, "balance": balance,
                        "flags": [], "locator": {"kind": "csv", "line": len(rows), "field": 7},
                        "printed": {"account": account, "date": dt, "type": typ, "num": num, "name": name,
                                    "memo": memo, "amount": printed(amount), "balance": printed(balance)}})
    doc = doc or f"general_ledger_{file_id}.csv"
    data = _csv(rows)
    return {"envelope": _envelope(file_id, doc, "general_ledger", data, records, {}), "bytes": data}


def account_ledger(file_id: str, name: str | None, lines: list[dict], *, opening: str, side: str = "Dr",
                   doc: str | None = None) -> dict:
    """A Tally-style ledger (04 §6.3 `account_ledger`): line 1 prints the ledger's name (owner rule 2026-10-16: the
    reader records it with its place), then the opening balance, the vouchers and the closing balance.
    `lines`: dicts with date (DD-MM-YYYY), vch (voucher type), no, party, description, debit, credit (decimal strings
    or None for a blank side), and optionally `parts`: a list of (party, description, amount) for a composite
    "(as per details)" voucher whose components carry the money (04 A-14). `side`: the printed Dr/Cr side that is
    positive. `name` None: a ledger that prints no name."""
    rows: list[list[str]] = []
    if name is not None:
        rows.append(["Ledger", name])
    rows.append(["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"])
    rows.append(["", "Opening Balance", "", "", printed(opening) if side == "Dr" else "",
                 printed(opening) if side == "Cr" else ""])
    records, seq = [], 0
    sign = Decimal(1) if side == "Dr" else Decimal(-1)
    running, tot_d, tot_c = Decimal(opening), Decimal(0), Decimal(0)

    def add(dt, vch, no, party, desc, debit, credit, composite=False, parent=None):
        nonlocal seq
        seq += 1
        rows.append([dt, party, vch, no, printed(debit) if debit else "", printed(credit) if credit else ""])
        rid = f"{file_id}-R{seq:04d}"
        rec = {"record_id": rid, "seq": seq, "date": iso(dt), "voucher_type": vch, "voucher_no": no, "ref": None,
               "party": party, "description": desc, "debit": debit, "credit": credit, "is_composite": composite,
               "parent_record_id": parent, "flags": [],
               "locator": {"kind": "csv", "line": len(rows), "field": 5 if debit else 6},
               "printed": {"date": dt, "voucher_type": vch, "voucher_no": no, "party": party,
                           **({"debit": printed(debit)} if debit else {}),
                           **({"credit": printed(credit)} if credit else {})}}
        records.append(rec)
        return rid

    for ln in lines:
        d, c = ln.get("debit"), ln.get("credit")
        if ln.get("parts"):
            parent = add(ln["date"], ln["vch"], ln["no"], "(as per details)", ln.get("description", ""), d, c, True)
            for party, desc, amount in ln["parts"]:
                add(ln["date"], ln["vch"], ln["no"], party, desc, amount if d else None, amount if c else None,
                    parent=parent)
        else:
            add(ln["date"], ln["vch"], ln["no"], ln["party"], ln.get("description", ""), d, c)
        tot_d += Decimal(d or "0")
        tot_c += Decimal(c or "0")
        running += sign * (Decimal(d or "0") - Decimal(c or "0"))
    rows.append(["", "Closing Balance", "", "", printed(str(running)) if side == "Dr" else "",
                 printed(str(running)) if side == "Cr" else ""])
    controls: dict = {"balance_side_positive": side, "opening_balance": f"{Decimal(opening):.2f}",
                      "closing_balance": f"{running:.2f}", "total_debit": f"{tot_d:.2f}", "total_credit": f"{tot_c:.2f}"}
    if name is not None:
        controls["ledger_name"] = {"printed": name, "locator": {"kind": "csv", "line": 1, "field": 2}}
    doc = doc or f"ledger_{file_id}.csv"
    data = _csv(rows)
    return {"envelope": _envelope(file_id, doc, "account_ledger", data, records, controls), "bytes": data}


def lender_statement(file_id: str, lender: str, facility_ref: str, lines: list[tuple[str, str, str]], *,
                     opening: str, statement_date: str, controls: dict | None = None) -> dict:
    """A lender's loan statement (the owner's definition of 2026-10-23): `lines` are (date DD-MM-YYYY, description,
    amount) with the amount's effect on the balance owed (drawn, interest, charges +; repayments −); each line prints
    the balance after it. `controls` overrides the printed totals (to plant an error)."""
    rows = [["Statement of account", lender], ["Facility", facility_ref],
            ["Date", "Particulars", "Amount", "Balance"], ["", "Opening balance", "", printed(opening)]]
    records, running = [], Decimal(opening)
    for n, (dt, desc, amount) in enumerate(lines, start=1):
        running += Decimal(amount)
        rows.append([dt, desc, printed(amount), printed(str(running))])
        records.append({"record_id": f"{file_id}-R{n:04d}", "seq": n, "date": iso(dt), "description": desc,
                        "amount": f"{Decimal(amount):.2f}", "balance": f"{running:.2f}", "flags": [],
                        "locator": {"kind": "csv", "line": len(rows), "field": 3},
                        "printed": {"date": dt, "description": desc, "amount": printed(amount),
                                    "balance": printed(str(running))}})
    rows.append(["", "Closing balance", "", printed(str(running))])
    base = {"lender": lender, "facility_ref": facility_ref, "opening_balance": f"{Decimal(opening):.2f}",
            "closing_balance": f"{running:.2f}", "statement_date": iso(statement_date)}
    data = _csv(rows)
    return {"envelope": _envelope(file_id, f"lender_{file_id}.csv", "lender_statement", data, records,
                                  dict(base, **(controls or {}))), "bytes": data}


def purchase_register(file_id: str, bills: list[tuple[str, str, str, str, str, str]], *,
                      grand_total: str | None = None) -> dict:
    """A purchase register (04 §6.3: "as sales_register with `vendor`"): `bills` are (date DD-MM-YYYY, bill number,
    vendor, quantity, unit, rate); each bill has one line and its amount is quantity x rate (a negative quantity is a
    debit note). The printed grand total is the bills' sum unless `grand_total` plants a different one."""
    rows = [["Bill No.", "Date", "Vendor", "Item", "Qty", "Unit", "Rate", "Value", "Amount"]]
    records, total = [], Decimal(0)
    for n, (dt, no, vendor, qty, unit, rate) in enumerate(bills, start=1):
        value = Decimal(qty) * Decimal(rate)
        total += value
        rows.append([no, dt, vendor, "Raw material", qty, unit, printed(rate), printed(f"{value:.2f}"),
                     printed(f"{value:.2f}")])
        records.append({"record_id": f"{file_id}-R{n:04d}", "seq": n, "invoice_no": no, "date": iso(dt),
                        "vendor": vendor, "amount": f"{value:.2f}", "units_from_text": None, "flags": [],
                        "lines": [{"description": "Raw material", "qty": qty, "unit": unit, "rate": rate,
                                   "value": f"{value:.2f}"}],
                        "locator": {"kind": "csv", "line": len(rows), "field": 9},
                        "printed": {"invoice_no": no, "date": dt, "vendor": vendor, "amount": printed(f"{value:.2f}"),
                                    "lines[0].qty": qty, "lines[0].rate": printed(rate),
                                    "lines[0].value": printed(f"{value:.2f}")}})
    rows.append(["", "", "", "", "", "", "", "Total", printed(grand_total or f"{total:.2f}")])
    data = _csv(rows)
    return {"envelope": _envelope(file_id, f"purchases_{file_id}.csv", "purchase_register", data, records,
                                  {"printed_grand_total": grand_total or f"{total:.2f}"}), "bytes": data}


def fact(fact_id: str, kind: str, subject: str, value: dict, recorded_by: str | None = PERSON) -> dict:
    return {"fact_id": fact_id, "kind": kind, "subject": subject, "statement": f"{subject} (synthetic test).",
            "value": value, "client_id": JOB["client_id"], "job_id": None,
            "scope": {"periods": []}, "source": {"who": "worker", "channel": "web", "date": "2026-10-16",
                                                 "evidence_ref": None},
            "confidence": "worker_assumed", "status": "active", "supersedes": None,
            "recorded_by": recorded_by, "recorded_at": "2026-10-16T10:00:00Z"}


def classification(fact_id: str, account: str, account_class: str, **kw) -> dict:
    return fact(fact_id, "classification", account, {"type": "enum", "v": account_class}, **kw)


def job_with_files(base: Path, files: list[dict], extra_facts=()) -> tuple[Path, dict, dict]:
    """The Indian sample plus `files`, through step 6. Returns (job_dir, job, step-6 result)."""
    job_dir, job = S.prepare(regenerate=False, data_dir=base, sample=SAMPLE)
    if extra_facts:
        facts = json.loads((job_dir / "facts.json").read_text(encoding="utf-8")) + list(extra_facts)
        (job_dir / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    envs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((SAMPLE / "proved").glob("*.extraction.json"))]
    for f in files:
        (job_dir / "files" / f["envelope"]["doc"]).write_bytes(f["bytes"])
        envs.append(f["envelope"])
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs}, originals=originals)
    return job_dir, job, r6


def step7(job_dir: Path, job: dict, base: Path, extra_answers=(), timeout: bool = True) -> dict:
    """Step 7 with the sample's recorded label answers plus `extra_answers`."""
    replay = json.loads((SAMPLE / "replay" / "label_answers.json").read_text(encoding="utf-8"))
    rows = [dict(a, by=replay["decided_by"]) for a in replay["answers"]] + list(extra_answers)
    return S.step7(job_dir, job, data_dir=base, answer_rows=rows, timeout_elapsed=timeout, sample=SAMPLE)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))
