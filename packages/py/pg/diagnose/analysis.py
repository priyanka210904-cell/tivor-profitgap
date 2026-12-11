"""Step 10's shared wording rules and date rule, used by pg.analysis (step 10), pg.render.lints (step 12) and
pg.analysis.targets. The file-based Diagnose analysis that lived here was retired on 2026-12-02 (owner: one pipeline);
step 10 itself is pg.analysis.
"""
import calendar
import datetime as dt
import re

ABSENCE = re.compile(r"(cannot show|can't show|can not show|do(es)? not show|don't show|doesn't show|not in the files|"
                     r"not received|were not sent|was not sent|we need|would need|no record of|not available in|missing from the files)", re.I)
VAGUE_TIME = re.compile(r"\b(this week|next week|soon|asap|right away|immediately|in due course|shortly)\b", re.I)
OTHER = re.compile(r"\bother\b", re.I)


def by_date(horizon, delivery, fy_start_month=1, fy_week_end=None):
    """Calendar date for a horizon code, from the delivery date (the analyst types no date). Default (owner can change):
    the next month end / quarter end / fiscal-year end on or after the delivery date. A 52/53-week client
    (fy_week_end) takes its quarter and year ends from pg.core.periods."""
    d = delivery
    if fy_week_end and horizon in ("next_quarter_end", "next_year_end"):
        from pg.core.periods import Calendar, fy_start_year, quarter_bounds, year_bounds
        cal = Calendar("US", fy_start_month, fy_week_end)
        y = fy_start_year(cal, d)
        if horizon == "next_year_end":
            return year_bounds(cal, y)[1]
        return next(e for q in range(1, 5) if (e := quarter_bounds(cal, y, q)[1]) >= d)
    if horizon == "next_month_end":
        return dt.date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
    if horizon == "next_quarter_end":
        qm = ((d.month - fy_start_month) // 3 + 1) * 3 + fy_start_month - 1
        y = d.year + (qm - 1) // 12
        m = (qm - 1) % 12 + 1
        return dt.date(y, m, calendar.monthrange(y, m)[1])
    if horizon == "next_year_end":
        em = (fy_start_month - 2) % 12 + 1
        y = d.year if d.month <= em else d.year + 1
        return dt.date(y, em, calendar.monthrange(y, em)[1])
    return None
