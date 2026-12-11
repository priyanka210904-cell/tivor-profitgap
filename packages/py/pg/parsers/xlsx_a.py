"""Engine A (Excel .xlsx / .xlsm): gets the file's bytes, reads every cell straight from the XML with xlexact
(exact stored digits, never a float), gives each cell an id and its address (sheet, cell), and builds the inventory.
The audit's findings (stale formulas, double counts, numbers outside a total's range, hidden or merged cells,
stray values) become flags on the cells they are about. Macros never run.

The reading (from development-and-testing/prototypes/exact/excel): cells and exact values, printed text from the number format, serial
dates, an exact formula recompute, and the audit (stale formulas, double counts, numbers outside sums, stray values).
"""

from __future__ import annotations

import datetime as dt
import io
import posixpath
import re
import zipfile
from collections import Counter, defaultdict
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation

from lxml import etree

from pg.core import inventory
from pg.core.flags import flag

ENGINE = "A:xlexact@1.0"
CODES = {  # audit finding -> closed flag code (None = information only)
    "stale_cached_value": "stale_formula", "formula_without_cache": "stale_formula", "volatile_formula": "stale_formula",
    "external_reference": "unsupported_formula", "circular_reference": "unsupported_formula",
    "error_value": "unsupported_formula", "external_links": "unsupported_formula",
    "double_count": "double_count_suspect", "number_outside_sum_range": "sum_range_short",
    "text_number_ignored_by_sum": "number_as_text", "number_stored_as_text": "number_as_text",
    "hidden_cell": "hidden_cell", "hidden_sheet": "hidden_cell", "value_hidden_under_merge": "merged_cell",
    "strikethrough_number": "cancelled_voucher", "possible_truncated_id": "possible_truncated_id",
    "stored_more_precise_than_printed": "stored_vs_printed_mismatch",
    "precision_as_displayed": "stored_vs_printed_mismatch", "phantom_date": "date_impossible",
    "invalid_date": "date_impossible", "format_scales_display": "scale_uncertain", "mixed_scale_headers": "scale_mixed",
    "lonely_value_row": "number_outside_table", "cell_outside_table": "content_outside_table",
    "total_does_not_foot": "footing_mismatch", "total_bases_disagree": "stray_value_in_total",
    "conflicting_date_order": "date_order_ambiguous", "ambiguous_date_order": "date_order_ambiguous",
    "date_year_outlier": "date_out_of_range",
}


def inventory_xlsx(data: bytes, file_sha256: str) -> dict:
    wb, findings, _, _ = audit(Workbook(io.BytesIO(data)))
    on_cell: dict[str, set] = {}
    flags = []
    for f in findings:
        code = CODES.get(f["kind"])
        if code is None:
            continue
        if re.fullmatch(r"[^!]+![A-Z]{1,3}\d+", f["where"]):  # about one cell: the flag goes on that cell too
            on_cell.setdefault(f["where"], set()).add(code)
        sheet, _, where = f["where"].partition("!")
        flags.append(flag(code, f"{f['where']}: {f['detail']}", {"kind": "xlsx", "sheet": sheet, "cell": where or "-"}))
    rows = []
    for sheet in wb.sheets:
        by_row: dict[int, dict] = {}
        for c in wb.sheet_cells(sheet["name"]):
            by_row.setdefault(c["row"], {})[c["col"]] = c
        for r in sorted(by_row):
            cells = by_row[r]
            rows.append(({"sheet": sheet["name"], "line": r},
                         [_cell(cells.get(col), sheet["name"], on_cell) if col in cells else ""
                          for col in range(1, max(cells) + 1)]))
    return inventory.build(ENGINE, file_sha256, "xlsx", "", rows, flags)


def _cell(c: dict, sheet: str, on_cell: dict) -> tuple[str, dict]:
    """(printed text, extra) for one xlexact cell: the text Excel shows, and the exact stored value."""
    extra = {"cell": c["ref"], "row": c["row"], "flags": sorted(on_cell.get(f"{sheet}!{c['ref']}", set()))}
    if c.get("formula"):
        extra["formula"] = c["formula"]
    if c["kind"] == "number":
        return c["printed"], {**extra, "kind": "money", "value": c["value15"]}
    if c["kind"] == "formula_no_cache":
        value = c.get("recomputed")
        return (value or ""), {**extra, "kind": "money", "value": value, "flags": extra["flags"] + ["stale_formula"]}
    if c["kind"] == "date":
        return c["printed"], {**extra, "kind": "date", "value": c["date"]}
    if c["kind"] == "text" and c.get("text_number") is not None:
        return c["value"], {**extra, "kind": "money", "value": c["text_number"]}
    if c["kind"] == "bool":
        return ("TRUE" if c["value"] else "FALSE"), {**extra, "kind": "text"}
    if c["kind"] == "error":
        return str(c["value"]), {**extra, "kind": "text", "flags": extra["flags"] + ["unsupported_formula"]}
    return c["value"], extra


# ---- dates ----

E1900 = dt.date(1899, 12, 31)
E1904 = dt.date(1904, 1, 1)


def serial_to_date(serial: Decimal, date1904: bool):
    """Returns (iso_date, time_fraction, flags). Handles the phantom 1900-02-29 (serial 60)."""
    flags = []
    day = int(serial // 1)
    frac = serial - day
    if date1904:
        d = E1904 + dt.timedelta(days=day)
    else:
        if day == 60:
            return "1900-02-29", frac, ["phantom_1900_02_29"]
        if day == 0:
            flags.append("serial_zero_date")
        d = E1900 + dt.timedelta(days=day - (1 if day > 60 else 0))
    if frac:
        flags.append("has_time_component")
    return d.isoformat(), frac, flags


MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_text_date(s):
    """Parse a printed date string. Returns list of candidate (iso, order) - more than one = ambiguous.
    Never guesses: invalid calendar dates and out-of-range years are returned as flags."""
    s = str(s).strip()
    m = re.fullmatch(r"(\d{1,4})[./\-](\d{1,2}|[A-Za-z]{3,9})[./\-](\d{2,5})", s)
    if not m:
        m2 = re.fullmatch(r"(\d{1,2})[ \-]([A-Za-z]{3,9})[ \-,]*(\d{2,4})", s)
        if not m2:
            return [], ["not_a_date"]
        a, b, c = m2.groups()
        m = None
        parts = (a, b, c)
    else:
        parts = m.groups()
    a, b, c = parts
    flags, cands = [], []
    if b.isalpha():
        mo = MONTHS.get(b[:3].lower())
        if not mo:
            return [], ["bad_month_name"]
        orders = [("DMY", int(a), mo, c)]
    elif len(a) == 4:
        orders = [("YMD", int(c), int(b), a)]
    elif "." in s:
        orders = [("DMY", int(a), int(b), c)]  # dotted numeric dates are day-first (EU/India); US month-first uses '/'
        flags.append("dot_separator_assumed_day_first")
    else:
        orders = [("DMY", int(a), int(b), c), ("MDY", int(b), int(a), c)]
    for name, d, mo, y in orders:
        if len(y) == 2:
            yy = int(y); y_full = 2000 + yy if yy < 30 else 1900 + yy  # Excel 2029 pivot
            flags.append("two_digit_year")
        elif len(y) == 4:
            y_full = int(y)
        else:
            flags.append(f"year_has_{len(y)}_digits")
            continue
        try:
            cands.append((dt.date(y_full, mo, d).isoformat(), name))
        except ValueError:
            flags.append(f"invalid_calendar_date_{name}")
    if len(cands) == 2 and cands[0][0] == cands[1][0]:
        cands = [(cands[0][0], "EITHER")]  # 05/05/2023: same date both ways, no evidence of order
    return cands, sorted(set(flags))


# ---- numfmt ----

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


# ---- core ----

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}
M = "{%s}" % NS["m"]


def col2num(c):
    n = 0
    for ch in c:
        n = n * 26 + ord(ch) - 64
    return n


def num2col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref):
    m = re.fullmatch(r"\$?([A-Z]{1,3})\$?(\d+)", ref)
    return col2num(m.group(1)), int(m.group(2))


