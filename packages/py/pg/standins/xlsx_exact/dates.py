"""Excel serial dates, both date systems, date-format rendering, and text-date parsing with explicit ambiguity.
Ported from development-and-testing/prototypes/exact/excel/xlexact/dates.py; render_date/has_date_part are new (the prototype printed ISO)."""
import datetime as dt
import re
from decimal import Decimal, ROUND_HALF_UP

E1900 = dt.date(1899, 12, 31)
E1904 = dt.date(1904, 1, 1)


def serial_to_date(serial: Decimal, date1904: bool):
    """Returns (iso_date, time_fraction, flags). Handles the phantom 1900-02-29 (serial 60)."""
    flags = []
    day = int(serial // 1)
    frac = serial - day
    if date1904:
        d = E1904 + dt.timedelta(days=day)
    else:
        if day == 60:
            return "1900-02-29", frac, ["phantom_1900_02_29"]
        if day == 0:
            flags.append("serial_zero_date")
        d = E1900 + dt.timedelta(days=day - (1 if day > 60 else 0))
    if frac:
        flags.append("has_time_component")
    return d.isoformat(), frac, flags


MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_text_date(s):
    """Parse a printed date string. Returns list of candidate (iso, order) - more than one = ambiguous.
    Never guesses: invalid calendar dates and out-of-range years are returned as flags."""
    s = str(s).strip()
    m = re.fullmatch(r"(\d{1,4})[./\-](\d{1,2}|[A-Za-z]{3,9})[./\-](\d{2,5})", s)
    if not m:
        m2 = re.fullmatch(r"(\d{1,2})[ \-]([A-Za-z]{3,9})[ \-,]*(\d{2,4})", s)
        if not m2:
            return [], ["not_a_date"]
        a, b, c = m2.groups()
        m = None
        parts = (a, b, c)
    else:
        parts = m.groups()
    a, b, c = parts
    flags, cands = [], []
    if b.isalpha():
        mo = MONTHS.get(b[:3].lower())
        if not mo:
            return [], ["bad_month_name"]
        orders = [("DMY", int(a), mo, c)]
    elif len(a) == 4:
        orders = [("YMD", int(c), int(b), a)]
    elif "." in s:
        orders = [("DMY", int(a), int(b), c)]  # dotted numeric dates are day-first (EU/India); US month-first uses '/'
        flags.append("dot_separator_assumed_day_first")
    else:
        orders = [("DMY", int(a), int(b), c), ("MDY", int(b), int(a), c)]
    for name, d, mo, y in orders:
        if len(y) == 2:
            yy = int(y); y_full = 2000 + yy if yy < 30 else 1900 + yy  # Excel 2029 pivot
            flags.append("two_digit_year")
        elif len(y) == 4:
            y_full = int(y)
        else:
            flags.append(f"year_has_{len(y)}_digits")
            continue
        try:
            cands.append((dt.date(y_full, mo, d).isoformat(), name))
        except ValueError:
            flags.append(f"invalid_calendar_date_{name}")
    if len(cands) == 2 and cands[0][0] == cands[1][0]:
        cands = [(cands[0][0], "EITHER")]  # 05/05/2023: same date both ways, no evidence of order
    return cands, sorted(set(flags))


# ---------------- date number formats -> printed text ----------------
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]
DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

# built-in ids whose display follows the system's short-date setting (Excel stores only the id)
_SHORT_DATE = {"US": "m/d/yyyy", "IN": "dd-mm-yyyy", "GB": "dd/mm/yyyy", "UK": "dd/mm/yyyy"}

_DTOK = re.compile(r'"[^"]*"|\\.|_.|\*.|\[[^\]]*\]|AM/PM|am/pm|A/P|a/p|y+|Y+|m+|M+|d+|D+|h+|H+|s+|S+|\.0+|.', re.S)


def _locale_code(code, fmt_id, locale):
    if fmt_id in (14, 22):
        short = locale.get("short_date") or _SHORT_DATE.get(str(locale.get("country", "")).upper(), "m/d/yyyy")
        return short if fmt_id == 14 else short + " h:mm"
    return code


def _tokens(code):
    from .numfmt import split_sections
    sec = split_sections(code)[0]
    return [t for t in _DTOK.findall(sec)]


def has_date_part(code, fmt_id=None):
    """True when the format prints a calendar date (y, d, or m used as month); False for time-only formats."""
    if fmt_id in (14, 15, 16, 17, 22):
        return True
    if fmt_id in (18, 19, 20, 21, 45, 46, 47):
        return False
    toks = _tokens(code or "")
    for i, t in enumerate(toks):
        lt = t.lower()
        if lt[:1] in ("y", "d") and lt.isalpha():
            return True
        if lt[:1] == "m" and lt.isalpha() and not _is_minute(toks, i):
            return True
    return False


