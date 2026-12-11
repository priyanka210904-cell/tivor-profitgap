"""Engine A (XBRL instance and inline XBRL; 04 §5.4 "XBRL / inline XBRL"): our own reader over the hardened tree.

Instance documents: the element text IS the value in units; `decimals` states precision only ("-3" = accurate to
thousands, never "multiply by 1000").
Inline XBRL: value = transform(printed text) × 10^scale, negated when sign="-"; a value split across nested spans is
joined; a "(" printed before a fact with no sign="-" is flagged (`sign_mismatch`: on 150 Espey values the printed sign
and the XBRL sign differed 20 times).
Duplicate facts (same concept, context and unit), per XBRL International's guidance: equal after rounding to the lower
precision = consistent (both kept); otherwise inconsistent (`voucher_duplicate` on both, never pick one).
A nil fact has no value: accounted for as skipped.

Records are `financial_statements` rows (04 §6.3): label = the concept as printed (prefix:name), period_start /
period_end from the context (an instant is its own end), value, plus context, unit, decimals and dimensions.
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_EVEN

from lxml import etree

from pg.parsers.structured import Builder, refused
from pg.parsers.xmlsafe import Refused, parse

ENGINE = "A:xbrl-read@1.0"
XBRLI = "http://www.xbrl.org/2003/instance"
IX = ("http://www.xbrl.org/2013/inlineXBRL", "http://www.xbrl.org/2008/inlineXBRL")
NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"


def qname(el) -> str:
    q = etree.QName(el)
    return f"{el.prefix}:{q.localname}" if el.prefix else q.localname


def path(el) -> str:
    steps = []
    while el is not None:
        parent = el.getparent()
        n = 1 + (sum(1 for s in parent if s is not el and s.tag == el.tag and parent.index(s) < parent.index(el))
                 if parent is not None else 0)
        steps.append(f"{qname(el)}[{n}]")
        el = parent
    return "/" + "/".join(reversed(steps))


def contexts(root) -> dict:
    out = {}
    for c in root.iter(f"{{{XBRLI}}}context"):
        get = lambda tag: c.find(f".//{{{XBRLI}}}{tag}")
        inst, start, end = get("instant"), get("startDate"), get("endDate")
        dims = sorted(f"{m.get('dimension')}={(m.text or '').strip()}" for m in c.iter() if m.get("dimension"))
        out[c.get("id")] = {"start": start, "end": end if end is not None else inst, "dims": dims}
    return out


def transform(fmt: str | None, text: str):
    """(value, problem) for inline XBRL's transformation registry (the numeric formats used in filings)."""
    t = text.strip()
    name = (fmt or "").split(":")[-1].replace("-", "").lower()
    if fmt is None:
        return (Decimal(t), None) if re.fullmatch(r"\d+(\.\d+)?", t) else (None, "unknown_with_money")
    if name in ("fixedzero", "zerodash", "numdash", "fixedempty"):
        return Decimal(0), None
    if name in ("numdotdecimal", "numcommadot", "numspacedot", "numdotdecimalin"):
        if not re.fullmatch(r"\d{1,3}(?:[,\s ' ]\d{2,3})*(\.\d+)?|\d+(\.\d+)?", t):
            return None, "grouping_invalid"
        return Decimal(re.sub(r"[^\d.]", "", t)), None
    if name in ("numcommadecimal", "numdotcomma", "numspacecomma"):
        if not re.fullmatch(r"\d{1,3}(?:[.\s ' ]\d{3})*(,\d+)?|\d+(,\d+)?", t):
            return None, "grouping_invalid"
        return Decimal(re.sub(r"[^\d,]", "", t).replace(",", ".")), None
    return None, "unsupported_formula"


def _round(v: Decimal, decimals):
    if decimals in (None, "INF"):
        return v
    return v.quantize(Decimal(1).scaleb(-int(decimals)), rounding=ROUND_HALF_EVEN)


