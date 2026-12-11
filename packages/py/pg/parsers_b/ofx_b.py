"""Engine B (OFX, QFX, .qbo; 04 §5.4): the same job as engine A, done differently. It turns the OFX body into a well-formed
XML tree itself (OFX 1.x SGML leaves are closed by their next tag; OFX 2.x is XML already), parses that tree with the
hardened lxml parser and walks it element by element. It never uses engine A's scanner.

The spec's second engine is ofxtools 1.1.1; it cannot be installed in this build environment (no package index), so
this independent tree reader takes its place (deviation recorded in build/PROGRESS.md). Like engine A it keeps every
printed string and takes the posting date from the first 8 characters of DTPOSTED.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from lxml import etree

from pg.core import date_reading
from pg.parsers.structured import Builder, refused
from pg.parsers.xmlsafe import PARSER, Refused, clean_text

ENGINE = "B:ofx-tree@1.0"


def to_xml(text: str) -> str:
    """The OFX body as XML: every SGML leaf (an open tag followed by text) gets its closing tag."""
    body = text[text.find("<OFX>"):] if "<OFX>" in text else text
    body = re.sub(r"<\?[^>]*\?>", "", body)
    out = []
    for part in re.split(r"(<[^>]+>)", body):
        if not part:
            continue
        out.append(part)
    xml, open_leaf, last_tag = [], None, None
    for part in out:
        if part.startswith("</"):
            if open_leaf is not None and part[2:-1].upper() != open_leaf:
                xml.append(f"</{open_leaf}>")
            open_leaf = None
            xml.append(part.upper())
        elif part.startswith("<"):
            if open_leaf is not None:
                xml.append(f"</{open_leaf}>")
                open_leaf = None
            xml.append(part.upper())
            last_tag = part[1:-1].upper()
        else:
            if part.strip():
                xml.append(part)                      # already escaped by xmlsafe.sanitize
                open_leaf = last_tag
            else:
                xml.append(part)
    if open_leaf is not None:
        xml.append(f"</{open_leaf}>")
    return "".join(xml)


def path_of(el) -> str:
    steps = []
    while el is not None:
        parent = el.getparent()
        same = [s for s in parent if s.tag == el.tag] if parent is not None else [el]
        steps.append(f"{el.tag}[{same.index(el) + 1}]")
        el = parent
    return "/" + "/".join(reversed(steps))


def _amount(raw: str):
    s = raw.strip().replace(" ", "")
    if re.fullmatch(r"[+-]?\d+,\d+", s):
        s = s.replace(",", ".")
    if not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)", s):
        return None, "unknown_with_money"
    try:
        v = Decimal(s.rstrip(".")) if not s.startswith(".") else Decimal("0" + s)
    except InvalidOperation:
        return None, "unknown_with_money"
    return str(v), None


def _date(raw: str):
    m = re.match(r"(\d{4})(\d{2})(\d{2})", raw.strip())
    if not m:
        return None, "date_impossible"
    try:
        d = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None, "date_impossible"
    return d.isoformat(), (None if date_reading.in_range(d) else "date_out_of_range")


def read(data: bytes, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    try:
        text, notes = clean_text(data)
        root = etree.fromstring(to_xml(text).encode("utf-8"), PARSER)
    except Refused as e:
        return refused(ctx, "B", ENGINE, str(e))
    except etree.XMLSyntaxError as e:
        return refused(ctx, "B", ENGINE, f"the OFX structure could not be read: {e}")
    b = Builder(ENGINE, "ofx", file_sha256)
    for note in notes:
        b.flag("encoding_uncertain", note)
    card = root.find(".//CCSTMTRS") is not None
    txs = root.findall(".//STMTTRN")
    if not txs and root.find(".//STMTRS") is None and not card:
        return refused(ctx, "B", ENGINE, "no OFX statement found in the file")
    seen: dict[str, int] = {}
    for line, tx in enumerate(txs, 1):
        fields, values, flags = {}, {}, []
        kids = {c.tag: c for c in tx}
        if "DTPOSTED" in kids:
            raw = (kids["DTPOSTED"].text or "").strip()
            iso, problem = _date(raw)
            fields["date"] = (b.cell(raw, path_of(kids["DTPOSTED"]), line, "date", iso), iso)
            flags += [problem] if problem else []
        if "TRNAMT" in kids:
            raw = (kids["TRNAMT"].text or "").strip()
            val, problem = _amount(raw)
            fields["amount"] = (b.cell(raw, path_of(kids["TRNAMT"]), line, "money", val), val)
            flags += [problem] if problem else []
            kind = (kids["TRNTYPE"].text or "").strip().upper() if "TRNTYPE" in kids else ""
            if val is not None and Decimal(val) != 0 and (
                    (kind in {"DEBIT", "PAYMENT", "CHECK", "ATM", "POS", "FEE", "SRVCHG", "DIRECTDEBIT",
                              "REPEATPMT", "CASH"} and Decimal(val) > 0)
                    or (kind in {"CREDIT", "DEP", "INT", "DIV", "DIRECTDEP"} and Decimal(val) < 0)):
                flags.append("sign_mismatch")
        for tag, name in (("NAME", "description"), ("MEMO", "memo"), ("FITID", "reference"),
                          ("CHECKNUM", "check_number"), ("TRNTYPE", "type")):
            if tag in kids:
                raw = (kids[tag].text or "").strip()
                fields[name] = (b.cell(raw, path_of(kids[tag]), line), raw)
        if "description" not in fields and "memo" in fields:
            values["description"] = fields["memo"][1]
        rec = b.record(line, path_of(tx), fields, values, flags)
        if rec.get("reference"):
            seen[rec["reference"]] = seen.get(rec["reference"], 0) + 1
    for rec in b.records:
        if rec.get("reference") and seen[rec["reference"]] > 1:
            rec["flags"] = sorted(set(rec["flags"]) | {"voucher_duplicate"})
            b.flag("voucher_duplicate", f"{rec['record_id']}: FITID {rec['reference']} repeated",
                   rec["locator"]["xpath"])
    n = len(txs) + 1
    stmt = root.find(".//CCSTMTRS") if card else root.find(".//STMTRS")
    if stmt is not None:
        ledger = stmt.find("LEDGERBAL")
        if ledger is not None and ledger.find("BALAMT") is not None:
            el = ledger.find("BALAMT")
            val, _ = _amount(el.text or "")
            b.control("new_balance" if card else "closing_balance",
                      b.cell((el.text or "").strip(), path_of(el), n, "money", val), val)
            if ledger.find("DTASOF") is not None:
                el2 = ledger.find("DTASOF")
                iso, _ = _date(el2.text or "")
                b.control("balance_date", b.cell((el2.text or "").strip(), path_of(el2), n, "date", iso), iso)
        avail = stmt.find("AVAILBAL/BALAMT")
        if avail is not None:
            val, _ = _amount(avail.text or "")
            b.control("available_balance", b.cell((avail.text or "").strip(), path_of(avail), n + 1, "money", val), val)
        tranlist = stmt.find("BANKTRANLIST")
        if tranlist is not None:
            for tag, name in (("DTSTART", "period_start"), ("DTEND", "period_end")):
                el = tranlist.find(tag)
                if el is not None:
                    iso, _ = _date(el.text or "")
                    b.control(name, b.cell((el.text or "").strip(), path_of(el), n + 2, "date", iso), iso)
        cur = stmt.find("CURDEF")
        if cur is not None:
            v = (cur.text or "").strip()
            b.control("currency_printed", b.cell(v, path_of(cur), n + 3), v)
            if v.upper() != (ctx.get("currency") or v).upper():
                b.flag("unknown_with_money", f"the file's currency {v} is not the client's currency "
                                             f"{ctx.get('currency')}: a person decides", path_of(cur))
        acct = stmt.find("BANKACCTFROM/ACCTID") if not card else stmt.find("CCACCTFROM/ACCTID")
        if acct is not None:
            v = (acct.text or "").strip()
            b.control("account", b.cell(v, path_of(acct), n + 4), v)
    doc_type = "credit_card_statement" if card else "bank_statement"
    return b.inventory(), b.extraction(ctx, "B", doc_type)
