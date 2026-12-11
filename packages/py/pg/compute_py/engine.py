"""Engine 1: evaluates the parsed metric formulas over the frozen records with Python `Decimal`.

Implements pg/compute/CONTRACT.md v1. Pure Python over the Parquet rows (no SQL, no floats).

    payload = run(inputs)                                   # what step 8 compares byte for byte
    payload, provenance = run_with_provenance(inputs)       # provenance: (metric, period) -> record ids
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pyarrow.parquet as pq

from pg.compute.formula import parse_rows
from pg.compute.inputs import EngineInputs
from pg.compute.registry import MetricDef, TableDef
from pg.compute_py.matching import match_receipts
from pg.core.decimal_ctx import fixed
from pg.core.periods import resolve
from pg.freeze.store import read_records

CONTRACT_VERSION = "40"
PL_SECTIONS = ("income", "cogs", "expenses", "other_income", "other_expenses")   # 04 §6.3, contract v30
BS_SECTIONS = ("assets", "liabilities", "equity")                                  # 04 §6.3, contract v31
FS_STATEMENTS = ("balance_sheet", "income_statement", "cash_flow")                 # 04 §6.3, contract v34
NO_FORMULA_TYPES = ("gov", "sefa")       # contract v34: in the record table, in no formula's row set
# contract v34 §7 `record_tables`: each doc type's row doc_type (§2.1; an account ledger is `bank` or `ledger`)
ROW_DOC_TYPE = {"bank_statement": "bank", "sales_register": "sales", "trial_balance": "tb", "general_ledger": "gl",
                "lender_statement": "lender", "purchase_register": "purchase", "credit_card_statement": "card",
                "profit_and_loss": "pl", "balance_sheet": "bs", "financial_statements": "fs",
                "payment_register": "payment", "payroll_register": "payroll", "ageing": "ageing",
                "government_tables": "gov", "sefa": "sefa"}
V34_TYPES = ("financial_statements", "payment_register", "payroll_register", "ageing", "government_tables", "sefa")
ZERO = Decimal(0)
TEN_PLACES = 10
AGEING_REASONS = ("bucket_unmapped", "terms_unclear", "more_than_one_ageing")   # contract v35 §2.2 point 5, in order


@dataclass(slots=True)
class Txn:
    record_id: str
    file_id: str
    seq: int
    doc_type: str
    date: date
    month: str
    direction: str
    amount: Decimal
    signed_amount: Decimal
    balance: Decimal | None
    invoice_no: str
    units: Decimal
    party_key: str
    category: str
    hold: str
    flags: dict[str, str]
    matched: str = "none"
    facility_type: str = "none"
    account_class: str = "n/a"   # contract v5
    bank_account: str = ""       # contract v7: `main`, or `book:<file_id>` for a bank book a person said is another account
    payee_kind: str = "n/a"      # contract v19: person | not_person | unconfirmed on bank rows (step 7's person vote)
    facility_id: str = ""        # contract v21: a bank row's loan facility (the lender's party key, or a split-off one)
    segment: str = ""            # contract v23: the party's segment on bank and sales rows (no_segment when none)
    section: str = ""            # contract v30/v31: the P&L or balance-sheet record's section; "" on every other row
    currency: str = ""           # contract v32: the row's printed currency ("" until build_txn sets the job's)
    original_amount: Decimal | None = None   # contract v32: abs of the printed amount before conversion (None = amount)
    span_start: str = ""         # contract v34: a `fs` row's printed period_start (ISO)
    net: Decimal = ZERO          # contract v34: a payroll row's net pay
    overtime: Decimal = ZERO     # contract v34: a payroll row's overtime (0 when not printed)
    employee_ref: str = ""       # contract v34: a payroll row's employee
    age_band: str = ""           # contract v34: an ageing row's band (shared code), "" when its bucket maps to none
    past_terms: str = ""         # contract v35: an ageing row's band wholly past its party's terms (shared code)

    def field(self, name: str) -> str:
        if name.startswith("label_flag:"):
            return self.flags[name.split(":", 1)[1]]
        return getattr(self, name)


@dataclass(frozen=True)
class Res:
    value: Decimal | None
    reason: str | None = None
    recs: frozenset = field(default_factory=frozenset)

    @property
    def ok(self) -> bool:
        return self.value is not None


def _nm(reason: str) -> Res:
    return Res(None, reason, frozenset())


def div_half_even(a: Decimal, b: Decimal, places: int = TEN_PLACES) -> Decimal:
    """Exact a / b rounded half-even to `places` decimals (integer arithmetic; no float, no early rounding)."""
    negative = (a < 0) != (b < 0) and a != 0
    a, b = abs(a), abs(b)
    exp = max(0, -a.as_tuple().exponent, -b.as_tuple().exponent)
    num = int(a.scaleb(exp)) * 10 ** places
    den = int(b.scaleb(exp))
    q, r = divmod(num, den)
    if 2 * r > den or (2 * r == den and q % 2 == 1):
        q += 1
    result = Decimal(q).scaleb(-places)
    return -result if negative else result


# ---------------------------------------------------------------- building the record table

def build_txn(inputs: EngineInputs) -> list[Txn]:
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    no_flags = {"operating": "no", "variable": "no", "sensitive": "no"}
    rows: list[Txn] = []
    known = ("bank_statement", "sales_register", "trial_balance", "general_ledger", "account_ledger",
             "lender_statement", "purchase_register", "credit_card_statement", "profit_and_loss", "balance_sheet") \
        + V34_TYPES
    for f in inputs.manifest["files"]:
        if f["doc_type"] not in known:   # checked before any read
            raise ValueError(f"engine 1 has no record mapping for doc type {f['doc_type']!r}")
    for f in inputs.manifest["files"]:
        if f["doc_type"] in V34_TYPES:   # contract v34: the six remaining types of 04 §6.3
            rows.extend(_v34_rows(inputs, f, labels, no_flags))
            continue
        if f["doc_type"] == "account_ledger":
            rows.extend(_ledger_rows(inputs, f, labels, no_flags))
            continue
        if f["doc_type"] == "profit_and_loss":   # contract v30: one row per leaf line per printed month
            rows.extend(_pl_rows(inputs, f, labels, no_flags))
            continue
        if f["doc_type"] == "lender_statement":
            facility = facility_of(f)
            for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"):
                lab, d, amt = labels[r["record_id"]], r["date"], r["amount"]   # contract v9: the balance owed
                if lab.get("feeds", "yes") == "no":   # the v6 rule, as for every other file
                    continue
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "lender", d, f"M{d.year:04d}-{d.month:02d}",
                                "in" if amt >= 0 else "out", abs(amt), amt, r["balance"], "", ZERO, "", "n/a", "no",
                                no_flags, account_class=lab["account_class"], bank_account=f"facility:{facility}"))
            continue
        records = read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")
        running = _derived_opening(f, records)   # contract v28: None unless the statement prints no running balance
        if running is not None:                  # v29: the worked-out balance runs in (date, seq, record_id) order
            records = sorted(records, key=lambda r: (r["date"], r["seq"], r["record_id"]))
        # contract v29: a card statement's printed previous balance; refused only when the file builds rows (as v28)
        owed = _card_previous(f) if any(labels[r["record_id"]].get("feeds", "yes") != "no" for r in records) else None
        for r in records:
            lab = labels[r["record_id"]]
            if lab.get("feeds", "yes") == "no":   # contract v6: a file a person chose not to use
                continue
            if f["doc_type"] == "general_ledger":   # contract v6: the sign as printed
                d, amt = r["date"], r["amount"]
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "gl", d, f"M{d.year:04d}-{d.month:02d}",
                                "in" if amt >= 0 else "out", abs(amt), amt, r["balance"], "", ZERO, "", "n/a", "no",
                                no_flags, account_class=lab["account_class"]))
                continue
            if f["doc_type"] == "balance_sheet":   # contract v31: dated like a trial balance (v5), else left out
                if r["section"] not in BS_SECTIONS:
                    raise ValueError(f"balance-sheet record {r['record_id']} has section {r['section']!r}, not one of "
                                     f"{', '.join(BS_SECTIONS)}")
                if r["amount"] is None:
                    raise ValueError(f"balance-sheet record {r['record_id']} has no amount")
                if not lab["as_at"]:
                    continue
                d = date.fromisoformat(lab["as_at"])
                signed = r["amount"] if r["section"] == "assets" else -r["amount"]
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "bs", d, f"M{d.year:04d}-{d.month:02d}",
                                "in" if signed >= 0 else "out", abs(signed), signed, None, "", ZERO, "", "n/a", "no",
                                no_flags, account_class=lab["account_class"], section=r["section"]))
                continue
            if f["doc_type"] == "trial_balance":   # contract v5: dated by its confirmed "as at" date, else left out
                if not lab["as_at"]:
                    continue
                d = date.fromisoformat(lab["as_at"])
                signed = (r["credit"] or ZERO) - (r["debit"] or ZERO)
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "tb", d, f"M{d.year:04d}-{d.month:02d}",
                                "in" if signed >= 0 else "out", abs(signed), signed, None, "", ZERO, "", "n/a", "no",
                                no_flags, account_class=lab["account_class"]))
                continue
            d = r["date"]
            if f["doc_type"] == "bank_statement":
                amt = r["amount"]
                balance = r["balance"]
                if running is not None:            # contract v28: printed opening plus the lines, in seq order
                    running += amt
                    balance = running
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "bank", d, f"M{d.year:04d}-{d.month:02d}",
                                "out" if amt < 0 else "in", abs(amt), amt, balance,
                                "", ZERO, lab["party_key"], lab["category"], lab["hold"],
                                inputs.label_flags.get(lab["category"], no_flags), bank_account=_account(lab),
                                payee_kind=_payee_kind(lab), facility_type=_facility(inputs, lab),
                                facility_id=_facility_id(inputs, r["record_id"], lab),
                                segment=inputs.segments.get(lab["party_key"] or "", "no_segment")))
            elif f["doc_type"] == "credit_card_statement":   # contract v29: card spend counted when it is spent
                owed += r["amount"]                           # the balance owed, from the printed previous balance
                signed = -r["amount"]
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "card", d, f"M{d.year:04d}-{d.month:02d}",
                                "in" if signed >= 0 else "out", abs(signed), signed, owed,
                                "", ZERO, lab["party_key"], lab["category"], lab["hold"],
                                inputs.label_flags.get(lab["category"], no_flags),
                                bank_account=lab.get("bank_account") or "",   # card:<last4>; `main` is a bank account
                                payee_kind=_payee_kind(lab),
                                segment=inputs.segments.get(lab["party_key"] or "", "no_segment")))
            elif f["doc_type"] == "purchase_register":   # contract v10: exactly as a sales row, doc_type purchase
                if lab["category"] is None or lab["hold"] is None:
                    raise ValueError(f"purchase record {r['record_id']} has a label with no category or hold")
                if lab["hold"] == "yes":
                    continue
                amt = r["amount"]
                units = abs(sum((ln["qty"] for ln in r["lines"] if ln["qty"] is not None), ZERO))   # v18
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "purchase", d, f"M{d.year:04d}-{d.month:02d}",
                                "in" if amt >= 0 else "out", abs(amt), amt, None, r["invoice_no"], units,
                                lab["party_key"] or "", lab["category"], lab["hold"], no_flags))
            elif f["doc_type"] == "sales_register":
                if lab["hold"] == "yes":       # an invoice a person excluded from sales (CONTRACT.md §2.1, v3)
                    continue
                printed, cur = r["amount"], r.get("currency") or inputs.currency
                rate = printed_rate(inputs, f, cur)          # contract v32: only the rate this file prints
                if cur != inputs.currency and rate is None:  # never converted at any other rate: no row
                    continue
                amt = printed if rate is None else printed * rate
                if amt != amt.quantize(Decimal("1e-6")):      # contract v32: exact, never rounded to fit
                    raise ValueError(f"sales record {r['record_id']}: {printed} x {rate} has more than 6 decimal places")
                units = abs(sum((ln["qty"] for ln in (r["lines"] or []) if ln["qty"] is not None), ZERO))   # v18
                rows.append(Txn(r["record_id"], f["file_id"], r["seq"], "sales", d, f"M{d.year:04d}-{d.month:02d}",
                                "in" if printed >= 0 else "out", abs(amt), amt, None, r["invoice_no"], units,
                                lab["party_key"], lab["category"], lab["hold"], no_flags,
                                segment=inputs.segments.get(lab["party_key"] or "", "no_segment"),
                                currency=cur, original_amount=abs(printed)))
    rows = [replace(t, currency=t.currency or inputs.currency,                     # contract v32: every row
                    original_amount=t.amount if t.original_amount is None else t.original_amount) for t in rows]
    # gov and sefa rows have no date (v34 point 6); they sort first only inside this internal list, which no output
    # shows in this order (`record_tables` is sorted by file id, and these rows are in no formula's row set)
    rows.sort(key=lambda t: (t.date is not None, t.date or date.min, t.file_id, t.seq, t.record_id))
    return rows


def _v34_rows(inputs: EngineInputs, f: dict, labels: dict, no_flags: dict) -> list[Txn]:
    """Contract v34 §2.1: the rows of financial_statements, payment_register, payroll_register, ageing,
    government_tables and sefa. A record with no label row, or a malformed record, is refused with an error naming it;
    a record whose label says feeds = no builds no row (before any other check)."""
    dt = f["doc_type"]
    out = []
    for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"):
        rid = r["record_id"]
        lab = labels.get(rid)
        if lab is None:
            raise ValueError(f"{dt} record {rid} has no label row")
        if lab.get("feeds", "yes") == "no":
            continue

        def need(name: str) -> Any:
            if r.get(name) is None:
                raise ValueError(f"{dt} record {rid} has no {name}")
            return r[name]

        if dt == "financial_statements":
            if r["statement"] not in FS_STATEMENTS:
                raise ValueError(f"financial-statements record {rid} has statement {r['statement']!r}, not one of "
                                 f"{', '.join(FS_STATEMENTS)}")
            value, start, d = need("value"), need("period_start"), need("period_end")
            out.append(Txn(rid, f["file_id"], r["seq"], "fs", d, _month(d), "in" if value >= 0 else "out", abs(value),
                           value, None, "", ZERO, "", "n/a", "no", no_flags, section=r["statement"],
                           span_start=start.isoformat()))
        elif dt == "payment_register":
            amt, d = need("amount"), need("date")
            if amt < 0:
                raise ValueError(f"payment-register record {rid} has a negative amount {amt}")
            out.append(Txn(rid, f["file_id"], r["seq"], "payment", d, _month(d), "out", amt, -amt, None,
                           r["reference"] or "", ZERO, lab["party_key"] or "", _label_value(lab, "category", dt),
                           _label_value(lab, "hold", dt), inputs.label_flags.get(lab["category"], no_flags),
                           payee_kind=_payee_kind(lab)))
        elif dt == "payroll_register":
            gross, net = need("gross"), need("net")   # owner 2026-11-14: a missing net is refused (0 is valid)
            if gross < 0:                             # owner 2026-11-14: a negative gross is refused, never abs()
                raise ValueError(f"payroll-register record {rid} has a negative gross {gross}")
            if r["pay_date"] is None:          # no row; the period's payroll metrics are not measurable (no_pay_date)
                continue
            d = r["pay_date"]
            out.append(Txn(rid, f["file_id"], r["seq"], "payroll", d, _month(d), "out", gross, -gross, None, "", ZERO,
                           "", "n/a", "no", no_flags, net=net,
                           overtime=ZERO if r["overtime"] is None else r["overtime"],
                           employee_ref=r["employee_ref"] or ""))
        elif dt == "ageing":
            amt = need("amount")
            bands = inputs.age_bands.get(f["file_id"])
            if bands is None or r["bucket"] not in bands:
                raise ValueError(f"ageing record {rid}: inputs.age_bands has no entry for its bucket {r['bucket']!r}")
            if not lab["as_at"] or lab["account_class"] not in ("receivables", "payables"):
                continue                       # undated, or not marked receivable or payable: no row (A4a)
            if inputs.ageing_past_terms.get(rid) not in ("yes", "no", ""):   # contract v35 §2.2 point 4
                raise ValueError(f"ageing record {rid}: inputs.ageing_past_terms has no yes, no or empty entry for it")
            d = date.fromisoformat(lab["as_at"])
            out.append(Txn(rid, f["file_id"], r["seq"], "ageing", d, _month(d), "in" if amt >= 0 else "out", abs(amt),
                           amt, None, "", ZERO, lab["party_key"] or "", _label_value(lab, "category", dt),
                           _label_value(lab, "hold", dt), no_flags, account_class=lab["account_class"],
                           segment=inputs.segments.get(lab["party_key"] or "", "no_segment"),
                           age_band=bands[r["bucket"]], past_terms=inputs.ageing_past_terms[rid]))
        else:                                  # government_tables, sefa: records only
            amt = need("value" if dt == "government_tables" else "amount")
            out.append(Txn(rid, f["file_id"], r["seq"], ROW_DOC_TYPE[dt], None, None, "in" if amt >= 0 else "out",
                           abs(amt), amt, None, "", ZERO, "", "n/a", "no", no_flags))   # date, month null (point 6)
    return out


def _month(d: date) -> str:
    return f"M{d.year:04d}-{d.month:02d}"


def _label_value(lab: dict, name: str, dt: str) -> str:
    if lab.get(name) is None:
        raise ValueError(f"{dt} record {lab['record_id']} has a label with no {name}")
    return lab[name]


def record_tables(inputs: EngineInputs, rows: list[Txn]) -> list[dict[str, Any]]:
    """Contract v34 §7 `record_tables`: per frozen file (all 16 types), its row doc_type, the rows built and
    Σ signed_amount of those rows."""
    count: dict[str, int] = {}
    total: dict[str, Decimal] = {}
    kind: dict[str, str] = {}
    for t in rows:
        count[t.file_id] = count.get(t.file_id, 0) + 1
        total[t.file_id] = total.get(t.file_id, ZERO) + t.signed_amount
        kind.setdefault(t.file_id, t.doc_type)
    labels = None
    out = []
    for f in sorted(inputs.manifest["files"], key=lambda x: x["file_id"]):
        fid = f["file_id"]
        dt = kind.get(fid)
        if dt is None and f["doc_type"] == "account_ledger":   # no rows: a bank book is `bank`, else `ledger` (v6)
            if labels is None:
                labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
            recs = [r for r in read_records(inputs.fact_store_dir / "records" / f"{fid}.parquet")
                    if not r["is_composite"]]
            first = labels.get(recs[0]["record_id"]) if recs else None
            dt = "bank" if first is not None and first["account_class"] == "bank" else "ledger"
        elif dt is None:
            dt = ROW_DOC_TYPE[f["doc_type"]]
        out.append({"file_id": fid, "doc_type": dt, "rows": count.get(fid, 0),
                    "signed_total": fixed(total.get(fid, ZERO), 6)})
    return out


def printed_rate(inputs: EngineInputs, f: dict, currency: str) -> Decimal | None:
    """Contract v32 §2.1: the rate the file prints for `currency` into the job's currency; None for the job's own
    currency or when the file prints none."""
    conv = (f.get("controls") or {}).get("conversion") or {}
    rate = (conv.get("rates") or {}).get(currency) if conv.get("to") == inputs.currency else None
    return None if currency == inputs.currency or rate is None else Decimal(rate)


def currency_conversions(inputs: EngineInputs) -> tuple[list[dict], set[date]]:
    """Contract v32 §7 `currency_conversions`, and the dates of the records that built no row for want of a printed
    rate (§3: a period holding one is not measurable `no_printed_rate`)."""
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    out, unconverted = [], set()
    for f in inputs.manifest["files"]:
        if f["doc_type"] != "sales_register":
            continue
        by_cur: dict[str, list[dict]] = {}
        for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"):
            cur = r.get("currency") or inputs.currency
            if cur != inputs.currency:
                by_cur.setdefault(cur, []).append(r)
        for cur in sorted(by_cur):
            rate = printed_rate(inputs, f, cur)
            kept = [r for r in by_cur[cur] if labels[r["record_id"]]["hold"] != "yes"]
            fed = [r for r in kept if labels[r["record_id"]].get("feeds", "yes") != "no"]   # the records with rows
            if rate is None:
                unconverted |= {r["date"] for r in fed}
            out.append({"file_id": f["file_id"], "currency": cur,
                        "rate": None if rate is None else f["controls"]["conversion"]["rates"][cur],
                        "records": len(by_cur[cur]),
                        "original_total": fixed(sum((abs(r["amount"]) for r in kept), ZERO), 6),
                        "converted_total": None if rate is None else
                        fixed(sum((abs(r["amount"] * rate) for r in fed), ZERO), 6)})
    return sorted(out, key=lambda c: (c["file_id"], c["currency"])), unconverted


def _pl_rows(inputs: EngineInputs, f: dict, labels: dict, no_flags: dict) -> list[Txn]:
    """Contract v30: a P&L's rows, one per leaf line per printed month column (`inputs.pl_months`, shared code). A file
    that is not by month builds none; a blank month cell builds none. Income and other income keep the printed sign;
    cost of sales, expenses and other expenses are negated."""
    if f["file_id"] not in inputs.pl_months:
        raise ValueError(f"P&L {f['file_id']} has no entry in inputs.pl_months")
    months = inputs.pl_months[f["file_id"]]
    out = []
    for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"):
        lab = labels[r["record_id"]]
        if lab.get("feeds", "yes") == "no":
            continue
        if r["section"] not in PL_SECTIONS:
            raise ValueError(f"P&L record {r['record_id']} has section {r['section']!r}, not one of "
                             f"{', '.join(PL_SECTIONS)}")
        if months is None:
            continue
        values = r["period"] or []
        if len(values) != len(months):
            raise ValueError(f"P&L record {r['record_id']} has {len(values)} period values for {len(months)} "
                             f"printed months")
        for i, v in enumerate(values):
            if v is None:
                continue
            d = date.fromisoformat(months[i])
            signed = v if r["section"] in ("income", "other_income") else -v
            out.append(Txn(r["record_id"], f["file_id"], r["seq"], "pl", d, f"M{d.year:04d}-{d.month:02d}",
                           "in" if signed >= 0 else "out", abs(signed), signed, None, "", ZERO, "", "n/a", "no",
                           no_flags, section=r["section"]))
    return out


def _derived_opening(f: dict, records: list[dict]) -> Decimal | None:
    """Contract v28: a bank statement with any line that prints no balance starts its running balance from the printed
    opening balance (refused when there is none); None for every other file."""
    if f["doc_type"] != "bank_statement" or all(r["balance"] is not None for r in records):
        return None
    opening = (f.get("controls") or {}).get("opening_balance")
    if not isinstance(opening, str) or opening == "":
        raise ValueError(f"bank statement {f['file_id']} prints no running balance and no opening_balance")
    return Decimal(opening)


def _card_previous(f: dict) -> Decimal | None:
    """Contract v29: a card statement's printed `previous_balance` (refused when missing); None for other files."""
    if f["doc_type"] != "credit_card_statement":
        return None
    prev = (f.get("controls") or {}).get("previous_balance")
    if not isinstance(prev, str) or prev == "":
        raise ValueError(f"card statement {f['file_id']} prints no previous_balance")
    return Decimal(prev)


