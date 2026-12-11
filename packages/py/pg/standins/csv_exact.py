"""Exact reader for CSV / TSV / delimited TXT / fixed-width TXT (04 §5.1-§5.3), producing the cell inventory (04 §6.6).

    inv = read(data, {"country": "US"})

Ported from development-and-testing/prototypes/exact/csv-xml/exact/csvtable.py (measured on the trap fixtures: 0 wrong values). The Python
stdlib `csv` module is the tokenizer; nothing else reads the file. Every non-empty field becomes one `Cell` with its
exact printed characters and its physical position; all typing is done here, per column, with explicit evidence,
and every doubtful decision becomes a 04 §6.4 flag with the value left blank. Never a float.

Choices this reader makes (documented once here):
- `printed` for a delimited field is the field exactly as the csv tokenizer returns it: the CSV quoting is removed
  (a doubled quote "" inside a quoted field becomes one "), every other character is kept, including spaces at the
  ends. For fixed-width text, `printed` is the character slice of the column with its alignment padding (spaces at
  both ends) removed; the characters inside are kept exactly.
- `row` / locator `line` is the physical 1-based line where the record starts (a quoted field may run over several
  lines). `col` / locator `field` is the 1-based field; for fixed-width files it is the 1-based index of the detected
  column span (meta["spans"] lists the spans as 1-based inclusive character ranges). In fixed-width lines that are not
  plain records (title lines, headers, lines with text outside the columns), each run of words is one cell, placed
  on the span it overlaps most; a run that cannot be placed there gets the next field number after the last span.
- kind: "date" when the cell reads as a date under its column's one date format (or would, but the format is
  ambiguous / the date impossible: then `date` is None and the cell is flagged); "money" for a number token with a
  decimal part, grouping, currency, a sign or Dr/Cr; "number" for a bare integer (voucher, cheque, invoice number) and
  for percentages; "text" otherwise. A number token the strict grammar rejects is "text" flagged `grouping_invalid` +
  `unknown_with_money`, so coverage still sees it (04 §5.2a money grammar).
- `value` keeps the printed magnitude with the sign only from brackets / minus / trailing minus / "(-)". Dr/Cr is
  never applied; the marker is recorded in meta["drcr_cells"] = {inventory_id: "Dr"|"Cr"} (no §6.4 code exists).
- A dash or "nil" printed in place of a number is "text" with no value; meta["value_markers"] = {id: "printed_dash"}.
- Float noise (37712.160000000105): with more than 15 significant digits the value is rounded to 15 significant
  digits (ROUND_HALF_UP) and flagged `pre_upload_damage`; with 15 or fewer the true value cannot be recovered, so the
  value is blank and flagged. Scientific notation, 16+ digit integers ending in 0, auto-dated codes and ##### are
  flagged `pre_upload_damage` with the value blank: detected, never undone.
- Locale: date order = locale["date_order"], else by country (US -> MDY, IN -> DMY). Decimal style per column ->
  per file -> locale["decimal"], else by country ("." for US and IN). locale["grouping"], when given, is the only
  grouping accepted ("3-3" Western, "2-2-3" Indian); without it both are accepted (each is unambiguous).
"""

from __future__ import annotations

from fractions import Fraction

import csv
import io
import re
from collections import Counter
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from pg.standins import csv_dateparse as dp
from pg.standins import csv_numparse as num
from pg.standins.csv_textdecode import decode
from pg.standins.inventory import Cell, Inventory, cell_id, sha256

DELIMS = [",", ";", "\t", "|"]
ID_HEADER = re.compile(r"(\bno\b|no\.|number|\bid\b|code|account|a/c|acct|ifsc|pin|zip|phone|mobile|cheque|chq|"
                       r"check\s*#|ref|utr|gstin|pan\b|invoice\s*#|voucher\s*no|fitid|serial)", re.I)
DATE_HEADER = re.compile(r"(date|dt\b|dated|posted|value\s*dt|txn\s*dt)", re.I)
TOTAL_RX = re.compile(r"^\s*(total|sub-?total|grand\s+total|closing\s+balance|opening\s+balance|balance\s+b/?f|"
                      r"balance\s+c/?f|carried\s+forward|brought\s+forward|net\s+total)\b|\s-\s*total\s*$|"
                      r"\btotal\s*:?\s*$", re.I)
AUTODATE_RX = re.compile(r"^\d{1,2}-(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)$|"
                         r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)-\d{2}$")
