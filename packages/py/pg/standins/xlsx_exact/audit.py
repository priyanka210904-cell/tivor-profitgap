"""
pg.standins.xlsx_exact.audit (ported from development-and-testing/prototypes/exact/excel/xlexact/audit.py) - structural and value
checks that decide whether a cell's number can be trusted as THE printed value, and which numbers must
never become records. Findings use the prototype's kinds; pg.standins.xlsx_exact maps them to 04 §6.4 codes.
"""
import re
from collections import defaultdict, Counter
from decimal import Decimal

from .core import Workbook, num2col, col2num
from .formula import Engine, Unsupported, tokenize, parse_ref
from .dates import parse_text_date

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
    """wb: core.Workbook (xlsx/xlsm only; the prototype's legacy .xls/.xlsb branch is out of scope)."""
    eng = Engine(wb)
    F = []
    numbers_per_col = Counter((sn, c["col"]) for (sn, _), c in wb.cells.items() if c["kind"] == "number")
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
                    from .numfmt import sig15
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
                if c["kind"] == "formula_no_cache":
                    F.append(finding("formula_without_cache", "warn", f"{sn}!{ref}", f"{c['formula']} has no stored result and cannot be recomputed ({e})."))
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
                    from .formula import topmost_duplicates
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
            colnums = numbers_per_col[(sn, c["col"])]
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
    return F, formula_status, eng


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
    F += text_dates(wb, sheet, rows, header, _locale_order(wb.locale))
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


def _locale_order(locale):
    """Client settings settle a day/month tie (04 §5.1): explicit date_order, else the country."""
    o = str((locale or {}).get("date_order") or "").upper()
    if o in ("DMY", "MDY"):
        return o
    return {"US": "MDY", "IN": "DMY"}.get(str((locale or {}).get("country") or "").upper())


def text_dates(wb, sheet, rows, header, locale_order=None):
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
        conflict = False
        if orders:
            dominant = orders.most_common(1)[0][0]
            if len(orders) > 1 and orders.most_common()[1][1] > 0 and {"DMY", "MDY"} <= set(orders):
                conflict = True
                F.append(finding("conflicting_date_order", "error", f"{sheet}!{num2col(col)}",
                                 f"Some dates are only valid as day-first, others only as month-first: {dict(orders)}."))
        elif locale_order:
            dominant = locale_order  # nothing in the column decides; the client's setting does
        for c in text_cs:
            c["date_conflict"] = conflict
        years = []
        for c, cands, flags in parsed:
            pick = [x for x in cands if dominant is None or x[1] in (dominant, "YMD", "EITHER")] or cands
            if not cands:
                F.append(finding("invalid_date", "error", f"{sheet}!{c['ref']}", f"{c['value']!r} is not a valid date ({', '.join(flags)})."))
                continue
            c["date_parsed"] = pick[0][0]
            c["date_order"] = pick[0][1]
            c["date_flags"] = flags
            if len(cands) > 1 and dominant is None:
                c.setdefault("flags", []).append("ambiguous_day_month")
            years.append(int(pick[0][0][:4]))
        for c in date_cs:
            if c.get("date"):
                years.append(int(c["date"][:4]))
        if len(years) >= 5:
            med = sorted(years)[len(years) // 2]
            for c in text_cs + date_cs:
                y = c.get("date_parsed") or c.get("date")
                if y and abs(int(y[:4]) - med) > 1:
                    c["date_outlier"] = True
                    F.append(finding("date_year_outlier", "error", f"{sheet}!{c['ref']}",
                                     f"{c.get('value', c.get('printed'))!r} -> {y}, far from the column's typical year {med}."))
        amb = [c for c, cands, _ in parsed if len(cands) > 1]
        if amb and dominant is None:
            F.append(finding("ambiguous_date_order", "error", f"{sheet}!{num2col(col)}",
                             f"{len(amb)} text dates fit both day-first and month-first and nothing in the column decides; ask."))
    return F
