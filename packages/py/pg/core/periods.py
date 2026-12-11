"""Period ids (CLAUDE.md §9.3): one grammar for the resolver, the engines, the briefs and the renderer.

    US / calendar clients:  FY2025 (the fiscal year ENDING in 2025), FY2025Q3, M2025-04, ALL
    Indian clients:         FY24-25 (start year, end year),         FY24-25Q1, M2024-04, ALL

A client never mixes the two forms; `resolve` refuses an id in the wrong form.

52/53-week years (owner, 2026-11-26): a client with `fy_week_end` (a weekday name) ends each fiscal year on that
weekday nearest the last day of the year's last month (Crown Crafts: the Sunday nearest 31 March), and starts it the
day after the year before ends. The ids do not change. Months stay calendar months; quarters stay three calendar
months, except that Q1 starts on the year's first day and Q4 ends on its last, so the quarters cover the year.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from pg.core import grammar

# The forms come from the generated config/period_grammar.v1.json (CLAUDE.md §9.3; 02 §12.1), never from coded rules.
_FORMS = grammar.period()["forms"]
_FY_US = re.compile(_FORMS["fy_us"]["pattern"])
_FY_IN = re.compile(_FORMS["fy_in"]["pattern"])
_MONTH = re.compile(_FORMS["month"]["pattern"])
_WEEK = re.compile(_FORMS["week"]["pattern"])
ALL = grammar.period()["special"]["all"]
LATEST_QUARTER = grammar.period()["special"]["latest_quarter"]


WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class Calendar:
    country: str          # "US" or "IN"
    fy_start_month: int   # 1 = January
    fy_week_end: str | None = None   # a 52/53-week year: the weekday it ends on, nearest its last month's end


def calendar_of(row) -> Calendar:
    """The client's calendar from a row or dict with country, fy_start_month and (optional) fy_week_end."""
    return Calendar(str(row["country"]), int(row["fy_start_month"]), row.get("fy_week_end") or None)