def derived_balance_files(inputs: EngineInputs) -> list[str]:
    """Contract v28 §7: the bank-statement files whose rows got the worked-out balance (a file nobody uses has none)."""
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    out = []
    for f in inputs.manifest["files"]:
        if f["doc_type"] != "bank_statement":
            continue
        records = read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")
        feeding = [r for r in records if labels[r["record_id"]].get("feeds", "yes") != "no"]
        if feeding and _derived_opening(f, records) is not None:
            out.append(f["file_id"])
    return sorted(out)


def _end_of_or_none(rows: list[Txn], d: date) -> Decimal | None:
    """The end-of-day balance of `_end_of`, None when the row it reads prints no balance."""
    before = [r for r in rows if r.date <= d]
    if before:
        return before[-1].balance
    return None if rows[0].balance is None else rows[0].balance - rows[0].signed_amount


def facility_of(f: dict) -> str:
    """Contract v9: a lender statement's facility is its printed `facility_ref`; it must also print its date."""
    ref, when = (f.get("controls") or {}).get("facility_ref"), (f.get("controls") or {}).get("statement_date")
    if not isinstance(ref, str) or ref == "":
        raise ValueError(f"lender statement {f['file_id']} has no facility_ref")
    if not isinstance(when, str) or not when:
        raise ValueError(f"lender statement {f['file_id']} has no statement_date")
    date.fromisoformat(when)
    return ref


