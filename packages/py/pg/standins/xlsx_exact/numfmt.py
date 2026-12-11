"""
pg.standins.xlsx_exact.numfmt (ported from development-and-testing/prototypes/exact/excel/xlexact/numfmt.py).
Exact number-format renderer (subset of ECMA-376 Part 1 §18.8.30/31 numFmt).
Works on decimal.Decimal only - never on float - so the rendered text is exactly
what a correctly-rounding Excel would print for the stored value.

render(value: Decimal, code: str) -> (text, info)
info = {"decimals": n, "scale": 10**k, "percent": bool, "is_date": bool, "section": i}
"""
from decimal import Decimal, ROUND_HALF_UP
import re

BUILTIN = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00",
    9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "# ?/?", 13: "# ??/??",
    14: "mm-dd-yy", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss", 22: "m/d/yy h:mm",
    37: "#,##0 ;(#,##0)", 38: "#,##0 ;[Red](#,##0)", 39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)", 45: "mm:ss", 46: "[h]:mm:ss", 47: "mmss.0",
    48: "##0.0E+0", 49: "@",
}
# 5-8 and 41-44 are locale currency/accounting formats; Excel writes them out in styles.xml
# when used, but if absent we treat them like 37-40 / accounting.
BUILTIN.update({5: '"$"#,##0_);("$"#,##0)', 6: '"$"#,##0_);[Red]("$"#,##0)',
                7: '"$"#,##0.00_);("$"#,##0.00)', 8: '"$"#,##0.00_);[Red]("$"#,##0.00)',
                41: '_(* #,##0_);_(* (#,##0);_(* "-"_);_(@_)',
                42: '_("$"* #,##0_);_("$"* (#,##0);_("$"* "-"_);_(@_)',
                43: '_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)',
                44: '_("$"* #,##0.00_);_("$"* (#,##0.00);_("$"* "-"??_);_(@_)'})
DATE_IDS = set(range(14, 23)) | {45, 46, 47}


def split_sections(code):
    out, cur, q, esc = [], "", False, False
    for ch in code:
        if esc:
            cur += ch; esc = False; continue
        if ch == "\\":
            cur += ch; esc = True; continue
        if ch == '"':
            q = not q
        if ch == ";" and not q:
            out.append(cur); cur = ""; continue
        cur += ch
    out.append(cur)
    return out


def _strip_literals(sec):
    """remove quoted text, escapes, _x, *x, [..] so we can inspect placeholders"""
    s = re.sub(r'"[^"]*"', "", sec)
    s = re.sub(r"\\.", "", s)
    s = re.sub(r"_.", "", s)
    s = re.sub(r"\*.", "", s)
    s = re.sub(r"\[[^\]]*\]", "", s)
    return s


def is_date_format(code, fmt_id=None):
    if fmt_id in DATE_IDS:
        return True
    if not code or code == "General":
        return False
    s = _strip_literals(split_sections(code)[0]).lower()
    if re.search(r"[0#?]", s) and not re.search(r"[dmyhs]", s):
        return False
    return bool(re.search(r"[dmyhs]", s.replace("general", "")))


def _cond(sec):
    m = re.match(r"\s*(?:\[[^\]]*\])*?\[(<=|>=|<>|<|>|=)(-?[\d.]+)\]", sec)
    if not m:
        return None
    op, v = m.group(1), Decimal(m.group(2))
    return {"<": lambda x: x < v, ">": lambda x: x > v, "<=": lambda x: x <= v, ">=": lambda x: x >= v,
            "=": lambda x: x == v, "<>": lambda x: x != v}[op]


def pick_section(value, code):
    secs = split_sections(code)
    conds = [_cond(s) for s in secs]
    if any(conds):
        for i, s in enumerate(secs):
            if conds[i] and conds[i](value):
                return i, s, True  # conditional sections print sign literally (no auto minus)
        # fallthrough: first section without condition
        for i, s in enumerate(secs):
            if not conds[i] and not re.fullmatch(r"\s*@?\s*", _strip_literals(s)):
                return i, s, value < 0
        return len(secs) - 1, secs[-1], value < 0
    if value > 0 or len(secs) == 1:
        return 0, secs[0], value < 0
    if value < 0:
        return 1, secs[1], False  # the negative section carries its own sign/parens
    if len(secs) >= 3:
        return 2, secs[2], False
    return 0, secs[0], False