def read(data: bytes, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    try:
        root, notes = parse(data)
    except Refused as e:
        return refused(ctx, "A", ENGINE, str(e))
    except etree.XMLSyntaxError as e:
        return refused(ctx, "A", ENGINE, f"the XBRL could not be read: {e}")
    inline = any(next(root.iter(f"{{{ns}}}nonFraction"), None) is not None for ns in IX) or any(
        ns in IX for ns in (root.nsmap or {}).values())
    fmt = "ixbrl" if inline else "xbrl"
    b = Builder(ENGINE, fmt, file_sha256)
    for note in notes:
        b.flag("encoding_uncertain", note)
    cx = contexts(root)
    facts = []
    if inline:
        for ns in IX:
            for el in root.iter(f"{{{ns}}}nonFraction"):
                parent = el.getparent()
                if parent is not None and etree.QName(parent).localname == "nonFraction":
                    continue
                facts.append(("inline", el))
    else:
        for el in root.iter():
            if isinstance(el.tag, str) and el.get("contextRef") is not None:
                facts.append(("instance", el))
    if not facts and not cx:
        return refused(ctx, "A", ENGINE, "no XBRL facts or contexts in the file")
    line, groups = 0, {}
    for kind, el in facts:
        concept = el.get("name") if kind == "inline" else qname(el)
        line += 1
        raw = "".join(el.itertext()).strip() if kind == "inline" else (el.text or "").strip()
        numeric = kind == "inline" or el.get("unitRef") is not None
        if el.get(NIL) == "true":
            b.skip([b.cell(raw, path(el), line)], path(el), "nil_fact")
            continue
        flags, value = [], None
        if numeric:
            if kind == "inline":
                value, problem = transform(el.get("format"), raw)
                if value is not None:
                    if el.get("scale"):
                        value = value.scaleb(int(el.get("scale")))
                    if el.get("sign") == "-":
                        value = -value
                    before = (el.getprevious().tail if el.getprevious() is not None else
                              (el.getparent().text if el.getparent() is not None else "")) or ""
                    if before.rstrip().endswith("(") and el.get("sign") != "-":
                        flags.append("sign_mismatch")
            else:
                ok = re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", raw)
                value, problem = (Decimal(raw), None) if ok else (None, "unknown_with_money")
            if problem:
                flags.append(problem)
        text_value = None if value is None else format(value, "f") if numeric else raw
        fields = {"label": (b.cell(concept, path(el) + "/@name" if kind == "inline" else path(el) + "/name()",
                                   line), concept),
                  "value": (b.cell(raw, path(el), line, "money" if numeric else "text",
                                   text_value if numeric else None), text_value if numeric else raw)}
        c = cx.get(el.get("contextRef"))
        values = {"context": el.get("contextRef"), "unit": el.get("unitRef"), "decimals": el.get("decimals"),
                  "statement": None}
        if c is None:
            flags.append("unknown_with_money")
        else:
            if c["start"] is not None:
                fields["period_start"] = (b.cell((c["start"].text or "").strip(), path(c["start"]), line, "date",
                                                 (c["start"].text or "").strip()), (c["start"].text or "").strip())
            else:
                values["period_start"] = None
            if c["end"] is not None:
                fields["period_end"] = (b.cell((c["end"].text or "").strip(), path(c["end"]), line, "date",
                                               (c["end"].text or "").strip()), (c["end"].text or "").strip())
            values["dimensions"] = ";".join(c["dims"]) or None
        rec = b.record(line, path(el), fields, values, flags)
        if numeric and value is not None:
            groups.setdefault((concept, el.get("contextRef"), el.get("unitRef")), []).append((rec, value))
    for (concept, context, _), recs in groups.items():
        if len(recs) < 2:
            continue
        decimals = [r["decimals"] for r, _ in recs if r["decimals"] not in (None, "INF")]
        lowest = min((int(d) for d in decimals), default=None)
        if len({_round(v, lowest) for _, v in recs}) > 1:
            for r, _ in recs:
                r["flags"] = sorted(set(r["flags"]) | {"voucher_duplicate"})
            b.flag("voucher_duplicate", f"{concept} in context {context} is reported with different values: "
                                        f"{', '.join(format(v, 'f') for _, v in recs)}")
    return b.inventory(), b.extraction(ctx, "A", "financial_statements")