def _is_minute(toks, i):
    """'m'/'mm' right after an hour token or right before a seconds token means minutes."""
    t = toks[i].lower()
    if len(t) > 2:
        return False
    for j in range(i - 1, -1, -1):
        u = toks[j].lower()
        if u[:1] in ("h",) and u.isalpha() or u.startswith("[h"):
            return True
        if u[:1] in ("y", "d", "m", "s") and u.isalpha():
            break
    for j in range(i + 1, len(toks)):
        u = toks[j].lower()
        if u[:1] == "s" and u.isalpha() or u.startswith("[s"):
            return True
        if u[:1] in ("y", "d", "m", "h") and u.isalpha():
            break
    return False


def render_date(serial: Decimal, code: str, fmt_id, date1904: bool, locale: dict | None = None) -> str:
    """Print a date/time serial with its Excel number format, exactly (Decimal maths, half-up seconds)."""
    locale = locale or {}
    code = _locale_code(code, fmt_id, locale)
    day = int(serial // 1)
    frac = serial - day
    secs_total = (frac * 86400)
    toks = _tokens(code)
    # fractional-second digits shown (".0", ".00")
    sub = max((len(t) - 1 for t in toks if re.fullmatch(r"\.0+", t)), default=0)
    q = Decimal(1).scaleb(-sub)
    secs_total = secs_total.quantize(q, rounding=ROUND_HALF_UP)
    if secs_total >= 86400:
        day += 1; secs_total -= 86400
    whole = int(secs_total)
    fsec = secs_total - whole
    hh, rem = divmod(whole, 3600)
    mi, ss = divmod(rem, 60)
    if date1904:
        d = E1904 + dt.timedelta(days=day)
        y, mo, dd, wd = d.year, d.month, d.day, (d.isoweekday() % 7)
    else:
        if day == 60:
            y, mo, dd = 1900, 2, 29
        elif day == 0:
            y, mo, dd = 1900, 1, 0
        else:
            d = E1900 + dt.timedelta(days=day - (1 if day > 60 else 0))
            y, mo, dd = d.year, d.month, d.day
        wd = (day - 1) % 7 if day > 0 else 6   # Excel's own weekday (serial 1 = Sunday)
    ampm = any(t.upper() in ("AM/PM", "A/P") for t in toks)
    out = []
    for i, t in enumerate(toks):
        lt = t.lower()
        if t.startswith('"'):
            out.append(t[1:-1])
        elif t.startswith("\\"):
            out.append(t[1])
        elif t.startswith("_"):
            out.append(" ")
        elif t.startswith("*"):
            pass
        elif t.startswith("["):
            inner = t[1:-1].lower()
            if inner in ("h", "hh"):
                out.append(str(day * 24 + hh).zfill(len(inner)))
            elif inner in ("m", "mm"):
                out.append(str((day * 24 + hh) * 60 + mi).zfill(len(inner)))
            elif inner in ("s", "ss"):
                out.append(str(((day * 24 + hh) * 60 + mi) * 60 + ss).zfill(len(inner)))
            elif inner.startswith("$"):
                out.append(inner[1:].split("-")[0])
            # colours / locale ids print nothing
        elif lt in ("am/pm", "a/p"):
            pm = hh >= 12
            txt = ("PM" if pm else "AM") if lt == "am/pm" else ("P" if pm else "A")
            out.append(txt if t[0].isupper() else txt.lower())
        elif lt[:1] == "y" and lt.isalpha():
            out.append(str(y)[-2:].zfill(2) if len(lt) <= 2 else str(y).zfill(4))
        elif lt[:1] == "d" and lt.isalpha():
            if len(lt) == 1: out.append(str(dd))
            elif len(lt) == 2: out.append(str(dd).zfill(2))
            elif len(lt) == 3: out.append(DAY_NAMES[wd][:3])
            else: out.append(DAY_NAMES[wd])
        elif lt[:1] == "m" and lt.isalpha():
            if _is_minute(toks, i):
                out.append(str(mi).zfill(len(lt)))
            elif len(lt) == 1: out.append(str(mo))
            elif len(lt) == 2: out.append(str(mo).zfill(2))
            elif len(lt) == 3: out.append(MONTH_NAMES[mo - 1][:3])
            elif len(lt) == 5: out.append(MONTH_NAMES[mo - 1][0])
            else: out.append(MONTH_NAMES[mo - 1])
        elif lt[:1] == "h" and lt.isalpha():
            h = hh % 12 or 12 if ampm else hh
            out.append(str(h).zfill(2) if len(lt) >= 2 else str(h))
        elif lt[:1] == "s" and lt.isalpha():
            out.append(str(ss).zfill(2) if len(lt) >= 2 else str(ss))
        elif re.fullmatch(r"\.0+", t):
            out.append("." + format(fsec, "f").partition(".")[2].ljust(sub, "0")[:sub])
        else:
            out.append(t)
    return "".join(out)
