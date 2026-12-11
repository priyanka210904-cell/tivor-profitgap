"""Engine A (OFX, QFX and .qbo bank downloads; 04 §5.4): our own scanner over the decoded, sanitized text.

OFX 1.x is SGML (leaf tags are never closed), OFX 2.x is XML; a `.qbo` QuickBooks download and a `.qfx` Quicken file
are OFX. The scanner reads both forms the same way: it walks the tags in order, keeps a stack of open aggregates and
takes every leaf's text exactly as printed. It never converts a time to UTC: the posting date is the first 8
characters of DTPOSTED ("20240115233000[-5:EST]" is 15 January as printed; in UTC it is the 16th).
OFX allows a comma as the decimal mark (spec 3.2.9.1): "-12,50" is a legal amount.

    inv, extraction = read(data, file_sha256, ctx)   # bank_statement (STMTRS) or credit_card_statement (CCSTMTRS)
"""

from __future__ import annotations

import re
from collections import Counter

from pg.core import date_reading, money
from pg.parsers.structured import Builder, refused
from pg.parsers.xmlsafe import Refused, clean_text

ENGINE = "A:ofx-scan@1.0"
TOKEN = re.compile(r"<(/?)([A-Za-z0-9.]+)>([^<]*)")
DEBIT_TYPES = {"DEBIT", "PAYMENT", "CHECK", "ATM", "POS", "FEE", "SRVCHG", "DIRECTDEBIT", "REPEATPMT", "CASH"}
CREDIT_TYPES = {"CREDIT", "DEP", "INT", "DIV", "DIRECTDEP"}


def leaves(text: str) -> list[tuple[str, str, str]]:
    """[(path, tag, printed text)] for every leaf, in file order. Path = /OFX[1]/…/TAG[n] (1-based, as XPath)."""
    start = text.find("<OFX>")
    body = text[start:] if start >= 0 else text
    stack: list[str] = []                       # open aggregates as "TAG[n]"
    counts: list[Counter] = [Counter()]          # child counts per open level
    out = []
    tokens = list(TOKEN.finditer(body))
    for i, m in enumerate(tokens):
        closing, tag, after = m.group(1) == "/", m.group(2).upper(), m.group(3)
        if closing:
            name = tag
            if stack and stack[-1].split("[")[0] == name:
                stack.pop()
                counts.pop()
            continue
        value = unescape(after.strip())
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        is_leaf = bool(value) or (nxt is not None and nxt.group(1) == "/" and nxt.group(2).upper() == tag)
        counts[-1][tag] += 1
        step = f"{tag}[{counts[-1][tag]}]"
        if is_leaf:
            out.append(("/" + "/".join(stack + [step]), tag, value))
        else:
            stack.append(step)
            counts.append(Counter())
    return out


def unescape(s: str) -> str:
    """The character a person reads: XML's five named entities and numeric references decoded (sanitize escaped a
    raw '&' first, so every '&' here starts an entity)."""
    def ref(m):
        body = m.group(1)
        if body.startswith("#x") or body.startswith("#X"):
            return chr(int(body[2:], 16))
        if body.startswith("#"):
            return chr(int(body[1:]))
        return {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}.get(body, m.group(0))
    return re.sub(r"&(#[xX][0-9a-fA-F]+|#\d+|[A-Za-z]+);", ref, s)


def amount(raw: str):
    """(value, problem). Comma decimals are legal OFX."""
    s = raw.strip()
    convention = "comma" if re.fullmatch(r"[+-]?\d+,\d+", s) else "dot"
    n = money.parse(s, convention)
    if n is None or n.value is None:
        return None, (n.problem if n is not None and n.problem else "unknown_with_money")
    return str(n.value), None


def posting_date(raw: str):
    """(ISO date of the first 8 characters, problem)."""
    if not re.fullmatch(r"\d{8}.*", raw.strip()):
        return None, "date_impossible"
    s = raw.strip()
    try:
        from datetime import date
        d = date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None, "date_impossible"
    return d.isoformat(), (None if date_reading.in_range(d) else "date_out_of_range")


