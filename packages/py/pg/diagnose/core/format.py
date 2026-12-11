"""pg.diagnose.core.format — Diagnose's number formatting, delegating to the one formatter pg.core.format (04 §14.5;
CLAUDE.md §9.2 item 24) for every currency it supports (INR with lakh/crore grouping, USD).

Diagnose-specific on top of pg.core.format: None renders "not measurable"; `money_short`/`money_k`/`money_m` pick the
currency's own short form (lakh/crore for INR); `per_unit` (money per cover, per hour); counts must be whole (never
rounded, E2E F1); days keep thousands grouping; pct accepts any precision. Rounding ROUND_HALF_UP at the shown
precision only. Negatives use the true minus U+2212 before the currency symbol.
"""
from decimal import Decimal, ROUND_HALF_UP

from pg.core import format as core

MINUS = core.MINUS
TIMES = "×"
FORMATS = ("money", "money_full", "money_short", "money_k", "money_m", "money_lakh", "money_cr", "pct", "points", "count",
           "days", "ratio", "per_unit")
CURRENCIES = tuple(core.SYMBOLS)


class FormatError(ValueError):
    pass


def _group(intpart: str, indian=False) -> str:
    return core._group(intpart, indian)


def _fixed(d: Decimal, places: int, indian=False) -> str:
    q = d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    s = format(abs(q), "f")
    if "." in s:
        i, f = s.split(".")
        return _group(i, indian) + "." + f
    return _group(s, indian)


def _sign(d: Decimal, places: int) -> str:
    q = d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return MINUS if q < 0 else ""


def fmt(value, fmt_id, currency="USD", precision=1, sign=False, unit=None):
    if value is None:
        return "not measurable"
    if fmt_id not in FORMATS:
        raise FormatError(f"unknown format id {fmt_id!r}")
    if currency not in CURRENCIES:
        raise FormatError(f"currency {currency!r} is not supported (supported: {', '.join(CURRENCIES)})")
    d = Decimal(value)
    indian = currency == "INR"
    if fmt_id in ("money_k", "money_m") and indian:      # a USD short form asked for an INR figure: the INR short form
        fmt_id = "money_short"
    if fmt_id in ("money_lakh", "money_cr") and not indian:
        fmt_id = "money_short"
    if fmt_id in ("money", "money_full", "money_short", "money_k", "money_m", "money_lakh", "money_cr", "ratio"):
        return core.fmt(d, fmt_id, currency=currency)
    if fmt_id == "points":
        return core.fmt(d, "points", precision=precision)
    if fmt_id == "pct":
        if precision in (0, 1):
            return core.fmt(d, "pct", precision=precision, sign=sign)
        v = d * 100
        s = _sign(v, precision)
        if sign and not s and v.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP) != 0:
            s = "+"
        return f"{s}{_fixed(v, precision)}%"
    if fmt_id == "count":
        if d != d.to_integral_value():
            raise FormatError("a count must be whole; counts are never rounded")
        return core.fmt(d, "count", currency=currency)
    if fmt_id == "days":
        q = d.quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return f"{_sign(d, 0)}{_fixed(d, 0, indian)} {'day' if abs(q) == 1 else 'days'}"
    if fmt_id == "per_unit":
        places = 2 if abs(d) < 100 else 0
        return f"{_sign(d, places)}{core.SYMBOLS[currency]}{_fixed(d, places, indian)}" + (f" / {unit}" if unit else "")
    raise FormatError(fmt_id)


DEFAULT_FMT = {"money": "money", "count": "count", "pct": "pct", "ratio": "ratio", "days": "days", "per_unit": "per_unit"}