# ---------- text that looks like a number ----------
TEXT_NUM = re.compile(
    r"""^\s*(?P<pre>[-+(]?)\s*(?P<cur>[$€£₹¥]|Rs\.?|INR|USD|EUR)?\s*(?P<pre2>[-+(]?)\s*
        (?P<num>\d{1,3}(?:[,  ']\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)\s*
        (?P<post>\)|-|%|\s*(?:Dr|Cr|DR|CR)\.?)?\s*$""", re.X)


def parse_text_number(s):
    """'12,345.60' '(312.40)' '1,23,456' '₹ 5,000' '1234-' '45.0 Cr' -> (Decimal, notes) or None.
    Rejects identifiers (leading zeros like '00123', long digit strings)."""
    if s is None:
        return None
    t = str(s).replace(" ", " ").strip()
    if not t or len(t) > 40:
        return None
    m = TEXT_NUM.match(t)
    if not m:
        return None
    num = m.group("num")
    digits = re.sub(r"\D", "", num)
    notes = []
    if re.match(r"0\d", num) and "." not in num[:2]:
        return None  # zero-padded code, keep as text
    if "," not in num and " " not in num and len(digits) > 12:
        return None  # long id / account number
    neg = False
    pre = (m.group("pre") or "") + (m.group("pre2") or "")
    post = (m.group("post") or "").strip()
    if "(" in pre and post == ")":
        neg = True; notes.append("parentheses_negative")
    elif "(" in pre or post == ")":
        return None
    if "-" in pre:
        neg = True
    if post == "-":
        neg = True; notes.append("trailing_minus")
    if post.upper().startswith("CR"):
        notes.append("cr_suffix")
    if post.upper().startswith("DR"):
        notes.append("dr_suffix")
    groups = re.split(r"[,  ']", num.split(".")[0])
    if len(groups) > 1:
        if all(len(g) == 3 for g in groups[1:]):
            notes.append("intl_grouping")
        elif len(groups[-1]) == 3 and all(len(g) == 2 for g in groups[1:-1]):
            notes.append("indian_grouping")
        else:
            return None  # e.g. '12,34,5' - not a well-formed number, leave for a human
    val = Decimal(re.sub(r"[,  ']", "", num))
    if post == "%":
        val = val / 100; notes.append("percent")
    if m.group("cur"):
        notes.append("currency_symbol")
    return (-val if neg else val), notes


# ---------- shared formula translation ----------
REF_RE = re.compile(r"(?<![A-Za-z_\d.!])(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(A-Za-z_])")


def shift_formula(f, drow, dcol):
    def rep(m):
        c = m.group(2) if m.group(1) else num2col(col2num(m.group(2)) + dcol)
        r = m.group(4) if m.group(3) else str(int(m.group(4)) + drow)
        return f"{m.group(1)}{c}{m.group(3)}{r}"
    # do not touch text inside quotes
    parts = re.split(r'("[^"]*")', f)
    return "".join(p if p.startswith('"') else REF_RE.sub(rep, p) for p in parts)


