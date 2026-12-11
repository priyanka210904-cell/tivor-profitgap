"""Read a printed date exactly, in the file's recorded date order (CLAUDE.md §3.3 "Dates"; N5 "flag, don't guess").

    parse_printed("12/31/2023", "MDY")      # -> date(2023, 12, 31)
    parse_printed("31 Mar 2025", "DMY")     # -> date(2025, 3, 31): a month name says itself which part is the month
    parse_printed("12/31/23", "MDY")        # -> None: a two-digit year cannot prove its century
    parse_printed_yy("1-Apr-23", "DMY")     # -> (date(2023, 4, 1), True): Tally's month-name form, century inferred

Anything that is not exactly one real date returns None; the caller flags it and never fills it in.
"""

from __future__ import annotations

import re
from datetime import date

ORDERS = ("DMY", "MDY", "YMD")
_MONTHS = {m: n for n, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                       "dec"), start=1)}
_FULL = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
         "november", "december")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_NUMERIC = re.compile(r"^(\d{1,4})([/.\-])(\d{1,2})\2(\d{1,4})$")
_WORDS = re.compile(r"^(\d{1,2})[ \-]([A-Za-z]+)[ \-,]+(\d{4})$|^([A-Za-z]+)[ \-](\d{1,2}),? (\d{4})$")
_WORDS_YY = re.compile(r"^(\d{1,2})-([A-Za-z]+)\.?-(\d{2})$")      # Tally's "1-Apr-23"
YY_PIVOT = 70        # 00-69 -> 20xx, 70-99 -> 19xx: the CSV reader's pivot (pg.standins.csv_dateparse.PIVOT)


def _make(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _month(word: str) -> int | None:
    w = word.lower()
    if w in _FULL:
        return _FULL.index(w) + 1
    return _MONTHS.get(w) if len(w) == 3 else None


def parse_printed(printed: str, date_order: str) -> date | None:
    if date_order not in ORDERS:
        raise ValueError(f"unknown date order {date_order!r}")
    text = (printed or "").strip()
    m = _ISO.match(text)
    if m:
        return _make(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _NUMERIC.match(text)
    if m:
        parts = (m.group(1), m.group(3), m.group(4))
        y, a, b = (parts[0], parts[1], parts[2]) if date_order == "YMD" else (parts[2], parts[0], parts[1])
        if len(y) != 4 or any(len(p) > 2 for p in (a, b)):
            return None
        month, day = (int(a), int(b)) if date_order in ("MDY", "YMD") else (int(b), int(a))
        return _make(int(y), month, day)
    m = _WORDS.match(text)
    if m:
        if m.group(1):
            day, word, year = m.group(1), m.group(2), m.group(3)
        else:
            word, day, year = m.group(4), m.group(5), m.group(6)
        month = _month(word)
        return None if month is None else _make(int(year), month, int(day))
    return None


def parse_printed_yy(printed: str, date_order: str) -> tuple[date | None, bool]:
    """parse_printed, plus Tally's "1-Apr-23": the month name proves which part is the month, so only the century is
    inferred (04-PIPELINE "two-digit years by locale + fiscal year"). Returns (date, century_inferred); the caller
    flags an inferred century. A numeric two-digit year ("12/31/23") stays None."""
    exact = parse_printed(printed, date_order)
    if exact is not None:
        return exact, False
    m = _WORDS_YY.match((printed or "").strip())
    month = _month(m.group(2)) if m else None
    if month is None:
        return None, False
    yy = int(m.group(3))
    found = _make(2000 + yy if yy < YY_PIVOT else 1900 + yy, month, int(m.group(1)))
    return found, found is not None
