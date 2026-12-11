"""Period ids (CLAUDE.md §9.3).

Two client forms; a client never mixes them and the resolver refuses an id in the other form:
  * US / calendar (four-digit): FY<yyyy> (the fiscal year ENDING in that year), FY<yyyy>Q<n>; label "FY 2025",
    "Q1 FY 2025"; a US off-cycle year (fy_start_month != 1) is labelled "FY 2025 (ends Jun 2025)".
  * Indian (two-digit, start year and end year): FY<yy>-<yy>, FY<yy>-<yy>Q<n>; label "FY 2024-25", "Q1 FY 2026-27".
Both forms: M<yyyy>-<mm> (a calendar month, "Apr 2026"), ALL, LATESTQ (resolved to the latest quarter the data covers).
Quarters count from the client's fiscal-year start (fy_start_month). Week ids (W<yyyy>-<ww>) are Tivor Live only and
refused here. The form is the job's `period_form` ("indian" | "us") when set, else "indian" for country IN, else "us".
A job with `fy_week_end` (a 52/53-week client) takes its fiscal-year and quarter dates from pg.core.periods.
"""
import calendar
import datetime as dt
import re

FY_RE = re.compile(r"^FY(\d{4})$")
Q_RE = re.compile(r"^FY(\d{4})Q([1-4])$")
FY_IN_RE = re.compile(r"^FY(\d{2})-(\d{2})$")
Q_IN_RE = re.compile(r"^FY(\d{2})-(\d{2})Q([1-4])$")
M_RE = re.compile(r"^M(\d{4})-(\d{2})$")
W_RE = re.compile(r"^W\d{4}-\d{2}$")
MONTHS = calendar.month_abbr


class PeriodError(ValueError):
    pass


class Period:
    def __init__(self, pid, kind, start, end, partial=False, label=None):
        self.id, self.kind, self.start, self.end, self.partial = pid, kind, start, end, partial
        self.label = label or pid

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def __repr__(self):
        return f"Period({self.id})"


def form(job):
    f = job.get("period_form")
    if f in ("indian", "us"):
        return f
    return "indian" if job.get("country") == "IN" else "us"


def _fy_bounds(year, fy_start_month):
    """Bounds of the fiscal year that ENDS in `year`."""
    if fy_start_month == 1:
        return dt.date(year, 1, 1), dt.date(year, 12, 31)
    start = dt.date(year - 1, fy_start_month, 1)
    end_m = fy_start_month - 1
    nxt = dt.date(year, end_m + 1, 1) if end_m < 12 else dt.date(year + 1, 1, 1)
    return start, nxt - dt.timedelta(days=1)


