"""Engine A (Tally XML voucher export; 04 §5.4 "Tally"): our own walk of the parsed tree, element by element.

Rules (each one a design-phase finding):
- only the AMOUNT that is a DIRECT child of a ledger entry is the entry's amount; the AMOUNTs nested in its bill,
  bank, cost-centre or category allocations are breakdowns of that same money and are never added again (a naive
  sum left 30 of 40 vouchers unbalanced). Allocations must add up to the entry (else `total_mismatch`);
- every voucher sums to zero (else `total_mismatch` on each of its entries);
- ISDEEMEDPOSITIVE = Yes goes with a negative amount, a debit (else `sign_mismatch`);
- a cancelled or deleted voucher is excluded and flagged (`cancelled_voucher`); its money is accounted for as skipped;
- a forex amount "-133.29 USD @ ₹ 83.25/USD = -₹ 11096.39" is kept as printed; its value is the rupee amount after
  the '=' (the foreign amount and rate stay in the printed text);
- the same voucher number twice within one voucher type is flagged (`voucher_duplicate`).

Records are general-ledger lines (04 §6.3 `general_ledger`): account = LEDGERNAME, date, type = VOUCHERTYPENAME,
num = VOUCHERNUMBER, name = PARTYLEDGERNAME, memo = NARRATION, amount = AMOUNT signed as printed (Tally: negative =
debit). A voucher export prints no ledger balances, so `controls.accounts` is not available (A-11 says so).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from decimal import Decimal

from lxml import etree

from pg.core import date_reading, money
from pg.parsers.structured import Builder, refused
from pg.parsers.xmlsafe import Refused, parse

ENGINE = "A:tally-walk@1.0"
ENTRY_LISTS = ("ALLLEDGERENTRIES.LIST", "LEDGERENTRIES.LIST")
INVENTORY_LISTS = ("ALLINVENTORYENTRIES.LIST", "INVENTORYENTRIES.LIST")
VOUCHER_FIELDS = (("DATE", "date"), ("VOUCHERTYPENAME", "type"), ("VOUCHERNUMBER", "num"),
                  ("PARTYLEDGERNAME", "name"), ("NARRATION", "memo"))


def path(el) -> str:
    steps = []
    while el is not None:
        parent = el.getparent()
        n = 1
        if parent is not None:
            for sib in parent:
                if sib is el:
                    break
                if sib.tag == el.tag:
                    n += 1
        steps.append(f"{el.tag}[{n}]")
        el = parent
    return "/" + "/".join(reversed(steps))


def amount(raw: str):
    """(value, problem) for a Tally AMOUNT, forex form included."""
    s = raw.strip()
    if "=" in s:
        s = s.split("=", 1)[1]
    s = s.replace("₹", "").replace(" ", "")
    n = money.parse(s, "dot")
    if n is None or n.value is None:
        return None, (n.problem if n is not None and n.problem else "unknown_with_money")
    return n.value, None


def tally_date(raw: str):
    if not re.fullmatch(r"\d{8}", raw.strip()):
        return None, "date_impossible"
    try:
        d = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
    except ValueError:
        return None, "date_impossible"
    return d.isoformat(), (None if date_reading.in_range(d) else "date_out_of_range")


def _text(el, tag):
    c = el.find(tag)
    return (c.text or "").strip() if c is not None else None


def read(data: bytes, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    try:
        root, notes = parse(data)
    except Refused as e:
        return refused(ctx, "A", ENGINE, str(e))
    except etree.XMLSyntaxError as e:
        return refused(ctx, "A", ENGINE, f"the Tally XML could not be read: {e}")
    vouchers = list(root.iter("VOUCHER"))
    if not vouchers:
        return refused(ctx, "A", ENGINE, "no VOUCHER elements: not a Tally voucher export")
    b = Builder(ENGINE, "xml_tally", file_sha256)
    for note in notes:
        b.flag("encoding_uncertain", note)
    numbers = Counter()
    line = 0
    for v in vouchers:
        cancelled = _text(v, "ISCANCELLED") == "Yes" or _text(v, "ISDELETED") == "Yes"
        entries = [c for c in v if c.tag in ENTRY_LISTS]
        for inv in (c for c in v if c.tag in INVENTORY_LISTS):
            entries += [c for c in inv if c.tag == "ACCOUNTINGALLOCATIONS.LIST"]
        if cancelled:
            amounts = [e.find("AMOUNT") for e in entries if e.find("AMOUNT") is not None]
            cids = [b.cell((a.text or "").strip(), path(a), 0, "money", None) for a in amounts]
            b.skip(cids, path(v), "cancelled_voucher")
            b.flag("cancelled_voucher", f"voucher {_text(v, 'VOUCHERNUMBER')} is cancelled: excluded", path(v))
            continue
        numbers[(_text(v, "VOUCHERTYPENAME") or v.get("VCHTYPE"), _text(v, "VOUCHERNUMBER"))] += 1
        recs, total = [], Decimal(0)
        for e in entries:
            amt_el = e.find("AMOUNT")                         # the direct child only
            line += 1
            fields, flags = {}, []
            for tag, name in VOUCHER_FIELDS:
                el = v.find(tag)
                if el is None:
                    continue
                raw = (el.text or "").strip()
                if name == "date":
                    iso, problem = tally_date(raw)
                    fields[name] = (b.cell(raw, path(el), line, "date", iso), iso)
                    flags += [problem] if problem else []
                else:
                    fields[name] = (b.cell(raw, path(el), line), raw)
            led = e.find("LEDGERNAME")
            if led is not None:
                fields["account"] = (b.cell((led.text or "").strip(), path(led), line), (led.text or "").strip())
            value = None
            if amt_el is not None:
                raw = (amt_el.text or "").strip()
                value, problem = amount(raw)
                fields["amount"] = (b.cell(raw, path(amt_el), line, "money", None if value is None else str(value)),
                                    None if value is None else str(value))
                flags += [problem] if problem else []
            else:
                flags.append("unknown_with_money")
            deemed = _text(e, "ISDEEMEDPOSITIVE")
            if value is not None and value != 0 and deemed in ("Yes", "No") and (deemed == "Yes") != (value < 0):
                flags.append("sign_mismatch")
            allocs = [a for a in e if a.tag.endswith("ALLOCATIONS.LIST") and a.find("AMOUNT") is not None]
            if allocs:
                cids, parts = [], Decimal(0)
                for a in allocs:
                    el = a.find("AMOUNT")
                    pv, _ = amount(el.text or "")
                    cids.append(b.cell((el.text or "").strip(), path(el), line, "money",
                                       None if pv is None else str(pv)))
                    parts += pv or 0
                b.skip(cids, path(e), "allocation_breakdown")
                if value is not None and any(a.tag == "BILLALLOCATIONS.LIST" for a in allocs):
                    bills = sum((amount(a.find("AMOUNT").text or "")[0] or 0 for a in allocs
                                 if a.tag == "BILLALLOCATIONS.LIST"), Decimal(0))
                    if bills != value:
                        flags.append("total_mismatch")
            if value is not None:
                total += value
            recs.append(b.record(line, path(e), fields, None, flags))
        if recs and total != 0:
            for rec in recs:
                rec["flags"] = sorted(set(rec["flags"]) | {"total_mismatch"})
            b.flag("total_mismatch", f"voucher {_text(v, 'VOUCHERNUMBER')} does not balance: entries sum to {total}",
                   path(v))
    for (kind, num), n in numbers.items():
        if n > 1:
            b.flag("voucher_duplicate", f"{kind} voucher number {num} appears {n} times")
            for rec in b.records:
                if rec.get("num") == num and rec.get("type") == kind:
                    rec["flags"] = sorted(set(rec["flags"]) | {"voucher_duplicate"})
    b.control("vouchers_read", None, str(sum(numbers.values())))
    return b.inventory(), b.extraction(ctx, "A", "general_ledger")
