"""Column-level exact date parsing (04 §5.2 step 8, §5.3 "Dates").

Ported from development-and-testing/prototypes/exact/csv-xml/exact/dateparse.py. One date format is chosen for a whole column: the candidate
formats that parse EVERY non-empty value survive. If more than one survives with different results (e.g. all days
<= 12, so D/M and M/D both work) the column is AMBIGUOUS; it is then decided only by the client locale's date order,
never guessed per cell. Excel serial numbers are accepted only when the caller says the column is a date column.

Difference from the prototype: Excel serials are converted with integer arithmetic (the prototype went through a binary float).
"""

from __future__ import annotations

import re
from datetime import date, timedelta

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MONTHS.update({"sept": 9, "june": 6, "july": 7, "january": 1, "february": 2, "march": 3, "april": 4,
               "august": 8, "september": 9, "october": 10, "november": 11, "december": 12})

# (name, regex, order)
FORMATS = [
    ("YMD", r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", "YMD"),
    ("YYYYMMDD", r"(\d{4})(\d{2})(\d{2})", "YMD"),
    ("DMY", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", "DMY"),
    ("MDY", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", "MDY"),
    ("DMY2", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})", "DMY"),
    ("MDY2", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})", "MDY"),
    ("D-b-Y", r"(\d{1,2})[-/ .]([A-Za-z]{3,9})\.?[-/ ,.]+(\d{4})", "DbY"),
    ("D-b-Y2", r"(\d{1,2})[-/ .]([A-Za-z]{3,9})\.?[-/ ,.]+(\d{2})", "DbY"),
    ("b-D-Y", r"([A-Za-z]{3,9})\.?[-/ .](\d{1,2}),?[-/ ,.]+(\d{4})", "bDY"),
]
FORMAT_BY_NAME = {f[0]: f for f in FORMATS}
TWO_DIGIT_YEAR = {"DMY2", "MDY2", "D-b-Y2"}
TIME_SUFFIX = re.compile(r"[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*(AM|PM|am|pm)?$")
PIVOT = 70


def _mk(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def try_format(fmt, s: str, pivot: int = PIVOT):
    _name, rx, order = fmt
    m = re.fullmatch(rx, s)
    if not m:
        return None
    a, b, c = m.groups()
    if order == "YMD":
        return _mk(int(a), int(b), int(c))
    if order in ("DMY", "MDY"):
        y = int(c)
        if len(c) == 2:
            y = (2000 + y) if y < pivot else (1900 + y)
        d, mo = (int(a), int(b)) if order == "DMY" else (int(b), int(a))
        return _mk(y, mo, d)
    if order == "DbY":
        mo = MONTHS.get(b.lower())
        y = int(c) if len(c) == 4 else ((2000 + int(c)) if int(c) < pivot else 1900 + int(c))
        return _mk(y, mo, int(a)) if mo else None
    if order == "bDY":
        mo = MONTHS.get(a.lower())
        return _mk(int(c), mo, int(b)) if mo else None
    return None


def clean(v: str) -> str:
    return TIME_SUFFIX.sub("", v.strip())


def parses_somehow(v: str) -> bool:
    """True when at least one format reads the value as a real calendar date."""
    s = clean(v)
    return any(try_format(f, s) for f in FORMATS)


def excel_serial(n: int, system1904: bool = False):
    # 1900 system: serial 60 is the fictitious 1900-02-29 (Lotus bug); serial 1 = 1900-01-01
    if system1904:
        return date(1904, 1, 1) + timedelta(days=n)
    if n == 60:
        return None
    return date(1899, 12, 30) + timedelta(days=n) if n > 60 else date(1899, 12, 31) + timedelta(days=n)


def serial_int(v: str) -> int | None:
    m = re.fullmatch(r"(\d{5})(\.0+)?", v.strip())
    return int(m.group(1)) if m else None


def infer_column(values: list[str], hint_order: str | None = None, pivot: int = PIVOT, date_column: bool = False):
    """Returns dict(format=name|None, ambiguous=bool, candidates=[...], decided_by=None|'locale', notes=[...])."""
    vals = [clean(v) for v in values]
    nonempty = [v for v in vals if v]
    survivors = [f for f in FORMATS if nonempty and all(try_format(f, v, pivot) for v in nonempty)]
    if not survivors and date_column and nonempty and all(serial_int(v) is not None for v in nonempty):
        return dict(format="excel_serial_1900", ambiguous=False, candidates=["excel_serial_1900"], decided_by=None,
                    notes=["Excel serial dates read in the 1900 system (1900 vs 1904 must be confirmed)"])
    names = [f[0] for f in survivors]
    if not survivors:
        return dict(format=None, ambiguous=False, candidates=[], decided_by=None, notes=["no date format fits all"])
    results = {f[0]: tuple(try_format(f, v, pivot) if v else None for v in vals) for f in survivors}
    if len(set(results.values())) == 1:
        return dict(format=names[0], ambiguous=False, candidates=names, decided_by=None, notes=[])
    if hint_order:
        pick = [n for n in names if n.startswith(hint_order)]
        if pick:
            return dict(format=pick[0], ambiguous=False, candidates=names, decided_by="locale",
                        notes=[f"decided by the locale date order {hint_order} (other readings: {','.join(names)})"])
    return dict(format=None, ambiguous=True, candidates=names, decided_by=None,
                notes=["ambiguous date format: " + "|".join(names)])


def parse_with(fmt_name: str, v: str, pivot: int = PIVOT):
    """Parse one value with the column's chosen format."""
    if fmt_name == "excel_serial_1900":
        n = serial_int(v)
        return excel_serial(n) if n is not None else None
    return try_format(FORMAT_BY_NAME[fmt_name], clean(v), pivot)
