"""When the quarterly re-check is due: rule fu_rediagnosis_quarter on the existing follow-up kind recheck_data
(change request A-3, A-4; add-on F-11 §5; 11 §7.4).

    from pg.rediagnosis.schedule import Settings, plan_dates, state_on
    dates = plan_dates(latest_delivered_at, "Asia/Kolkata", fy_start_month=4)   # due, nudges, lapse: local dates
    state, nudge = state_on(today, dates, files_received=False)

- Due `rediag_close_days` (15) days after the first of the client's fiscal quarters (periods of `rediag_months`, 3,
  counted from the start of its financial year) that ends on or after the latest delivery, so the full quarter's
  records exist (CLAUDE.md §9.2 item 135, owner 2026-12-02; it replaced "3 months after delivery"). The delivery's
  date is taken in the assignee's time zone (a delivery at 23:30 UTC on 31 Dec is 1 Jan in India).
- Repeating: each new delivery moves the next due date; only the latest delivery counts.
- In-app nudges `rediag_nudge_days` (7, 14) after the due date; `rediag_lapse_days` (45) after it without files the plan
  is lapsed and the client manager is told. Code only: no AI, and no email is ever sent (W8, W11).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

RULE_ID = "fu_rediagnosis_quarter"
KIND = "recheck_data"


@dataclass(frozen=True)
class Settings:
    rediag_months: int = 3
    rediag_nudge_days: tuple[int, ...] = (7, 14)
    rediag_lapse_days: int = 45
    rediag_close_days: int = 15

    def __post_init__(self) -> None:
        if not 1 <= self.rediag_months <= 12:
            raise ValueError("rediag_months must be 1-12")
        if not 0 <= self.rediag_close_days <= 60:
            raise ValueError("rediag_close_days must be 0-60")
        if any(d <= 0 for d in self.rediag_nudge_days) or list(self.rediag_nudge_days) != sorted(self.rediag_nudge_days):
            raise ValueError("rediag_nudge_days must be positive and ascending")
        if self.rediag_nudge_days and self.rediag_lapse_days <= self.rediag_nudge_days[-1]:
            raise ValueError("rediag_lapse_days must come after the last nudge")


@dataclass(frozen=True)
class PlanDates:
    delivered_on: date
    due: date
    nudges: tuple[date, ...]
    lapse: date


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def local_date(at: datetime, tz: str) -> date:
    if at.tzinfo is None:
        raise ValueError("delivery time must carry a time zone")
    return at.astimezone(ZoneInfo(tz)).date()


def period_end_after(on: date, fy_start_month: int, months: int) -> date:
    """The last day of the first period of `months` months, counted from the start of the client's financial year,
    that ends on or after `on` (months = 3: the fiscal quarter `on` falls in)."""
    if not 1 <= fy_start_month <= 12:
        raise ValueError("fy_start_month must be 1-12")
    start = date(on.year if on.month >= fy_start_month else on.year - 1, fy_start_month, 1)
    while True:
        nxt = add_months(start, months)
        if nxt > on:
            return nxt - timedelta(days=1)
        start = nxt


def plan_dates(delivered_at: datetime | Iterable[datetime], tz: str, settings: Settings = Settings(),
               fy_start_month: int = 1) -> PlanDates:
    """The plan's dates from the latest delivery (one time or all of the client's delivery times)."""
    times = [delivered_at] if isinstance(delivered_at, datetime) else list(delivered_at)
    if not times:
        raise ValueError("no delivery yet: nothing to re-check")
    delivered_on = local_date(max(times), tz)
    due = period_end_after(delivered_on, fy_start_month, settings.rediag_months) + timedelta(
        days=settings.rediag_close_days)
    return PlanDates(delivered_on, due, tuple(due + timedelta(days=n) for n in settings.rediag_nudge_days),
                     due + timedelta(days=settings.rediag_lapse_days))


def state_on(today: date, dates: PlanDates, files_received: bool) -> tuple[str, int | None]:
    """(state, nudge number or None) on `today`, a local date. States as rediag_plans.state."""
    if files_received:
        return "running", None
    if today < dates.due:
        return "scheduled", None
    if today >= dates.lapse:
        return "lapsed", None
    nudge = dates.nudges.index(today) + 1 if today in dates.nudges else None
    return "due", nudge