def read(data: bytes, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    try:
        text, notes = clean_text(data)
    except Refused as e:
        return refused(ctx, "A", ENGINE, str(e))
    found = leaves(text)
    if not any(tag == "STMTTRN" or "/STMTTRN[" in path for path, tag, _ in found):
        if not any("STMTRS[" in p for p, _, _ in found):
            return refused(ctx, "A", ENGINE, "no OFX statement found in the file")
    b = Builder(ENGINE, "ofx", file_sha256)
    for note in notes:
        b.flag("encoding_uncertain", note)
    by_parent: dict[str, dict[str, tuple[str, str]]] = {}
    order: list[str] = []
    for path, tag, value in found:
        parent = path.rsplit("/", 1)[0]
        if parent not in by_parent:
            by_parent[parent] = {}
            order.append(parent)
        by_parent[parent][tag] = (path, value)
    card = any("CCSTMTRS[" in p for p in order)
    doc_type = "credit_card_statement" if card else "bank_statement"
    statements = sorted({re.sub(r"(CC)?STMTRS\[\d+\].*", "", p) for p in order if "STMTRS[" in p})
    if len(statements) > 1:
        b.flag("unknown_with_money", f"{len(statements)} statements in one file: read together, check by account")
    line = 0
    fitids = Counter()
    for parent in order:
        if not re.search(r"/STMTTRN\[\d+\]$", parent):
            continue
        line += 1
        f = by_parent[parent]
        fields, values, flags = {}, {}, []
        if "DTPOSTED" in f:
            p, v = f["DTPOSTED"]
            iso, problem = posting_date(v)
            fields["date"] = (b.cell(v, p, line, "date", iso), iso)
            flags += [problem] if problem else []
        if "TRNAMT" in f:
            p, v = f["TRNAMT"]
            val, problem = amount(v)
            fields["amount"] = (b.cell(v, p, line, "money", val), val)
            flags += [problem] if problem else []
            kind = f.get("TRNTYPE", ("", ""))[1].upper()
            if val is not None and ((kind in DEBIT_TYPES and not val.startswith("-") and val != "0")
                                    or (kind in CREDIT_TYPES and val.startswith("-"))):
                flags.append("sign_mismatch")
        for tag, name in (("NAME", "description"), ("MEMO", "memo"), ("FITID", "reference"),
                          ("CHECKNUM", "check_number"), ("TRNTYPE", "type")):
            if tag in f:
                p, v = f[tag]
                fields[name] = (b.cell(v, p, line), v)
        if "description" not in fields and "memo" in fields:
            values["description"] = fields["memo"][1]
        if "reference" in fields:
            fitids[fields["reference"][1]] += 1
        b.record(line, parent, fields, values, flags)
    for rec in b.records:
        if rec.get("reference") and fitids[rec["reference"]] > 1:
            rec["flags"] = sorted(set(rec["flags"]) | {"voucher_duplicate"})
            b.flag("voucher_duplicate", f"{rec['record_id']}: FITID {rec['reference']} appears "
                                        f"{fitids[rec['reference']]} times", rec["locator"]["xpath"])
    _controls(b, by_parent, order, card, ctx, line)
    return b.inventory(), b.extraction(ctx, "A", doc_type)


def _controls(b: Builder, by_parent: dict, order: list[str], card: bool, ctx: dict, line: int) -> None:
    ctl_line = line + 1
    for parent in order:
        f = by_parent[parent]
        if re.search(r"/LEDGERBAL\[1\]$", parent) and "BALAMT" in f:
            p, v = f["BALAMT"]
            val, _ = amount(v)
            b.control("new_balance" if card else "closing_balance", b.cell(v, p, ctl_line, "money", val), val)
            if "DTASOF" in f:
                p2, v2 = f["DTASOF"]
                iso, _ = posting_date(v2)
                b.control("balance_date", b.cell(v2, p2, ctl_line, "date", iso), iso)
        if re.search(r"/AVAILBAL\[1\]$", parent) and "BALAMT" in f:
            p, v = f["BALAMT"]
            val, _ = amount(v)
            b.control("available_balance", b.cell(v, p, ctl_line + 1, "money", val), val)
        if re.search(r"/BANKTRANLIST\[1\]$", parent):
            for tag, name in (("DTSTART", "period_start"), ("DTEND", "period_end")):
                if tag in f:
                    p, v = f[tag]
                    iso, _ = posting_date(v)
                    b.control(name, b.cell(v, p, ctl_line + 2, "date", iso), iso)
        if re.search(r"/(CC)?STMTRS\[1\]$", parent) and "CURDEF" in f:
            p, v = f["CURDEF"]
            b.control("currency_printed", b.cell(v, p, ctl_line + 3), v)
            if v.upper() != (ctx.get("currency") or v).upper():
                b.flag("unknown_with_money", f"the file's currency {v} is not the client's currency "
                                             f"{ctx.get('currency')}: a person decides", p)
        if re.search(r"/(BANK|CC)ACCTFROM\[1\]$", parent) and "ACCTID" in f:
            p, v = f["ACCTID"]
            b.control("account", b.cell(v, p, ctl_line + 4), v)
