"""Engine B (Tally XML voucher export; 04 §5.4): the same job as engine A, done differently. It first validates every
field it uses against our own structural schema (`tally_voucher.xsd`, next to this file: DATE as YYYYMMDD, AMOUNT as a
signed decimal or the forex form, ISDEEMEDPOSITIVE as Yes/No) with lxml's XML Schema validator, then selects the
values with XPath expressions. It never uses engine A's walk.

The spec names xmlschema 4.3.2 for the schema check; it cannot be installed in this build environment, so lxml's own
validator (libxml2) runs the same XSD (deviation recorded in build/PROGRESS.md). A schema error is reported per
element (`unknown_with_money` on an amount, `date_impossible` on a date); the rest of the file is still read.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree

from pg.core import date_reading
from pg.parsers.structured import Builder, refused
from pg.parsers.xmlsafe import Refused, parse

ENGINE = "B:tally-xsd@1.0"
XSD = Path(__file__).with_name("tally_voucher.xsd")
DATE_RE = re.compile(r"(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")
AMOUNT_RE = re.compile(r"-?\d+(\.\d{1,4})?|-?\d+(\.\d+)? [A-Z]{3} @ .+ = -?.?\s?\d+(\.\d+)?")


def _schema():
    return etree.XMLSchema(etree.parse(str(XSD)))


def where(el) -> str:
    """Path with a 1-based position on every step, from XPath's own count of preceding same-name siblings."""
    out = []
    for node in [el] + list(el.iterancestors()):
        n = int(node.xpath("count(preceding-sibling::*[name()=$t])", t=node.tag)) + 1
        out.append(f"{node.tag}[{n}]")
    return "/" + "/".join(reversed(out))


def value_of(raw: str):
    text = raw.strip()
    if not AMOUNT_RE.fullmatch(text):
        return None, "unknown_with_money"
    rupees = text.split("=")[-1]
    digits = re.sub(r"[^0-9.\-]", "", rupees)
    try:
        return Decimal(digits), None
    except InvalidOperation:
        return None, "unknown_with_money"


def date_of(raw: str):
    text = raw.strip()
    if not DATE_RE.fullmatch(text):
        return None, "date_impossible"
    try:
        d = date(int(text[0:4]), int(text[4:6]), int(text[6:8]))
    except ValueError:
        return None, "date_impossible"
    return d.isoformat(), (None if date_reading.in_range(d) else "date_out_of_range")


def read(data: bytes, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    try:
        root, notes = parse(data)
    except Refused as e:
        return refused(ctx, "B", ENGINE, str(e))
    except etree.XMLSyntaxError as e:
        return refused(ctx, "B", ENGINE, f"the Tally XML could not be read: {e}")
    if not root.xpath("//VOUCHER"):
        return refused(ctx, "B", ENGINE, "no VOUCHER elements: not a Tally voucher export")
    b = Builder(ENGINE, "xml_tally", file_sha256)
    for note in notes:
        b.flag("encoding_uncertain", note)
    schema = _schema()
    for v in root.xpath("//VOUCHER"):
        if not schema.validate(etree.ElementTree(etree.fromstring(etree.tostring(v)))):
            for err in schema.error_log:
                b.flag("unknown_with_money", f"voucher {v.findtext('VOUCHERNUMBER')}: schema: {err.message}",
                       where(v))
    seen = defaultdict(int)
    line = 0
    for v in root.xpath("//VOUCHER"):
        num, kind = v.findtext("VOUCHERNUMBER"), v.findtext("VOUCHERTYPENAME") or v.get("VCHTYPE")
        if v.xpath("ISCANCELLED[normalize-space()='Yes'] | ISDELETED[normalize-space()='Yes']"):
            amts = v.xpath("ALLLEDGERENTRIES.LIST/AMOUNT | LEDGERENTRIES.LIST/AMOUNT"
                           " | ALLINVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST/AMOUNT"
                           " | INVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST/AMOUNT")
            b.skip([b.cell((a.text or "").strip(), where(a), 0, "money") for a in amts], where(v), "cancelled_voucher")
            b.flag("cancelled_voucher", f"voucher {num} is cancelled: excluded", where(v))
            continue
        seen[(kind, num)] += 1
        entries = v.xpath("ALLLEDGERENTRIES.LIST | LEDGERENTRIES.LIST"
                          " | ALLINVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST"
                          " | INVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST")
        total, recs = Decimal(0), []
        for e in entries:
            line += 1
            fields, flags = {}, []
            for tag, name in (("DATE", "date"), ("VOUCHERTYPENAME", "type"), ("VOUCHERNUMBER", "num"),
                              ("PARTYLEDGERNAME", "name"), ("NARRATION", "memo")):
                hit = v.xpath(tag)
                if not hit:
                    continue
                raw = (hit[0].text or "").strip()
                if name == "date":
                    iso, problem = date_of(raw)
                    fields["date"] = (b.cell(raw, where(hit[0]), line, "date", iso), iso)
                    if problem:
                        flags.append(problem)
                else:
                    fields[name] = (b.cell(raw, where(hit[0]), line), raw)
            led = e.xpath("LEDGERNAME")
            if led:
                txt = (led[0].text or "").strip()
                fields["account"] = (b.cell(txt, where(led[0]), line), txt)
            amt = e.xpath("AMOUNT")                       # a direct child: allocations are below other children
            val = None
            if amt:
                raw = (amt[0].text or "").strip()
                val, problem = value_of(raw)
                text = None if val is None else str(val)
                fields["amount"] = (b.cell(raw, where(amt[0]), line, "money", text), text)
                if problem:
                    flags.append(problem)
            else:
                flags.append("unknown_with_money")
            deemed = e.findtext("ISDEEMEDPOSITIVE")
            if val is not None and val != 0 and deemed and deemed.strip() in ("Yes", "No") \
                    and (deemed.strip() == "Yes") is not (val < 0):
                flags.append("sign_mismatch")
            nested = e.xpath("*[substring(name(), string-length(name()) - 15) = 'ALLOCATIONS.LIST']/AMOUNT")
            if nested:
                b.skip([b.cell((a.text or "").strip(), where(a), line, "money") for a in nested], where(e),
                       "allocation_breakdown")
                bills = e.xpath("BILLALLOCATIONS.LIST/AMOUNT")
                if bills and val is not None:
                    parts = [value_of(x.text or "")[0] for x in bills]
                    if None in parts or sum(parts, Decimal(0)) != val:
                        flags.append("total_mismatch")
            if val is not None:
                total += val
            recs.append(b.record(line, where(e), fields, None, flags))
        if recs and total != 0:
            for rec in recs:
                rec["flags"] = sorted(set(rec["flags"]) | {"total_mismatch"})
            b.flag("total_mismatch", f"voucher {num} does not balance: entries sum to {total}", where(v))
    for (kind, num), n in seen.items():
        if n > 1:
            b.flag("voucher_duplicate", f"{kind} voucher number {num} appears {n} times")
            for rec in b.records:
                if rec.get("num") == num and rec.get("type") == kind:
                    rec["flags"] = sorted(set(rec["flags"]) | {"voucher_duplicate"})
    b.control("vouchers_read", None, str(sum(seen.values())))
    return b.inventory(), b.extraction(ctx, "B", "general_ledger")
