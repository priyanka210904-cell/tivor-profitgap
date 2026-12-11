"""Step 13's own way from the locked model to a display string (Task G; O1). It does not call the step-12 resolver
(pg.render.placeholders): it parses the placeholder with the shared grammar file (config/placeholder_grammar.v1.json),
finds the row in the locked model itself and formats it through pg.core.format, the one formatter. A difference
between this and what the renderer recorded is an O1 failure.

Also: the money-token rule of G6-2 (what counts as a money-shaped token in a document's text).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from pg.core import format as core_format
from pg.core import grammar

_GRAMMAR = grammar.placeholder()                 # the shared grammar file (config), not the step-12 resolver
_BODY = {k: re.compile(v["body"]) for k, v in _GRAMMAR["kinds"].items()}
_RAW = re.compile(r"^\{\{(?P<kind>[a-z]+):(?P<body>.*)\}\}$", re.S)
DEFAULT_FMT = {"money": "money", "pct": "pct", "ratio": "ratio", "count": "count", "days": "days",
               "per_unit": "per_unit"}
QUARTER = re.compile(r"^(FY\d{4}|FY\d{2}-\d{2})Q[1-4]$")

# A money-shaped token: an optional minus, a currency sign, digits with grouping and decimals, an optional short unit.
MONEY_TOKEN = re.compile(r"[−-]?[$₹]\s?\d+(?:,\d+)*(?:\.\d+)?(?:\s?(?:Cr|L|K|M)\b)?")


def money_tokens(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", m.group(0)) for m in MONEY_TOKEN.finditer(text or "")]


PERCENT_TOKEN = re.compile(r"[+−-]?\d+(?:,\d+)*(?:\.\d+)?\s?%")


def percent_tokens(text: str) -> list[str]:
    return [re.sub(r"\s+", "", m.group(0)) for m in PERCENT_TOKEN.finditer(text or "")]


def parse(raw: str) -> tuple[str, dict[str, Any]] | None:
    m = _RAW.match(raw or "")
    if not m or m.group("kind") not in _BODY:
        return None
    b = _BODY[m.group("kind")].fullmatch(m.group("body"))
    if b is None:
        return None
    gd = {k: v for k, v in b.groupdict().items() if v is not None}
    opts = {}
    for part in (gd.pop("opts", "") or "").strip("|").split("|"):
        if part:
            k, _, v = part.partition("=")
            opts[k] = v
    gd["options"] = opts
    return m.group("kind"), gd


def _dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, float):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _flag(v: Any) -> bool:
    return str(v).lower() == "true"


def display(value: Any, mtype: str, fmt_id: str | None, definition: Mapping[str, Any], currency: str) -> str | None:
    """The display string for one model value, or None when it cannot be formatted."""
    v = _dec(value)
    if v is None:
        return None
    fmt_id = fmt_id or definition.get("display") or DEFAULT_FMT.get(mtype)
    try:
        if fmt_id == "pct":
            return core_format.fmt(v, "pct", precision=int(str(definition.get("display_precision", "1"))),
                                   sign=_flag(definition.get("display_sign", "false")))
        if fmt_id == "per_unit":
            text = core_format.fmt(v, "money_full" if currency == "USD" and abs(v) < 100 else "money",
                                   currency=currency)
            return f"{text} / {definition['unit']}" if definition.get("unit") else text
        if fmt_id is None:
            return None
        return core_format.fmt(v, fmt_id, currency=currency)
    except (ValueError, TypeError, KeyError):
        return None


def _defn(defs: Mapping[str, Mapping[str, Any]], mid: str) -> Mapping[str, Any]:
    return defs.get(mid) or defs.get(mid.split("[", 1)[0]) or {}


def _rows(model: Mapping[str, Any], mid: str, pid: str) -> list[dict]:
    rows = [m for m in model.get("metrics") or [] if m.get("id") == mid]
    if pid == "LATESTQ":
        return [m for m in rows if QUARTER.match(str(m.get("period") or ""))]
    return [m for m in rows if m.get("period") == pid]


def expected(raw: str, model: Mapping[str, Any], defs: Mapping[str, Mapping[str, Any]],
             currency: str) -> tuple[str, set[str] | None, str | None]:
    """(kind, the display strings this placeholder may print, why not) for one figure placeholder. A set of None
    with a reason means this module does not work the kind out (it is checked elsewhere: pj by G6-5, forecasts by
    G6-6); an empty set means the model has no such figure."""
    parsed = parse(raw)
    if parsed is None:
        return "?", set(), "not a placeholder of the grammar"
    kind, g = parsed
    if kind == "m":
        rows = _rows(model, g["id"], g.get("period") or "")
        if not rows:
            return kind, set(), "the locked model has no such figure"
        out = set()
        for row in rows:
            value, mtype = row.get("value"), row.get("type") or _defn(defs, g["id"]).get("type") or ""
            if "alt" in g["options"]:
                value = ((row.get("alts") or {}).get(g["options"]["alt"]) or {}).get("value")
            text = display(value, mtype, g["options"].get("fmt"), _defn(defs, g["id"]), currency)
            if text is not None:
                out.add(text)
        return kind, out, None if out else "the model value cannot be formatted"
    if kind == "tg" and g.get("field") in ("from", "to"):
        t = next((t for t in model.get("targets") or [] if t.get("id") == g["id"]), None)
        if t is None:
            return kind, set(), "the locked model has no such target"
        d = _defn(defs, t.get("metric") or "")
        mtype = d.get("type") or next((m.get("type") for m in model.get("metrics") or []
                                       if m.get("id") == t.get("metric")), "") or ""
        text = display(t.get(g["field"]), mtype, None, d, currency)
        return kind, {text} if text else set(), None if text else "the target value cannot be formatted"
    if kind == "d":
        row = next((x for x in model.get("gate_deltas") or [] if x.get("id") == g["id"]), None)
        text = display(row.get("value"), "money", "money", {}, currency) if row else None
        return kind, {text} if text else set(), None if text else "the locked model has no such difference"
    if kind == "f":
        row = next((x for x in model.get("facts_cited") or [] if x.get("id") == g["id"]), None)
        if row is None:
            return kind, set(), "the locked model cites no such fact"
        if row.get("display") and not row.get("type"):
            return kind, {str(row["display"])}, None
        text = display(row.get("value"), row.get("type") or "", None, {}, currency)
        return kind, {text} if text else set(), None if text else "the fact cannot be formatted"
    return kind, None, f"{kind} figures are compared by their own check"


def wrong_strings(fig: Mapping[str, Any], defs: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """A money figure's two strings are its amount's, full and short (04 §19.3; pg.core.format)."""
    if _defn(defs, str(fig.get("id"))).get("type") != "money" or fig.get("amount") is None or not fig.get("currency"):
        return []
    want = {"display": "money", "displayShort": "money_short"}
    return [f"shows {fig.get(k)!r} for the amount {fig['amount']}" for k, f in want.items()
            if fig.get(k) != display(str(fig["amount"]), "money", f, {}, fig["currency"])]


def dashboard_display(fig: Mapping[str, Any], raw: str, defs: Mapping[str, Mapping[str, Any]]) -> str | None:
    """Which of a dashboard figure object's strings (04 §19.3) the same (metric, period, format) would show: for money
    `display` is the full form ("money") and `displayShort` the short one ("money_short"), whichever of them is the
    metric's own; for any other type `display` is its own format. None when the figure has no string in that format."""
    parsed = parse(raw)
    if parsed is None or parsed[0] != "m":
        return None
    own = _defn(defs, parsed[1]["id"]).get("display")
    fmt_id = parsed[1]["options"].get("fmt") or own
    if fmt_id == "money_short":
        return fig.get("displayShort")
    if fmt_id in (None, "money") or (fmt_id == own and not str(own).startswith("money")):
        return fig.get("display")
    return None
