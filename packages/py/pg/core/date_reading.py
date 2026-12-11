"""Printed text -> date (04 §5.2). Ported from the prototype.

- With the recipe's format (e.g. MM/DD/YYYY), each value must fit it.
- Without one, a format must fit the whole column; if two fit (all days <= 12), only the client's date order decides.
- Anything that does not fit is left blank with a flag. Nothing is auto-corrected.
"""

from __future__ import annotations

import calendar
import re
from datetime import date

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun",
                                       "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MONTHS.update({"sept": 9, "june": 6, "july": 7, "january": 1, "february": 2, "march": 3, "april": 4,
               "august": 8, "september": 9, "october": 10, "november": 11, "december": 12})
COLUMN_FORMATS = [  # (name, regex, order)
    ("YMD", r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", "YMD"),
    ("DMY", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", "DMY"),
    ("MDY", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", "MDY"),
    ("DMY2", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})", "DMY"),
    ("MDY2", r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})", "MDY"),
    ("DbY", r"(\d{1,2})[-/ .]([A-Za-z]{3,9})\.?[-/ ,.]+(\d{4}|\d{2})", "DbY"),
    ("bDY", r"([A-Za-z]{3,9})\.?[-/ .](\d{1,2}),?[-/ ,.]+(\d{4})", "bDY"),
]
TIME_SUFFIX = re.compile(r"[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*(AM|PM|am|pm)?$")


def _make(y: int, m: int | None, d: int) -> date | None:
    try:
        return date(y, m, d) if m else None
    except ValueError:
        return None


def _year(text: str) -> int:
    y = int(text)
    return (2000 + y if y < 70 else 1900 + y) if len(text) == 2 else y


def _try(fmt: tuple, s: str) -> date | None:
    m = re.fullmatch(fmt[1], s)
    if not m:
        return None
    a, b, c = m.groups()
    order = fmt[2]
    if order == "YMD":
        return _make(int(a), int(b), int(c))
    if order == "DMY":
        return _make(_year(c), int(b), int(a))
    if order == "MDY":
        return _make(_year(c), int(a), int(b))
    if order == "DbY":
        return _make(_year(c), MONTHS.get(b.lower()), int(a))
    return _make(int(c), MONTHS.get(a.lower()), int(b))


def read_with_format(text: str, fmt: str, month_end: bool | None = None) -> tuple[date | None, str | None]:
    """(date, None) or (None, flag code). fmt uses DD, MM, Mon, YY, YYYY.

    A format with no day ("Mon YYYY": a quarterly P&L's "Mar 2023") names a month, not a day. It is read only where
    the field says which day it means: `month_end` True = the month's last day (a period end), False = its first
    day (a period start). Without that (None) it is flagged, never guessed (N5)."""
    parts, rx, i = [], "", 0
    tokens = [("YYYY", r"(\d{4})"), ("YY", r"(\d{2})"), ("MM", r"(\d{1,2})"), ("DD", r"(\d{1,2})"),
              ("Mon", r"([A-Za-z]{3,9})\.?")]
    while i < len(fmt):
        tok = next(((t, p) for t, p in tokens if fmt.startswith(t, i)), None)
        if tok:
            parts.append(tok[0])
            rx += tok[1]
            i += len(tok[0])
        else:
            rx += re.escape(fmt[i])
            i += 1
    m = re.fullmatch(rx, TIME_SUFFIX.sub("", text.strip()))
    if not m:
        return None, "date_impossible"
    got = dict(zip(parts, m.groups()))
    y = int(got["YYYY"]) if "YYYY" in got else _year(got["YY"])
    month = MONTHS.get(got["Mon"].lower()) if "Mon" in got else int(got["MM"])
    if "DD" not in got:
        if month_end is None or not month or not 1 <= month <= 12:
            return None, "date_impossible"
        day = calendar.monthrange(y, month)[1] if month_end else 1
    else:
        day = int(got["DD"])
    d = _make(y, month, day)
    return (d, None) if d else (None, "date_impossible")


def infer_column(values: list[str], date_order: str | None = None) -> dict:
    """One format for the whole column -> {'parsed': [date|None per value], 'flag': code|None}."""
    vals = [TIME_SUFFIX.sub("", v.strip()) for v in values]
    filled = [v for v in vals if v]
    fits = [f for f in COLUMN_FORMATS if filled and all(_try(f, v) for v in filled)]
    if not fits:
        return {"parsed": [None] * len(vals), "flag": "date_impossible"}
    readings = {f[0]: [_try(f, v) if v else None for v in vals] for f in fits}
    if len({tuple(r) for r in readings.values()}) == 1:
        return {"parsed": readings[fits[0][0]], "flag": None}
    pick = next((f for f in fits if date_order and f[2] == date_order), None)
    if pick:
        return {"parsed": readings[pick[0]], "flag": None}
    return {"parsed": [None] * len(vals), "flag": "date_order_ambiguous"}


def possible(text: str) -> set[date]:
    """Every date this printed text could mean, across the known formats (used to confirm a tester's finding)."""
    v = TIME_SUFFIX.sub("", text.strip())
    return {d for f in COLUMN_FORMATS if (d := _try(f, v)) is not None} if v else set()


def in_range(d: date) -> bool:
    """Between 1950-01-01 and two years from now (04 A-06)."""
    return date(1950, 1, 1) <= d <= date(date.today().year + 2, 12, 31)