def _add_months(year: int, month: int, n: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + n
    return total // 12, total % 12 + 1


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def fy_start_year(cal: Calendar, d: date) -> int:
    """Calendar year in which the fiscal year containing `d` starts (its nominal start month's year)."""
    year = d.year if d.month >= cal.fy_start_month else d.year - 1
    if cal.fy_week_end:   # a 52/53-week year can start a few days before, or end a few days after, its months
        start, end = _fy_bounds(cal, year)
        year += -1 if d < start else 1 if d > end else 0
    return year


def fy_id(cal: Calendar, start_year: int) -> str:
    if cal.country == "IN":
        return f"FY{start_year % 100:02d}-{(start_year + 1) % 100:02d}"
    end_year = start_year if cal.fy_start_month == 1 else start_year + 1
    return f"FY{end_year}"


def month_id(d: date) -> str:
    return f"M{d.year:04d}-{d.month:02d}"


def _nearest(weekday: str, d: date) -> date:
    """The day with that weekday nearest `d` (at most 3 days away, so never a tie)."""
    if weekday not in WEEKDAYS:
        raise ValueError(f"fy_week_end {weekday!r} is not a weekday name ({', '.join(WEEKDAYS)})")
    ahead = (WEEKDAYS.index(weekday) - d.weekday()) % 7
    return d + timedelta(days=ahead if ahead <= 3 else ahead - 7)


def _fy_bounds(cal: Calendar, start_year: int) -> tuple[date, date]:
    start = date(start_year, cal.fy_start_month, 1)
    ey, em = _add_months(start_year, cal.fy_start_month, 11)
    end = _month_end(ey, em)
    if cal.fy_week_end:
        py, pm = _add_months(start_year, cal.fy_start_month, -1)
        return _nearest(cal.fy_week_end, _month_end(py, pm)) + timedelta(days=1), _nearest(cal.fy_week_end, end)
    return start, end


def resolve(cal: Calendar, period_id: str, all_range: tuple[date, date] | None = None) -> tuple[date, date]:
    """Inclusive (start, end) dates of a period id."""
    if period_id == ALL:
        if all_range is None:
            raise ValueError("ALL needs the job's date range")
        return all_range
    if _WEEK.match(period_id):
        raise ValueError(f"{period_id!r} is a week id: Tivor Live only (CLAUDE.md §9.3)")
    m = _MONTH.match(period_id)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return date(y, mo, 1), _month_end(y, mo)
    if cal.country == "IN":
        m = _FY_IN.match(period_id)
        if not m:
            raise ValueError(f"{period_id!r} is not an Indian-form period id (e.g. FY24-25)")
        start_year = 2000 + int(m.group(1))
        if (start_year + 1) % 100 != int(m.group(2)):
            raise ValueError(f"{period_id!r}: years are not consecutive")
        quarter = m.group(3)
    else:
        m = _FY_US.match(period_id)
        if not m:
            raise ValueError(f"{period_id!r} is not a US-form period id (e.g. FY2025)")
        end_year = int(m.group(1))
        start_year = end_year if cal.fy_start_month == 1 else end_year - 1
        quarter = m.group(2)
    return quarter_bounds(cal, start_year, int(quarter)) if quarter else year_bounds(cal, start_year)


def year_bounds(cal: Calendar, start_year: int) -> tuple[date, date]:
    """(first day, last day) of the fiscal year whose nominal start month falls in `start_year`."""
    return _fy_bounds(cal, start_year)


def quarter_bounds(cal: Calendar, start_year: int, q: int) -> tuple[date, date]:
    """(first day, last day) of quarter q (1-4) of that fiscal year: three calendar months, except that Q1 starts on
    the year's first day and Q4 ends on its last (they differ only in a 52/53-week year)."""
    start, end = _fy_bounds(cal, start_year)
    sy, sm = _add_months(start_year, cal.fy_start_month, 3 * (q - 1))
    ey, em = _add_months(sy, sm, 2)
    return (start if q == 1 else date(sy, sm, 1)), (end if q == 4 else _month_end(ey, em))


def label(cal: Calendar, period_id: str) -> str:
    """The display label of CLAUDE.md §9.3: "FY 2024-25", "FY 2025", "FY 2025 (ends Jun 2025)", "Q1 FY 2026-27",
    "Apr 2026", "All years". An id this client's form does not allow is refused, as in resolve()."""
    if period_id == ALL:
        return "All years"
    if period_id == LATEST_QUARTER:
        return "Latest quarter"
    start, _ = resolve(cal, period_id)
    if _MONTH.match(period_id):
        return f"{start:%b} {start.year}"
    fy, _, quarter = period_id.partition("Q")
    if _FY_IN.match(fy):
        text = f"FY {resolve(cal, fy)[0].year}-{fy.split('-')[1]}"
    else:
        last = resolve(cal, fy)[1]
        ends = f" (ends {last.day} {last:%b} {last.year})" if cal.fy_week_end else f" (ends {last:%b} {last.year})"
        text = f"FY {fy[2:]}" + ("" if quarter or (cal.fy_start_month == 1 and not cal.fy_week_end) else ends)
    return f"Q{quarter} {text}" if quarter else text


def fiscal_years(cal: Calendar, first: date, last: date) -> list[str]:
    """Every fiscal-year id touched by the dates first..last, oldest first."""
    return [fy_id(cal, y) for y in range(fy_start_year(cal, first), fy_start_year(cal, last) + 1)]


def job_periods(cal: Calendar, first: date, last: date) -> list[str]:
    """The periods every scalar metric is computed for: each fiscal year, its quarters, then ALL."""
    out: list[str] = []
    for fy in fiscal_years(cal, first, last):
        out.append(fy)
        out.extend(f"{fy}Q{q}" for q in range(1, 5))
    out.append(ALL)
    return out