class Workbook:
    def __init__(self, path):
        """path: a file path or a binary file object (io.BytesIO)."""
        self.path = path
        self.z = zipfile.ZipFile(path)
        self.names = set(self.z.namelist())
        self.findings = []
        self._read_workbook()
        self._read_styles()
        self._read_shared_strings()
        self.cells = {}           # (sheet, ref) -> cell dict
        self.sheet_meta = {}
        for sh in self.sheets:
            self._read_sheet(sh)

    # ---- workbook.xml ----
    def _xml(self, name):
        return etree.fromstring(self.z.read(name))

    def _rels(self, name):
        d, b = posixpath.split(name)
        rn = posixpath.join(d, "_rels", b + ".rels")
        out = {}
        if rn in self.names:
            for r in self._xml(rn):
                tgt = r.get("Target")
                if r.get("TargetMode") == "External":
                    out[r.get("Id")] = ("external", tgt)
                else:
                    out[r.get("Id")] = (r.get("Type").rsplit("/", 1)[-1],
                                        posixpath.normpath(posixpath.join(d, tgt)) if not tgt.startswith("/") else tgt[1:])
        return out

    def _read_workbook(self):
        wb = self._xml("xl/workbook.xml")
        pr = wb.find("m:workbookPr", NS)
        self.date1904 = pr is not None and pr.get("date1904") in ("1", "true")
        calc = wb.find("m:calcPr", NS)
        self.calc = dict(calc.attrib) if calc is not None else {}
        self.full_precision = self.calc.get("fullPrecision", "1") not in ("0", "false")
        rels = self._rels("xl/workbook.xml")
        self.sheets = []
        for s in wb.find("m:sheets", NS):
            rid = s.get("{%s}id" % NS["r"])
            self.sheets.append({"name": s.get("name"), "state": s.get("state", "visible"),
                                "part": rels[rid][1]})
        self.defined_names = []
        dn = wb.find("m:definedNames", NS)
        if dn is not None:
            for d in dn:
                self.defined_names.append({"name": d.get("name"), "ref": d.text, "hidden": d.get("hidden") == "1"})
        self.external_links = [p for p in self.names if p.startswith("xl/externalLinks/externalLink")]
        app = "docProps/app.xml"
        self.application = None
        if app in self.names:
            m = re.search(rb"<Application>(.*?)</Application>", self.z.read(app))
            self.application = m.group(1).decode() if m else None
        self.has_calc_chain = "xl/calcChain.xml" in self.names

    def _read_styles(self):
        self.xf_fmt, self.fmt_codes, self.xf_quote, self.xf_strike = [], {}, [], []
        if "xl/styles.xml" not in self.names:
            return
        st = self._xml("xl/styles.xml")
        nf = st.find("m:numFmts", NS)
        if nf is not None:
            for f in nf:
                self.fmt_codes[int(f.get("numFmtId"))] = f.get("formatCode")
        fonts = st.find("m:fonts", NS)
        strike = []
        if fonts is not None:
            for f in fonts:
                s = f.find("m:strike", NS)
                strike.append(s is not None and s.get("val", "1") not in ("0", "false"))
        cx = st.find("m:cellXfs", NS)
        if cx is not None:
            for x in cx:
                self.xf_fmt.append(int(x.get("numFmtId", 0)))
                self.xf_quote.append(x.get("quotePrefix") in ("1", "true"))
                fid = int(x.get("fontId", 0))
                self.xf_strike.append(strike[fid] if fid < len(strike) else False)

    def fmt_for(self, s):
        fid = self.xf_fmt[s] if s < len(self.xf_fmt) else 0
        code = self.fmt_codes.get(fid, BUILTIN.get(fid, "General"))
        return fid, code

    def _read_shared_strings(self):
        self.sst = []
        p = "xl/sharedStrings.xml"
        if p not in self.names:
            return
        for si in self._xml(p).findall("m:si", NS):
            # concatenate all runs, skip phonetic (rPh) text
            txt = "".join(t.text or "" for t in si.iter(M + "t") if t.getparent().tag != M + "rPh")
            self.sst.append(txt)

    # ---- worksheet ----
    def _read_sheet(self, sh):
        name = sh["name"]
        x = self._xml(sh["part"])
        meta = {"state": sh["state"], "hidden_rows": set(), "hidden_cols": set(), "merges": [],
                "outline_rows": {}, "autofilter": None, "dimension": None, "row_heights_zero": set()}
        dim = x.find("m:dimension", NS)
        meta["dimension"] = dim.get("ref") if dim is not None else None
        cols = x.find("m:cols", NS)
        if cols is not None:
            for c in cols:
                if c.get("hidden") in ("1", "true") or (c.get("width") and float(c.get("width")) == 0):  # float-ok: column width / row height, not money
                    for k in range(int(c.get("min")), int(c.get("max")) + 1):
                        meta["hidden_cols"].add(k)
        af = x.find("m:autoFilter", NS)
        if af is not None:
            meta["autofilter"] = af.get("ref")
        mc = x.find("m:mergeCells", NS)
        if mc is not None:
            meta["merges"] = [m.get("ref") for m in mc]
        shared = {}
        sd = x.find("m:sheetData", NS)
        for row in sd:
            rn = int(row.get("r"))
            if row.get("hidden") in ("1", "true"):
                meta["hidden_rows"].add(rn)
            if row.get("ht") is not None and float(row.get("ht")) == 0 and row.get("customHeight") in ("1", "true"):  # float-ok: column width / row height, not money
                meta["hidden_rows"].add(rn)
            if row.get("outlineLevel"):
                meta["outline_rows"][rn] = int(row.get("outlineLevel"))
            for c in row:
                ref = c.get("r")
                t = c.get("t", "n")
                s = int(c.get("s", 0))
                fe = c.find("m:f", NS)
                ve = c.find("m:v", NS)
                ise = c.find("m:is", NS)
                formula = None
                ftype = None
                if fe is not None:
                    ftype = fe.get("t", "normal")
                    if ftype == "shared":
                        si = fe.get("si")
                        if fe.text:
                            shared[si] = (ref, fe.text)
                            formula = fe.text
                        elif si in shared:
                            base_ref, base_f = shared[si]
                            bc, br = split_ref(base_ref)
                            cc, cr = split_ref(ref)
                            formula = shift_formula(base_f, cr - br, cc - bc)
                    else:
                        formula = fe.text
                    if formula is not None and not formula.startswith("="):
                        formula = "=" + formula
                raw = ve.text if ve is not None else None
                if raw is None and ise is not None:
                    raw = "".join(tt.text or "" for tt in ise.iter(M + "t") if tt.getparent().tag != M + "rPh")
                if raw is None and formula is None:
                    continue  # styled empty cell
                cell = self._make_cell(name, ref, t, s, raw, formula, ftype)
                self.cells[(name, ref)] = cell
        # merged ranges: covered cells get merged_into
        for mref in meta["merges"]:
            a, _, b = mref.partition(":")
            c1, r1 = split_ref(a); c2, r2 = split_ref(b or a)
            for r in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    k = (name, f"{num2col(cc)}{r}")
                    if k in self.cells and (r, cc) != (r1, c1):
                        self.cells[k]["merged_into"] = a  # value hidden by merge
                        self.cells[k].setdefault("flags", []).append("value_hidden_under_merge")
            if (name, a) in self.cells:
                self.cells[(name, a)]["merge_range"] = mref
        self.sheet_meta[name] = meta
        for (sn, ref), cell in self.cells.items():
            if sn != name:
                continue
            if cell["row"] in meta["hidden_rows"]:
                cell.setdefault("flags", []).append("hidden_row")
            if cell["col"] in meta["hidden_cols"]:
                cell.setdefault("flags", []).append("hidden_col")
            if meta["state"] != "visible":
                cell.setdefault("flags", []).append(f"sheet_{meta['state']}")
            if meta["outline_rows"].get(cell["row"]):
                cell["outline_level"] = meta["outline_rows"][cell["row"]]

    def _make_cell(self, sheet, ref, t, s, raw, formula, ftype):
        col, row = split_ref(ref)
        fid, code = self.fmt_for(s)
        cell = {"sheet": sheet, "ref": ref, "row": row, "col": col, "t": t, "raw": raw,
                "formula": formula, "numfmt": code, "flags": []}
        if ftype and ftype not in ("normal", "shared"):
            cell["formula_type"] = ftype
        if s < len(self.xf_strike) and self.xf_strike[s]:
            cell["flags"].append("strikethrough")
        if formula is not None and raw is None:
            cell["kind"] = "formula_no_cache"
            cell["flags"].append("formula_without_cached_value")
            return cell
        if t == "s":
            text = self.sst[int(raw)]
            return self._text_cell(cell, text, s)
        if t in ("str", "inlineStr"):
            return self._text_cell(cell, raw, s)
        if t == "b":
            cell.update(kind="bool", value=raw in ("1", "true"))
            return cell
        if t == "e":
            cell.update(kind="error", value=raw)
            cell["flags"].append("error_value")
            return cell
        if t == "d":  # ISO 8601 date cell (strict OOXML)
            cell.update(kind="date", date=raw[:10], printed=raw)
            return cell
        # number
        try:
            exact = Decimal(raw.strip())
        except InvalidOperation:
            cell.update(kind="error", value=raw); cell["flags"].append("unparseable_number")
            return cell
        v15 = sig15(exact)
        cell.update(kind="number", exact=str(exact), value15=_dstr(v15))
        if len(re.sub(r"\D", "", raw.split("E")[0].split("e")[0]).lstrip("0")) > 15:
            cell["flags"].append("float_noise_in_xml" if v15 != exact else "")
        if v15.copy_abs() >= Decimal("1E15") and v15 == v15.to_integral():
            cell["flags"].append("over_15_digits_possible_truncated_id")
        if is_date_format(code, fid):
            iso, frac, fl = serial_to_date(exact, self.date1904)
            cell.update(kind="date", date=iso, serial=str(exact))
            cell["flags"] += fl
            cell["printed"] = iso
            return cell
        txt, info = render(exact, code, fid)
        cell["printed"] = txt
        dec = info.get("decimals")
        cell["fmt_decimals"] = dec
        if info.get("scale", 1) != 1:
            cell["flags"].append(f"format_scales_display_by_{info['scale']}")
        if info.get("percent"):
            cell["flags"].append("percent_format")
        if dec is not None and not info.get("percent") and info.get("scale", 1) == 1:
            if v15 != v15.quantize(Decimal(1).scaleb(-dec), rounding="ROUND_HALF_UP"):
                cell["flags"].append("stored_value_has_more_decimals_than_printed")
        cell["flags"] = [f for f in cell["flags"] if f]
        return cell

    def _text_cell(self, cell, text, s):
        cell.update(kind="text", value=text)
        if s < len(self.xf_quote) and self.xf_quote[s]:
            cell["flags"].append("quote_prefix")
        tn = parse_text_number(text)
        if tn is not None:
            cell["text_number"] = str(tn[0])
            cell["flags"].append("number_stored_as_text")
            cell["flags"] += tn[1]
        if text != text.strip():
            cell["flags"].append("leading_or_trailing_space")
        return cell

    # ---- convenience ----
    def get(self, sheet, ref):
        return self.cells.get((sheet, ref))

    def sheet_cells(self, sheet):
        return sorted((c for (s, _), c in self.cells.items() if s == sheet), key=lambda c: (c["row"], c["col"]))


def _dstr(d):
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def exact_cents(value_str, places=2):
    """Decimal string -> integer minor units, refusing to round silently."""
    d = Decimal(value_str) * (10 ** places)
    if d != d.to_integral():
        raise ValueError(f"{value_str} has more than {places} decimals")
    return int(d)


# ---- formula ----

class Unsupported(Exception):
    pass


TOK = re.compile(r"""
 (?P<ws>\s+)
|(?P<str>"(?:[^"]|"")*")
|(?P<ref>(?:(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)
|(?P<num>\d+(?:\.\d*)?(?:[Ee][+-]?\d+)?|\.\d+)
|(?P<func>[A-Za-z_][\w.]*)\s*\(
|(?P<op><=|>=|<>|[-+*/^&=<>%(),:])
|(?P<name>[A-Za-z_\\][\w.]*)
|(?P<ext>\[\d+\])
""", re.X)


def tokenize(f):
    s = f[1:] if f.startswith("=") else f
    out, i = [], 0
    while i < len(s):
        m = TOK.match(s, i)
        if not m:
            raise Unsupported(f"cannot tokenize at {s[i:i+10]!r}")
        i = m.end()
        k = m.lastgroup
        if k == "ws":
            continue
        if k == "ext":
            raise Unsupported("external workbook reference")
        out.append((k, m.group(k) if k != "func" else m.group("func").upper()))
    return out