def _add_months(d, n):
    m = d.month - 1 + n
    return dt.date(d.year + m // 12, m % 12 + 1, 1)


def fy_id(end_year, job):
    """The id of the fiscal year ending in end_year, in the job's form."""
    if form(job) == "indian":
        return f"FY{(end_year - 1) % 100:02d}-{end_year % 100:02d}"
    return f"FY{end_year}"


def _week_calendar(job, fsm):
    """The core calendar of a 52/53-week client (job `fy_week_end`), else None (owner, 2026-11-26)."""
    from pg.core.periods import Calendar
    wk = job.get("fy_week_end")
    return Calendar("IN" if form(job) == "indian" else "US", fsm, wk) if wk else None


def _start_year(end_year, fsm):
    return end_year if fsm == 1 else end_year - 1


def _fy_label(end_year, job, fsm):
    if form(job) == "indian":
        return f"FY {end_year - 1}-{end_year % 100:02d}"
    if (cal := _week_calendar(job, fsm)) is not None:
        from pg.core.periods import year_bounds
        e = year_bounds(cal, _start_year(end_year, fsm))[1]
        return f"FY {end_year} (ends {e.day} {MONTHS[e.month]} {e.year})"
    if fsm != 1:
        _, e = _fy_bounds(end_year, fsm)
        return f"FY {end_year} (ends {MONTHS[e.month]} {e.year})"
    return f"FY {end_year}"


def _two_digit_year(start_yy, end_yy, data_start):
    """Full end year of FY<yy>-<yy>: the century that puts it nearest the job's data."""
    if (start_yy + 1) % 100 != end_yy:
        raise PeriodError(f"FY{start_yy:02d}-{end_yy:02d}: the end year must follow the start year")
    base = data_start.year - data_start.year % 100
    cands = [base - 100 + end_yy, base + end_yy, base + 100 + end_yy]
    return min(cands, key=lambda y: abs(y - data_start.year))


def _covered(pid, s, e, data_start, data_end, what="fully covered"):
    if e > data_end or s < data_start:
        raise PeriodError(f"period {pid} is not {what} by this job's data")


def _fiscal_year_of(pid, job, data_start):
    """(end_year, quarter or None) for a fiscal-year or quarter id in the job's form; raises on the other form."""
    f = form(job)
    m = FY_RE.match(pid) or Q_RE.match(pid)
    if m:
        if f != "us":
            raise PeriodError(f"period id {pid!r} is in the four-digit form; this client uses FY<yy>-<yy> (e.g. FY24-25)")
        return int(m.group(1)), (int(m.group(2)) if m.re is Q_RE else None)
    m = FY_IN_RE.match(pid) or Q_IN_RE.match(pid)
    if m:
        if f != "indian":
            raise PeriodError(f"period id {pid!r} is in the two-digit form; this client uses FY<yyyy> (e.g. FY2025)")
        y = _two_digit_year(int(m.group(1)), int(m.group(2)), data_start)
        return y, (int(m.group(3)) if m.re is Q_IN_RE else None)
    return None, None


def resolve(pid, job):
    """Resolve a period id for a job (job dict has data_start, data_end, fy_start_month; optional country, period_form)."""
    fsm = job.get("fy_start_month", 1)
    data_start = dt.date.fromisoformat(job["data_start"])
    data_end = dt.date.fromisoformat(job["data_end"])
    if pid == "ALL":
        return Period("ALL", "all", data_start, data_end, partial=False, label="All years")
    if pid == "LATESTQ":
        return latest_quarter(job)
    if W_RE.match(pid):
        raise PeriodError(f"week id {pid!r}: week periods are for Tivor Live only, not a Tivor Technology job")
    m = M_RE.match(pid)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if not 1 <= mo <= 12:
            raise PeriodError(f"period id {pid!r}: month must be 01 to 12")
        s = dt.date(y, mo, 1)
        e = _add_months(s, 1) - dt.timedelta(days=1)
        _covered(pid, s, e, data_start, data_end, "covered")
        return Period(pid, "month", s, e, label=f"{MONTHS[mo]} {y}")
    y, q = _fiscal_year_of(pid, job, data_start)
    if y is None:
        ex = "FY<yy>-<yy>, FY<yy>-<yy>Q<n>" if form(job) == "indian" else "FY<yyyy>, FY<yyyy>Q<n>"
        raise PeriodError(f"period id {pid!r} does not match the client's form ({ex}, M<yyyy>-<mm>, ALL, LATESTQ)")
    cal = _week_calendar(job, fsm)
    if cal is not None:   # a 52/53-week year: the dates of pg.core.periods, the one definition of the rule
        from pg.core.periods import quarter_bounds, year_bounds
        fs, fe = year_bounds(cal, _start_year(y, fsm))
    else:
        fs, fe = _fy_bounds(y, fsm)
    fy_label = _fy_label(y, job, fsm)
    if q is None:
        _covered(pid, fs, fe, data_start, data_end)
        return Period(pid, "fy", fs, fe, label=fy_label)
    if cal is not None:
        s, e = quarter_bounds(cal, _start_year(y, fsm), q)
    else:
        s = _add_months(fs, 3 * (q - 1))
        e = _add_months(s, 3) - dt.timedelta(days=1)
    _covered(pid, s, e, data_start, data_end, "covered")
    return Period(pid, "quarter", s, e, label=f"Q{q} {fy_label}")


def latest_quarter(job):
    """LATESTQ: the latest quarter the job's data fully covers."""
    data_start = dt.date.fromisoformat(job["data_start"])
    data_end = dt.date.fromisoformat(job["data_end"])
    for y in range(data_end.year + 1, data_start.year - 1, -1):
        for q in range(4, 0, -1):
            try:
                return resolve(f"{fy_id(y, job)}Q{q}", job)
            except PeriodError:
                pass
    raise PeriodError("LATESTQ: the job's data covers no full quarter")


def job_periods(job):
    """Every period the model is built for: full fiscal years, every quarter, ALL. The job's `periods` list
    marks which are headline periods; `partial_periods` marks the partial one(s)."""
    out = []
    data_start = dt.date.fromisoformat(job["data_start"])
    data_end = dt.date.fromisoformat(job["data_end"])
    for y in range(data_start.year, data_end.year + 2):
        fid = fy_id(y, job)
        try:
            out.append(resolve(fid, job))
        except PeriodError:
            pass
        for q in range(1, 5):
            try:
                out.append(resolve(f"{fid}Q{q}", job))
            except PeriodError:
                pass
    out.append(resolve("ALL", job))
    partial = set(job.get("partial_periods", []))
    for p in out:
        if p.id in partial:
            p.partial = True
    return out


def comparable(a, b):
    """PD-04: a from-to change needs two periods of the same kind, and a partial period only against the same kind."""
    if a.kind != b.kind:
        return False, f"{a.id} is a {a.kind} and {b.id} is a {b.kind}; a change needs two periods of the same kind"
    if a.kind == "all":
        return False, "ALL is not a period to compare"
    return True, ""