def _account(lab: dict) -> str:
    """Contract v7: a bank row's account group; a labels file without `bank_account` reads as `main`."""
    return lab.get("bank_account") or "main"


def _ledger_rows(inputs: EngineInputs, f: dict, labels: dict, no_flags: dict) -> list[Txn]:
    """Contract v6: an account ledger's rows. A bank-class ledger (a bank book) is a bank record: money in is a debit,
    and its balance is the running money balance from the printed opening (negated when printed on the Cr side). Any
    other ledger keeps its printed side. Composite "(as per details)" vouchers are skipped; their parts carry money."""
    recs = sorted(read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"), key=lambda r: r["seq"])
    recs = [r for r in recs if not r["is_composite"] and labels[r["record_id"]].get("feeds", "yes") != "no"]
    if not recs:
        return []
    c = f.get("controls") or {}
    side = c.get("balance_side_positive")
    if side not in ("Dr", "Cr") or "opening_balance" not in c:
        raise ValueError(f"account ledger {f['file_id']} has no printed opening balance or Dr/Cr side")
    opening = Decimal(c["opening_balance"])
    out = []
    bank = labels[recs[0]["record_id"]]["account_class"] == "bank"
    running = (opening if side == "Dr" else -opening) if bank else opening
    s = Decimal(1) if side == "Dr" else Decimal(-1)
    for r in recs:
        lab = labels[r["record_id"]]
        d = r["date"]
        move = (r["debit"] or ZERO) - (r["credit"] or ZERO)
        signed = move if bank else s * move
        running += signed
        if bank:
            out.append(Txn(r["record_id"], f["file_id"], r["seq"], "bank", d, f"M{d.year:04d}-{d.month:02d}",
                           "in" if signed >= 0 else "out", abs(signed), signed, running, "", ZERO, lab["party_key"],
                           lab["category"], lab["hold"], inputs.label_flags.get(lab["category"], no_flags),
                           account_class="bank", bank_account=_account(lab),
                           payee_kind=_payee_kind(lab), facility_type=_facility(inputs, lab),
                                facility_id=_facility_id(inputs, r["record_id"], lab),
                                segment=inputs.segments.get(lab["party_key"] or "", "no_segment")))
        else:
            out.append(Txn(r["record_id"], f["file_id"], r["seq"], "ledger", d, f"M{d.year:04d}-{d.month:02d}",
                           "in" if signed >= 0 else "out", abs(signed), signed, running, "", ZERO, "", "n/a", "no",
                           no_flags, account_class=lab["account_class"]))
    return out


# ---------------------------------------------------------------- conditions

def holds(row: Txn, cond: dict[str, Any]) -> bool:
    op = cond["op"]
    if op == "and":
        return all(holds(row, c) for c in cond["args"])
    if op == "or":
        return any(holds(row, c) for c in cond["args"])
    if op == "not":
        return not holds(row, cond["arg"])
    value = row.field(cond["field"])
    if op == "eq":
        return value == cond["value"]
    if op == "ne":
        return value != cond["value"]
    if op == "in":
        return value in cond["values"]
    raise ValueError(f"unknown condition {op!r}")


def _mentions(cond: dict[str, Any], name: str) -> bool:
    """Whether a condition compares the field `name` anywhere."""
    if cond["op"] in ("and", "or"):
        return any(_mentions(c, name) for c in cond["args"])
    if cond["op"] == "not":
        return _mentions(cond["arg"], name)
    return cond.get("field") == name


def _values_of(cond: dict[str, Any], name: str) -> list[str]:
    """Contract v34 `bucket_unmapped`: every band value the condition can tell apart for the field `name` (each string
    it names, and one it does not name), so a row with no band is one the formula "would read" when the condition
    holds for any of them."""
    out: set[str] = set()

    def walk(c: dict[str, Any]) -> None:
        if c["op"] in ("and", "or"):
            for x in c["args"]:
                walk(x)
        elif c["op"] == "not":
            walk(c["arg"])
        elif c.get("field") == name:
            out.update([c["value"]] if "value" in c else c["values"])
    walk(cond)
    other = "\x00other band"
    return sorted(v for v in out if v != "") + [other]


# ---------------------------------------------------------------- the evaluator

class Engine:
    def __init__(self, inputs: EngineInputs) -> None:
        self.inputs = inputs
        self.reg = inputs.registry
        self.record_rows = build_txn(inputs)   # contract v34: every row built, for `record_tables`
        self.rows = [r for r in self.record_rows if r.doc_type not in NO_FORMULA_TYPES]   # v34: formula rows
        self.conversions, self.unconverted_dates = currency_conversions(inputs)   # contract v32
        self.settled: dict[str, list] = {}   # contract v13: what each match settled on each invoice
        self.matching = match_receipts(self.rows, inputs.matching, inputs.all_range, inputs.accepted_matches,
                                       inputs.pinned_matches, settled=self.settled)
        self.dates = [r.date for r in self.rows]
        self.tb_dates: dict[str, set[date]] = {}   # file id -> the "as at" date(s) of its rows (contract v5)
        lab_rows = pq.read_table(inputs.labels_path).to_pylist()
        fed: dict[str, bool] = {}
        for lab in lab_rows:                        # v6: a file whose rows all say feeds = no covers nothing
            fed[lab["file_id"]] = fed.get(lab["file_id"], False) or lab.get("feeds", "yes") != "no"
        self.unfed_files = {fid for fid, any_fed in fed.items() if not any_fed}
        self.bank_ledgers: set[str] = set()         # bank-class account ledgers: bank records (v6)
        self.bs_dates: dict[str, set[date]] = {}   # file id -> the "as at" date(s) of its rows (contract v31)
        for r in self.rows:
            if r.doc_type == "tb":
                self.tb_dates.setdefault(r.file_id, set()).add(r.date)
            if r.doc_type == "bs":
                self.bs_dates.setdefault(r.file_id, set()).add(r.date)
        types = {f["file_id"]: f["doc_type"] for f in inputs.manifest["files"]}
        self.bank_ledgers = {r.file_id for r in self.rows if r.doc_type == "bank" and types[r.file_id] == "account_ledger"}
        self.cache: dict[tuple, Res] = {}
        self.has_ageing = any(r.doc_type == "ageing" for r in self.rows)   # contract v35 §2.2 point 5
        self.bounds = {p: inputs.period_range(p) for p in inputs.periods + inputs.table_periods}

    # -- periods --
    def range_of(self, period: str) -> tuple[date, date]:
        if period not in self.bounds:
            self.bounds[period] = resolve(self.inputs.calendar, period, self.inputs.all_range)
        return self.bounds[period]

    def previous(self, period: str) -> str | None:
        if period == "ALL":
            return None
        cal = self.inputs.calendar
        if period.startswith("M"):                                       # v39: the calendar month before
            y, mo = int(period[1:5]), int(period[6:8])
            prev = f"M{y - (mo == 1):04d}-{12 if mo == 1 else mo - 1:02d}"
        elif "Q" in period:
            fy, q = period.split("Q")
            prev = f"{fy}Q{int(q) - 1}" if int(q) > 1 else f"{self._prev_fy(fy)}Q4"
        else:
            prev = self._prev_fy(period)
        start, _ = resolve(cal, prev)
        return prev if start >= self.inputs.all_range[0] else None

    def _prev_fy(self, fy: str) -> str:
        if self.inputs.calendar.country == "IN":
            a = int(fy[2:4]) - 1
            return f"FY{a % 100:02d}-{(a + 1) % 100:02d}"
        return f"FY{int(fy[2:]) - 1}"

    def in_period(self, period: str) -> list[Txn]:
        start, end = self.range_of(period)
        lo = bisect.bisect_left(self.dates, start)
        hi = bisect.bisect_right(self.dates, end)
        fy = self.is_fiscal_year(period)
        # contract v34: a `fs` row counts only in the fiscal year its span is exactly (a balance sheet: the fiscal
        # year whose last day is its date); in every other period it counts in nothing.
        # contract v35 §2.2 point 3: an `ageing` row counts only in a period whose last day is its date
        return [r for r in self.rows[lo:hi]
                if (r.doc_type != "fs" or (fy and r.date == end
                                           and (r.section == "balance_sheet" or r.span_start == start.isoformat())))
                and (r.doc_type != "ageing" or r.date == end)]

    @staticmethod
    def is_fiscal_year(period: str) -> bool:
        """A fiscal-year period id (`FY2025`, `FY24-25`): not `ALL`, not a quarter, not a month."""
        return period.startswith("FY") and "Q" not in period

    def sources_ok(self, metric: MetricDef, period: str) -> bool:
        return self.source_reason(metric, period) is None

    def source_reason(self, metric: MetricDef, period: str) -> str | None:
        """None when M's sources cover P, else the not_measurable reason (§3 sources_required; v30, v31)."""
        start, end = self.range_of(period)
        if "sales_register" in metric.sources_required and any(start <= d <= end for d in self.unconverted_dates):
            return "no_printed_rate"                # contract v32: before coverage; never another rate
        if "payroll_register" in metric.sources_required and any(
                self._no_pay_date(f, start, end) for f in self.inputs.manifest["files"]):
            return "no_pay_date"                    # contract v34 point 4: decided before coverage
        for kind in metric.sources_required:
            if kind == "financial_statements" and not self.is_fiscal_year(period):
                return "annual_figure_only"         # contract v34: whole fiscal years only
            if kind == "profit_and_loss":           # contract v30
                used = [f for f in self.inputs.manifest["files"]
                        if f["doc_type"] == kind and f["file_id"] not in self.unfed_files]
                if not any(self._covers(f, start, end) for f in used):
                    return ("pl_not_by_month" if any(self.inputs.pl_months[f["file_id"]] is None for f in used)
                            else "source_missing")
                seen: set[str] = set()
                for f in used:
                    inside = {m for m in (self.inputs.pl_months[f["file_id"]] or [])
                              if start <= date.fromisoformat(m) <= end}
                    if inside & seen:
                        return "more_than_one_pl"
                    seen |= inside
                continue
            if kind == "balance_sheet":             # contract v31
                dated = [fid for fid, ds in self.bs_dates.items() if any(start <= d <= end for d in ds)]
                if not dated:
                    return "source_missing"
                if len(dated) > 1:
                    return "more_than_one_balance_sheet"
                continue
            if kind == "lender_statement":         # contract v9: every facility must be covered (v26: or its ledger)
                sources = self.debt_sources_at(start, end)
                if not sources or any(s["source"] == "none" for s in sources):
                    return "source_missing"
                continue
            if not any(self._kind(f) == kind and self._covers(f, start, end) for f in self.inputs.manifest["files"]):
                return "source_missing"
        return None

    def _no_pay_date(self, f: dict, start: date, end: date) -> bool:
        """Contract v34: a used payroll register holding a record with no pay_date, whose period overlaps P (a file
        with no pay date at all has no period: every period)."""
        if f["doc_type"] != "payroll_register" or f["file_id"] in self.unfed_files:
            return False
        if not hasattr(self, "_undated_payroll"):
            labels = {r["record_id"]: r for r in pq.read_table(self.inputs.labels_path).to_pylist()}
            self._undated_payroll = {
                g["file_id"] for g in self.inputs.manifest["files"] if g["doc_type"] == "payroll_register"
                and any(r["pay_date"] is None and labels[r["record_id"]].get("feeds", "yes") != "no"
                        for r in read_records(self.inputs.fact_store_dir / "records" / f"{g['file_id']}.parquet"))}
        if f["file_id"] not in self._undated_payroll:
            return False
        if not f["period_start"]:
            return True
        return date.fromisoformat(f["period_start"]) <= end and date.fromisoformat(f["period_end"]) >= start

    # -- contract v26: a linked loan ledger that ties stands in for a lender statement --
    @staticmethod
    def _end_of(rows: list[Txn], d: date) -> Decimal:
        """The balance at the end of day d: the last row dated <= d, else the first row's opening."""
        before = [r for r in rows if r.date <= d]
        return before[-1].balance if before else rows[0].balance - rows[0].signed_amount

    def _statement_rows(self, ref: str) -> list[Txn]:
        files = {f["file_id"] for f in self.inputs.manifest["files"]
                 if f["doc_type"] == "lender_statement" and facility_of(f) == ref}
        return sorted((t for t in self.rows if t.doc_type == "lender" and t.file_id in files),
                      key=lambda t: (t.date, t.seq, t.record_id))

    def ledger_tie(self, ref: str) -> dict[str, Any] | None:
        """Contract v26 §3: does the facility's linked ledger tie to its statements? None when it has no link."""
        if not hasattr(self, "_ties"):
            self._ties = {}
        if ref in self._ties:
            return self._ties[ref]
        files = self.inputs.loan_links["by_facility"].get(ref)
        tie = None
        if files:
            spans = [(date.fromisoformat(f["period_start"]), date.fromisoformat(f["period_end"]))
                     for f in self.inputs.manifest["files"] if f["file_id"] in files and f["period_start"]]
            led = sorted((t for t in self.rows if t.doc_type == "ledger" and t.file_id in files),
                         key=lambda t: (t.date, t.seq, t.record_id))
            stm = self._statement_rows(ref)
            days = sorted({t.date for t in stm if any(a <= t.date <= b for a, b in spans)})
            first = None
            if not led and days:                    # contract v26 §9 item 30 (1): no ledger rows -> no balance
                first = {"date": days[0].isoformat(), "statement": fixed(self._end_of(stm, days[0]), 6), "ledger": None}
            if led:
                for d in days:
                    s_bal, l_bal = self._end_of(stm, d), self._end_of(led, d)
                    if s_bal != l_bal:
                        first = {"date": d.isoformat(), "statement": fixed(s_bal, 6), "ledger": fixed(l_bal, 6)}
                        break
            tie = {"facility_ref": ref, "file_ids": sorted(files), "tied": bool(days) and bool(led) and first is None,
                   "dates_checked": len(days), "first_difference": first, "_rows": led}
        self._ties[ref] = tie
        return tie

    def debt_sources_at(self, start: date, end: date) -> list[dict[str, Any]]:
        """Contract v26 §7 `debt_sources` for one period: per facility, where its balance owed at `end` comes from."""
        files = [f for f in self.inputs.manifest["files"] if f["doc_type"] == "lender_statement"]
        out = []
        for ref in sorted({facility_of(f) for f in files}):
            covering = sorted(f["file_id"] for f in files if facility_of(f) == ref and self._covers(f, start, end))
            if covering:
                out.append({"facility_ref": ref, "source": "statement", "file_ids": covering})
                continue
            tie = self.ledger_tie(ref)
            led = [] if not (tie and tie["tied"]) else sorted(
                f["file_id"] for f in self.inputs.manifest["files"] if f["file_id"] in tie["file_ids"]
                and f["file_id"] not in self.unfed_files and f["period_start"]
                and date.fromisoformat(f["period_start"]) <= end <= date.fromisoformat(f["period_end"]))
            out.append({"facility_ref": ref, "source": "ledger" if led else "none", "file_ids": led})
        return out

    def _kind(self, f: dict) -> str:
        """Contract v6: a bank-class account ledger counts as a bank statement source (it is a bank record)."""
        return "bank_statement" if f["file_id"] in self.bank_ledgers else f["doc_type"]

    def _covers(self, f: dict, start: date, end: date) -> bool:
        if f["file_id"] in self.unfed_files:
            return False                            # contract v6: a file whose rows all say feeds = no covers nothing
        if f["doc_type"] == "trial_balance":   # contract v5: by its confirmed "as at" date; undated covers nothing
            return any(start <= d <= end for d in self.tb_dates.get(f["file_id"], ()))
        if f["doc_type"] == "balance_sheet":   # contract v31: as a trial balance
            return any(start <= d <= end for d in self.bs_dates.get(f["file_id"], ()))
        if f["doc_type"] == "ageing":          # contract v35 §2.2 point 3: a row dated on the period's last day
            return any(r.date == end for r in self.rows if r.file_id == f["file_id"])
        if f["doc_type"] == "profit_and_loss":   # contract v30: from its first month's first day to its last month's end
            months = self.inputs.pl_months.get(f["file_id"])
            if not months:
                return False
            ends = sorted(date.fromisoformat(m) for m in months)
            return ends[0].replace(day=1) <= end and ends[-1] >= start
        if not f["period_start"]:
            return False
        if f["doc_type"] == "lender_statement":     # contract v9: runs through the period's last day
            return date.fromisoformat(f["period_start"]) <= end <= date.fromisoformat(f["controls"]["statement_date"])
        return date.fromisoformat(f["period_start"]) <= end and date.fromisoformat(f["period_end"]) >= start

    def _covers_every_month(self, kind: str, start: date, end: date) -> bool:
        """Every calendar month of [start, end] is covered: for a P&L, a used file lists that month; for other kinds,
        a used file's dates reach into it."""
        used = [f for f in self.inputs.manifest["files"]
                if self._kind(f) == kind and f["file_id"] not in self.unfed_files]
        listed = {m for f in used if kind == "profit_and_loss" for m in (self.inputs.pl_months.get(f["file_id"]) or [])}
        first = start.replace(day=1)
        while first <= end:
            nxt = (first + timedelta(days=32)).replace(day=1)
            last = nxt - timedelta(days=1)
            if kind == "profit_and_loss":
                if last.isoformat() not in listed:
                    return False
            elif not any(f["period_start"] and date.fromisoformat(f["period_start"]) <= last
                         and date.fromisoformat(f["period_end"]) >= first for f in used):
                return False
            first = nxt
        return True

    # -- metrics --
    def metric(self, mid: str, period: str, group: tuple[str, str] | None = None) -> Res:
        key = (mid, period, group)
        if key in self.cache:
            return self.cache[key]
        m = self.reg.metrics[mid]
        reason = self.source_reason(m, period)
        if reason is None:
            reason = self._metric_ageing_reason(m.ast, period, group)   # contract v35 §2.2 point 5
        if reason is None:
            reason = self._metric_printed_total_reason(m.ast, period)   # contract v36 §2.3 point 3
        if reason is not None:
            res = _nm(reason)
        else:
            raw = self.eval(m.ast, period, group)
            res = Res(Decimal(fixed(raw.value, m.scale)), None, raw.recs) if raw.ok else Res(None, raw.reason)
        self.cache[key] = res
        return res

    def eval(self, node: dict[str, Any], period: str, group: tuple[str, str] | None) -> Res:
        op = node["op"]
        if op == "num":
            return Res(Decimal(node["value"]))
        if op == "metric":
            target = period
            if node["period"] == "PREV":
                target = self.previous(period)
                if target is None:
                    return _nm("no_previous_period")
            res = self.metric(node["id"], target, group)
            return res if res.ok else _nm("depends_not_measurable")
        if op == "agg":
            return self.agg(node, period, group)
        if op in ("add", "sub", "mul", "div"):
            a, b = (self.eval(x, period, group) for x in node["args"])
            if not (a.ok and b.ok):
                return _nm("depends_not_measurable")
            recs = a.recs | b.recs
            if op == "add":
                return Res(a.value + b.value, None, recs)
            if op == "sub":
                return Res(a.value - b.value, None, recs)
            if op == "mul":
                return Res(a.value * b.value, None, recs)
            if b.value == 0:
                return _nm("division_by_zero")
            return Res(div_half_even(a.value, b.value), None, recs)
        if op == "func":
            fn = node["fn"]
            if fn == "whole_period_days":   # v37: part-period records -> not measurable
                start, end = self.range_of(period)
                if not self._covers_every_month(node["kind"], start, end):
                    return _nm("part_period")
                return Res(Decimal((end - start).days + 1), None, frozenset())
            if fn == "if_present":
                first = self.eval(node["args"][0], period, group)
                return first if first.ok else self.eval(node["args"][1], period, group)
            if fn == "balance_owed":                   # contract v26: each facility's statement, else its tied ledger
                if group is not None:
                    raise ValueError("balance_owed is not allowed under a group filter")
                start, end = self.range_of(period)
                total, used = ZERO, set()
                for src in self.debt_sources_at(start, end):
                    if src["source"] == "none":
                        return _nm("source_missing")
                    rows = self._statement_rows(src["facility_ref"]) if src["source"] == "statement" \
                        else self.ledger_tie(src["facility_ref"])["_rows"]
                    if not rows:
                        return _nm("no_records")
                    total += self._end_of(rows, end)
                    before = [r for r in rows if r.date <= end]
                    used.add((before[-1] if before else rows[0]).record_id)
                return Res(total, None, frozenset(used))
            if fn in ("material_value", "material_quantity", "shipped_units"):   # contract v25: the main raw material
                if group is not None:
                    raise ValueError(f"{fn} is not allowed under a group filter")
                start, end = self.range_of(period)
                if fn == "shipped_units":
                    lines, recs = [], set()
                    for t, rec in self._invoices(period):
                        for ln in rec.get("lines") or []:
                            if ln["qty"] is not None:
                                lines.append(ln)
                                recs.add(t.record_id)
                    if not lines:
                        return _nm("no_records")
                    unit_ids = {self._unit(ln) for ln in lines}
                    if len(unit_ids) != 1 or None in unit_ids:
                        return _nm("sales_units_mixed")
                    return Res(sum((ln["qty"] for ln in lines), ZERO), None, frozenset(recs))
                mm = self.inputs.main_material
                if mm is None:
                    return _nm("no_main_material")
                if not hasattr(self, "_purchase_recs"):
                    self._purchase_recs = {r["record_id"]: r for f in self.inputs.manifest["files"]
                                           if f["doc_type"] == "purchase_register"
                                           for r in read_records(self.inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")}
                text = (mm["line_text"] or "").lower()
                q, v, recs = ZERO, ZERO, set()
                for t in self.rows:
                    if (t.doc_type != "purchase" or t.direction != "in" or not start <= t.date <= end
                            or t.party_key not in mm["suppliers"]):
                        continue
                    for ln in self._purchase_recs[t.record_id].get("lines") or []:
                        if (ln["qty"] is None or ln["value"] is None or self._unit(ln) != mm["unit"]
                                or (text and text not in (ln.get("description") or "").lower())):
                            continue
                        q, v = q + ln["qty"], v + ln["value"]
                        recs.add(t.record_id)
                if not recs:
                    return _nm("no_records")
                return Res(v if fn == "material_value" else q, None, frozenset(recs))
            if fn == "fixed_monthly":                  # contract v22: recurring payments, an average month
                if group is not None:
                    raise ValueError("fixed_monthly is not allowed under a group filter")
                start, end = self.range_of(period)
                months = _months_back(end, 6)
                if start > date(months[0][0], months[0][1], 1):
                    return _nm("period_too_short")
                lenders = {sch["party_key"] for sch in self.inputs.schedules}
                skip = {"own_transfer_out", "loan_principal_repaid", "interest_paid", "financing_in"}
                totals: dict[str, dict[tuple[int, int], Decimal]] = {}
                rows_of: dict[str, list[str]] = {}
                for t in self.rows:
                    ym = (t.date.year, t.date.month)
                    if (t.doc_type == "bank" and t.direction == "out" and t.party_key and t.category not in skip
                            and t.party_key not in lenders and ym in months):
                        totals.setdefault(t.party_key, {})[ym] = totals.get(t.party_key, {}).get(ym, ZERO) + t.amount
                        rows_of.setdefault(t.party_key, []).append(t.record_id)
                total, used = ZERO, set()
                for pk, by_month in totals.items():
                    six = [by_month.get(ym, ZERO) for ym in months]
                    ordered = sorted(six)
                    med = (ordered[2] + ordered[3]) / 2
                    ok = sum(1 for v in six if v > 0 and abs(v - med) * 20 <= med)
                    if med > 0 and ok >= 5:
                        total += sum(six, ZERO)
                        used |= set(rows_of[pk])
                return Res(div_half_even(total, Decimal(6), 6), None, frozenset(used))
            if fn == "unused_limits":                  # contract v21: facility limits not drawn, by lender statement
                if group is not None:
                    raise ValueError("unused_limits is not allowed under a group filter")
                start, end = self.range_of(period)
                total, used = ZERO, set()
                for row in self.facility_limit_rows(start, end):
                    if row["status"] == "used":
                        total += Decimal(row["limit"]) - row["_drawn"]
                        used |= row["_recs"]
                return Res(total, None, frozenset(used))
            if fn == "printed_total":                  # contract v36 §2.3: an audited statement's printed total
                return self.printed_total(node["control"], period)
            if fn == "days_in_period":                 # contract v16: the period's days, both ends included
                start, end = self.range_of(period)
                return Res(Decimal((end - start).days + 1), None, frozenset())
            if fn == "owner_formula":                  # contract v14: the client's own P/L formula (a fact)
                of = self.inputs.owner_formula
                why = {"none": "no_owner_formula", "two": "two_owner_formulas", "invalid": "owner_formula_invalid"}
                if of["state"] != "ok":
                    return _nm(why[of["state"]])
                if of["periods"] and period not in of["periods"]:
                    return _nm("out_of_scope")
                return self.eval(of["ast"], period, group)
            if fn == "sum_full_years":                 # contract v12: all years combined, full years only
                if group is not None:
                    raise ValueError("sum_full_years is not allowed under a group filter")
                if period != "ALL":
                    return _nm("combined_period_only")
                arg = node["args"][0]
                if arg.get("key") is not None or arg.get("period") is not None:
                    raise ValueError("sum_full_years takes a plain metric(id), with no key and no period")
                mid = arg["id"]
                years = self.inputs.full_years.get(mid, [])
                if not years:
                    return _nm("no_full_year")
                total, recs = ZERO, frozenset()
                for fy in years:
                    r = self.metric(mid, fy)
                    if not r.ok:
                        return _nm("depends_not_measurable")
                    total, recs = total + r.value, recs | r.recs
                return Res(total, None, recs)
            args = [self.eval(x, period, group) for x in node["args"]]
            if not all(a.ok for a in args):
                return _nm("depends_not_measurable")
            recs = frozenset().union(*(a.recs for a in args))
            vals = [a.value for a in args]
            if fn in ("ratio", "cover_ratio"):
                if vals[1] <= 0:
                    return _nm("base_not_positive")
                if fn == "cover_ratio" and vals[0] < 0:     # contract v11: a cover ratio is never negative
                    return _nm("numerator_negative")
                return Res(div_half_even(vals[0], vals[1]), None, recs)
            if fn == "abs":
                return Res(abs(vals[0]), None, recs)
            if fn == "min":
                return Res(min(vals), None, recs)
            if fn == "max":
                return Res(max(vals), None, recs)
        raise ValueError(f"unknown formula node {op!r}")

    def agg(self, node: dict[str, Any], period: str, group: tuple[str, str] | None) -> Res:
        fn, where = node["fn"], node["where"]
        if fn in ("opening_balance", "closing_balance"):
            if group is not None:
                raise ValueError("balance aggregates are not allowed under a group filter")
            start, end = self.range_of(period)
            s = [r for r in self.rows if holds(r, where)]
            if not s:
                return _nm("no_records")
            if fn == "closing_balance" and not any(r.date <= end for r in s):
                return _nm("no_records")
            groups: dict[str, list[Txn]] = {}   # contract v7: each bank account's own balance, then added
            for r in s:
                groups.setdefault(r.bank_account or "main", []).append(r)
            total, used = ZERO, set()
            for _, g in sorted(groups.items()):
                g.sort(key=lambda r: (r.date, r.seq, r.record_id))
                if fn == "opening_balance":      # v7: the balance just before the period's first line, if any
                    inside = [r for r in g if start <= r.date <= end]
                    if inside:
                        if inside[0].balance is None:
                            return Res(None, None, frozenset())
                        total += inside[0].balance - inside[0].signed_amount
                        used.add(inside[0].record_id)
                        continue
                cut = [r for r in g if (r.date < start if fn == "opening_balance" else r.date <= end)]
                if cut:
                    if cut[-1].balance is None:
                        return Res(None, None, frozenset())
                    total += cut[-1].balance
                    used.add(cut[-1].record_id)
                else:                            # the group's balance before its first line
                    if g[0].balance is None:
                        return Res(None, None, frozenset())
                    total += g[0].balance - g[0].signed_amount
                    used.add(g[0].record_id)
            return Res(total, None, frozenset(used))
        if fn in ("new_party_sum", "new_party_count"):   # contract v38: first payment to a party in w days
            if group is not None:
                raise ValueError(f"{fn} is not allowed under a group filter")
            start, end = self.range_of(period)
            new = [r for r in self.new_parties(where, node["n"]) if start <= r.date <= end]
            used = frozenset(r.record_id for r in new)
            if fn == "new_party_count":
                return Res(Decimal(len(new)), None, used)
            return Res(sum((r.amount for r in new), ZERO), None, used)
        if fn in ("repeat_sum", "repeat_count"):     # contract v15: possible repeats (11 §3.6 spec D-1)
            if group is not None:
                raise ValueError(f"{fn} is not allowed under a group filter")
            start, end = self.range_of(period)
            reps = [r for r, _ in self.repeats(where, node["n"]) if start <= r.date <= end]
            used = frozenset(r.record_id for r in reps)
            if fn == "repeat_count":
                return Res(Decimal(len(reps)), None, used)
            return Res(sum((r.amount for r in reps), ZERO), None, used)
        for reason in AGEING_REASONS:   # contract v34/v35 (normally already decided for the metric, §2.2 point 5)
            if self._ageing_reason(reason, where, period, group):
                return _nm(reason)
        base = [r for r in self.in_period(period)
                if holds(r, where) and (group is None or r.field(group[0]) == group[1])]
        recs = frozenset(r.record_id for r in base)
        if fn == "days_to_pay":                       # contract v13: weighted by what each match settled (v16: per group too)
            invoice_date = {r.record_id: r.date for r in self.rows if r.doc_type == "sales"}
            num, den, used = ZERO, ZERO, set()
            for r in base:
                for iid, w in self.settled.get(r.record_id, []):
                    num += Decimal((r.date - invoice_date[iid]).days) * w
                    den += w
                    used.add(r.record_id)
            if not used or den == 0:
                return _nm("no_records")
            return Res(div_half_even(num, den), None, frozenset(used))
        if fn == "sum":
            return Res(sum((r.amount for r in base), ZERO), None, recs)
        if fn in ("round_sum", "round_count"):   # contract v38: amounts that are an exact multiple of the step
            from pg.compute.formula import ROUND_STEP
            if node["n"] == "currency" and self.inputs.currency not in ROUND_STEP:
                return _nm("no_round_step")
            step = Decimal(ROUND_STEP[self.inputs.currency] if node["n"] == "currency" else node["n"])
            hits = [r for r in base if step > 0 and r.amount >= step and r.amount % step == 0]
            used = frozenset(r.record_id for r in hits)
            if fn == "round_count":
                return Res(Decimal(len(hits)), None, used)
            return Res(sum((r.amount for r in hits), ZERO), None, used)
        if fn == "net_sum_present":    # v37: a missing section is not measurable, never zero
            return Res(sum((r.signed_amount for r in base), ZERO), None, recs) if base else _nm("no_records")
        if fn == "net_sum_at_end":     # v37: only rows dated on the period's last day
            end = self.range_of(period)[1]
            if any(r.doc_type == "bs" and r.date == end and r.account_class in ("unclassified", "n/a")
                   for r in self.in_period(period)):
                return _nm("unclassified_lines")
            last = [r for r in base if r.date == end]
            if not last:
                return _nm("no_records")
            return Res(sum((r.signed_amount for r in last), ZERO), None, frozenset(r.record_id for r in last))
        if fn == "count":
            return Res(Decimal(len(base)), None, recs)
        if fn == "count_distinct":
            return Res(Decimal(len({r.field(node["field"]) for r in base})), None, recs)
        if fn == "sum_of":
            return Res(sum((getattr(r, node["field"]) for r in base), ZERO), None, recs)
        if fn == "top_sum":
            groups: dict[str, Decimal] = {}
            for r in base:
                k = r.field(node["field"])
                groups[k] = groups.get(k, ZERO) + r.amount
            top = sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))[: node["n"]]
            return Res(sum((v for _, v in top), ZERO), None, recs)
        if fn == "top_net_sum":   # v4: signed amounts, so credit notes reduce their customer's sum (CONTRACT §3)
            groups = {}
            for r in base:
                k = r.field(node["field"])
                groups[k] = groups.get(k, ZERO) + r.signed_amount
            top = sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))[: node["n"]]
            return Res(sum((v for _, v in top), ZERO), None, recs)
        raise ValueError(f"unknown aggregate {fn!r}")

    def _ageing_reason(self, reason: str, where: dict[str, Any], period: str, group: tuple[str, str] | None) -> bool:
        """Whether one aggregate (condition `where`, under the group filter) meets `reason` in the period:
        v34 `bucket_unmapped`, v35 `terms_unclear` and `more_than_one_ageing` (§2.2 points 3 and 4)."""
        in_group = [r for r in self.in_period(period) if group is None or r.field(group[0]) == group[1]]
        if reason == "bucket_unmapped":   # an ageing row it would read whose bucket maps to no band
            if not _mentions(where, "age_band"):
                return False
            values = _values_of(where, "age_band")
            return any(r.doc_type == "ageing" and r.age_band == ""
                       and any(holds(replace(r, age_band=v), where) for v in values) for r in in_group)
        if reason == "terms_unclear":     # an ageing row it would read under yes or under no, marked ""
            if not _mentions(where, "past_terms"):
                return False
            return any(r.doc_type == "ageing" and r.past_terms == ""
                       and any(holds(replace(r, past_terms=v), where) for v in ("yes", "no")) for r in in_group)
        # more_than_one_ageing: two ageing lists are never added together
        return len({r.file_id for r in in_group if r.doc_type == "ageing" and holds(r, where)}) > 1

    def printed_total(self, control: str, period: str) -> Res:
        """Contract v36 §2.3 point 3: the one file's printed total at P's last day, exact and signed as printed; it
        reads and adds no record-table rows (point 4)."""
        if not self.is_fiscal_year(period):
            return _nm("annual_figure_only")
        _, end = self.range_of(period)
        files = self.inputs.fs_totals.get(control, {}).get(end.isoformat(), {})
        if not files:
            return _nm("source_missing")
        if len(files) > 1:
            return _nm("more_than_one_statement")   # two statements are never added together
        (value,) = files.values()
        return Res(Decimal(value), None, frozenset())

    def _metric_printed_total_reason(self, ast: dict[str, Any], period: str) -> str | None:
        """Contract v36 §2.3 point 3: the reason of the first not-measurable `printed_total` of the metric's own
        formula, left to right; never through `metric(id)`."""
        def walk(x: Any) -> str | None:
            if isinstance(x, dict):
                if x.get("op") == "metric":
                    return None
                if x.get("op") == "func" and x.get("fn") == "printed_total":
                    return self.printed_total(x["control"], period).reason
                for v in x.values():
                    found = walk(v)
                    if found is not None:
                        return found
            elif isinstance(x, list):
                for v in x:
                    found = walk(v)
                    if found is not None:
                        return found
            return None
        return walk(ast)

    def _metric_ageing_reason(self, ast: dict[str, Any], period: str, group: tuple[str, str] | None) -> str | None:
        """Contract v35 §2.2 point 5: the reason belongs to the metric when any aggregate of its own formula meets it
        (whatever arithmetic surrounds it), first in the order of AGEING_REASONS; never through `metric(id)`."""
        if not self.has_ageing:
            return None
        aggs: list[dict[str, Any]] = []

        def walk(x: Any) -> None:
            if isinstance(x, dict):
                if x.get("op") == "metric":
                    return
                if x.get("op") == "agg" and x["fn"] not in ("opening_balance", "closing_balance",
                                                            "repeat_sum", "repeat_count",
                                                            "new_party_sum", "new_party_count"):
                    aggs.append(x)
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(ast)
        for reason in AGEING_REASONS:
            if any(self._ageing_reason(reason, a["where"], period, group) for a in aggs):
                return reason
        return None

    def new_parties(self, where: dict[str, Any], window: int) -> list[Txn]:
        """Contract v38: C = the rows where `where` holds, of any date, ordered by (date, seq, record_id). A row r is a
        new-party row when its party key is not empty, no earlier row of C has the same party key at most `window`
        days before it, and C reaches back far enough to tell: its earliest row is dated at least `window` days
        before r. Rows of government tables and SEFA are never in C (as for repeats)."""
        c = sorted((r for r in self.rows if r.doc_type not in ("gov", "sefa") and holds(r, where)),
                   key=lambda r: (r.date, r.seq, r.record_id))
        if not c:
            return []
        first, last_seen, out = c[0].date, {}, []
        for r in c:
            if r.party_key == "":
                continue
            prev = last_seen.get(r.party_key)
            if (r.date - first).days >= window and (prev is None or (r.date - prev).days > window):
                out.append(r)
            last_seen[r.party_key] = r.date
        return out

    def repeats(self, where: dict[str, Any], window: int) -> list[tuple[Txn, Txn]]:
        """Contract v15 §3: every possible repeat among the rows where `where` holds, of any date, with the nearest
        earlier row it repeats (same party key, not empty; same signed amount; at most `window` days before)."""
        c = sorted((r for r in self.rows if holds(r, where)), key=lambda r: (r.date, r.seq, r.record_id))
        out = []
        for i, r in enumerate(c):
            if r.party_key == "":
                continue
            for e in reversed(c[:i]):
                if (e.party_key == r.party_key and e.signed_amount == r.signed_amount
                        and (r.date - e.date).days <= window):
                    out.append((r, e))
                    break
        # contract v27: a repeat whose later payment falls in an agreed-instalments span of its party is left out
        spans = self.inputs.instalments["by_party"]
        return [(r, e) for r, e in out
                if not any(date.fromisoformat(a) <= r.date <= date.fromisoformat(b) for a, b in spans.get(r.party_key, []))]

    def possible_duplicate_payments(self) -> list[dict[str, Any]]:
        """Contract v15 §7: the D-1 table (11 §3.6), one row per possible repeat."""
        where = parse_rows("records where doc_type = bank and direction = out and not category in "
                           "[own_transfer_out, taxes_paid, salaries, loan_principal_repaid, sales_tax_paid, income_tax_paid, "
                           "payroll_tax]")   # v38: the three new tax categories
        return [{"later_id": r.record_id, "later_date": r.date.isoformat(), "earlier_id": e.record_id,
                 "earlier_date": e.date.isoformat(), "amount": fixed(r.amount, 6), "party_key": r.party_key}
                for r, e in self.repeats(where, 7)]

    def _invoices(self, period: str) -> list[tuple[Txn, dict]]:
        """Contract v17 §7: the period's invoices (credit notes left out) with their frozen record (lines, text)."""
        if not hasattr(self, "_sales_recs"):
            self._sales_recs = {r["record_id"]: r for f in self.inputs.manifest["files"]
                                if f["doc_type"] == "sales_register"
                                for r in read_records(self.inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")}
        start, end = self.range_of(period)
        return [(t, self._sales_recs[t.record_id]) for t in self.rows
                if t.doc_type == "sales" and t.direction == "in" and start <= t.date <= end]

    def _unit(self, line: dict) -> str | None:
        return None if line["unit"] is None else self.inputs.units["unit_names"].get(line["unit"])

    def _tranches(self) -> list[dict[str, Any]]:
        """Contract v22: every schedule row in the job's currency with its facility key and whether a repayment settled it."""
        tranches = []
        for sch in self.inputs.schedules:
            key = sch["party_key"] if sch["facility_id"] is None else f"{sch['party_key']}/{sch['facility_id']}"
            for n, row in enumerate(sch["rows"]):
                if row["currency"] == self.inputs.currency:
                    tranches.append({"fact_id": sch["fact_id"], "facility": key, "n": n,
                                     "due_date": date.fromisoformat(row["due_date"]), "principal": Decimal(row["principal"])})
        taken = set()
        for tr in sorted(tranches, key=lambda t: (t["facility"], t["due_date"], t["fact_id"], t["n"])):
            hit = next((t for t in sorted(self.rows, key=lambda t: (t.date, t.seq, t.record_id))
                        if t.doc_type == "bank" and t.direction == "out" and t.category == "loan_principal_repaid"
                        and t.facility_id == tr["facility"] and t.amount == tr["principal"] and t.date <= tr["due_date"]
                        and t.record_id not in taken), None)
            tr["settled"] = hit is not None
            if hit is not None:
                taken.add(hit.record_id)
        return tranches

    def _supplier_matching(self) -> tuple[dict[str, Any], dict[str, list[tuple[str, Decimal]]]]:
        """Contract v24 §4.2: §4's passes 1-3 with bills in the place of invoices and payments in the place of receipts
        (engine 1 runs its own §4 matcher on the rows recast that way; no pins, no pass 4)."""
        if not hasattr(self, "_supplier"):
            skip = {"own_transfer_out", "loan_principal_repaid", "interest_paid", "taxes_paid", "salaries"}
            bills = [replace(t, doc_type="sales") for t in self.rows
                     if t.doc_type == "purchase" and t.direction == "in" and t.amount > 0]
            pays = [replace(t, direction="in", category="customer_receipts") for t in self.rows
                    if t.doc_type == "bank" and t.direction == "out" and t.amount > 0 and t.hold == "no"
                    and t.party_key and t.category not in skip]
            settled: dict[str, list[tuple[str, Decimal]]] = {}
            m = match_receipts(bills + pays, self.inputs.matching, self.inputs.all_range, settled=settled)
            section = {"matches": [{"payment_id": x["receipt_id"], "pass": x["pass"], "bill_ids": x["invoice_ids"],
                                    "difference": x["difference"]} for x in m["matches"]],
                       "ambiguous_payments": sorted(a["receipt_id"] for a in m.get("ambiguous_receipts", []))}
            self._supplier = (section, settled)
        return self._supplier

    def payables_due(self) -> dict[str, list[dict[str, Any]]]:
        """Contract v24 §7 `payables_due`: bills still unpaid on each period's last day, by when they fall due."""
        _, settled = self._supplier_matching()
        date_of = {t.record_id: t.date for t in self.rows}
        bills = [t for t in self.rows if t.doc_type == "purchase" and t.direction == "in" and t.amount > 0]
        paid_all: dict[str, Decimal] = {}
        last_pay: dict[str, date] = {}
        for pid, items in settled.items():
            for bid, w in items:
                paid_all[bid] = paid_all.get(bid, ZERO) + w
                last_pay[bid] = max(last_pay.get(bid, date_of[pid]), date_of[pid])
        days: dict[str, list[int]] = {}
        for b in bills:
            if b.amount - paid_all.get(b.record_id, ZERO) == 0 and b.record_id in last_pay:
                days.setdefault(b.party_key, []).append((last_pay[b.record_id] - b.date).days)
        median = {pk: sorted(v)[(len(v) - 1) // 2] for pk, v in days.items()}
        order = ["overdue", "due-0-30", "due-31-60", "due-61-90", "later", "no-due-date"]
        out = {}
        for p in self.inputs.table_periods:
            _, end = self.range_of(p)
            paid: dict[str, Decimal] = {}
            for pid, items in settled.items():
                if date_of[pid] <= end:
                    for bid, w in items:
                        paid[bid] = paid.get(bid, ZERO) + w
            sums: dict[str, list] = {}
            for b in bills:
                if b.date > end:
                    continue
                open_amt = b.amount - paid.get(b.record_id, ZERO)
                if open_amt <= 0:
                    continue
                by_median = False
                if b.party_key in self.inputs.payment_terms:
                    due = b.date + timedelta(days=self.inputs.payment_terms[b.party_key])
                elif b.party_key in median:
                    due, by_median = b.date + timedelta(days=median[b.party_key]), True
                else:
                    due = None
                if due is None:
                    band = "no-due-date"
                elif due < end:
                    band = "overdue"
                else:
                    ahead = (due - end).days
                    band = "due-0-30" if ahead <= 30 else "due-31-60" if ahead <= 60 else "due-61-90" if ahead <= 90 else "later"
                row = sums.setdefault(band, [ZERO, 0, 0])
                row[0] += open_amt
                row[1] += 1
                row[2] += 1 if by_median else 0
            out[p] = [{"band": band, "amount": fixed(sums[band][0], 6), "bills": sums[band][1],
                       "by_median": sums[band][2]} for band in order if band in sums]
        return out

    def receivables_aged(self) -> dict[str, list[dict[str, Any]]]:
        """Contract v23 §7 `receivables_aged`: money still owed on each period's last day, by segment and age band."""
        bands = self.inputs.receivable_age_bands
        if not bands or any(not isinstance(b, int) or b < 0 for b in bands) or any(a >= b for a, b in zip(bands, bands[1:])):
            raise ValueError(f"receivable_age_bands {bands!r} is not a rising list of whole days")   # v23 readings
        names = [f"{lo}-{hi}" for lo, hi in zip([0] + [b + 1 for b in bands[:-1]], bands)] + [f"over-{bands[-1]}"]
        date_of = {t.record_id: t.date for t in self.rows}
        out = {}
        for p in self.inputs.table_periods:
            _, end = self.range_of(p)
            paid: dict[str, Decimal] = {}
            for rid, items in self.settled.items():
                if date_of.get(rid) is not None and date_of[rid] <= end:
                    for iid, w in items:
                        paid[iid] = paid.get(iid, ZERO) + w
            sums: dict[tuple[str, int], Decimal] = {}
            for t in self.rows:
                if t.doc_type != "sales" or t.direction != "in" or t.date > end:
                    continue
                open_amt = t.amount - paid.get(t.record_id, ZERO)
                if open_amt <= 0:
                    continue
                age = (end - t.date).days
                band = next((n for n, b in enumerate(bands) if age <= b), len(bands))
                sums[(t.segment, band)] = sums.get((t.segment, band), ZERO) + open_amt
            out[p] = [{"segment": seg, "band": names[b], "amount": fixed(v, 6)} for (seg, b), v in sorted(sums.items())]
        return out

    def loan_monthly(self) -> dict[str, Any]:
        """Contract v22 §7 `loan_monthly`."""
        out = {}
        for p in self.inputs.table_periods:
            _, end = self.range_of(p)
            months = _months_after(end, 3)
            amounts = {ym: ZERO for ym in months}
            other = 0
            for sch in self.inputs.schedules:
                for row in sch["rows"]:
                    due = date.fromisoformat(row["due_date"])
                    ym = (due.year, due.month)
                    if ym not in amounts:
                        continue
                    if row["currency"] != self.inputs.currency:
                        other += 1
                        continue
                    amounts[ym] += Decimal(row["principal"]) + (Decimal(row["interest"]) if row["interest"] else ZERO)
            out[p] = {"months": [{"month": f"M{y:04d}-{m:02d}", "amount": fixed(amounts[(y, m)], 6)} for y, m in months],
                      "other_currency_rows": other}
        return out

    def credit_tranches_overdue(self) -> dict[str, Any]:
        """Contract v22 §7 `credit_tranches_overdue`."""
        tranches = self._tranches()
        out = {}
        for p in self.inputs.table_periods:
            _, end = self.range_of(p)
            due = sorted((t for t in tranches if t["due_date"] <= end and not t["settled"]),
                         key=lambda t: (t["due_date"], t["facility"], t["fact_id"]))
            out[p] = {"count": len(due), "amount": fixed(sum((t["principal"] for t in due), ZERO), 6),
                      "tranches": [{"fact_id": t["fact_id"], "facility": t["facility"],
                                    "due_date": t["due_date"].isoformat(), "principal": fixed(t["principal"], 6)}
                                   for t in due]}
        return out

    def facility_limit_rows(self, start: date, end: date) -> list[dict[str, Any]]:
        """Contract v21: each facility fact dated in [start, end] with its drawn amount from a covering lender statement."""
        out = []
        for fac in sorted(self.inputs.facility_facts, key=lambda f: (f["party_key"], f["facility_id"], f["fact_id"])):
            as_at = date.fromisoformat(fac["as_at"])
            if not start <= as_at <= end:
                continue
            row = {"fact_id": fac["fact_id"], "party_key": fac["party_key"], "facility_id": fac["facility_id"],
                   "limit": fac["limit"], "_drawn": None, "_recs": frozenset()}
            if fac["currency"] != self.inputs.currency:
                out.append(dict(row, status="other_currency"))
                continue
            files = {f["file_id"] for f in self.inputs.manifest["files"]
                     if f["doc_type"] == "lender_statement"
                     and (f.get("controls") or {}).get("facility_ref") == fac["facility_id"]
                     and f["period_start"] and date.fromisoformat(f["period_start"]) <= as_at
                     <= date.fromisoformat(f["controls"]["statement_date"])}
            rows = sorted((t for t in self.rows if t.doc_type == "lender" and t.file_id in files),
                          key=lambda t: (t.date, t.seq, t.record_id))
            if not rows:
                out.append(dict(row, status="no_statement"))
                continue
            before = [t for t in rows if t.date <= as_at]
            drawn = before[-1].balance if before else rows[0].balance - rows[0].signed_amount
            used = before[-1].record_id if before else rows[0].record_id
            out.append(dict(row, status="used", _drawn=drawn, _recs=frozenset({used})))
        return out

    def facility_limits(self) -> dict[str, list[dict[str, Any]]]:
        """Contract v21 §7 `facility_limits`."""
        out = {}
        for p in self.inputs.table_periods:
            start, end = self.range_of(p)
            out[p] = [{"fact_id": r["fact_id"], "party_key": r["party_key"], "facility_id": r["facility_id"],
                       "limit": fixed(Decimal(r["limit"]), 6),
                       "drawn": fixed(r["_drawn"], 6) if r["_drawn"] is not None else None,
                       "unused": fixed(Decimal(r["limit"]) - r["_drawn"], 6) if r["_drawn"] is not None else None,
                       "status": r["status"]} for r in self.facility_limit_rows(start, end)]
        return out

    def biggest_payments_rows(self) -> dict[str, list[dict[str, Any]]]:
        """Contract v19 §7: per table period, the 20 largest money-out bank lines, own-account transfers left out."""
        if not hasattr(self, "_checks"):
            self._checks = {r["record_id"]: r.get("check_number") or "" for f in self.inputs.manifest["files"]
                            if f["doc_type"] == "bank_statement"
                            for r in read_records(self.inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")}
        out = {}
        for p in self.inputs.table_periods:
            start, end = self.range_of(p)
            rows = sorted((t for t in self.rows if t.doc_type == "bank" and t.direction == "out"
                           and t.category != "own_transfer_out" and start <= t.date <= end),
                          key=lambda t: (-t.amount, t.date, t.seq, t.record_id))[:20]
            out[p] = [{"record_id": t.record_id, "date": t.date.isoformat(), "party_key": t.party_key,
                       "category": t.category, "payee_kind": t.payee_kind, "amount": fixed(t.amount, 6),
                       "voucher": self._checks.get(t.record_id, "")} for t in rows]
        return out

    def quantity_coverage(self) -> dict[str, dict[str, int]]:
        """Contract v18 §7: per period, the invoices and those with at least one line whose quantity is printed."""
        out = {}
        for p in self.inputs.periods:
            inv = self._invoices(p)
            out[p] = {"invoices": len(inv),
                      "with_quantity": sum(1 for _, rec in inv
                                           if any(ln["qty"] is not None for ln in rec.get("lines") or []))}
        return out

    def units_by_type(self) -> dict[str, Any]:
        """Contract v17 §7 `units_by_type` (04 §10.2 `units_sold_by_type[*]`; never converted, R-040)."""
        out = {}
        for p in self.inputs.table_periods:
            units: dict[str, Decimal] = {}
            invoices: dict[str, set[str]] = {}
            no_unit = not_read = 0
            for t, rec in self._invoices(p):
                lines = rec.get("lines") or []
                counting = [ln for ln in lines if ln["qty"] is not None and self._unit(ln)]
                no_unit += sum(1 for ln in lines if ln["qty"] is not None and not self._unit(ln))
                items = [(self._unit(ln), ln["qty"]) for ln in counting]
                if not counting and rec.get("units_from_text"):
                    read = self.inputs.units["units_text"].get(rec["units_from_text"])
                    if read is None:
                        not_read += 1
                    else:
                        q = Decimal(read["qty"])
                        if -q.as_tuple().exponent > 6:   # contract v17 §9 item 21: never rounded
                            raise ValueError(f"units_from_text quantity {read['qty']!r} has more than 6 decimal places")
                        items = [(read["unit"], q)]
                for u, q in items:
                    units[u] = units.get(u, ZERO) + q
                    invoices.setdefault(u, set()).add(t.record_id)
            out[p] = {"rows": [{"unit": u, "units": fixed(units[u], 6), "invoices": len(invoices[u])}
                               for u in sorted(units)],
                      "lines_without_unit": no_unit, "texts_not_read": not_read}
        return out

    def price_per_unit_by_customer(self) -> dict[str, Any]:
        """Contract v17 §7 `price_per_unit_by_customer` (04 §10.2): Σ line value ÷ Σ line quantity per customer and unit.
        v33: a converted invoice's line values at its file's printed rate, so every price is in the job's currency."""
        files = {f["file_id"]: f for f in self.inputs.manifest["files"]}
        out = {}
        for p in self.inputs.table_periods:
            sums: dict[tuple[str, str], list] = {}
            left = 0
            for t, rec in self._invoices(p):
                rate = printed_rate(self.inputs, files[t.file_id], t.currency)   # None in the job's currency
                for ln in rec.get("lines") or []:
                    u = self._unit(ln) if ln["qty"] is not None else None
                    if u is None or ln["value"] is None:
                        left += 1
                        continue
                    value = ln["value"] if rate is None else ln["value"] * rate
                    if value != value.quantize(Decimal("1e-6")):     # contract v33: exact, never rounded to fit
                        raise ValueError(f"invoice {t.record_id}: line value x rate has more than 6 decimal places")
                    s = sums.setdefault((t.party_key, u), [ZERO, ZERO, set()])
                    s[0] += ln["qty"]
                    s[1] += value
                    s[2].add(t.currency)
            out[p] = {"rows": [{"party_key": k, "unit": u, "quantity": fixed(q, 6), "value": fixed(v, 6),
                                "price": fixed(div_half_even(v, q), 10) if q > 0 else None, "currencies": sorted(cs)}
                               for (k, u), (q, v, cs) in sorted(sums.items())],
                      "lines_left_out": left}
        return out

    # -- tables --
    def table(self, t: TableDef, period: str) -> list[dict[str, Any]]:
        keys = sorted({r.field(t.group_by) for r in self.in_period(period) if holds(r, t.rows_ast)})
        rows = []
        for k in keys:
            row: dict[str, Any] = {"key": k}
            for c in t.columns:
                raw = self.eval(c.ast, period, (t.group_by, k))
                row[c.id] = Decimal(fixed(raw.value, c.scale)) if raw.ok else None
            rows.append(row)
        if t.share_of:
            total = sum((r[t.share_of] for r in rows if r[t.share_of] is not None), ZERO)
            for r in rows:
                r["share"] = (div_half_even(r[t.share_of], total)
                              if total > 0 and r[t.share_of] is not None else None)
        rows.sort(key=lambda r: r["key"])
        for spec in reversed(t.sort):
            col, desc = spec["column"], spec["dir"] == "desc"
            if col == "key":
                rows.sort(key=lambda r: r["key"], reverse=desc)
            else:
                rows.sort(key=lambda r: (r[col] is None, (-r[col] if desc else r[col]) if r[col] is not None else ZERO))
        if t.limit is not None:
            rows = rows[: t.limit]
        scales = {c.id: c.scale for c in t.columns} | {"share": TEN_PLACES}
        return [{k: (fixed(v, scales[k]) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows]

    # -- the payload --
    def payload(self) -> tuple[dict[str, Any], dict[tuple[str, str], list[str]]]:
        metrics, prov = [], {}
        by_month = set(self.inputs.month_metrics)
        for mid in sorted(self.reg.metrics):
            m = self.reg.metrics[mid]
            months = self.inputs.month_periods if mid in by_month else []   # v39 §2
            for p in sorted(self.inputs.periods + months):
                res = self.metric(mid, p)
                metrics.append({"id": mid, "period": p, "value": fixed(res.value, m.scale) if res.ok else None,
                                "status": "ok" if res.ok else "not_measurable", "reason": res.reason,
                                "record_count": len(res.recs) if res.ok else None})
                prov[(mid, p)] = sorted(res.recs) if res.ok else []
        tables = {tid: {p: self.table(t, p) for p in self.inputs.table_periods}
                  for tid, t in sorted(self.reg.tables.items())}
        out = {"contract_version": CONTRACT_VERSION, "job_id": self.inputs.job_id,
               "fact_store": self.inputs.manifest["merkle_root"], "labels": self.inputs.labels_sha256,
               "periods": list(self.inputs.periods), "month_periods": list(self.inputs.month_periods),
               "metrics": metrics, "tables": tables,
               "matching": self.matching, "ledgers": self.ledgers(), "bank_files": self.bank_files(),
               "account_balances": self.account_balances(),                  # H-4 per account (change request)
               "possible_duplicate_payments": self.possible_duplicate_payments(),
               "units_by_type": self.units_by_type(), "price_per_unit_by_customer": self.price_per_unit_by_customer(),
               "quantity_coverage": self.quantity_coverage(),
               "biggest_payments_rows": self.biggest_payments_rows(), "facility_limits": self.facility_limits(),
               "loan_monthly": self.loan_monthly(), "credit_tranches_overdue": self.credit_tranches_overdue(),
               "receivables_aged": self.receivables_aged(), "supplier_matching": self._supplier_matching()[0],
               "payables_due": self.payables_due(),
               "derived_balance_files": derived_balance_files(self.inputs),   # contract v28 §7
               "currency_conversions": self.conversions,                       # contract v32 §7
               "record_tables": record_tables(self.inputs, self.record_rows),  # contract v34 §7
               # contract v26 §7: where each facility's balance owed comes from, and each linked ledger's tie
               "debt_sources": {p: self.debt_sources_at(*self.range_of(p)) for p in self.inputs.table_periods},
               "loan_ledger_ties": [{k: v for k, v in t.items() if k != "_rows"} for t in (
                   self.ledger_tie(ref) for ref in sorted({facility_of(f) for f in self.inputs.manifest["files"]
                                                           if f["doc_type"] == "lender_statement"}))
                   if t is not None]}
        return out, prov

    def account_balances(self) -> dict[str, dict[str, list[dict[str, Any]]]]:
        """§7 `account_balances` (change request 2026-11-22 H-4; proposed contract addition): per quarter, each bank
        account's opening and closing balance and each loan facility's balance owed just before the quarter and at
        its end, so a re-check can chain every account across two jobs.

        bank: the rows of `closing_cash` (doc_type = bank), split by bank_account as §3 splits them (none = `main`);
          an account is listed for a quarter when it has a row dated on or before the quarter's end. Opening and
          closing follow the §3 opening_balance / closing_balance rules applied to that account alone. `files` = the
          account's file ids, sorted.
        loan: per facility, the source `balance_owed` picks for the quarter (§7 `debt_sources`); a facility with
          source `none` (or no rows) has null balances. closing = the end-of-day balance on the quarter's last day,
          opening = the end-of-day balance on the day before its first day, both from the same rows."""
        quarters = [p for p in self.inputs.periods if "Q" in p]
        bank = [r for r in self.rows if r.doc_type == "bank"]
        accounts: dict[str, list[Txn]] = {}
        for r in bank:
            accounts.setdefault(r.bank_account or "main", []).append(r)
        for g in accounts.values():
            g.sort(key=lambda r: (r.date, r.seq, r.record_id))
        has_lenders = any(f["doc_type"] == "lender_statement" for f in self.inputs.manifest["files"])
        out: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for p in quarters:
            start, end = self.range_of(p)
            rows_b = []
            for acct, g in sorted(accounts.items()):
                if not any(r.date <= end for r in g):
                    continue
                inside = [r for r in g if start <= r.date <= end]
                before = [r for r in g if r.date < start]
                if inside:
                    first = inside[0]
                    opening = None if first.balance is None else first.balance - first.signed_amount
                elif before:
                    opening = before[-1].balance
                else:
                    opening = None if g[0].balance is None else g[0].balance - g[0].signed_amount
                upto = [r for r in g if r.date <= end]
                closing = upto[-1].balance
                rows_b.append({"account": acct, "files": sorted({r.file_id for r in g}),
                               "opening": fixed(opening, 6) if opening is not None else None,
                               "closing": fixed(closing, 6) if closing is not None else None})
            rows_l = []
            for src in (self.debt_sources_at(start, end) if has_lenders else []):
                ref = src["facility_ref"]
                rows = [] if src["source"] == "none" else (
                    self._statement_rows(ref) if src["source"] == "statement" else self.ledger_tie(ref)["_rows"])
                opening = closing = None
                if rows:
                    opening = _end_of_or_none(rows, start - timedelta(days=1))
                    closing = _end_of_or_none(rows, end)
                rows_l.append({"facility": ref, "source": src["source"],
                               "opening": fixed(opening, 6) if opening is not None else None,
                               "closing": fixed(closing, 6) if closing is not None else None})
            out[p] = {"bank": rows_b, "loan": rows_l}
        return out

    def bank_files(self) -> list[dict[str, Any]]:
        """Contract v7 §7 `bank_files`: every bank file, feeding or not, with each overlapping fiscal year's money in,
        money out (own transfers included) and closing balance (owner decision D, 2026-10-20)."""
        labs: dict[str, list[dict]] = {}
        for lab in pq.read_table(self.inputs.labels_path).to_pylist():
            labs.setdefault(lab["file_id"], []).append(lab)
        fys = [p for p in self.inputs.table_periods if p != "ALL"]
        out = []
        for f in sorted(self.inputs.manifest["files"], key=lambda x: x["file_id"]):
            fl = labs.get(f["file_id"], [])
            if not (f["doc_type"] == "bank_statement"
                    or (f["doc_type"] == "account_ledger" and any(x["account_class"] == "bank" for x in fl))):
                continue
            rows = sorted(_bank_file_rows(self.inputs, f), key=lambda x: (x[0], x[1], x[2]))
            accounts = {x.get("bank_account") or "main" for x in fl}
            if len(accounts) > 1:
                raise ValueError(f"bank file {f['file_id']} has rows in more than one bank account")
            periods = {}
            first, last = (rows[0][0], rows[-1][0]) if rows else (None, None)
            for p in (fys if rows else []):
                start, end = self.range_of(p)
                if end < first or start > last:
                    continue
                inside = [x for x in rows if start <= x[0] <= end]
                upto = [x for x in rows if x[0] <= end]
                bal = upto[-1][4] if upto else None
                periods[p] = {"money_in": fixed(sum((x[3] for x in inside if x[3] > 0), ZERO), 6),
                              "money_out": fixed(sum((-x[3] for x in inside if x[3] < 0), ZERO), 6),
                              "closing": fixed(bal, 6) if bal is not None else None}
            feeds = "no" if fl and all(x.get("feeds", "yes") == "no" for x in fl) else "yes"
            account = next(iter(accounts), "main")
            out.append({"file_id": f["file_id"], "feeds": feeds, "bank_account": account, "periods": periods})
        return out

    def ledgers(self) -> list[dict[str, Any]]:
        """Contract v6 §7 `ledgers`: per account ledger in the record table, each overlapping fiscal year's opening,
        closing, debits and credits on the printed side (X-05 per ledger, X-12)."""
        out = []
        in_table = {r.record_id for r in self.rows}
        fys = [p for p in self.inputs.table_periods if p != "ALL"]
        for f in sorted(self.inputs.manifest["files"], key=lambda x: x["file_id"]):
            if f["doc_type"] != "account_ledger":
                continue
            recs = [r for r in read_records(self.inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")
                    if r["record_id"] in in_table]
            if not recs:
                continue
            c = f["controls"]
            s = Decimal(1) if c["balance_side_positive"] == "Dr" else Decimal(-1)
            o = Decimal(c["opening_balance"])
            first, last = min(r["date"] for r in recs), max(r["date"] for r in recs)
            cls = next(t.account_class for t in self.rows if t.record_id == recs[0]["record_id"])
            periods = {}
            for p in fys:
                start, end = self.range_of(p)
                if end < first or start > last:
                    continue
                move = lambda rows: sum(((r["debit"] or ZERO) - (r["credit"] or ZERO) for r in rows), ZERO)  # noqa: E731
                inside = [r for r in recs if start <= r["date"] <= end]
                periods[p] = {"opening": fixed(o + s * move([r for r in recs if r["date"] < start]), 6),
                              "closing": fixed(o + s * move([r for r in recs if r["date"] <= end]), 6),
                              "debits": fixed(sum((r["debit"] or ZERO for r in inside), ZERO), 6),
                              "credits": fixed(sum((r["credit"] or ZERO for r in inside), ZERO), 6)}
            out.append({"file_id": f["file_id"], "side": c["balance_side_positive"], "account_class": cls,
                        "periods": periods})
        return out


def _months_back(end: date, n: int) -> list[tuple[int, int]]:
    """Contract v22: the n calendar months that end with the month of `end`, oldest first."""
    y, m = end.year, end.month
    out = []
    for _ in range(n):
        out.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def _months_after(end: date, n: int) -> list[tuple[int, int]]:
    """Contract v22: the n calendar months after the month of `end`."""
    y, m = end.year, end.month
    out = []
    for _ in range(n):
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
        out.append((y, m))
    return out


def _facility_id(inputs: EngineInputs, record_id: str, lab: dict) -> str:
    """Contract v21: shared code's split-off facility for the line, else the lender's party key (its main facility)."""
    return inputs.facility_lines["by_record"].get(record_id) or (lab["party_key"] or "")


def _facility(inputs: EngineInputs, lab: dict) -> str:
    """Contract v20: a bank row's facility type: `packing_credit` for the packing-credit lender's rows, else `none`."""
    return "packing_credit" if (lab["party_key"] or "") in inputs.facilities["packing_credit"] else "none"


def _payee_kind(lab: dict) -> str:
    """Contract v19: a bank row's person-vote answer; no value reads as `unconfirmed`; any other value is refused."""
    kind = lab.get("payee_kind")
    if kind is None:
        return "unconfirmed"
    if kind not in ("person", "not_person", "unconfirmed"):
        raise ValueError(f"record {lab['record_id']} has payee_kind {kind!r}, not person, not_person or unconfirmed")
    return kind


def _bank_file_rows(inputs: EngineInputs, f: dict) -> list[tuple[date, int, str, Decimal, Decimal | None]]:
    """Contract v7 §7 `bank_files`: a bank file's rows from its frozen records (composites skipped):
    (date, seq, record_id, money amount, balance)."""
    recs = sorted(read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"), key=lambda r: r["seq"])
    out = []
    if f["doc_type"] == "bank_statement":
        for r in recs:
            if r["amount"] is None or r["date"] is None or r["seq"] is None:
                raise ValueError(f"bank statement {f['file_id']} has a row with no amount, date or seq")
            out.append((r["date"], r["seq"], r["record_id"], r["amount"], r["balance"]))
        return out
    c = f.get("controls") or {}
    known = "opening_balance" in c and c.get("balance_side_positive") in ("Dr", "Cr")
    running = (Decimal(c["opening_balance"]) * (1 if c["balance_side_positive"] == "Dr" else -1)) if known else None
    for r in recs:
        if r["is_composite"]:
            continue
        amt = (r["debit"] or ZERO) - (r["credit"] or ZERO)
        if running is not None:      # a book with no printed opening or side: its balance is unknown (null)
            running += amt
        out.append((r["date"], r["seq"], r["record_id"], amt, running))
    return out


def run(inputs: EngineInputs) -> dict[str, Any]:
    return Engine(inputs).payload()[0]


def run_with_provenance(inputs: EngineInputs) -> tuple[dict[str, Any], dict[tuple[str, str], list[str]]]:
    return Engine(inputs).payload()