# binary-float noise written as text: 0.30000000000000004, 37712.160000000105, 1234.5599999999
FLOAT_NOISE = re.compile(r"[.,]\d*(0{5,}|9{5,})\d{1,4}$|[.,]\d{9,}$")
FORMULA_RX = re.compile(r"^[=@]|^[+\-][A-Za-z(]")
HASH_RX = re.compile(r"#+")
LONG_DATE_RX = re.compile(r"\d{1,2}[- ][A-Za-z]{3,9}[- ,]+\d{2,4}|[A-Za-z]{3,9} \d{1,2}, \d{4}")
SCALE_RX = re.compile(r"(?:\$|usd|inr|rs\.?|₹|amounts?|figures?|rupees|dollars)?\s*in\s+(thousands|millions|billions|"
                      r"lakhs?|lacs?|crores?)\b|\((000s|'000|000's|\$000)\)", re.I)
SCALE_FACTORS = {"thousands": 3, "millions": 6, "billions": 9, "lakh": 5, "lakhs": 5, "lac": 5, "lacs": 5,
                 "crore": 7, "crores": 7, "000s": 3, "'000": 3, "000's": 3, "$000": 3}
LINE_SPLIT = re.compile(r"\r\n|\r|\n")
COUNTRY_DATE_ORDER = {"US": "MDY", "IN": "DMY"}
COUNTRY_DECIMAL = {"US": "dot", "IN": "dot"}
DECIMAL_NAMES = {".": "dot", ",": "comma"}
from pg.core.decimal_ctx import EXCEL_15 as _CTX15  # noqa: E402  (one module owns decimal contexts: PG002)


# ---------------------------------------------------------------- dialect

def _split(text: str, delim: str):
    """Strict tokenize. Returns (rows, start_lines, error, error_line)."""
    rows, lines = [], []
    rdr = csv.reader(io.StringIO(text, newline=""), delimiter=delim, quotechar='"', doublequote=True, strict=True)
    prev = 0
    try:
        for row in rdr:
            rows.append(row)
            lines.append(prev + 1)  # physical line where the record STARTS
            prev = rdr.line_num
    except csv.Error as e:
        return None, None, str(e), rdr.line_num
    return rows, lines, None, None


def _split_lenient(text: str, delim: str):
    rows, lines = [], []
    rdr = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
    prev = 0
    for r in rdr:
        rows.append(r)
        lines.append(prev + 1)
        prev = rdr.line_num
    return rows, lines


def _type_ok(cell: str) -> bool:
    c = cell.strip()
    if c == "":
        return True
    if num.tokenize(c) is not None:
        return True
    return bool(re.fullmatch(r"[\w\s.&'/()\-#@:%₹$€£,]*", c)) and not any(d in c for d in ";|\t")


def detect_dialect(text: str, sample_lines: int = 400) -> dict:
    sample = "\n".join(LINE_SPLIT.split(text)[:sample_lines])
    scored = []
    for d in DELIMS:
        rows, _, err, _ = _split(sample, d)
        if rows is None:
            scored.append((0, 0, d, "parse_error:" + err))
            continue
        widths = [len(r) for r in rows if any(c.strip() for c in r)]
        if not widths:
            continue
        mode_w, cnt = Counter(widths).most_common(1)[0]
        if mode_w < 2:
            scored.append((0, mode_w, d, "single_column"))
            continue
        consistency = cnt / len(widths)
        cells = [c for r in rows for c in r]
        tscore = sum(_type_ok(c) for c in cells) / max(1, len(cells))
        scored.append((consistency * tscore, mode_w, d, None))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    best = scored[0] if scored else (0, 0, None, None)
    info = {"delimiter": best[2], "score": best[0], "ranking": [(s[2], round(s[0], 4), s[1]) for s in scored]}
    try:  # second opinion (04 §5.3): CleverCSV, when installed
        import clevercsv  # type: ignore[import-not-found]
        dia = clevercsv.Detector().detect(sample, delimiters=DELIMS)
        info["clevercsv"] = dia.delimiter if dia else None
        if dia and dia.delimiter != best[2]:
            info["disagreement"] = True
    except ImportError:
        info["clevercsv"] = "not installed"
    except Exception as e:  # pragma: no cover - a detector crash is reported, never fatal
        info["clevercsv"] = f"error: {type(e).__name__}"
    if len(scored) > 1 and scored[1][0] > 0 and best[0] - scored[1][0] < Fraction(1, 50):
        info["near_tie"] = [scored[0][2], scored[1][2]]
    return info


# ---------------------------------------------------------------- fixed width

def fixed_width_spans(lines: list[str]) -> list[tuple[int, int]]:
    body = [ln.rstrip() for ln in lines if ln.strip()]
    if not body:
        return []
    width = max(len(ln) for ln in body)
    is_gap = [all(i >= len(ln) or ln[i] == " " for ln in body) for i in range(width)]
    spans, start = [], None
    for i, g in enumerate(is_gap + [True]):
        if not g and start is None:
            start = i
        elif g and start is not None:
            spans.append((start, i))
            start = None
    return spans


