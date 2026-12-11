"""Engine B (XBRL instance and inline XBRL; 04 §5.4): the same job as engine A, done differently: facts and contexts are
selected with XPath expressions, and the inline transformations are its own code (digits and the decimal mark the
format names). It never uses engine A's walker or transform table.

The spec's second engine is Arelle with offline taxonomy packages; Arelle cannot be installed in this build
environment (and gave 0 values offline without the packages in the design tests), so this independent reader takes its
place (deviation recorded in build/PROGRESS.md).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from lxml import etree

from pg.parsers.structured import Builder, refused
from pg.parsers.xmlsafe import Refused, parse

ENGINE = "B:xbrl-xpath@1.0"
NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
ZERO_FORMATS = {"fixedzero", "zerodash", "numdash", "fixedempty"}
COMMA_DECIMAL = {"numcommadecimal", "numdotcomma", "numspacecomma"}
DOT_DECIMAL = {"numdotdecimal", "numcommadot", "numspacedot", "numdotdecimalin"}


def name_of(el) -> str:
    return el.xpath("name()")


def where(el) -> str:
    steps = []
    for node in [el] + list(el.iterancestors()):
        n = int(node.xpath("count(preceding-sibling::*[name()=$n])", n=name_of(node))) + 1
        steps.append(f"{name_of(node)}[{n}]")
    return "/" + "/".join(reversed(steps))


def number(fmt: str | None, text: str):
    t = text.strip()
    key = (fmt or "").rsplit(":", 1)[-1].replace("-", "").lower()
    if key in ZERO_FORMATS:
        return Decimal(0), None
    if fmt is None:
        digits = t
    elif key in COMMA_DECIMAL:
        if t.count(",") > 1:
            return None, "grouping_invalid"
        head, _, tail = t.partition(",")
        groups = re.split(r"[.\s ' ]", head)
        if any(not g.isdigit() for g in groups) or any(len(g) != 3 for g in groups[1:]) or (tail and not tail.isdigit()):
            return None, "grouping_invalid"
        digits = "".join(groups) + ("." + tail if tail else "")
    elif key in DOT_DECIMAL:
        if t.count(".") > 1:
            return None, "grouping_invalid"
        head, _, tail = t.partition(".")
        groups = re.split(r"[,\s ' ]", head)
        if any(not g.isdigit() for g in groups) or any(len(g) not in (2, 3) for g in groups[1:]) \
                or (tail and not tail.isdigit()):
            return None, "grouping_invalid"
        digits = "".join(groups) + ("." + tail if tail else "")
    else:
        return None, "unsupported_formula"
    try:
        return Decimal(digits), None
    except InvalidOperation:
        return None, "unknown_with_money"


def read(data: bytes, file_sha256: str, ctx: dict) -> tuple[dict | None, dict]:
    try:
        root, notes = parse(data)
    except Refused as e:
        return refused(ctx, "B", ENGINE, str(e))
    except etree.XMLSyntaxError as e:
        return refused(ctx, "B", ENGINE, f"the XBRL could not be read: {e}")
    inline_facts = root.xpath("//*[local-name()='nonFraction' and not(parent::*[local-name()='nonFraction'])]")
    inline = bool(inline_facts) or bool(root.xpath("//*[local-name()='header' and contains(namespace-uri(), "
                                                   "'inlineXBRL')]"))
    facts = inline_facts if inline else root.xpath("//*[@contextRef]")
    contexts = {c.get("id"): c for c in root.xpath("//*[local-name()='context']")}
    if not facts and not contexts:
        return refused(ctx, "B", ENGINE, "no XBRL facts or contexts in the file")
    b = Builder(ENGINE, "ixbrl" if inline else "xbrl", file_sha256)
    for note in notes:
        b.flag("encoding_uncertain", note)
    by_key: dict = {}
    for line, el in enumerate(facts, 1):
        concept = el.get("name") if inline else name_of(el)
        raw = el.xpath("string(.)").strip() if inline else (el.text or "").strip()
        numeric = inline or el.get("unitRef") is not None
        if el.get(NIL) in ("true", "1"):
            b.skip([b.cell(raw, where(el), line)], where(el), "nil_fact")
            continue
        flags, value = [], None
        if numeric:
            if inline:
                value, problem = number(el.get("format"), raw)
                if value is not None:
                    value = value.scaleb(int(el.get("scale") or 0))
                    value = -value if el.get("sign") == "-" else value
                    left = el.xpath("string(preceding-sibling::node()[1])") if el.xpath("preceding-sibling::node()") \
                        else ""
                    if left.rstrip()[-1:] == "(" and el.get("sign") != "-":
                        flags.append("sign_mismatch")
            else:
                try:
                    value, problem = (Decimal(raw), None) if re.fullmatch(r"[+-]?\d*\.?\d+\.?\d*", raw) \
                        else (None, "unknown_with_money")
                except InvalidOperation:
                    value, problem = None, "unknown_with_money"
            if problem:
                flags.append(problem)
        text = (None if value is None else format(value, "f")) if numeric else raw
        fields = {"label": (b.cell(concept, where(el) + ("/@name" if inline else "/name()"), line), concept),
                  "value": (b.cell(raw, where(el), line, "money" if numeric else "text", text if numeric else None),
                            text)}
        values = {"context": el.get("contextRef"), "unit": el.get("unitRef"), "decimals": el.get("decimals"),
                  "statement": None}
        c = contexts.get(el.get("contextRef"))
        if c is None:
            flags.append("unknown_with_money")
        else:
            start = c.xpath(".//*[local-name()='startDate']")
            end = c.xpath(".//*[local-name()='endDate']") or c.xpath(".//*[local-name()='instant']")
            if start:
                t = (start[0].text or "").strip()
                fields["period_start"] = (b.cell(t, where(start[0]), line, "date", t), t)
            else:
                values["period_start"] = None
            if end:
                t = (end[0].text or "").strip()
                fields["period_end"] = (b.cell(t, where(end[0]), line, "date", t), t)
            dims = sorted(f"{m.get('dimension')}={(m.text or '').strip()}" for m in c.xpath(".//*[@dimension]"))
            values["dimensions"] = ";".join(dims) or None
        rec = b.record(line, where(el), fields, values, flags)
        if numeric and value is not None:
            by_key.setdefault((concept, el.get("contextRef"), el.get("unitRef")), []).append((rec, value))
    for (concept, context, _), recs in by_key.items():
        if len(recs) < 2:
            continue
        precisions = [int(r["decimals"]) for r, _ in recs if r["decimals"] not in (None, "INF")]
        if precisions:
            q = Decimal(1).scaleb(-min(precisions))
            distinct = {v.quantize(q, rounding="ROUND_HALF_EVEN") for _, v in recs}
        else:
            distinct = {v for _, v in recs}
        if len(distinct) > 1:
            for r, _ in recs:
                r["flags"] = sorted(set(r["flags"]) | {"voucher_duplicate"})
            b.flag("voucher_duplicate", f"{concept} in context {context}: values differ")
    return b.inventory(), b.extraction(ctx, "B", "financial_statements")
