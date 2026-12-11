"""
pg.standins.xlsx_exact.core (ported from development-and-testing/prototypes/exact/excel/xlexact/core.py) - read an .xlsx/.xlsm straight from its XML so every number keeps the exact
digits that were written to disk (the <v> text), never a Python float.

Every non-empty cell becomes a dict:
  sheet, ref, row, col, kind (number|text|bool|error|date|formula_text),
  raw            exact <v> text, or the shared/inline string
  formula        formula text (shared formulas expanded), None if constant
  cached_missing True when a formula has no <v> (file written by a tool that never calculated)
  exact          Decimal of raw (numbers), as a string
  value15        Excel's 15-significant-digit value (what the user typed / formula bar shows)
  printed        text Excel prints with the cell's number format
  numfmt, style_id, hidden (row/col/sheet), merged_into, text_number (parsed Decimal) ...
"""
import io
import re
import zipfile
import posixpath
from decimal import Decimal, InvalidOperation
from lxml import etree

from . import numfmt as NF
from .dates import serial_to_date, render_date, has_date_part

# hardened parser: no entity expansion (XXE), no network
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)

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
    def __init__(self, data: bytes, locale: dict | None = None):
        self.locale = locale or {}
        self.z = zipfile.ZipFile(io.BytesIO(data))
        self.names = set(self.z.namelist())
        self.wb_part = self._office_document()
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
        return etree.fromstring(self.z.read(name), _PARSER)

    def _office_document(self):
        """The workbook part named by the package relationships (usually xl/workbook.xml)."""
        if "_rels/.rels" in self.names:
            for r in self._xml("_rels/.rels"):
                if (r.get("Type") or "").endswith("/officeDocument"):
                    t = r.get("Target") or ""
                    t = t[1:] if t.startswith("/") else t
                    if t in self.names:
                        return t
        if "xl/workbook.xml" in self.names:
            return "xl/workbook.xml"
        raise ValueError("not an xlsx/xlsm package: no workbook part")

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
        wb = self._xml(self.wb_part)
        pr = wb.find("m:workbookPr", NS)
        self.date1904 = pr is not None and pr.get("date1904") in ("1", "true")
        calc = wb.find("m:calcPr", NS)
        self.calc = dict(calc.attrib) if calc is not None else {}
        self.full_precision = self.calc.get("fullPrecision", "1") not in ("0", "false")
        rels = self._rels(self.wb_part)
        self.wb_rels = rels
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
        self.external_links = sorted(p for p in self.names if p.startswith("xl/externalLinks/externalLink"))
        app = "docProps/app.xml"
        self.application = None
        if app in self.names:
            m = re.search(rb"<Application>(.*?)</Application>", self.z.read(app))
            self.application = m.group(1).decode() if m else None
        self.has_calc_chain = "xl/calcChain.xml" in self.names

    def _wb_part_of(self, rel_type, default):
        for typ, tgt in self.wb_rels.values():
            if typ == rel_type and tgt in self.names:
                return tgt
        return default

    def _read_styles(self):
        self.xf_fmt, self.fmt_codes, self.xf_quote, self.xf_strike = [], {}, [], []
        sp = self._wb_part_of("styles", "xl/styles.xml")
        if sp not in self.names:
            return
        st = self._xml(sp)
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
        code = self.fmt_codes.get(fid, NF.BUILTIN.get(fid, "General"))
        return fid, code

    def _read_shared_strings(self):
        self.sst = []
        p = self._wb_part_of("sharedStrings", "xl/sharedStrings.xml")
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
                if c.get("hidden") in ("1", "true") or (c.get("width") and Decimal(c.get("width")) == 0):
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
        rn = 0
        for row in (sd if sd is not None else []):
            if row.tag != M + "row":
                continue
            rn = int(row.get("r")) if row.get("r") else rn + 1   # r is optional in OOXML
            if row.get("hidden") in ("1", "true"):
                meta["hidden_rows"].add(rn)
            if row.get("ht") is not None and Decimal(row.get("ht")) == 0 and row.get("customHeight") in ("1", "true"):
                meta["hidden_rows"].add(rn)
            if row.get("outlineLevel"):
                meta["outline_rows"][rn] = int(row.get("outlineLevel"))
            cn = 0
            for c in row:
                if c.tag != M + "c":
                    continue
                ref = c.get("r")
                if ref:
                    cn = split_ref(ref)[0]
                else:
                    cn += 1
                    ref = f"{num2col(cn)}{rn}"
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
                "formula": formula, "numfmt": code, "style_id": s, "flags": []}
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
        v15 = NF.sig15(exact)
        cell.update(kind="number", exact=str(exact), value15=_dstr(v15))
        if len(re.sub(r"\D", "", raw.split("E")[0].split("e")[0]).lstrip("0")) > 15:
            cell["flags"].append("float_noise_in_xml" if v15 != exact else "")
        if v15.copy_abs() >= Decimal("1E15") and v15 == v15.to_integral():
            cell["flags"].append("over_15_digits_possible_truncated_id")
        if NF.is_date_format(code, fid):
            cell.update(kind="date", serial=str(exact))
            if exact < 0 or exact >= Decimal(2958466):
                # Excel prints #### for serials outside 1900-01-00 .. 9999-12-31
                cell.update(date=None, printed=NF.general(exact))
                cell["flags"].append("serial_out_of_range")
                return cell
            iso, frac, fl = serial_to_date(exact, self.date1904)
            cell["date"] = iso
            cell["flags"] += fl
            cell["date_format"] = has_date_part(code, fid)
            cell["printed"] = render_date(exact, code, fid, self.date1904, self.locale)
            return cell
        txt, info = NF.render(exact, code, fid)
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