def parse_ref(tok, cur_sheet):
    sheet = cur_sheet
    if "!" in tok:
        sheet, tok = tok.rsplit("!", 1)
        if sheet.startswith("'"):
            sheet = sheet[1:-1].replace("''", "'")
    tok = tok.replace("$", "")
    a, _, b = tok.partition(":")
    m1 = re.fullmatch(r"([A-Z]+)(\d+)", a)
    c1, r1 = col2num(m1.group(1)), int(m1.group(2))
    if b:
        m2 = re.fullmatch(r"([A-Z]+)(\d+)", b)
        c2, r2 = col2num(m2.group(1)), int(m2.group(2))
    else:
        c2, r2 = c1, r1
    return sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


class Parser:
    """Pratt parser -> AST tuples."""
    PREC = {"=": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "<>": 1, "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 5}

    def __init__(self, toks, sheet):
        self.t, self.i, self.sheet = toks, 0, sheet

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek(); self.i += 1; return tok

    def parse(self):
        e = self.expr(0)
        if self.i != len(self.t):
            raise Unsupported(f"trailing tokens {self.t[self.i:]}")
        return e

    def expr(self, minp):
        left = self.unary()
        while True:
            k, v = self.peek()
            if k == "op" and v == "%":
                self.take(); left = ("pct", left); continue
            if k != "op" or v not in self.PREC or self.PREC[v] < minp:
                return left
            self.take()
            p = self.PREC[v]
            right = self.expr(p + (0 if v == "^" else 1))
            left = ("bin", v, left, right)

    def unary(self):
        k, v = self.peek()
        if k == "op" and v in "+-":
            self.take()
            e = self.unary()
            return ("neg", e) if v == "-" else e
        return self.atom()

    def atom(self):
        k, v = self.take()
        if k == "num":
            return ("num", Decimal(v))
        if k == "str":
            return ("str", v[1:-1].replace('""', '"'))
        if k == "ref":
            return ("ref",) + parse_ref(v, self.sheet)
        if k == "op" and v == "(":
            e = self.expr(0)
            if self.take() != ("op", ")"):
                raise Unsupported("missing )")
            return e
        if k == "func":
            args = []
            if self.peek() == ("op", ")"):
                self.take(); return ("fn", v, args)
            while True:
                if self.peek() == ("op", ","):
                    args.append(("blank",))
                else:
                    args.append(self.expr(0))
                k2, v2 = self.take()
                if (k2, v2) == ("op", ")"):
                    break
                if (k2, v2) != ("op", ","):
                    raise Unsupported("bad arg list")
            return ("fn", v, args)
        if k == "name":
            if v.upper() in ("TRUE", "FALSE"):
                return ("num", Decimal(1 if v.upper() == "TRUE" else 0))
            raise Unsupported(f"defined name {v}")
        raise Unsupported(f"unexpected token {k} {v}")


class Engine:
    def __init__(self, wb):
        self.wb = wb
        self.cache = {}
        self.ast = {}
        self.unsupported = {}

    # value of a cell as Excel would use it in arithmetic
    def leaf_value(self, sheet, ref):
        c = self.wb.get(sheet, ref)
        if c is None:
            return None
        if c.get("formula"):
            return self.eval_cell(sheet, ref)
        if c["kind"] == "number":
            return Decimal(c["value15"])   # the value as typed (15 significant digits), not the binary-float noise
        if c["kind"] == "date":
            return Decimal(c.get("serial") or 0)
        if c["kind"] == "bool":
            return Decimal(1 if c["value"] else 0)
        if c["kind"] == "text":
            return ("text", c["value"])
        if c["kind"] == "error":
            return ("error", c["value"])
        return None

    def get_ast(self, sheet, ref):
        k = (sheet, ref)
        if k not in self.ast:
            c = self.wb.get(sheet, ref)
            try:
                self.ast[k] = Parser(tokenize(c["formula"]), sheet).parse()
            except Unsupported as e:
                self.ast[k] = None
                self.unsupported[k] = str(e)
        return self.ast[k]

    def eval_cell(self, sheet, ref, stack=()):
        k = (sheet, ref)
        if k in self.cache:
            return self.cache[k]
        if k in stack:
            raise Unsupported("circular reference")
        a = self.get_ast(sheet, ref)
        if a is None:
            raise Unsupported(self.unsupported[k])
        v = self.ev(a, stack + (k,))
        self.cache[k] = v
        return v

    def cells_in(self, node):
        _, sh, r1, c1, r2, c2 = node
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                yield sh, f"{num2col(c)}{r}"

    def _scalar(self, node, stack):
        v = self.ev(node, stack)
        if isinstance(v, list):
            if len(v) == 1:
                v = v[0]
            else:
                raise Unsupported("range used as scalar")
        if v is None:
            return Decimal(0)
        if isinstance(v, tuple):
            if v[0] == "text":
                tn = parse_text_number(v[1])
                if tn is None:
                    raise Unsupported("#VALUE! text in arithmetic")
                return tn[0]  # Excel coerces numeric text in + - * /
            raise Unsupported(f"error {v[1]}")
        return v

    def ev(self, n, stack):
        t = n[0]
        if t == "num":
            return n[1]
        if t == "str":
            return ("text", n[1])
        if t == "blank":
            return None
        if t == "ref":
            vals = []
            for sh, rf in self.cells_in(n):
                if (sh, rf) in stack:
                    raise Unsupported("circular reference")
                c = self.wb.get(sh, rf)
                if c is not None and c.get("formula"):
                    vals.append(self.eval_cell(sh, rf, stack))
                else:
                    vals.append(self.leaf_value(sh, rf))
            return vals if (n[2], n[3]) != (n[4], n[5]) else vals[0]
        if t == "neg":
            return -self._scalar(n[1], stack)
        if t == "pct":
            return self._scalar(n[1], stack) / 100
        if t == "bin":
            op = n[1]
            a, b = self._scalar(n[2], stack), self._scalar(n[3], stack)
            if op == "+": return a + b
            if op == "-": return a - b
            if op == "*": return a * b
            if op == "/":
                if b == 0: raise Unsupported("#DIV/0!")
                return a / b
            if op == "^":  # a fractional power has no exact decimal answer: flag it, never go through float (N3, N5)
                if b != b.to_integral(): raise Unsupported("fractional power")
                return a ** int(b)
            if op in ("=", "<", ">", "<=", ">=", "<>"):
                return Decimal(int({"=": a == b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b, "<>": a != b}[op]))
            raise Unsupported(f"operator {op}")
        if t == "fn":
            return self.fn(n[1], n[2], stack)
        raise Unsupported(t)

    def _nums(self, args, stack, direct_text=True):
        out = []
        for a in args:
            v = self.ev(a, stack)
            vs = v if isinstance(v, list) else [v]
            from_range = isinstance(v, list) or a[0] == "ref"
            for x in vs:
                if x is None:
                    continue
                if isinstance(x, tuple):
                    if x[0] == "error":
                        raise Unsupported(f"error {x[1]}")
                    if from_range:
                        continue  # SUM ignores text (incl. numbers stored as text) in ranges
                    tn = parse_text_number(x[1])
                    if tn: out.append(tn[0])
                    continue
                out.append(x)
        return out

    def fn(self, name, args, stack):
        if name in ("SUM",):
            return sum(self._nums(args, stack), Decimal(0))
        if name == "SUBTOTAL":
            k = int(self._scalar(args[0], stack))
            if k not in (9, 109):
                raise Unsupported(f"SUBTOTAL {k}")
            # SUBTOTAL skips other SUBTOTAL cells in its range
            tot = Decimal(0)
            for a in args[1:]:
                for sh, rf in (self.cells_in(a) if a[0] == "ref" else []):
                    c = self.wb.get(sh, rf)
                    if c is None: continue
                    if c.get("formula") and "SUBTOTAL" in c["formula"].upper(): continue
                    if k == 109 and "hidden_row" in c.get("flags", []): continue
                    v = self.leaf_value(sh, rf)
                    if isinstance(v, Decimal): tot += v
            return tot
        if name in ("ROUND", "ROUNDUP", "ROUNDDOWN"):
            v = self._scalar(args[0], stack)
            d = int(self._scalar(args[1], stack)) if len(args) > 1 else 0
            mode = {"ROUND": ROUND_HALF_UP, "ROUNDUP": ROUND_UP, "ROUNDDOWN": ROUND_DOWN}[name]
            return v.quantize(Decimal(1).scaleb(-d), rounding=mode) if d >= 0 else \
                (v.scaleb(d).quantize(Decimal(1), rounding=mode)).scaleb(-d)
        if name == "ABS":
            return abs(self._scalar(args[0], stack))
        if name in ("MIN", "MAX"):
            xs = self._nums(args, stack)
            return (min if name == "MIN" else max)(xs) if xs else Decimal(0)
        if name == "COUNT":
            return Decimal(len(self._nums(args, stack)))
        if name == "AVERAGE":
            xs = self._nums(args, stack)
            if not xs: raise Unsupported("#DIV/0!")
            return sum(xs, Decimal(0)) / len(xs)
        if name == "IF":
            c = self._scalar(args[0], stack)
            br = args[1] if c != 0 else (args[2] if len(args) > 2 else ("num", Decimal(0)))
            return self._scalar(br, stack)
        if name == "SUMPRODUCT":
            vs = [self.ev(a, stack) for a in args]
            vs = [v if isinstance(v, list) else [v] for v in vs]
            tot = Decimal(0)
            for row in zip(*vs):
                p = Decimal(1)
                for x in row:
                    p *= x if isinstance(x, Decimal) else Decimal(0)
                tot += p
            return tot
        raise Unsupported(f"function {name}")

    # ---------- dependency paths ----------
    def leaf_paths(self, sheet, ref, stack=()):
        """dict leaf(sheet,ref) -> number of distinct additive paths. Only follows + - SUM SUBTOTAL
        and scalar multiplication; returns None when the formula is not a pure aggregate."""
        a = self.get_ast(sheet, ref)
        if a is None:
            return None
        out = {}

        def add(d, mult=1):
            for k, v in d.items():
                out[k] = out.get(k, 0) + v * mult

        def walk(n, st):
            t = n[0]
            if t in ("num", "blank", "str"):
                return {}
            if t == "neg" or t == "pct":
                return walk(n[1], st)
            if t == "bin" and n[1] in "+-*/":
                l, r = walk(n[2], st), walk(n[3], st)
                if l is None or r is None:
                    return None
                d = dict(l)
                for k, v in r.items():
                    d[k] = d.get(k, 0) + v
                return d
            if t == "fn" and n[1] in ("SUM", "SUBTOTAL", "ROUND"):
                d = {}
                for x in (n[2][1:] if n[1] == "SUBTOTAL" else n[2][:1] if n[1] == "ROUND" else n[2]):
                    w = walk(x, st + (("__subtotal__",),) if n[1] == "SUBTOTAL" else st)
                    if w is None:
                        return None
                    for k, v in w.items():
                        d[k] = d.get(k, 0) + v
                return d
            if t == "ref":
                d = {}
                for sh, rf in self.cells_in(n):
                    c = self.wb.get(sh, rf)
                    if c is None:
                        continue
                    if c.get("formula"):
                        if ("__subtotal__",) in st and "SUBTOTAL" in c["formula"].upper():
                            continue  # SUBTOTAL ignores nested SUBTOTALs - not a double count
                        if (sh, rf) in st:
                            return None
                        if self.get_ast(sh, rf) is None:
                            return None
                        sub = walk(self.get_ast(sh, rf), st + ((sh, rf),))
                        if sub is None:
                            return None
                        for k, v in sub.items():
                            d[k] = d.get(k, 0) + v
                    elif c["kind"] in ("number",):
                        d[(sh, rf)] = d.get((sh, rf), 0) + 1
                return d
            return None

        return walk(a, ((sheet, ref),))


def node_paths(engine, sheet, ref):
    """Count additive paths to every node (formula or constant) under a formula.
    Returns {node: count} or None if the formula is not a pure aggregate."""
    counts = {}

    def refs_of(sh, rf):
        a = engine.get_ast(sh, rf)
        if a is None:
            return None
        out = []
        ok = [True]

        def walk(n, in_sub=False):
            t = n[0]
            if t in ("num", "blank", "str"):
                return
            if t in ("neg", "pct"):
                return walk(n[1], in_sub)
            if t == "bin" and n[1] in "+-*/":
                walk(n[2], in_sub); walk(n[3], in_sub); return
            if t == "fn" and n[1] in ("SUM", "SUBTOTAL", "ROUND"):
                args = n[2][1:] if n[1] == "SUBTOTAL" else n[2][:1] if n[1] == "ROUND" else n[2]
                for x in args:
                    walk(x, in_sub or n[1] == "SUBTOTAL")
                return
            if t == "ref":
                for k in engine.cells_in(n):
                    c = engine.wb.get(*k)
                    if c is None:
                        continue
                    if in_sub and c.get("formula") and "SUBTOTAL" in c["formula"].upper():
                        continue
                    if c.get("formula") or c["kind"] == "number":
                        out.append(k)
                return
            ok[0] = False
        walk(a)
        return out if ok[0] else None

    def visit(k, stack):
        if k in stack:
            raise ValueError("cycle")
        rs = refs_of(*k)
        if rs is None:
            raise ValueError("not aggregate")
        for x in rs:
            counts[x] = counts.get(x, 0) + 1
            c = engine.wb.get(*x)
            if c.get("formula"):
                visit(x, stack + (k,))
    try:
        visit((sheet, ref), ())
    except ValueError:
        return None
    return counts


def topmost_duplicates(engine, sheet, ref):
    counts = node_paths(engine, sheet, ref)
    if not counts:
        return []
    dup = {k for k, v in counts.items() if v >= 2}
    # drop nodes that sit underneath another duplicated formula node
    under = set()
    for k in dup:
        c = engine.wb.get(*k)
        if c.get("formula"):
            sub = node_paths(engine, *k) or {}
            under |= set(sub)
    return [(k, counts[k]) for k in dup if k not in under]


# ---- audit ----

TOTAL_LABEL = re.compile(r"^\s*(sub[\s-]?total|grand\s+total|total\b|totals\b|net\s+total|"
                         r"carried\s+(forward|fwd)|c/f\b|b/f\b|brought\s+forward)", re.I)
ANY_TOTAL = re.compile(r"\btotal\b", re.I)
SCALE_RE = re.compile(
    r"(?:in|\(|\$|₹|rs\.?|inr|usd|eur|amounts?)\s*(?:in\s+)?(thousands?|millions?|billions?|lakhs?|lacs?|crores?|'000s?|000s|mn|bn|cr\.?)\b"
    r"|\b(thousands?|millions?|lakhs?|crores?)\s+of\s+(?:dollars|rupees|euros)", re.I)
SCALE_MAP = {"thousand": 3, "'000": 3, "000": 3, "million": 6, "mn": 6, "billion": 9, "bn": 9,
             "lakh": 5, "lac": 5, "crore": 7, "cr": 7}
NOT_SCALED = re.compile(r"per\s+share|par\s+value|\beps\b|in\s+dollars\s+per|in\s+shares\b|\bshares\b|"
                        r"\bpercent|%|\bratio\b|\brate\b|\bdays\b|\bemployees\b|\bunits?\b|\bnumber of\b", re.I)


def finding(kind, severity, where, detail, **kw):
    d = {"kind": kind, "severity": severity, "where": where, "detail": detail}
    d.update(kw)
    return d


def audit(wb):
    """wb: a core.Workbook (.xlsx / .xlsm). Returns (wb, findings, formula_status, engine)."""
    eng = Engine(wb)
    F = []
    # ---------------- workbook level ----------------
    if wb.date1904:
        F.append(finding("date1904", "info", "workbook", "Workbook uses the 1904 date system; serials are 1,462 days off the 1900 system. Converted accordingly."))
    if not wb.full_precision:
        F.append(finding("precision_as_displayed", "warn", "workbook", "calcPr fullPrecision=0 ('Set precision as displayed'): Excel computed with rounded values; stored constants may have been truncated permanently."))
    if wb.external_links:
        F.append(finding("external_links", "warn", "workbook", f"{len(wb.external_links)} external workbook link(s): cached values come from another file and cannot be recomputed here."))
    if wb.application and "Microsoft Excel" != wb.application.strip():
        F.append(finding("written_by_non_excel", "info", "workbook", f"Application={wb.application!r}: formula caches may be absent or stale (only Excel/LibreOffice compute them)."))
    for sh in wb.sheets:
        if sh["state"] != "visible":
            n = len(wb.sheet_cells(sh["name"]))
            F.append(finding("hidden_sheet", "warn" if n else "info", sh["name"], f"Sheet state={sh['state']} with {n} non-empty cells."))
    for dn in wb.defined_names:
        if dn["hidden"] and not dn["name"].startswith("_xlnm"):
            F.append(finding("hidden_defined_name", "info", dn["name"], str(dn["ref"])))

    # ---------------- per cell ----------------
    formula_status = Counter()
    sum_ranges = defaultdict(list)       # (sheet, col) -> list of (r1, r2, formula_ref)
    money_cols = defaultdict(set)
    for (sn, ref), c in list(wb.cells.items()):
        fl = c.get("flags", [])
        for f in fl:
            if f in ("hidden_row", "hidden_col") and (c["kind"] == "number" or c.get("text_number")):
                F.append(finding("hidden_cell", "warn", f"{sn}!{ref}", f"{f}: value {c.get('raw')!r} is not visible when printed."))
            if f == "value_hidden_under_merge":
                F.append(finding("value_hidden_under_merge", "warn", f"{sn}!{ref}", f"Cell has a value but is covered by merge at {c['merged_into']}; Excel does not show it."))
            if f == "strikethrough" and c["kind"] in ("number",):
                F.append(finding("strikethrough_number", "warn", f"{sn}!{ref}", f"Number {c.get('printed')} is struck through (cancelled?)."))
            if f == "empty_string_cell":
                F.append(finding("empty_string_cell", "warn", f"{sn}!{ref}", "Cell holds an empty string - in .xls this is typically a formula whose result was never calculated."))
            if f == "error_value":
                F.append(finding("error_value", "warn", f"{sn}!{ref}", f"Cell shows {c['value']}."))
            if f == "over_15_digits_possible_truncated_id":
                F.append(finding("possible_truncated_id", "warn", f"{sn}!{ref}", f"{c['raw']} has >=16 digits; Excel keeps 15 significant digits, so an ID typed as a number lost its last digits."))
            if f == "stored_value_has_more_decimals_than_printed":
                F.append(finding("stored_more_precise_than_printed", "warn", f"{sn}!{ref}",
                                 f"Stored {c['value15']} prints as {c['printed']!r}; totals use the stored value.", printed=c["printed"], stored=c["value15"]))
            if f == "phantom_1900_02_29":
                F.append(finding("phantom_date", "warn", f"{sn}!{ref}", "Serial 60 = 29-Feb-1900, a date that never existed (Excel/Lotus bug)."))
            if f.startswith("format_scales_display_by_"):
                F.append(finding("format_scales_display", "warn", f"{sn}!{ref}", f"Number format {c['numfmt']!r} prints stored {c['value15']} as {c['printed']!r}."))
        if c.get("formula"):
            if c["kind"] == "formula_no_cache":
                formula_status["no_cache"] += 1
            try:
                val = eng.eval_cell(sn, ref)
                if isinstance(val, list):
                    raise Unsupported("array result")
                c["recomputed"] = str(val) if isinstance(val, Decimal) else None
                if c["kind"] == "formula_no_cache":
                    F.append(finding("formula_without_cache", "warn", f"{sn}!{ref}", f"{c['formula']} has no stored result; recomputed exactly = {val}.", recomputed=str(val)))
                elif c["kind"] == "number" and isinstance(val, Decimal):
                    cached = Decimal(c["value15"])
                    if sig15(val) != cached and abs(cached - val) > Decimal("1E-13") * max(Decimal(1), abs(val)):
                        formula_status["stale"] += 1
                        F.append(finding("stale_cached_value", "error", f"{sn}!{ref}",
                                         f"{c['formula']}: cached {c['value15']} but inputs give {val.normalize()} (diff {(cached - val).normalize()}).",
                                         cached=c["value15"], recomputed=str(val.normalize())))
                    else:
                        formula_status["match"] += 1
                        if Decimal(c["exact"]) != val:
                            c["exact_recomputed"] = str(val.normalize())  # exact Decimal result of the typed inputs  # same number, float noise removed
            except Unsupported as e:
                formula_status["unsupported"] += 1
                c["recompute_error"] = str(e)
                if "external" in str(e):
                    F.append(finding("external_reference", "warn", f"{sn}!{ref}", c["formula"]))
                elif "circular" in str(e):
                    F.append(finding("circular_reference", "error", f"{sn}!{ref}", c["formula"]))
            # volatile
            if re.search(r"\b(TODAY|NOW|RAND|RANDBETWEEN|OFFSET|INDIRECT)\s*\(", c["formula"], re.I):
                F.append(finding("volatile_formula", "warn", f"{sn}!{ref}", f"{c['formula']}: value depends on when the file was last calculated."))
            # hard-coded constants inside formulas (FX rates, plugs)
            consts = [x for k, x in _safe_tokens(c["formula"]) if k == "num" and Decimal(x) not in (0, 1, 2, 9, 100, 109, 1000)]
            if consts and not re.match(r"=\s*(ROUND|SUBTOTAL)", c["formula"], re.I):
                F.append(finding("constant_in_formula", "info", f"{sn}!{ref}", f"{c['formula']} contains literal {', '.join(consts)} (rate/plug typed into a formula)."))
            # sum ranges
            for k, x in _safe_tokens(c["formula"]):
                if k == "ref" and ":" in x:
                    sh, r1, c1, r2, c2 = parse_ref(x, sn)
                    if c1 == c2:
                        sum_ranges[(sh, c1)].append((r1, r2, ref, c["row"], sn))
                        money_cols[sh].add(c1)
            # double counting
            paths = eng.leaf_paths(sn, ref)
            if paths:
                twice = {k: v for k, v in paths.items() if v >= 2}
                if twice:
                    ex = sorted(twice, key=lambda k: (k[0], col2num(re.match(r'[A-Z]+', k[1]).group()), int(re.search(r'\d+', k[1]).group())))
                    top = topmost_duplicates(eng, sn, ref)
                    def _v(k):
                        cc = wb.get(*k)
                        return Decimal(cc.get("recomputed") or cc.get("value15") or 0)
                    extra = sum((_v(k) * (n - 1) for k, n in top), Decimal(0))
                    tops = ", ".join(f"{k[1]} (x{n})" for k, n in top)
                    F.append(finding("double_count", "error", f"{sn}!{ref}",
                                     f"{c['formula']} counts {tops} more than once (reaches {len(twice)} input cells by two paths, e.g. "
                                     f"{', '.join(k[1] for k in ex[:6])}); overstatement = {extra} if the duplicated term is additive.",
                                     cells=[f'{k[0]}!{k[1]}' for k in ex], duplicated=[f"{k[0]}!{k[1]}" for k, _ in top], overstatement=str(extra)))
        if c["kind"] == "text" and "number_stored_as_text" in c.get("flags", []):
            colnums = sum(1 for (s2, _), c2 in wb.cells.items() if s2 == sn and c2["col"] == c["col"] and c2["kind"] == "number")
            is_year = re.fullmatch(r"\s*(19|20)\d\d\s*", c["value"]) is not None
            F.append(finding("number_stored_as_text", "warn" if colnums >= 3 and not is_year else "info", f"{sn}!{ref}",
                             f"Text {c['value']!r} = {c['text_number']} ; SUM() ignores it.", value=c["text_number"]))
    # ---------------- sum-range coverage ----------------
    for (sh, col), lst in sum_ranges.items():
        for r1, r2, fref, frow, fsheet in lst:
            if fsheet != sh:
                continue
            fcol = col2num(re.match(r"[A-Z]+", fref).group())
            if fcol != col or frow <= r2:
                continue
            for r in range(r2 + 1, frow):
                cc = wb.get(sh, f"{num2col(col)}{r}")
                if cc and cc["kind"] == "number" and not cc.get("formula"):
                    F.append(finding("number_outside_sum_range", "error", f"{sh}!{cc['ref']}",
                                     f"{cc['printed']} sits between the end of {fref}'s range (row {r2}) and the total, so the total leaves it out."))
            for r in range(r1, r2 + 1):
                cc = wb.get(sh, f"{num2col(col)}{r}")
                if cc and cc["kind"] == "text" and cc.get("text_number"):
                    F.append(finding("text_number_ignored_by_sum", "error", f"{sh}!{cc['ref']}",
                                     f"{cc['value']!r} is text inside {fref}'s SUM range; Excel's total excludes {cc['text_number']}."))
    # ---------------- per sheet layout ----------------
    for sh in wb.sheets:
        F += sheet_layout(wb, sh["name"], money_cols[sh["name"]])
    return wb, F, formula_status, eng


def _safe_tokens(f):
    try:
        return tokenize(f)
    except Unsupported:
        return []


def rows_of(wb, sheet):
    rows = defaultdict(dict)
    for c in wb.sheet_cells(sheet):
        rows[c["row"]][c["col"]] = c
    return rows


def is_texty(c):
    return c["kind"] == "text" and c["value"].strip() and not c.get("text_number")


def is_num(c):
    return c["kind"] == "number" or (c["kind"] == "text" and c.get("text_number"))


def num_of(c):
    """the value as typed/printed at full display precision (15 significant digits)"""
    if c["kind"] == "number":
        return Decimal(c.get("exact_recomputed") or c["value15"])
    return Decimal(c["text_number"])


def sheet_layout(wb, sheet, money_cols):
    F = []
    rows = rows_of(wb, sheet)
    if not rows:
        return F
    # scale notes
    scale_notes = []
    for r, cs in rows.items():
        for col, c in cs.items():
            if c["kind"] == "text":
                m = SCALE_RE.search(c["value"])
                if m:
                    word = (m.group(1) or m.group(2)).lower().rstrip(".")
                    exp = next((v for k, v in SCALE_MAP.items() if word.startswith(k)), None)
                    if exp:
                        scale_notes.append((c["ref"], word, exp, c["value"][:80]))
    if scale_notes:
        F.append(finding("scale_header", "warn", f"{sheet}!{scale_notes[0][0]}",
                         f"Printed numbers are in {scale_notes[0][1]} (x10^{scale_notes[0][2]}): {scale_notes[0][3]!r}. Multiply exactly; never apply to per-share/share-count/percent lines.",
                         exponent=scale_notes[0][2], all=[s[0] for s in scale_notes]))
        if len({s[2] for s in scale_notes}) > 1:
            F.append(finding("mixed_scale_headers", "error", sheet, f"Different scales on one sheet: {[(s[0], s[1]) for s in scale_notes]}"))
        for r, cs in rows.items():
            label = " ".join(c["value"] for c in cs.values() if c["kind"] == "text")
            if NOT_SCALED.search(label) and any(c["kind"] == "number" for c in cs.values()):
                # does the header itself declare this unit (e.g. 'shares in Thousands')?
                F.append(finding("scale_exception_line", "info", f"{sheet}!row{r}",
                                 f"Line {label[:70]!r} is per-share / count / ratio: do NOT apply the sheet scale unless its own label says so."))
    # money columns by total-label rows
    total_rows = {}
    for r, cs in rows.items():
        texts = [c for c in cs.values() if is_texty(c)]
        nums = [c for c in cs.values() if is_num(c) or c.get("formula")]
        lab = " ".join(c["value"] for c in texts)
        if texts and nums and TOTAL_LABEL.search(lab) or (nums and texts and ANY_TOTAL.search(lab) and len(lab) < 60):
            total_rows[r] = lab
            for c in nums:
                money_cols.add(c["col"])
    formula_rows = {r for r, cs in rows.items() if any(c.get("formula") for c in cs.values())}
    # lonely value rows: only numeric constants in money columns, no text anywhere in the row
    allrows = sorted(rows)
    col_values = defaultdict(list)
    for r, cs in rows.items():
        for col, c in cs.items():
            if is_num(c) and not c.get("formula"):
                col_values[col].append((r, num_of(c)))
    for r in allrows:
        cs = rows[r]
        consts = [c for c in cs.values() if not c.get("formula")]
        if not consts or any(c["kind"] != "number" for c in consts):
            continue
        if any(c["col"] not in money_cols for c in consts):
            continue
        if r in total_rows:
            continue
        # must sit inside data: a labelled row above within 3 rows
        above = [x for x in allrows if x < r][-3:]
        if not any(any(is_texty(c) for c in rows[x].values()) for x in above):
            continue
        for c in consts:
            v = num_of(c)
            dups = [f"{num2col(c['col'])}{rr}" for rr, vv in col_values[c["col"]] if vv == v and rr != r]
            F.append(finding("lonely_value_row", "error" if dups else "warn", f"{sheet}!{c['ref']}",
                             f"{c['printed']} is alone on row {r} (no label, no ID, no description)"
                             + (f" and equals {', '.join(dups[:3])}" if dups else "")
                             + "; likely a stray/duplicate, not a record. If a total range includes it, the total is overstated.",
                             duplicates=dups))
    # cells outside the table: find header row = first row with >=3 text cells followed by numeric rows
    header = None
    for r in allrows[:30]:
        texts = [c for c in rows[r].values() if is_texty(c)]
        if len(texts) >= 3 and any(any(is_num(c) for c in rows[x].values()) for x in allrows if r < x <= r + 5):
            header = r
            break
    if header:
        hcols = sorted(c for c, cell in rows[header].items() if is_texty(cell))
        right = max(hcols)
        for r in allrows:
            if r <= header:
                continue
            for col, c in rows[r].items():
                if col > right + 1 and (c["kind"] in ("number", "text")) and (c.get("raw") or "").strip():
                    F.append(finding("cell_outside_table", "warn", f"{sheet}!{c['ref']}",
                                     f"{str(c.get('value', c.get('printed')))[:60]!r} is right of the table (last header column {num2col(right)}); not part of any record."))
    # footing of labelled total rows with constant values
    F += footing(wb, sheet, rows, total_rows, allrows)
    # dates in text
    F += text_dates(wb, sheet, rows, header)
    return F


def _shape(label):
    t = re.sub(r"\d+", "#", label.lower())
    t = re.sub(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", "M", t)
    return re.sub(r"\s+", " ", t).strip()


def _heading_for(label):
    m = re.match(r"\s*(?:grand\s+|sub[\s-]?)?total(?:s)?\s*(?:for|of)?\s*[:\-]?\s*(.*)$", label, re.I)
    return m.group(1).strip().lower() if m and m.group(1).strip() else None


def footing(wb, sheet, rows, total_rows, allrows):
    """Every labelled total printed as a constant must equal some sum of the lines it closes.
    Candidates (exact Decimal, 15-digit values): heading-delimited section, lines since the previous
    total, totals of the next-lower level, or a running-balance carry. Any match = foots."""
    F = []
    label_of = {r: " ".join(c["value"] for c in rows[r].values() if is_texty(c)) for r in allrows}
    tot_list = [r for r in allrows if r in total_rows and TOTAL_LABEL.search(total_rows[r])]
    # statement-style roll-up: a total closes the most recent run of still-open items (lines or earlier totals)
    suffix_ok = set()
    cols = {col for r in allrows for col in rows[r]}
    for col in cols:
        open_items = []
        for x in allrows:
            if col not in rows[x] or not is_num(rows[x][col]):
                continue
            v = num_of(rows[x][col])
            if x in total_rows:
                acc = Decimal(0)
                for k in range(1, len(open_items) + 1):
                    acc += open_items[-k][1]
                    if acc == v:
                        suffix_ok.add((x, col)); open_items = open_items[:-k]; break
                open_items.append((x, v))
            else:
                open_items.append((x, v))
    for r in tot_list:
        label = total_rows[r]
        head = _heading_for(label)
        head_row = None
        if head:
            for x in reversed([x for x in allrows if x < r]):
                lx = label_of[x].strip().lower()
                if lx == head or (lx.endswith(head) and len(lx) - len(head) < 3):
                    head_row = x; break
        for col, c in rows[r].items():
            if not is_num(c):
                continue
            tv = num_of(c) if not c.get("formula") else None
            if tv is None:
                continue  # formula totals are checked by recomputation
            if "percent_format" in c.get("flags", []) or (r, col) in suffix_ok:
                continue
            def lines(lo, hi, include_totals=False):
                return [(x, num_of(rows[x][col])) for x in allrows if lo < x < hi and col in rows[x]
                        and is_num(rows[x][col]) and (include_totals or x not in total_rows)]
            cands = {}
            if head_row is not None:
                # section = leaves directly in it + totals of nested sections (skip leaves inside nested sections)
                nested = [t for t in tot_list if head_row < t < r]
                inner_spans = []
                for t in nested:
                    h2 = _heading_for(total_rows[t])
                    hr2 = next((x for x in reversed([x for x in allrows if head_row < x < t])
                                if h2 and label_of[x].strip().lower().endswith(h2)), None)
                    if hr2 is not None:
                        inner_spans.append((hr2, t))
                items = [(x, v) for x, v in lines(head_row - 1, r, True)
                         if not any(a < x < b for a, b in inner_spans) and (x not in total_rows or any(x == b for _, b in inner_spans))]
                cands["section_under_heading"] = sum((v for _, v in items), Decimal(0))
            prev_any = max([t for t in tot_list if t < r] or [min(allrows) - 1])
            cands["lines_since_previous_total"] = sum((v for _, v in lines(prev_any, r)), Decimal(0))
            prev_same = max([t for t in tot_list if t < r and _shape(total_rows[t]) == _shape(label)] or [min(allrows) - 1])
            between = [t for t in tot_list if prev_same < t < r and col in rows[t] and is_num(rows[t][col])]
            if between:
                lower_shape = _shape(total_rows[between[-1]])
                cands["sum_of_lower_totals"] = sum((num_of(rows[t][col]) for t in between if _shape(total_rows[t]) == lower_shape), Decimal(0))
            cands["all_lines_above"] = sum((v for _, v in lines(min(allrows) - 1, r)), Decimal(0))
            # a total that adds ACROSS the row just above ("TOTAL VALUE IN RS." under a row of per-currency values):
            # only when it is the row's one number and the row above prints several; still exact (D115)
            prev_row = max((x for x in allrows if x < r), default=None)
            across = [num_of(cc) for cc in rows[prev_row].values() if is_num(cc)] if prev_row is not None else []
            if len([cc for cc in rows[r].values() if is_num(cc)]) == 1 and len(across) > 1:
                cands["across_row_above"] = sum(across, Decimal(0))
            above = [v for _, v in lines(prev_any, r)]
            if above and above[-1] == tv:
                cands["running_balance_carry"] = above[-1]
            if any(v == tv for v in cands.values()):
                lt = cands.get("sum_of_lower_totals")
                if lt is not None and lt != tv and cands["all_lines_above"] == tv and r == tot_list[-1]:
                    diff = tv - lt
                    pool = [(x, num_of(rows[x][col])) for x in allrows if x < r and col in rows[x] and is_num(rows[x][col]) and x not in total_rows]
                    expl = [f"{num2col(col)}{x}" for x, v in pool if v == diff]
                    if expl: F.append(finding("total_bases_disagree", "error", f"{sheet}!{c['ref']}",
                                     f"{label.strip()[:40]!r} {c.get('printed')} equals the sum of all lines but NOT the sum of its subtotals ({lt}); "
                                     f"difference {diff}" + (f" = value of {', '.join(expl[:3])}" if expl else "") + " - a line the subtotals exclude is inside the grand total.",
                                     difference=str(diff), explained_by=expl))
                continue
            key = "section_under_heading" if "section_under_heading" in cands else min(cands, key=lambda k: abs(cands[k] - tv))
            diff = tv - cands[key]
            pool = [(x, num_of(rows[x][col])) for x in allrows if x < r and col in rows[x] and is_num(rows[x][col])]
            expl = [f"{num2col(col)}{x}" for x, v in pool if v == -diff or v == diff]
            F.append(finding("total_does_not_foot", "error" if head_row is not None or expl else "warn", f"{sheet}!{c['ref']}",
                             f"{label.strip()[:40]!r} prints {c.get('printed', c.get('value'))} but {key} = {cands[key]}; difference {diff}"
                             + (f" = value of {', '.join(expl[:3])}" if expl else ""), difference=str(diff), explained_by=expl, basis=key))
    return F


def text_dates(wb, sheet, rows, header):
    F = []
    bycol = defaultdict(list)
    for r, cs in rows.items():
        for col, c in cs.items():
            if c["kind"] == "text" and re.fullmatch(r"\s*\d{1,4}[./\-](\d{1,2}|[A-Za-z]{3,9})[./\-]\d{2,5}\s*", c["value"]):
                bycol[col].append(c)
            elif c["kind"] == "date":
                bycol[col].append(c)
    for col, cs in bycol.items():
        text_cs = [c for c in cs if c["kind"] == "text"]
        date_cs = [c for c in cs if c["kind"] == "date"]
        if text_cs and date_cs:
            F.append(finding("mixed_date_storage", "info", f"{sheet}!{num2col(col)}",
                             f"{len(date_cs)} real dates and {len(text_cs)} text dates in one column."))
        orders = Counter()
        parsed = []
        for c in text_cs:
            cands, flags = parse_text_date(c["value"])
            parsed.append((c, cands, flags))
            if len(cands) == 1 and cands[0][1] in ("DMY", "MDY"):
                orders[cands[0][1]] += 1
        dominant = None
        if orders:
            dominant = orders.most_common(1)[0][0]
            if len(orders) > 1 and orders.most_common()[1][1] > 0 and {"DMY", "MDY"} <= set(orders):
                F.append(finding("conflicting_date_order", "error", f"{sheet}!{num2col(col)}",
                                 f"Some dates are only valid as day-first, others only as month-first: {dict(orders)}."))
        years = []
        for c, cands, flags in parsed:
            pick = [x for x in cands if dominant is None or x[1] in (dominant, "YMD", "EITHER")] or cands
            if not cands:
                F.append(finding("invalid_date", "error", f"{sheet}!{c['ref']}", f"{c['value']!r} is not a valid date ({', '.join(flags)})."))
                continue
            c["date_parsed"] = pick[0][0]
            c["date_order"] = pick[0][1]
            if len(cands) > 1 and dominant is None:
                c.setdefault("flags", []).append("ambiguous_day_month")
            years.append(int(pick[0][0][:4]))
        for c in date_cs:
            years.append(int(c["date"][:4]))
        if len(years) >= 5:
            # An outlier year is one apart from the column's main run of consecutive years (a typed 2062 among
            # 2023-2026), not merely far from the middle: a three-year register spans four calendar years and its
            # first and last years are both correct (J-2026-AFE04F flagged every invoice of 2026).
            med = sorted(years)[len(years) // 2]
            run, lo, hi = set(years), med, med
            while lo - 1 in run:
                lo -= 1
            while hi + 1 in run:
                hi += 1
            for c in text_cs + date_cs:
                y = c.get("date_parsed") or c.get("date")
                if y and not lo - 1 <= int(y[:4]) <= hi + 1:
                    F.append(finding("date_year_outlier", "error", f"{sheet}!{c['ref']}",
                                     f"{c.get('value', c.get('printed'))!r} -> {y}, far from the column's typical year {med}."))
        amb = [c for c, cands, _ in parsed if len(cands) > 1]
        if amb and dominant is None:
            F.append(finding("ambiguous_date_order", "error", f"{sheet}!{num2col(col)}",
                             f"{len(amb)} text dates fit both day-first and month-first and nothing in the column decides; ask."))
    return F
