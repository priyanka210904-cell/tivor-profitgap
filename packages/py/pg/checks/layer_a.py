"""Layer (a) of the extraction gate: code checks on one reading (04 §4.2, A-01 … A-15).

Each check looks at one extraction and the inventory it was read from, and writes
{"check_id", "name", "passed", "evidence"}. passed is True, False, or None (not applicable to this file).
Money is compared as exact Decimals: one cent off is a fail. Nothing is corrected here, only reported.

The checks by document type:
- statements (bank, card, credit union): opening + every amount = closing; each group total = its records;
  the running balance and the daily balances follow the amounts; dates sit inside the statement period;
- ledgers: the same per account (general ledger) or with debit and credit (account ledger);
- trial balance: debits = credits; balance sheet: assets = liabilities + equity; P&L: gross profit, operating
  income and net income follow from the section totals, month by month;
- every printed total is footed against the lines it covers (A-03), including totals of totals ("rollup").

Also here, for a failed layer (a): the diagnosis (04 §4.8), what an exact difference itself points to; and the
links between the job's files (A-07 across statements, A-15): the same account must show the same balance.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import jsonschema

from pg.core import date_reading as dates, money
from pg.core.flags import BLOCKING, CODES
from pg.core.locator import check_records

SCHEMA = json.loads((Path(__file__).resolve().parents[4] / "schemas" / "extraction.v1.json").read_text("utf-8"))
NOT_A_RECORD = re.compile(r"(?i)\(as per details\)|\bb/f\b|\bc/o\b|brought forward|carried forward|"
                          r"^(opening|closing|beginning|ending) balance$|^total\b")
BALANCES = [("opening_balance", "closing_balance"), ("previous_balance", "new_balance")]
REQUIRED = {  # the controls each document type must print (A-11)
    "bank_statement": ["opening_balance", "closing_balance"],
    "credit_card_statement": ["previous_balance", "new_balance"],
    "account_ledger": ["opening_balance", "closing_balance"],
    "general_ledger": ["accounts"],
    "trial_balance": ["total_debit", "total_credit"],
    "balance_sheet": ["total_assets", "total_liabilities_and_equity"],
    "profit_and_loss": ["net_income_total"],
    "sales_register": ["printed_grand_total"],
}
# A balance control A-11 requires only when the file prints it (G-US run 3, owner 2026-12-01): a bank download that
# prints no opening or closing line, only a running balance, is recorded as `no_printed_total`. Whether the file prints
# it is read from the file itself (every text cell), never from the reading, so a reading cannot skip a printed one.
BALANCE_LABELS = {
    "opening_balance": re.compile(r"(?i)\b(opening|beginning|starting)\s+balance\b|\bbalance\s+(b/f|brought forward)\b"),
    "closing_balance": re.compile(r"(?i)\b(closing|ending)\s+balance\b|\bbalance\s+(c/f|carried forward)\b"),
    "previous_balance": re.compile(r"(?i)\bprevious\s+balance\b"),
    "new_balance": re.compile(r"(?i)\bnew\s+balance\b"),
}


def not_printed(doc_type: str, controls: dict, inv: dict | None) -> list[str]:
    """The required balance controls the reading lacks and the file does not print anywhere."""
    if inv is None:
        return []
    texts = [c.get("printed_text") or "" for c in inv.get("cells", {}).values()]
    return [c for c in REQUIRED.get(doc_type, []) if c in BALANCE_LABELS and controls.get(c) in (None, {}, [])
            and not any(BALANCE_LABELS[c].search(t) for t in texts)]


SEQUENCES = ("check_number", "invoice_no", "voucher_no")
MONEY = ("amount", "debit", "credit", "balance", "total", "period")
# a payroll's period is a month as printed; its gross, net and deductions{} are money (as the reader reads them)
MONEY_OF = {"payroll_register": ("gross", "net", "deductions")}
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}


def run(extraction: dict, inv: dict | None) -> dict:
    """{"result": "pass" | "fail" | "not_run", "checks": [...]} for one reading."""
    if extraction["status"] != "extracted" or inv is None:
        return {"result": "not_run", "reason": "the file could not be read, so a person must decide", "checks": []}
    recs, controls = extraction["records"], extraction["controls"]
    footing, covered = _footing(recs, controls, _strays(extraction, inv))
    checks = [
        _control_totals(recs, controls),
        _balance_chain(recs, controls),
        footing,
        _sequence(recs, controls),
        _date_blocks(recs, controls, covered),
        _dates(recs),
        _identities(recs, controls, extraction["doc_type"]),
        _scale(extraction),
        _no_record_lines(recs, extraction.get("doc_type")),
        _coverage(extraction),
        _flags_and_controls(extraction, inv),
        _provenance(extraction, inv),
        _unresolved(recs),
        _composites(recs),
        _check("A-15", "Cross-source reconciliation", None, {"reason": "checked across the job's files (job checks)"}),
    ]
    return {"result": "fail" if any(c["passed"] is False for c in checks) else "pass", "checks": checks}


def _composites(recs) -> dict:
    """A-14: a composite (parent) amount = the sum of its components, in every money field it prints (Tally
    "(as per details)"). Only components feed the figures; the engines leave the parent out (is_composite)."""
    parents = [r for r in recs if r.get("is_composite")]
    if not parents:
        return _check("A-14", "Composite rows", None, {"reason": "no composite (parent) rows in this reading"})
    problems = []
    for p in parents:
        parts = [r for r in recs if r.get("parent_record_id") == p["record_id"]]
        if not parts:
            problems.append({"record_id": p["record_id"], "problem": "a composite row with no components"})
            continue
        for field in ("amount", "debit", "credit"):
            if p.get(field) in (None, "0") and not any(r.get(field) not in (None, "0") for r in parts):
                continue
            total = sum((Decimal(r[field]) for r in parts if r.get(field) is not None), Decimal(0))
            if Decimal(p.get(field) or "0") != total:
                problems.append({"record_id": p["record_id"], "field": field, "printed": p.get(field),
                                 "components": str(total), "component_ids": [r["record_id"] for r in parts]})
    return _check("A-14", "Composite rows", not problems, {"composites": len(parents), "problems": problems})


def _check(check_id: str, name: str, passed: bool | None, evidence: dict) -> dict:
    return {"check_id": check_id, "name": name, "passed": passed, "evidence": evidence}


def _d(value) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return None     # not a number (a plan read text as a balance): the check reports it missing, never crashes


def _delta(r: dict, controls: dict) -> Decimal | None:
    """How much a record moves the balance: its signed amount, or credit − debit on a ledger kept credit-positive."""
    if "amount" in r:
        return _d(r["amount"])
    if "debit" in r or "credit" in r:
        dr, cr = _d(r.get("debit")) or Decimal(0), _d(r.get("credit")) or Decimal(0)
        return cr - dr if controls.get("balance_side_positive") == "Cr" else dr - cr
    return None


# ---- A-01 control totals ----

def _control_totals(recs, controls) -> dict:
    """A-01: opening + every amount = the printed closing; each group (and account) total = its records."""
    results = []
    for first, last in BALANCES:
        if first in controls or last in controls:
            # a composite "(as per details)" voucher moves the balance once: through its parts (A-14 proves the
            # parts equal it), as the engines count it; counting the parent too would count its money twice
            deltas = [_delta(r, controls) for r in recs if not r.get("is_composite")]
            opening, closing = _d(controls.get(first)), _d(controls.get(last))
            if opening is None or closing is None or None in deltas:
                results.append({"control": f"{first} → {last}", "passed": False, "problem": "a balance or an amount is missing"})
            else:
                expected = opening + sum(deltas, Decimal(0))
                results.append({"control": f"{first} → {last}", "passed": expected == closing, "opening": str(opening),
                                "movement": str(expected - opening), "expected": str(expected), "printed": str(closing)})
    for group, printed in (controls.get("group_totals") or {}).items():
        summed = sum((_d(r.get("amount")) or Decimal(0) for r in recs if r.get("group") == group), Decimal(0))
        results.append({"control": f"group {group}", "passed": _d(printed) == summed, "printed": printed, "sum": str(summed)})
    for account, v in (controls.get("accounts") or {}).items():
        if "beginning" in v and "ending" in v:  # a parent account prints only its total (footed in A-03)
            moved = sum((_d(r.get("amount")) or Decimal(0) for r in recs if r.get("account") == account), Decimal(0))
            results.append({"control": f"account {account}", "passed": _d(v["beginning"]) + moved == _d(v["ending"]),
                            "beginning": v["beginning"], "movement": str(moved), "printed_ending": v["ending"]})
    if not results:
        return _check("A-01", "Control totals", None, {"reason": "no printed balances or group totals (totals: A-03)"})
    failed = [r for r in results if not r["passed"]]
    return _check("A-01", "Control totals", not failed, {"checked": len(results), "failed": failed})


# ---- A-02 balance chain ----

def _balance_chain(recs, controls) -> dict:
    """A-02: balance before + amount = the printed balance, line by line and at each day's end; the last = closing.
    A line without a printed balance carries the running balance on. A general ledger is chained per account."""
    daily = {x["date"]: _d(x["balance"]) for x in controls.get("daily_balances", [])}
    if not any(r.get("balance") is not None for r in recs) and not daily:
        return _check("A-02", "Balance chain", None, {"reason": "no running or daily balances printed"})
    accounts = controls.get("accounts")
    chains: dict = {}
    for r in recs:
        chains.setdefault(r.get("account") if accounts else None, []).append(r)
    breaks, lines = [], 0
    for account, chain in chains.items():
        if accounts:
            start, end = _d(accounts.get(account, {}).get("beginning")), _d(accounts.get(account, {}).get("ending"))
        else:
            first, last = next(((a, b) for a, b in BALANCES if a in controls), (None, None))
            start, end = _d(controls.get(first)), _d(controls.get(last))
        running = start
        for r in chain:
            d, printed = _delta(r, controls), _d(r.get("balance"))
            running = None if running is None or d is None else running + d
            if printed is not None:
                lines += 1
                if running is not None and running != printed:
                    breaks.append({"record_id": r["record_id"], "expected": str(running), "printed": str(printed)})
                running = printed  # carry on from what is printed, so one break is reported once
        if end is not None and running is not None and running != end and any(r.get("balance") for r in chain):
            breaks.append({"record_id": "closing", "account": account, "expected": str(running), "printed": str(end)})
    if daily:  # each day's printed end balance = opening + everything dated up to that day (sections may be apart)
        first = next((a for a, _ in BALANCES if a in controls), None)
        opening = _d(controls.get(first)) if first else None
        undated = [r["record_id"] for r in recs if not r.get("date")]
        for day, printed in sorted(daily.items()):
            lines += 1
            moved = [_delta(r, controls) for r in recs if r.get("date") and r["date"] <= day]
            if opening is None or undated or None in moved:
                breaks.append({"daily_balance": day, "problem": "no opening balance, or a record has no date or amount"})
            elif opening + sum(moved, Decimal(0)) != printed:
                breaks.append({"daily_balance": day, "expected": str(opening + sum(moved, Decimal(0))), "printed": str(printed)})
    return _check("A-02", "Balance chain", not breaks, {"balances_checked": lines, "breaks": breaks})


# ---- A-03 line footing ----

def _value(item: dict, field: str):
    """A record's (or a total's) value for a footed field: a number, or a list (one per period)."""
    if field in item:
        v = item[field]
        return [Decimal(x) for x in v] if isinstance(v, list) else _d(v)
    if field in ("amount_in", "amount_out") and item.get("amount") is not None:
        a = Decimal(item["amount"])
        return max(a, Decimal(0)) if field == "amount_in" else max(-a, Decimal(0))
    return None


def _add(a, b):
    if a is None or b is None:
        return None
    if isinstance(a, list) or isinstance(b, list):
        return [x + y for x, y in zip(a, b)] if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) else None
    return a + b


def _sum(items: list[dict], field: str):
    if not items:
        return Decimal(0)
    total = None
    for it in items:
        v = _value(it, field)
        if v is None:
            return None
        total = v if total is None else _add(total, v)
    return total


def _signed_sum(entries: list[dict], field: str, subtracts: str | None):
    """The sum of footing entries ({"item", "label"?}); a line whose label matches `subtracts` is taken away (a
    plan's `subtracts_label_regex`: "Less accumulated depreciation" is printed positive and deducted). The lines keep
    their printed values; only this sum signs them."""
    if not subtracts:
        return _sum([e["item"] for e in entries], field)
    total = Decimal(0)
    for e in entries:
        v = _sum([e["item"]], field)
        if v is None:
            return None
        label = e.get("label") or e["item"].get("label") or e["item"].get("description") or ""
        if re.search(subtracts, label):
            v = [-x for x in v] if isinstance(v, list) else -v
        total = v if total == Decimal(0) and isinstance(v, list) else _add(total, v)
    return total


def _in_group(entry: dict, group: dict) -> bool:
    """A footing entry shares the total's `within` values: a record by its own fields, a total by the ones it
    was kept under."""
    have = entry.get("group") if "group" in entry else entry["item"]
    return all(have.get(f) == v for f, v in group.items())


def _strays(extraction, inv: dict | None) -> list[dict]:
    """Money the reader kept out of the records as `not_a_record_line`, with the value code read from its cell (the
    inventory's own parse): a total that is off by exactly one of these is explained by it (stray_value_in_total)."""
    if inv is None:
        return []
    out, seen = [], set()
    for f in extraction.get("flags", []):
        loc = f.get("locator") or {}
        if f.get("code") != "not_a_record_line" or not loc:
            continue
        cell = next((c for c in inv.get("cells", {}).values() if c.get("kind") == "money" and c.get("value") is not None
                     and all(c["locator"].get(k) == v for k, v in loc.items())), None)
        if cell is None or cell["id"] in seen:
            continue
        seen.add(cell["id"])
        out.append({"value": Decimal(cell["value"]), "where": {**loc, "printed": cell["printed_text"]}})
    return out


def _footing(recs, controls, strays: list[dict] | None = None) -> tuple[dict, dict]:
    """A-03 (mandatory): every printed total = the sum of what it covers, one total and one column at a time.
    A total of named lines (a group, a section, the whole file) covers what the reader listed. A rollup total
    (a subtotal of subtotals: "Total Current Assets", "Total Q1") covers the open lines just above it: the
    shortest run of them that adds up exactly, in every footed column; those lines then close and the total
    becomes one line for the totals above it. A rollup no run adds up to fails."""
    by_id = {r["record_id"]: r for r in recs}
    totals = controls.get("printed_totals", [])
    order = sorted(range(len(totals)), key=lambda i: totals[i]["records_before"])
    problems, covered, stack, done = [], {}, [], 0
    for i in order:
        t = totals[i]
        while done < t["records_before"]:
            stack.append({"ids": [recs[done]["record_id"]], "item": recs[done]})
            done += 1
        fields = {f: v for f, v in t["fields"].items() if v is not None}
        if not fields:
            problems.append({"total": t["label"], "problem": "the printed total has no value"})
            continue
        group, minus = t.get("within") or {}, t.get("subtracts")
        closed = {"item": fields, "label": t["label"], **({"group": group} if group else {})}
        if t["sums"] == "rollup":
            # with `within`, only the open lines of the total's own group (one period of a long-format export)
            mine = [j for j, s in enumerate(stack) if _in_group(s, group)]
            hit = None
            for k in range(0 if all(not any(_typed(v)) if isinstance(v, list) else _typed(v) == 0 for v in fields.values()) else 1,
                           len(mine) + 1):
                run = [stack[j] for j in mine[len(mine) - k:]]
                if all(_signed_sum(run, f, minus) == _typed(v) for f, v in fields.items()):
                    hit = k
                    break
            if hit is None:
                # The shortest run that is off by exactly a value the reader kept out of the records explains the
                # total (stray_value_in_total; it still fails). Its lines then stay open, so the totals above it are
                # compared with the lines themselves, not with this unproven total (G-US run 3, 2026-12-01).
                found = None
                for k in range(1, len(mine) + 1) if strays else ():
                    run = [stack[j] for j in mine[len(mine) - k:]]
                    sums = {f: _signed_sum(run, f, minus) for f in fields}
                    if any(isinstance(v, list) or not isinstance(sums[f], Decimal) for f, v in fields.items()):
                        continue
                    diffs = {Decimal(v) - sums[f] for f, v in fields.items()}
                    who = [x["where"] for x in strays if len(diffs) == 1 and x["value"] in diffs]
                    if who:
                        found = (next(iter(diffs)), who)
                        break
                if found:
                    problems.append({"total": t["label"], "printed": fields,
                                     "problem": "the total includes a value that is not a line",
                                     "difference": str(found[0]), "flag": "stray_value_in_total",
                                     "explained_by": found[1]})
                    continue
                everything = {f: _signed_sum([stack[j] for j in mine], f, minus) for f in fields}
                problems.append({"total": t["label"], "printed": fields, "problem": "no run of the open lines above adds up to it",
                                 "difference": next((str(Decimal(v) - everything[f]) for f, v in fields.items()
                                                     if not isinstance(v, list) and isinstance(everything[f], Decimal)), None),
                                 "difference_is_from": "all the open lines above it"
                                                       + (" with the same " + ", ".join(group) if group else "")})
                stack.append({"ids": [], **closed})
                continue
            picked = mine[len(mine) - hit:]
            ids = [x for j in picked for x in stack[j]["ids"]]
            for j in reversed(picked):
                del stack[j]
            stack.append({"ids": ids, **closed})
            covered[i] = ids
            continue
        if t["sums"] is None:
            problems.append({"total": t["label"], "problem": "unfooted: the recipe does not say what it covers"})
            continue
        # a printed column adds each voucher once: a composite's parts are its detail, not more lines of the column
        items = [by_id[x] for x in t["covers"] if not by_id[x].get("parent_record_id")]
        covered[i] = list(t["covers"])
        opening = _d(controls.get("opening_balance")) if t.get("includes_opening") else None
        for f, printed in fields.items():
            summed = _signed_sum([{"item": x} for x in items], f, minus)
            if opening and isinstance(summed, Decimal) and f == ("credit" if opening < 0 else "debit"):
                summed += abs(opening)    # Tally prints the opening balance in its own column and totals it
            try:
                wanted = _typed(printed)
            except (InvalidOperation, TypeError, ValueError):
                # a printed total that is not a number (a plan pointed a total at a text cell): the footing fails
                # for this total, it never stops the check (an exception here halted the job's engine pass)
                problems.append({"total": t["label"], "field": f, "printed": str(printed)[:80],
                                 "problem": "the printed total is not a number"})
                continue
            if summed != wanted:
                diff = None if summed is None or isinstance(summed, list) else Decimal(printed) - summed
                stray = [x["record_id"] for x in items if diff and _d(x.get(f) if f in x else x.get("amount")) is not None
                         and abs(_d(x.get(f) if f in x else x.get("amount"))) == abs(diff)]
                problems.append({"total": t["label"], "field": f, "printed": printed,
                                 "sum_of_lines": _show(summed), "difference": _show(diff),
                                 **({"flag": "stray_value_in_total", "explained_by": stray} if stray else {})})
        ids = set(t["covers"])
        stack = [s for s in stack if not set(s["ids"]) & ids] + [{"ids": list(ids), **closed}]
    invoices = [r for r in recs if r.get("lines")]  # an invoice's printed total = the sum of its printed lines
    for r in invoices:
        values = [_d(line.get("value")) for line in r["lines"]]
        if any(v is None for v in values) or _d(r.get("amount")) is None:
            problems.append({"total": r["record_id"], "problem": "an invoice line or the invoice total has no value"})
        elif sum(values, Decimal(0)) != _d(r["amount"]):
            problems.append({"total": r["record_id"], "field": "amount", "printed": r["amount"],
                             "sum_of_lines": str(sum(values, Decimal(0))),
                             "difference": str(_d(r["amount"]) - sum(values, Decimal(0)))})
    if not totals and not invoices:
        return _check("A-03", "Line footing", None, {"reason": "no printed totals in this file"}), covered
    count = len(totals) + len(invoices)
    return _check("A-03", "Line footing", not problems,
                  {"totals": count, "footed": count - len({p["total"] for p in problems}),
                   "invoices": len(invoices), "problems": problems}), covered


def _typed(v):
    return [Decimal(x) for x in v] if isinstance(v, list) else Decimal(v)


def _show(v):
    return None if v is None else [str(x) for x in v] if isinstance(v, list) else str(v)


# ---- A-04 … A-06 ----

def _sequence(recs, controls: dict | None = None) -> dict:
    """A-04: check, invoice or voucher numbers: a duplicate blocks; a gap is listed as a question for the person.
    Vouchers are numbered per voucher type (Payment 1 and Receipt 1 are not duplicates); with the plan's
    voucher_series, gaps are listed only for the types it expects to be contiguous (batch 4a)."""
    field = next((f for f in SEQUENCES if any(r.get(f) for r in recs)), None)
    if field is None:
        return _check("A-04", "Number sequence", None, {"reason": "no check, invoice or voucher numbers"})
    typed = any(r.get("voucher_type") for r in recs)
    vtype = (lambda r: str(r.get("voucher_type") or "").strip()) if typed else (lambda r: "")
    series = {s["type"].casefold(): s["expect_contiguous"] for s in (controls or {}).get("_voucher_series", [])}
    named = (lambda t, no: f"{t} {no}") if typed else (lambda t, no: no)
    # A duplicate is the same printed number (any form, "INV-1001" too) for the same customer or vendor and voucher
    # type: two suppliers may use one number. Rows of one invoice read as separate records show up here (C5111D).
    # A composite voucher's parts ("(as per details)") print their parent's number: one voucher, counted once
    # (2026-11-30: A-04 refused the answer key's own reading of the synthetic bank book). A part with another
    # number is still counted.
    by_id = {r["record_id"]: r for r in recs}
    same_as_parent = {r["record_id"] for r in recs if r.get("parent_record_id") in by_id
                      and str(by_id[r["parent_record_id"]].get(field) or "").strip() == str(r.get(field) or "").strip()
                      and vtype(by_id[r["parent_record_id"]]) == vtype(r)}
    seen: dict = {}
    for r in recs:                # a value with no digit (" / ", an Indian bank's empty Ref No.) is no number
        if r.get(field) and re.search(r"\d", str(r[field])) and r["record_id"] not in same_as_parent:
            party = r.get("customer") or r.get("vendor") or ""
            seen.setdefault((str(party).strip().lower(), vtype(r), str(r[field]).strip()), []).append(r["record_id"])
    dupes = {named(t, no): ids for (_, t, no), ids in seen.items() if len(ids) > 1}
    # Gaps: numbers that are digits after one shared prefix ("INV-1001" -> "INV-", 1001), per voucher type
    gaps, count = [], 0
    for t in dict.fromkeys(vtype(r) for r in recs if r.get(field)):
        split = [re.fullmatch(r"(.*?)(\d+)", str(r[field]).strip()) for r in recs if r.get(field) and vtype(r) == t]
        prefixes = {m.group(1) for m in split if m}
        nums: set[int] = {int(m.group(2)) for m in split if m} if len(prefixes) == 1 and all(split) else set()
        count += len(nums)
        if series and not series.get(t.casefold(), False):
            continue                                   # not expected to be contiguous (a Journal series, say)
        prefix = next(iter(prefixes)) if nums else ""
        gaps += [named(t, f"{prefix}{n}") for n in range(min(nums), max(nums) + 1) if n not in nums] if nums else []
    return _check("A-04", "Number sequence", not dupes,
                  {"field": field, "numbers": count, "duplicates": dupes, "gaps_to_ask_about": gaps})


def _date_blocks(recs, controls, covered) -> dict:
    """A-05: each date lies inside the statement period, and inside the month a monthly total prints for it."""
    period = controls.get("_period")
    bad = []
    if period:
        bad += [{"record_id": r["record_id"], "date": r["date"], "block": period} for r in recs
                if r.get("date") and not period[0] <= r["date"] <= period[1]]
    months = 0
    for i, t in enumerate(controls.get("printed_totals", [])):
        m = re.fullmatch(r"([A-Za-z]+) (\d{4})", str(t.get("key") or ""))
        if not m or m.group(1).lower() not in MONTHS or i not in covered:
            continue
        months += 1
        block = f"{m.group(2)}-{MONTHS[m.group(1).lower()]:02d}"
        bad += [{"record_id": x, "date": r["date"], "block": block} for x in covered[i]
                for r in [next(r for r in recs if r["record_id"] == x)] if r.get("date") and r["date"][:7] != block]
    by_id = {r["record_id"]: r for r in recs}
    for b in controls.get("_date_blocks", []):          # records printed under a month heading (batch 4a)
        months += 1
        bad += [{"record_id": x, "date": by_id[x]["date"], "block": b["block"]} for x in b["records"]
                if x in by_id and by_id[x].get("date") and by_id[x]["date"][:7] != b["block"]]
    if not period and not months:
        return _check("A-05", "Dates inside printed date blocks", None, {"reason": "no printed period or monthly totals"})
    return _check("A-05", "Dates inside printed date blocks", not bad, {"period": period, "monthly_blocks": months, "outside": bad})


def _dates(recs) -> dict:
    """A-06: every record has a real date, from 1950 to two years from now (or a flag says why it has none)."""
    if not any("date" in r for r in recs):
        return _check("A-06", "Dates in range", None, {"reason": "this document has no dated records"})
    bad = [r["record_id"] for r in recs
           if (r.get("date") is None and not any(f.startswith("date_") for f in r["flags"]))
           or (r.get("date") is not None and not dates.in_range(date.fromisoformat(r["date"])))]
    return _check("A-06", "Dates in range", not bad, {"records": len(recs), "bad": bad})


# ---- A-07 statement identities ----

def _identities(recs, controls, doc_type) -> dict:
    """A-07 (inside one file): TB debits = credits; assets = liabilities + equity; the P&L lines follow from its
    sections, in the year column and in every month. Links between files are checked at job level."""
    out = []
    c = controls
    if doc_type == "trial_balance":
        dr = sum((_d(r.get("debit")) or Decimal(0) for r in recs), Decimal(0))
        cr = sum((_d(r.get("credit")) or Decimal(0) for r in recs), Decimal(0))
        out.append({"identity": "total debits = total credits", "left": str(dr), "right": str(cr), "passed": dr == cr})
    if doc_type == "balance_sheet":
        a, l, e, le = (_d(c.get(k)) for k in ("total_assets", "total_liabilities", "total_equity", "total_liabilities_and_equity"))
        if None not in (a, le):
            out.append({"identity": "assets = liabilities and equity", "left": str(a), "right": str(le), "passed": a == le})
        if None not in (l, e, le):
            out.append({"identity": "liabilities + equity = their printed total", "left": str(l + e), "right": str(le),
                        "passed": l + e == le})
    if doc_type == "profit_and_loss":
        out += _pnl(c)
    if "conversion" in c:
        out += _conversion(c)
    if not out:
        return _check("A-07", "Statement links", None, {"reason": "no identity inside this document type"})
    return _check("A-07", "Statement links", all(x["passed"] for x in out), {"identities": out})


PAISA = Decimal("0.01")
FS_STATEMENTS = ("balance_sheet", "income_statement", "cash_flow")


def _conversion(c: dict) -> list[dict]:
    """A register printed in several currencies and converted at rates printed in the file (D115). Printed figures
    only, never an outside rate: each currency's printed total x its printed rate = its printed converted value; the
    target currency's own total is its converted value; the converted values add up to the printed grand total.
    A product has more decimals than a printed amount can show (535508.55 x 89.35 = 47847688.9425): it passes when
    the printed value is the exact product, or the exact product rounded half up to the paisa/cent (the smallest unit
    that can be printed); the exact product and the remainder are always shown. One paisa more is a failure."""
    conv, totals = c["conversion"] or {}, c.get("printed_grand_total")
    to, rates, converted = conv.get("to"), conv.get("rates") or {}, conv.get("converted") or {}
    out = []
    if not to or not isinstance(totals, dict):
        return [{"identity": "printed conversion", "passed": False,
                 "problem": "the conversion needs its printed target currency and a printed total per currency"}]
    for cur, total in totals.items():
        printed = converted.get(cur)
        if cur == to:
            out.append({"identity": f"{cur} total = printed value in {to}", "total": total, "printed": printed,
                        "passed": printed is not None and Decimal(printed) == Decimal(total)})
            continue
        name = f"{cur} total x printed rate = printed value in {to}"
        if cur not in rates or printed is None:
            out.append({"identity": name, "passed": False, "total": total, "printed": printed,
                        "problem": f"no printed rate for {cur}" if cur not in rates else
                                   f"no printed value in {to} for {cur}",
                        "note": "a rate is never taken from outside the file"})
            continue
        product = Decimal(total) * Decimal(rates[cur])
        rounded = product.quantize(PAISA, ROUND_HALF_UP)
        out.append({"identity": name, "total": total, "rate": rates[cur], "exact_product": str(product),
                    "rounded_half_up_to_paisa": str(rounded), "printed": printed,
                    "remainder_below_paisa": str(Decimal(printed) - product),
                    "passed": Decimal(printed) in (product, rounded)})
    for cur in sorted(set(converted) - set(totals)):
        out.append({"identity": f"{cur} printed value in {to} has a printed total", "passed": False,
                    "problem": f"a value in {to} is printed for {cur} but no {cur} total is"})
    grand = conv.get("converted_total")
    added = sum((Decimal(v) for v in converted.values()), Decimal(0))
    out.append({"identity": f"printed values in {to} add up to the printed total", "sum": str(added), "printed": grand,
                "difference": None if grand is None else str(Decimal(grand) - added),
                "passed": grand is not None and Decimal(grand) == added})
    return out


def _pnl(c: dict) -> list[dict]:
    sections = {t["key"]: t["fields"] for t in c.get("printed_totals", []) if t.get("key") and t["sums"] == "context"}
    get = lambda name, f: _typed(sections[name][f]) if name in sections and sections[name].get(f) is not None else None
    zero = lambda f: [Decimal(0)] * len(c.get("periods", [])) if f == "period" else Decimal(0)
    sub = lambda x, y: None if x is None or y is None else [a - b for a, b in zip(x, y)] if isinstance(x, list) else x - y
    out = []
    for f, suffix in (("total", "_total"), ("period", "_period")):
        printed = lambda name: _typed(c[name + suffix]) if c.get(name + suffix) is not None else None
        gp = sub(get("income", f), get("cogs", f) if "cogs" in sections else zero(f))
        noi = sub(printed("gross_profit"), get("expenses", f))
        other = sub(get("other_income", f) if "other_income" in sections else zero(f),
                    get("other_expenses", f) if "other_expenses" in sections else zero(f))
        ni = None if printed("net_operating_income") is None or printed("net_other_income") is None else \
            _add(printed("net_operating_income"), printed("net_other_income"))
        for name, expected in (("gross_profit", gp), ("net_operating_income", noi), ("net_other_income", other),
                               ("net_income", ni)):
            if expected is not None and printed(name) is not None:
                out.append({"identity": f"{name}{suffix}", "expected": _show(expected), "printed": _show(printed(name)),
                            "passed": expected == printed(name)})
    return out


# ---- A-08 … A-13 ----

def _scale(extraction) -> dict:
    """A-08: the scale is stated, and in a file printed in units no money value has more than two decimals."""
    scale = extraction["scale_printed"]
    if scale != "units":
        return _check("A-08", "Scale sanity", True, {"scale": scale})
    money_fields = MONEY_OF.get(extraction.get("doc_type"), MONEY)
    values = [(r["record_id"], f, x) for r in extraction["records"] for f in money_fields if r.get(f) is not None
              for x in (r[f] if isinstance(r[f], list) else list(r[f].values()) if isinstance(r[f], dict) else [r[f]])]
    bad = [f"{rid}.{f}={x}" for rid, f, x in values if Decimal(x) != Decimal(x).quantize(Decimal("0.01"))]
    return _check("A-08", "Scale sanity", not bad, {"scale": scale, "values": len(values), "more_than_cents": bad})


def _an_entry(r: dict) -> bool:
    """A line that is an entry whatever its words: it has its own voucher, invoice or check number, or it is a part
    of a composite voucher (a ledger name). A party called "Total Pack" is a supplier, not a totals line."""
    return bool(r.get("parent_record_id") or any(r.get(k) for k in SEQUENCES))


# A document type whose records are labelled line items, where "Total income" or "Total assets" is a line item in its
# own right (a statement's line), not a totals line: only the b/f, c/o and "as per details" words count there.
LINE_ITEM_TYPES = {"financial_statements"}
NOT_A_RECORD_LINE_ITEMS = re.compile(r"(?i)\(as per details\)|\bb/f\b|\bc/o\b|brought forward|carried forward")


def _no_record_lines(recs, doc_type: str | None = None) -> dict:
    """A-09: "(as per details)", b/f, c/o, totals and opening/closing lines are never records. A composite
    "(as per details)" voucher the recipe read with its parts (is_composite; its parts carry the money, A-14) is the
    one exception: it is kept as the parent of its parts, never counted as money itself."""
    words = NOT_A_RECORD_LINE_ITEMS if doc_type in LINE_ITEM_TYPES else NOT_A_RECORD
    bad = [r["record_id"] for r in recs if not r.get("is_composite") and not _an_entry(r)
           and words.search((r.get("description") or r.get("label") or "").strip())]
    return _check("A-09", "No-record lines", not bad, {"counted_by_mistake": bad})


def _coverage(extraction) -> dict:
    """A-10: every money value in the file was used or skipped with a reason. Unused money must be 0."""
    cov = extraction["coverage"]
    unused = cov["money_tokens"] - cov["money_tokens_assigned"]
    # a file that prints money but yields no record at all was not read, whatever its rows were skipped as
    # (J-2026-844864: a plan classed every data row "informational" and passed with 0 records)
    nothing = cov["money_tokens"] > 0 and not extraction["records"]
    return _check("A-10", "Coverage", unused == 0 and not nothing,
                  {"money_values": cov["money_tokens"], "used": cov["money_tokens_assigned"], "unused": unused,
                   **({"records": 0, "why": "the file prints money but the plan read no record: every row was "
                                            "skipped; check the row classes and each region's columns"}
                      if nothing else {})})


def _flags_and_controls(extraction, inv: dict | None = None) -> dict:
    """A-11: output matches the schema, every flag is on the closed list, the document's controls are printed. A
    balance the file itself does not print is not required (it is `no_printed_total`); one it prints must be read."""
    problems = [f"flag {f['code']!r} is not on the closed list" for f in extraction["flags"] if f["code"] not in CODES]
    absent = not_printed(extraction["doc_type"], extraction["controls"], inv)
    problems += [f"{c} missing" for c in REQUIRED.get(extraction["doc_type"], [])
                 if extraction["controls"].get(c) in (None, {}, []) and c not in absent]
    derived = extraction["controls"].get("_derived") or {}       # worked out by the reader, though the file prints it
    texts = [c.get("printed_text") or "" for c in (inv or {}).get("cells", {}).values()]
    problems += [f"{c} missing" for c in REQUIRED.get(extraction["doc_type"], [])
                 if c in derived and c in BALANCE_LABELS and any(BALANCE_LABELS[c].search(t) for t in texts)]
    if extraction["doc_type"] == "financial_statements":   # 04 §6.3: `statement` is one of three codes (B1, 2026-11-14)
        problems += [f"{r['record_id']}: statement {r.get('statement')!r} is not balance_sheet, income_statement or "
                     f"cash_flow" for r in extraction["records"] if r.get("statement") not in FS_STATEMENTS]
        # both step-8 engines refuse a statement line with no period_start or period_end (v34 §2.1); found here, while
        # the reading plan can still read it, not two steps later (J-2026-844864: 19 step-8 tries, every one refused)
        # Income statement and cash flow lines cover a span, so both ends are required. A balance sheet line is "as at"
        # one day and many files print no start for it (the Crown Crafts statements CSV): not decided here.
        problems += [f"{r['record_id']}: {f} is empty (a statement line needs the period it covers; a quarter label "
                     f"column can give period_start with \"format\": \"quarter\")"
                     for r in extraction["records"] if r.get("statement") in ("income_statement", "cash_flow")
                     for f in ("period_start", "period_end") if not r.get(f)]
    if extraction["doc_type"] == "account_ledger":   # what step 6 needs to lock it (decision 17), found here, where a
        from pg.freeze.store import ledger_problems  # diagnosis can still add it to the reading plan
        problems += ledger_problems(extraction["controls"])
    try:
        jsonschema.validate(extraction, SCHEMA)
    except jsonschema.ValidationError as e:
        problems.append(f"schema: {e.message}")
    return _check("A-11", "Flags and controls", not problems,
                  {"problems": problems, **({"not_printed": absent} if absent else {})})


def _provenance(extraction, inv) -> dict:
    """A-12: every value is exactly what its cell prints, and every amount has its cell's digits (the sign comes
    from the column or section, so it is compared in layer b and by the tester)."""
    problems = check_records(extraction, inv)
    scale = extraction["scale_printed"]
    for r in extraction["records"]:
        for field, cid in r["cells"].items():
            cell_value = inv["cells"][cid]["value"]
            mine = r.get("amount") if field in ("amount_in", "amount_out") else r.get(field)
            summed = any(k.startswith(f"{field}#") for k in r["cells"])  # several lines added into one value
            if cell_value is None or mine is None or isinstance(mine, list) or field in r.get("spans", {}) or summed \
                    or "#" in field:
                continue
            try:            # a line printed in another scale than the file (a per-share line) carries its own
                if field in ("amount_in", "amount_out", "debit", "credit") and Decimal(cell_value) == 0                         and Decimal(mine) != 0:
                    continue        # a zero on the side the line does not use: the amount is the other side's
                expected = abs(money.scaled(Decimal(cell_value), r.get("scale") or scale))
                if abs(Decimal(mine)) != expected:
                    problems.append(f"{r['record_id']}.{field}: says {mine}, cell {cid} is {expected}")
            except ArithmeticError:
                continue  # a text cell (a date, a name): its characters were compared above
    return _check("A-12", "Provenance (re-read)", not problems, {"problems": problems})


def _unresolved(recs) -> dict:
    """A-13: a record with a flag that puts its value in doubt blocks the file until the flag is resolved."""
    open_flags = {r["record_id"]: sorted(set(r["flags"]) & BLOCKING) for r in recs if set(r["flags"]) & BLOCKING}
    return _check("A-13", "Unresolved flags block", not open_flags, {"open": open_flags})


# ---- diagnosis of a failed layer (a): delta signatures (04 §4.8) ----

AMOUNTS = ("amount", "debit", "credit", "total")


def diagnose(layer_a: dict, extraction: dict, inv: dict | None) -> list[dict]:
    """One entry per failed difference: {"check_id", "where", "difference", "signatures": [...]}."""
    out = []
    for check in layer_a.get("checks", []):
        if check["passed"] is not False:
            continue
        for where, diff in _differences(check):
            out.append({"check_id": check["check_id"], "where": where, "difference": str(diff),
                        "signatures": _signatures(diff, extraction, inv) or
                        [{"cause": "unexplained", "detail": "no signature fits: ask the person where the difference is"}]})
    return out


def _differences(check: dict) -> list[tuple[str, Decimal]]:
    ev, out = check["evidence"], []
    for f in ev.get("failed", []):  # A-01
        if f.get("expected") is not None and f.get("printed") is not None:
            out.append((f["control"], Decimal(f["printed"]) - Decimal(f["expected"])))
        elif f.get("sum") is not None:
            out.append((f["control"], Decimal(f["printed"]) - Decimal(f["sum"])))
        elif f.get("printed_ending") is not None:
            out.append((f["control"], Decimal(f["printed_ending"]) - Decimal(f["beginning"]) - Decimal(f["movement"])))
    for b in ev.get("breaks", []):  # A-02
        if b.get("expected") is not None and b.get("printed") is not None:
            out.append((b.get("record_id") or f"daily {b.get('daily_balance')}", Decimal(b["printed"]) - Decimal(b["expected"])))
    for p in ev.get("problems", []):  # A-03
        if isinstance(p, dict) and p.get("difference") and not isinstance(p["difference"], list):
            out.append((p["total"], Decimal(p["difference"])))
    return [(w, d) for w, d in out if d != 0]


def _signatures(diff: Decimal, ext: dict, inv: dict | None) -> list[dict]:
    size, out = abs(diff), []
    used = {c for r in ext["records"] for c in r.get("cells", {}).values()}
    for cid, cell in (inv or {}).get("cells", {}).items():
        if cell["kind"] == "money" and cell.get("value") is not None and cid not in used and abs(Decimal(cell["value"])) == size:
            out.append({"cause": "orphan_or_stray_value", "detail": f"{cell['printed_text']!r} is in the file but in no record",
                        "locator": cell["locator"]})
    for r in ext["records"]:
        for f in AMOUNTS:
            v = r.get(f)
            if v is None or isinstance(v, list) or Decimal(v) == 0:
                continue
            a = abs(Decimal(v))
            if a == size:
                out.append({"cause": "missing_extra_or_duplicated_record", "record_id": r["record_id"], "field": f})
            elif a * 2 == size:
                out.append({"cause": "sign_flipped", "record_id": r["record_id"], "field": f})
            elif any(a * Decimal(10) ** k == size + a or a * Decimal(10) ** k == a - size for k in (-3, -2, -1, 1, 2, 3)):
                out.append({"cause": "digit_spill_or_scale", "record_id": r["record_id"], "field": f})
    for t in ext["controls"].get("printed_totals", []):
        if any(not isinstance(v, list) and v is not None and abs(Decimal(v)) == size for v in t["fields"].values()):
            out.append({"cause": "subtotal_counted_as_record", "detail": f"{t['label']!r} prints this amount"})
    if not out and (size * 100) % 9 == 0:
        out.append({"cause": "transposition", "detail": "the difference in cents divides by 9: two digits may be swapped"})
    return out[:10]


# ---- links between the job's files (A-07, A-15) ----

CREDIT_SECTIONS = {"liabilities", "equity", "income", "other_income"}


def links(extractions: dict[str, dict]) -> dict:
    """extractions: file name -> reader A's extraction. {"links": [...], "differences": n}"""
    by_type: dict = {}
    for name, ext in extractions.items():
        if ext and ext["status"] == "extracted":
            by_type.setdefault(ext["doc_type"], []).append((name, ext))
    sources = [(name, _accounts(ext)) for t in ("trial_balance", "balance_sheet", "general_ledger", "profit_and_loss")
               for name, ext in by_type.get(t, [])]
    links = []
    for i, (n1, acc1) in enumerate(sources):
        for n2, acc2 in sources[i + 1:]:
            for code in sorted(set(acc1) & set(acc2)):
                links.append({"link": f"account {code}", "files": [n1, n2], "values": [str(acc1[code]), str(acc2[code])],
                              "agree": acc1[code] == acc2[code]})
    for pl_name, pl in by_type.get("profit_and_loss", []):
        for bs_name, bs in by_type.get("balance_sheet", []):
            ni = next((r.get("amount") for r in bs["records"] if re.fullmatch(r"(?i)net income", r.get("label") or "")), None)
            if ni is not None and pl["controls"].get("net_income_total") is not None:
                links.append({"link": "net income", "files": [pl_name, bs_name],
                              "values": [pl["controls"]["net_income_total"], ni],
                              "agree": Decimal(pl["controls"]["net_income_total"]) == Decimal(ni)})
        for sr_name, sr in by_type.get("sales_register", []):
            sales = sum((Decimal(r["amount"]) for r in sr["records"] if r.get("amount") is not None), Decimal(0))
            income = pl["controls"].get("section_totals", {}).get("income")
            if income is not None:
                links.append({"link": "sales register vs P&L income", "files": [sr_name, pl_name],
                              "values": [str(sales), income], "agree": sales == Decimal(income), "explain_if_different": True})
    return {"links": links, "differences": sum(1 for x in links if not x["agree"])}


def _accounts(ext: dict) -> dict[str, Decimal]:
    """Account number -> balance (debit-positive) as this file prints it."""
    out = {}
    if ext["doc_type"] == "general_ledger":
        for name, v in (ext["controls"].get("accounts") or {}).items():
            code = _code(name)
            if code and v.get("ending") is not None and v.get("beginning") is not None:
                out[code] = Decimal(v["ending"])
        return out
    for r in ext["records"]:
        code = _code(r.get("code") or r.get("account") or r.get("label") or "")
        if not code:
            continue
        if "debit" in r or "credit" in r:
            out[code] = Decimal(r.get("debit") or 0) - Decimal(r.get("credit") or 0)
        elif r.get("amount") is not None or r.get("total") is not None:
            v = Decimal(r.get("amount") if r.get("amount") is not None else r["total"])
            out[code] = -v if r.get("section") in CREDIT_SECTIONS else v
    return out


def _code(text: str) -> str | None:
    m = re.match(r"\s*(\d{3,6})\b", str(text))
    return m.group(1) if m else None