def _bridging_lines(lines: list[str], spans) -> set[int]:
    """Indexes of lines whose digits fill a gap that (almost) every other line leaves blank INSIDE one span: a number
    crossing a column boundary (04 §5.3), which would otherwise merge two columns. A run of 2+ positions that at
    most max(1, 1%) of lines use, with busier positions on both sides of it in the same span, and only digits or
    number separators in it."""
    body = [ln.rstrip() for ln in lines]
    t = max(1, len(body) // 100)
    out: set[int] = set()
    for a, b in spans:
        cnt = [sum(1 for ln in body if i < len(ln) and ln[i] != " ") for i in range(a, b)]
        k = 0
        while k < len(cnt):
            if cnt[k] > t:
                k += 1
                continue
            q = k
            while q < len(cnt) and cnt[q] <= t:
                q += 1
            if q - k >= 2 and any(c > t for c in cnt[:k]) and any(c > t for c in cnt[q:]):
                for li, ln in enumerate(body):
                    seg = ln[a + k:a + q] if a + k < len(ln) else ""
                    if seg.strip() and re.fullmatch(r"[\d,.'() \-]+", seg):
                        out.add(li)
            k = q
    return out


def _best_span(a: int, b: int, spans) -> int:
    return max(range(len(spans)), key=lambda k: (min(b, spans[k][1]) - max(a, spans[k][0]),
                                                 -abs((a + b) / 2 - (spans[k][0] + spans[k][1]) / 2)))


def fixed_header(line: str, spans) -> list[str]:
    """Header words are often wider than the data under them: assign each word group (separated by 2+ spaces) to
    the data span it overlaps most, or the nearest one."""
    names = [""] * len(spans)
    for m in re.finditer(r"\S+(?: \S+)*", line):
        k = _best_span(m.start(), m.end(), spans)
        names[k] = (names[k] + " " + m.group(0)).strip()
    return names


def looks_fixed_width(text: str) -> bool:
    lines = [ln for ln in LINE_SPLIT.split(text) if ln.strip()][:200]
    if len(lines) < 3:
        return False
    runs = sum(1 for ln in lines if re.search(r"\S {2,}\S", ln))
    return runs * 5 > len(lines) * 4


def _fields_hold_columns(text: str, delim: str | None) -> bool:
    """Fixed-width text that happens to contain the delimiter (Indian-grouped amounts hold commas) splits into
    fields that still hold several aligned columns: runs of 2+ spaces between words INSIDE one field. A real
    delimited file almost never has that. True when most non-blank records show it."""
    rows, _ = _split_lenient("\n".join(LINE_SPLIT.split(text)[:400]), delim or ",")
    nonblank = [r for r in rows if any(c.strip() for c in r)]
    if not nonblank:
        return False
    hits = sum(1 for r in nonblank if any(re.search(r"\S {2,}\S", c) for c in r))
    return hits * 2 > len(nonblank)


def _word_groups(line: str, spans) -> list[tuple[int, str]]:
    """Exact substrings of a fixed-width line that is not a plain record: (field, printed)."""
    out: list[list] = []            # [field, start, end]
    used: set[int] = set()
    overflow = max(len(spans), 1)
    last_field = None
    for m in re.finditer(r"\S+(?: \S+)*", line):
        k = _best_span(m.start(), m.end(), spans) + 1 if spans else 1
        if k == last_field:          # consecutive groups on one span: one cell, the exact slice between them
            out[-1][2] = m.end()
            continue
        if k in used:                # the span already has a cell: next free field after the last span
            overflow += 1
            out.append([overflow, m.start(), m.end()])
            last_field = None
            continue
        used.add(k)
        out.append([k, m.start(), m.end()])
        last_field = k
    return [(f, line[a:b]) for f, a, b in out]


# ---------------------------------------------------------------- helpers

def _header_like(cells, hdr) -> bool:
    """A row that repeats the header (possibly a shorter section header)."""
    ne = [(j, c.strip()) for j, c in enumerate(cells) if c.strip()]
    if len(ne) < 2:
        return False
    same = sum(1 for j, c in ne if j < len(hdr) and c.lower() == hdr[j].strip().lower())
    return same >= 2 and same * 5 >= len(ne) * 4


def _is_numberish(c: str) -> bool:
    n = num.tokenize(c)
    return n is not None and n.kind != "null"


def _is_dateish(c: str) -> bool:
    return bool(re.fullmatch(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[- ][A-Za-z]{3}[- ]\d{2,4}", c.strip()))


def _looks_date(c: str) -> bool:
    return _is_dateish(c) or bool(LONG_DATE_RX.fullmatch(c.strip()))


def _strip_frac_zeros(d: Decimal) -> Decimal:
    if d == d.to_integral_value():
        return d.quantize(Decimal(1))
    return d.normalize()


def _sig_digits(body: str) -> int:
    return len(re.sub(r"\D", "", body).lstrip("0"))


class _Damage:
    """Collects pre-upload damage per (kind, column) for one file-level flag each."""

    def __init__(self):
        self.items: dict[tuple[str, str], list] = {}

    def add(self, kind: str, column: str, line: int, printed: str):
        self.items.setdefault((kind, column), []).append((line, printed))

    def flags(self) -> list[dict]:
        text = {
            "scientific_notation": "scientific notation (digits beyond the mantissa are lost)",
            "beyond_15_digits": "more than 15 digits ending in 0 (Excel keeps 15 significant digits; truncated)",
            "float_noise_rounded": "binary float noise; value rounded to 15 significant digits",
            "float_noise": "binary float noise with 15 or fewer significant digits; true value unknown, left blank",
            "autodate": "codes turned into dates by Excel",
            "hash_overflow": "##### printed instead of the value (column too narrow when saved)",
        }
        out = []
        for (kind, col), hits in self.items.items():
            lines = [h[0] for h in hits]
            out.append({"code": "pre_upload_damage",
                        "detail": f"{kind}: {text[kind]} in column {col!r}, {len(hits)} cell(s), lines "
                                  f"{min(lines)}-{max(lines)}, e.g. {hits[0][1]!r}"})
        return out


# ---------------------------------------------------------------- number cells

def _number_cell(raw: str, conv: str | None, grouping: str | None):
    """Classify one number-ish token. Returns (kind, value, flags, drcr, marker, damage_kind)."""
    s = raw.strip()
    n = num.tokenize(s)
    if n is None:
        return "text", None, [], None, None, None
    if n.kind == "null":
        return "text", None, [], None, "printed_dash", None
    if n.kind == "sci":
        return "number", None, ["pre_upload_damage"], n.drcr, None, "scientific_notation"
    n = num.parse(s, conv, grouping)
    if n.value is None:
        if "ambiguous_decimal_convention" in n.flags or "convention_conflict" in n.flags:
            return "money", None, ["decimal_style_ambiguous"], n.drcr, None, None
        return "text", None, ["grouping_invalid", "unknown_with_money"], n.drcr, None, None
    if "double_negative_marker" in n.flags or not num.roundtrip_ok(n):
        return "text", None, ["unknown_with_money"], n.drcr, None, None
    if "leading_zero" in n.flags:
        return "text", None, [], None, None, None          # 00123 is a code, not a number
    has_frac = n.value != n.value.to_integral_value() or "." in format(abs(n.value), "f")
    decorated = bool(n.currency or n.neg or n.drcr or (n.grouping not in (None, "none")))
    kind = "number" if n.kind == "percent" else ("money" if has_frac or decorated else "number")
    if FLOAT_NOISE.search(s):
        if _sig_digits(n.body) > 15:
            return kind, _strip_frac_zeros(_CTX15.plus(n.value)), ["pre_upload_damage"], n.drcr, None, \
                "float_noise_rounded"
        return kind, None, ["pre_upload_damage"], n.drcr, None, "float_noise"
    int_digits = format(abs(n.value).to_integral_value(rounding=ROUND_DOWN), "f")
    if len(int_digits) > 15 and int_digits.endswith("0"):
        return kind, None, ["pre_upload_damage"], n.drcr, None, "beyond_15_digits"
    return kind, n.value, [], n.drcr, None, None


# ---------------------------------------------------------------- main reader

def _hints(locale: dict) -> dict:
    country = (locale.get("country") or "").upper() or None
    decimal = DECIMAL_NAMES.get(locale.get("decimal") or "") or COUNTRY_DECIMAL.get(country or "")
    grouping = locale.get("grouping") if locale.get("grouping") in ("3-3", "2-2-3") else None
    order = locale.get("date_order") if locale.get("date_order") in ("DMY", "MDY", "YMD") else None
    return {"country": country, "decimal": decimal, "grouping": grouping,
            "date_order": order or COUNTRY_DATE_ORDER.get(country or "")}


def read(data: bytes, locale: dict) -> Inventory:
    locale = locale or {}
    hints = _hints(locale)
    text, enc = decode(data)
    flags: list[dict] = []
    notes: list[str] = []
    for kind, detail in enc["notes"]:
        if kind == "info":
            notes.append(detail)
        else:
            flags.append({"code": kind, "detail": detail})

    dialect = detect_dialect(text)
    fixed = looks_fixed_width(text) and (dialect["score"] < Fraction(1, 2) or _fields_hold_columns(text, dialect["delimiter"]))
    bad_lines: set[int] = set()      # records the strict tokenizer could not read
    spans: list[tuple[int, int]] = []
    fw_lines: list[str] = []
    stray_rows: set[int] = set()
    if fixed:
        if "\t" in text:
            flags.append({"code": "delimiter_uncertain",
                          "detail": "tab characters inside a fixed-width file; columns were cut on the raw "
                                    "characters (tabs not expanded)"})
        lines = LINE_SPLIT.split(text)
        nonblank = [(i + 1, ln) for i, ln in enumerate(lines) if ln.strip()]
        digit_lines = [ln for _, ln in nonblank if re.search(r"\d", ln)]
        spans = fixed_width_spans(digit_lines)
        bridging = _bridging_lines(digit_lines, spans)
        if bridging:   # lay the columns out without them; their characters then fall outside the columns
            spans = fixed_width_spans([ln for i, ln in enumerate(digit_lines) if i not in bridging])
        covered = {i for a, b in spans for i in range(a, b)}
        rows, line_nos = [], []
        for idx, (ln_no, ln) in enumerate(nonblank):
            rows.append([ln[a:b].strip() if a < len(ln) else "" for a, b in spans])
            line_nos.append(ln_no)
            fw_lines.append(ln)
            if any(ch != " " for i, ch in enumerate(ln) if i not in covered):
                stray_rows.add(idx)
        delimiter = "fixed_width"
    else:
        delimiter = dialect["delimiter"] or ","
        rows, line_nos, err, err_line = _split(text, delimiter)
        if rows is None:
            rows, line_nos = _split_lenient(text, delimiter)
            starts = line_nos + [10 ** 12]
            for i, st in enumerate(line_nos):
                if st <= err_line < starts[i + 1]:
                    bad_lines.add(st)
            flags.append({"code": "row_line_mismatch",
                          "detail": f"strict CSV tokenizing failed near line {err_line} ({err}); that record is "
                                    f"blanked; later quoting errors, if any, were read leniently"})
    if dialect.get("disagreement"):
        flags.append({"code": "delimiter_uncertain",
                      "detail": f"delimiter detectors disagree: ours {dialect['delimiter']!r}, clevercsv "
                                f"{dialect.get('clevercsv')!r}; ranking {dialect['ranking']}"})
    if dialect.get("near_tie") and not fixed:
        flags.append({"code": "delimiter_uncertain",
                      "detail": f"near tie between delimiters {dialect['near_tie']}; ranking {dialect['ranking']}"})

    inv = Inventory(format="txt" if fixed else ("tsv" if delimiter == "\t" else "csv"), sha256=sha256(data))
    _build(inv, rows, line_nos, hints, flags, notes, spans, fw_lines, stray_rows, bad_lines)
    inv.meta.update({
        "encoding": enc["encoding"], "bom": enc["bom"], "delimiter": delimiter, "fixed_width": fixed,
        "dialect_ranking": dialect["ranking"], "clevercsv": dialect.get("clevercsv"),
        "spans": [f"{a + 1}-{b}" for a, b in spans] if fixed else None,
        "date_order": hints["date_order"], "locale_used": {k: v for k, v in hints.items() if v},
        "notes": notes,
    })
    seen, uniq = set(), []
    for f in flags:
        key = (f["code"], f["detail"])
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    inv.flags = uniq
    return inv


def _build(inv: Inventory, rows, line_nos, hints, flags, notes, spans, fw_lines, stray_rows, bad_lines) -> None:
    fixed = bool(fw_lines)
    widths = [len(r) for r in rows if any(c.strip() for c in r)]
    mode_w = Counter(widths).most_common(1)[0][0] if widths else 0

    # ---- header detection (prototype rule)
    header_idx = -1
    for i, r in enumerate(rows[:40]):
        ne = [c for c in r if c.strip()]
        if len(r) * 5 < mode_w * 4 or 2 * len(ne) < max(4, len(r)):
            continue
        if sum(_is_numberish(c) or _is_dateish(c) for c in ne) >= max(1, len(ne) // 3):
            break  # first wide row is data: there is no header
        header_idx = i
        break
    if header_idx == -1:
        first_data = 0
        for i, r in enumerate(rows[:40]):
            ne = [c for c in r if c.strip()]
            if len(r) * 5 >= mode_w * 4 and 2 * len(ne) >= max(4, len(r)):
                first_data = i
                break
        headers = ["col_%d" % (j + 1) for j in range(mode_w)]
        notes.append("no header row found")
        preamble_end = first_data
    else:
        first_data = header_idx + 1
        preamble_end = header_idx
        headers = [h.strip() for h in rows[header_idx]]
        if fixed:
            headers = fixed_header(fw_lines[header_idx], spans)
    seen: Counter = Counter()
    deduped = []
    for j, h in enumerate(headers):
        name = h or "col_%d" % (j + 1)
        if not h:
            notes.append("empty header in column %d" % (j + 1))
        seen[name] += 1
        if seen[name] > 1:
            notes.append("duplicate header %r (column %d)" % (name, j + 1))
            name = "%s__%d" % (name, seen[name])
        deduped.append(name)
    headers = deduped
    hdr_raw = [h.strip() for h in rows[header_idx]] if header_idx >= 0 and not fixed else (
        headers if header_idx >= 0 else None)

    # ---- classify rows after the header
    raw_rows = []
    for i in range(first_data, len(rows)):
        r = rows[i]
        kind = "data"
        if not any(c.strip() for c in r):
            kind = "blank"
        elif hdr_raw and _header_like(r, hdr_raw):
            kind = "repeated_header"
        if len(r) != len(headers) and kind == "data":
            extra = r[len(headers):]
            if any(c.strip() for c in extra):
                kind = "malformed"
            elif len(r) < len(headers) and sum(1 for c in r if c.strip()) <= 1:
                kind = "note"
        if i in stray_rows or line_nos[i] in bad_lines:
            kind = "malformed"
        raw_rows.append({"i": i, "line": line_nos[i], "kind": kind, "fields": r,
                         "raw": (list(r) + [""] * len(headers))[:len(headers)]})

    # ---- column typing on data rows
    data_rows = [r for r in raw_rows if r["kind"] == "data"]
    file_conv_votes: Counter = Counter()
    col_info: dict = {}
    for j, h in enumerate(headers):
        vals = [r["raw"][j] for r in data_rows]
        info = col_info[h] = {"index": j, "type": "text", "convention": None, "date": None}
        nonempty = [v.strip() for v in vals if v.strip()]
        if not nonempty:
            info["type"] = "empty"
            continue
        is_id = bool(ID_HEADER.search(h)) and not DATE_HEADER.search(h)
        dated = sum(_looks_date(v) for v in nonempty)
        is_date_hdr = bool(DATE_HEADER.search(h))
        if dated * 5 >= len(nonempty) * 4 or (is_date_hdr and not is_id):
            res = dp.infer_column(vals, hints["date_order"], date_column=is_date_hdr)
            if res["format"] or res["ambiguous"] or dated:
                if res["format"] is None:
                    # leave out text and impossible dates; the format must still fit every real date
                    sub = [v if (_looks_date(v) and dp.parses_somehow(v)) else "" for v in vals]
                    if any(s.strip() for s in sub) and sub != vals:
                        res2 = dp.infer_column(sub, hints["date_order"])
                        if res2["format"] or res2["ambiguous"]:
                            res = res2
                info.update(type="date", date=res)
                if res["ambiguous"]:
                    flags.append({"code": "date_order_ambiguous",
                                  "detail": f"column {h!r}: {res['notes'][0]}; dates left blank (set the client's "
                                            f"date order to decide)"})
                elif res["format"] is None:
                    flags.append({"code": "date_order_ambiguous",
                                  "detail": f"column {h!r}: no single date format fits every date; left blank"})
                elif res["format"] in dp.TWO_DIGIT_YEAR:
                    flags.append({"code": "year_inferred",
                                  "detail": f"column {h!r}: two-digit years read with pivot {dp.PIVOT} "
                                            f"(00-{dp.PIVOT - 1} -> 20xx)"})
                for nt in res["notes"]:
                    notes.append(f"column {h!r}: {nt}")
                continue
        toks = [num.tokenize(v) for v in nonempty]
        numeric = [t for t in toks if t is not None and t.kind != "null"]
        if numeric and 2 * len(numeric) >= len([t for t in toks if not (t and t.kind == "null")]):
            conv, votes = num.infer_convention(nonempty)
            info.update(type="number", convention=conv, votes=votes)
            if votes.get("conflict"):
                flags.append({"code": "decimal_style_ambiguous",
                              "detail": f"column {h!r} mixes decimal styles (1,234.56 and 1.234,56): {votes}; "
                                        f"only tokens that prove their own style were read"})
            elif conv:
                file_conv_votes[conv] += 1
            lead0 = [v for v in nonempty if re.fullmatch(r"0\d+", v)]
            if is_id or lead0:
                info["type"] = "id_text"
                if lead0:
                    notes.append(f"column {h!r}: leading zeros present (kept as text)")
                lens = Counter(len(v) for v in nonempty)
                if len(lens) > 1 and is_id and all(v.isdigit() for v in nonempty):
                    info["max_len"] = max(lens)
                    flags.append({"code": "possible_truncated_id",
                                  "detail": f"column {h!r}: id lengths vary {dict(lens)}; leading zeros may have "
                                            f"been stripped before upload"})
    file_conv = None
    if len(file_conv_votes) == 1:
        file_conv = next(iter(file_conv_votes))
    elif len(file_conv_votes) > 1:
        flags.append({"code": "decimal_style_ambiguous",
                      "detail": f"file has columns in different decimal styles: {dict(file_conv_votes)}"})
    fallback = file_conv or hints["decimal"]
    for h, info in col_info.items():
        if info["type"] == "number" and info["convention"] is None and fallback:
            info["convention"] = fallback
            notes.append(f"column {h!r}: decimal style from the {'file' if file_conv else 'locale'}: {fallback}")

    # ---- scale note in the preamble or header: kept next to the values, never applied to them
    texts = [(line_nos[i], " ".join(rows[i])) for i in range(preamble_end)]
    if header_idx >= 0:
        texts.append((line_nos[header_idx], " ".join(headers)))
    for ln, tx in texts:
        m = SCALE_RX.search(tx)
        if m:
            word = (m.group(1) or m.group(2)).lower()
            inv.meta["scale"] = {"exponent": SCALE_FACTORS[word], "note": tx.strip()[:120], "line": ln}
            found = {SCALE_FACTORS[w.lower()] for w in re.findall(
                r"in\s+(thousands|millions|billions|lakhs?|lacs?|crores?)", tx, re.I)}
            if len(found) > 1:
                flags.append({"code": "scale_mixed", "detail": f"line {ln}: more than one scale in {tx[:120]!r}"})
            break
    inv.meta.setdefault("scale", None)

    # ---- row kinds after typing (total / partial / note), prototype rules
    for r in raw_rows:
        if r["kind"] != "data":
            continue
        label_cells = [r["raw"][col_info[h]["index"]] for h in headers
                       if col_info[h]["type"] in ("text", "empty", "id_text")]
        date_cols = [h for h in headers if col_info[h]["type"] == "date"]
        if any(TOTAL_RX.search(x) for x in label_cells) and \
                (not date_cols or all(not r["raw"][col_info[h]["index"]].strip() for h in date_cols)):
            r["kind"] = "total"
            continue
        idcols = [h for h in headers if col_info[h]["type"] in ("date", "id_text")]
        nums = [h for h in headers if col_info[h]["type"] == "number"]
        if idcols and nums and all(not r["raw"][col_info[h]["index"]].strip() for h in idcols) \
                and any(r["raw"][col_info[h]["index"]].strip() for h in nums):
            r["kind"] = "partial"
            continue
        typed = [h for h in headers if col_info[h]["type"] in ("number", "date")]
        if typed and all(not r["raw"][col_info[h]["index"]].strip() for h in typed):
            r["kind"] = "note"

    # ---- emit cells
    damage = _Damage()
    drcr: dict[str, str] = {}
    markers: dict[str, str] = {}
    formula_like: list[str] = []
    row_kinds: dict[int, str] = {}
    malformed_lines: list[int] = []

    def emit(line: int, field: int, printed: str, kind: str, value=None, iso=None, cflags=()):
        cid = cell_id(0, line, field)
        uniq = tuple(dict.fromkeys(cflags))
        inv.cells.append(Cell(inventory_id=cid, locator={"kind": "csv", "line": line, "field": field}, sheet=None,
                              row=line, col=field, printed=printed, kind=kind, value=value, date=iso, flags=uniq))
        return cid

    def standalone(line: int, field: int, printed: str, extra=(), blank=False):
        kind, value, cf, dc, marker, dmg = _number_cell(printed, fallback, hints["grouping"])
        if blank and value is not None:
            value = None
        cid = emit(line, field, printed, kind, value, None, list(cf) + list(extra))
        if dc and kind == "money":
            drcr[cid] = dc.capitalize()
        if marker:
            markers[cid] = marker
        if dmg and not blank:
            damage.add(dmg, "(outside the table)", line, printed.strip())

    def fw_free_cells(idx: int, line: int, extra=(), header=False):
        for field, printed in _word_groups(fw_lines[idx], spans):
            if header:
                emit(line, field, printed, "text", cflags=extra)
            else:
                standalone(line, field, printed, extra, blank=bool(extra))

    # preamble and header
    for i in range(preamble_end):
        row_kinds[line_nos[i]] = "preamble"
        if fixed:
            fw_free_cells(i, line_nos[i])
        else:
            for j, c in enumerate(rows[i]):
                if c.strip():
                    standalone(line_nos[i], j + 1, c)
    if header_idx >= 0:
        row_kinds[line_nos[header_idx]] = "header"
        if fixed:
            fw_free_cells(header_idx, line_nos[header_idx], header=True)
        else:
            for j, c in enumerate(rows[header_idx]):
                if c.strip():
                    emit(line_nos[header_idx], j + 1, c, "text")
    today = date.today()
    lo, hi = date(1950, 1, 1), date(today.year + 2, 12, 31)
    for r in raw_rows:
        line = r["line"]
        if r["kind"] != "blank":
            row_kinds[line] = r["kind"]
        if r["kind"] == "blank":
            continue
        if r["kind"] == "malformed":
            malformed_lines.append(line)
            if fixed:
                fw_free_cells(r["i"], line, extra=("row_line_mismatch",))
            else:
                for j, c in enumerate(r["fields"]):
                    if c.strip():
                        standalone(line, j + 1, c, ("row_line_mismatch",), blank=True)
            continue
        if r["kind"] == "repeated_header":
            if fixed:
                fw_free_cells(r["i"], line, header=True)
            else:
                for j, c in enumerate(r["fields"]):
                    if c.strip():
                        emit(line, j + 1, c, "text")
            continue
        for j, c in enumerate(r["fields"]):
            if not c.strip():
                continue
            field = j + 1
            if j >= len(headers):        # only reachable for empty extras; kept for safety
                standalone(line, field, c, ("row_line_mismatch",), blank=True)
                continue
            h = headers[j]
            info = col_info[h]
            v = c.strip()
            if FORMULA_RX.match(v) and not _is_numberish(v):
                formula_like.append(cell_id(0, line, field))
            if info["type"] != "date" and AUTODATE_RX.match(v):
                damage.add("autodate", h, line, v)
                emit(line, field, c, "text", cflags=["pre_upload_damage"])
                continue
            if HASH_RX.fullmatch(v):
                damage.add("hash_overflow", h, line, v)
                emit(line, field, c, "text", cflags=["pre_upload_damage"])
                continue
            if info["type"] == "date":
                res = info["date"]
                if res["format"]:
                    d = dp.parse_with(res["format"], v)
                    if d is not None:
                        if not (lo <= d <= hi):
                            emit(line, field, c, "date", cflags=["date_out_of_range"])
                            flags.append({"code": "date_out_of_range",
                                          "detail": f"line {line} column {h!r}: {v!r} reads as {d.isoformat()}, "
                                                    f"outside {lo.isoformat()}..{hi.isoformat()}; left blank"})
                        else:
                            yf = ["year_inferred"] if res["format"] in dp.TWO_DIGIT_YEAR else []
                            emit(line, field, c, "date", iso=d.isoformat(), cflags=yf)
                        continue
                    if _looks_date(v) and not dp.parses_somehow(v):
                        emit(line, field, c, "date", cflags=["date_impossible"])
                        flags.append({"code": "date_impossible",
                                      "detail": f"line {line} column {h!r}: {v!r} is not a real date; left blank"})
                        continue
                elif _looks_date(v) or dp.parses_somehow(v):
                    code = "date_order_ambiguous" if dp.parses_somehow(v) else "date_impossible"
                    emit(line, field, c, "date", cflags=[code])
                    continue
                standalone(line, field, c)
                continue
            if info["type"] == "id_text":
                if v.isdigit() and not (len(v) > 1 and v.startswith("0")):
                    cf = []
                    if info.get("max_len") and len(v) < info["max_len"]:
                        cf.append("possible_truncated_id")
                    if len(v) > 15 and v.endswith("0"):
                        damage.add("beyond_15_digits", h, line, v)
                        emit(line, field, c, "number", cflags=cf + ["pre_upload_damage"])
                    else:
                        emit(line, field, c, "number", value=Decimal(v), cflags=cf)
                    continue
                t = num.tokenize(v)
                if t is not None and t.kind == "sci":
                    damage.add("scientific_notation", h, line, v)
                    emit(line, field, c, "number", cflags=["pre_upload_damage"])
                    continue
                emit(line, field, c, "text")
                continue
            if info["type"] == "number":
                kind, value, cf, dc, marker, dmg = _number_cell(c, info["convention"], hints["grouping"])
            else:  # text / empty column: a number here is read on its own evidence
                kind, value, cf, dc, marker, dmg = _number_cell(c, fallback, hints["grouping"])
            cid = emit(line, field, c, kind, value, None, cf)
            if dc and kind == "money":
                drcr[cid] = dc.capitalize()
            if marker:
                markers[cid] = marker
            if dmg:
                damage.add(dmg, h, line, v)

    if malformed_lines:
        flags.append({"code": "row_line_mismatch",
                      "detail": f"{len(malformed_lines)} line(s) do not fit the columns (more fields than the header, "
                                f"text outside the fixed-width columns, or a quoting error): lines "
                                f"{malformed_lines[:20]}; their values are left blank"})
    flags.extend(damage.flags())
    inv.meta.update({
        "header_line": line_nos[header_idx] if header_idx >= 0 else None,
        "headers": headers,
        "columns": {h: {k: v for k, v in (("type", i["type"]), ("convention", i["convention"]),
                                          ("date_format", (i["date"] or {}).get("format"))) if v is not None}
                    for h, i in col_info.items()},
        "row_kinds": row_kinds,
        "drcr_cells": drcr,
        "value_markers": markers,
        "formula_like_cells": formula_like,
    })