def general(value):
    """Excel 'General' / formula-bar rendering: up to 15 significant digits, no grouping."""
    v = sig15(value)
    if v == 0:
        return "0"
    t = format(v.normalize(), "f")
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    if abs(v) >= Decimal("1E15") or (abs(v) < Decimal("1E-9")):
        t = format(v.normalize(), "E")
    return t


def sig15(value):
    """Round to 15 significant digits (what Excel shows / what the user typed)."""
    if value == 0:
        return Decimal(0)
    exp = value.adjusted()
    q = Decimal(1).scaleb(exp - 14)
    return value.quantize(q, rounding=ROUND_HALF_UP)


def _group(intpart, style):
    if style == "indian":
        if len(intpart) <= 3:
            return intpart
        head, tail = intpart[:-3], intpart[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        if head:
            parts.insert(0, head)
        return ",".join(parts + [tail])
    out = ""
    while len(intpart) > 3:
        out = "," + intpart[-3:] + out; intpart = intpart[:-3]
    return intpart + out


def render(value, code="General", fmt_id=None):
    """value: Decimal. Returns (text, info). Dates are not rendered here (see dates.py)."""
    info = {"decimals": None, "scale": 1, "percent": False, "section": 0, "general": False}
    if code is None or code == "" or code.lower() == "general":
        info["general"] = True
        return general(value), info
    idx, sec, auto_minus = pick_section(value, code)
    info["section"] = idx
    core = _strip_literals(sec)
    if "@" in core and not re.search(r"[0#?]", core):
        return general(value), info
    if re.fullmatch(r"\s*general\s*", core, re.I):
        info["general"] = True
        t = general(abs(value) if not auto_minus else value)
        return re.sub(r"(?i)general", lambda m: t, re.sub(r"\[[^\]]*\]", "", sec).replace('"', "")), info
    # placeholders block = first run of [0#?,.%E+-]
    m = re.search(r"[0#?][0#?,.\s]*(?:[Ee][+-][0#?]+)?|\.[0#?]+", core)
    if not m:
        # literal only (e.g. "-" zero section)
        t = re.sub(r"\*.|\[[^\]]*\]", "", sec)
        t = re.sub(r"_.", " ", t).replace("?", " ")
        return re.sub(r'"([^"]*)"', r"\1", t).replace("\\", ""), info
    ph = m.group(0).rstrip()
    percent = core.count("%")
    sci = re.search(r"[Ee][+-]", ph)
    # trailing commas after last digit placeholder = scale /1000 each
    tc = re.search(r"([0#?.]+)(,+)\s*$", ph)
    scale_k = len(tc.group(2)) if tc else 0
    # also trailing commas right before a literal suffix in original section
    if not scale_k:
        tc2 = re.search(r"[0#?](,+)(?![0#?])", core)
        if tc2 and not re.search(r"[0#?]", core[tc2.end():]):
            scale_k = len(tc2.group(1))
    body = ph[:len(ph) - scale_k] if scale_k and ph.endswith("," * scale_k) else ph
    grouping = "," in body
    dec_part = body.split(".", 1)[1] if "." in body else ""
    decimals = len(re.findall(r"[0#?]", dec_part))
    info.update(decimals=decimals, scale=10 ** (3 * scale_k), percent=bool(percent))
    v = abs(value) if not auto_minus else abs(value)
    v = v * (Decimal(100) ** percent)
    v = v / (Decimal(1000) ** scale_k)
    if sci:
        t = f"{v:.{decimals}E}"
        num = t
    else:
        q = Decimal(1).scaleb(-decimals)
        v = sig15(v) if v != 0 else v   # Excel formats the 15-digit value
        r = v.quantize(q, rounding=ROUND_HALF_UP)
        s = format(r, "f")
        ip, _, fp = s.partition(".")
        int_ph = body.split(".")[0].replace(",", "")
        min_int = int_ph.count("0")
        if ip == "0" and min_int == 0:
            ip = ""
        ip = ip.rjust(min_int, "0")
        # '?' integer placeholders print a space for each insignificant digit (accounting "-"?? zero section)
        ip = ip.rjust(min_int + int_ph.count("?"), " ")
        # optional decimals '#'
        opt = len(re.findall(r"#", dec_part))
        if opt and fp:
            keep = decimals - opt
            fp2 = fp.rstrip("0")
            fp = fp2.ljust(keep, "0") if len(fp2) < decimals else fp2
        positional = _positional_int_pattern(sec)
        if positional is not None:
            return _render_positional(positional, ip, fp, value, auto_minus, sec), info
        if grouping and ip:
            ip = _group(ip, "intl")  # Excel groups by 3 whatever the comma positions (locale separator)
        num = ip + ("." + fp if (fp or "." in body) else "")
        if "." in body and not fp:
            num = ip + "."
        if not ip and not fp:
            num = "0" if min_int else ""
    # rebuild with literals: prefix/suffix around placeholder block in the raw section
    raw = sec
    raw = re.sub(r"\[(?:Red|Black|Blue|Cyan|Green|Magenta|White|Yellow|Color\s*\d+)\]", "", raw, flags=re.I)
    raw = re.sub(r"\[(<=|>=|<>|<|>|=)-?[\d.]+\]", "", raw)
    raw = re.sub(r"\[\$([^\]-]*)(-[^\]]*)?\]", r'"\1"', raw)
    out, i, placed = "", 0, False
    lit = re.compile(r'"([^"]*)"|\\(.)|_(.)|\*(.)|([0#?,.%Ee+\-]+)|(.)', re.S)
    for mm in lit.finditer(raw):
        q, esc, pad, fill, phs, other = mm.groups()
        if q is not None:
            out += q
        elif esc is not None:
            out += esc
        elif pad is not None:
            out += " "
        elif fill is not None:
            pass
        elif phs is not None:
            if re.search(r"[0#?]", phs) or (phs.startswith(".") and len(phs) > 1):
                if not placed:
                    out += num; placed = True
                if phs.endswith("%"):
                    out += "%" * phs.count("%")
            elif phs == "%":
                out += "%"
            elif phs in ("-", "+"):
                out += phs
            elif set(phs) <= {","}:
                pass
            else:
                out += phs if not placed else ""
        else:
            out += other
    if auto_minus and value < 0 and not ("(" in out and ")" in out):
        out = "-" + out
    return out, info


def _positional_int_pattern(sec):
    """If literals (\\, or "x") sit BETWEEN integer digit placeholders (e.g. Indian ##\\,##\\,##0),
    return the token list of the integer zone; else None."""
    body = re.sub(r"\[[^\]]*\]", "", sec)
    toks = re.findall(r'"[^"]*"|\\.|_.|\*.|[0#?]|\.|,|.', body)
    intz = []
    for t in toks:
        if t == ".":
            break
        intz.append(t)
    dig = [i for i, t in enumerate(intz) if t in ("0", "#", "?")]
    if len(dig) < 2:
        return None
    inner = intz[dig[0]:dig[-1] + 1]
    if not any(t.startswith("\\") or t.startswith('"') for t in inner):
        return None
    return toks


def _render_positional(toks, ip, fp, value, auto_minus, sec):
    # split zones
    try:
        dot = toks.index(".")
    except ValueError:
        dot = len(toks)
    intz, rest = toks[:dot], toks[dot:]
    dig = [i for i, t in enumerate(intz) if t in ("0", "#", "?")]
    first, last = dig[0], dig[-1]
    digits = list(ip)
    out = []
    for t in reversed(intz[first:last + 1]):
        if t in ("0", "#", "?"):
            if digits:
                out.append(digits.pop())
            elif t == "0":
                out.append("0")
            elif t == "?":
                out.append(" ")
        elif t.startswith("\\"):
            out.append(t[1])
        elif t.startswith('"'):
            out.append(t[1:-1])
    num = "".join(digits) + "".join(reversed(out))
    def lit(ts):
        o = ""
        for t in ts:
            if t.startswith('"'): o += t[1:-1]
            elif t.startswith("\\"): o += t[1]
            elif t.startswith("_"): o += " "
            elif t.startswith("*") or t == ",": pass
            elif t in ("0", "#", "?", "."): pass
            else: o += t
        return o
    frac = ""
    if rest:
        frac = "." + fp if fp else ("." if "." in rest else "")
    txt = lit(intz[:first]) + num + frac + lit(intz[last + 1:]) + lit(rest)
    if auto_minus and value < 0:
        txt = "-" + txt
    return txt
