"""Chart data of the dashboard's evidence sections, from the locked model's tables (09 §3.3, §5.6 step 3, §6.2 d_*).

    cells = cells_of(figs, currency)                    # {"<id>@<period>": Cell}: every table cell a chart may print
    view = view_of(module_id, figs, period, currency, names, cells)   # {"period", "state", "data" | "note"}

Every printed number is a figure object made here by code from one cell of the locked model; no number is worked out
except the "All other customers" row (09 §6.2: rows + rest = total), an exact subtraction. A section this file has no
rule for says `not_available` with its reason: nothing is guessed and no other chart stands in (E-01 ... E-08).

Built: base.monthly_revenue_spend, base.month_wise_table, base.top_customers, base.biggest_payments. The rest:
PROGRESS D148 (the model has no such table, or 09 leaves the shape open).

Defaults (owner can change): the month table shows the latest 8 months (09: "8 rows shown"); a table cell carries the
tag and status of its metric's figure for the same year, and a figure only code subtracts is D.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from functools import lru_cache
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from types import SimpleNamespace
from typing import Any, Mapping

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTH_COLUMNS = ("revenue_invoiced", "operating_spend", "operating_net")
PARTS = {"operating_net": ("revenue_invoiced", "operating_spend")}
SERIES = (("revenue_invoiced", "Sales invoiced", "solid"), ("operating_spend", "Running costs", "outline"))
ROWS_SHOWN, MIN_MONTHS = 8, 3
NOT_BUILT = "This section's chart is not built yet."
NOT_FOR_PERIOD = "Not available for this period."
WEAKEST = ("verified", "repaired", "single_source", "derived", "assumption")


@dataclass(frozen=True)
class Cell:
    figure: dict
    metrics: tuple[str, ...]                       # the year's metrics whose records this cell is a part of
    year: str
    where: Mapping[str, Any] = field(default_factory=dict)   # which of those records: month, party, not_parties, record


def _figure(fid: str, period: str, value: str, currency: str | None, tag: str, status: str) -> dict:
    from pg.core.format import fmt

    return {"id": fid, "period": period, "amount": str(value), "currency": currency,
            "display": fmt(value, "money", currency=currency),
            "displayShort": fmt(value, "money_short", currency=currency),
            "tag": tag, "status": status, "prov": f"{fid}@{period}"}


def _basis(figs, metrics: tuple[str, ...], year: str) -> tuple[str, str] | None:
    """(tag, status) of the year's figures a cell is part of; None when one of them is not shown as a number."""
    rows = [figs.by_ref.get((m, year)) for m in metrics]
    if any(r is None or r.get("value") is None or r.get("tag") not in ("V", "D", "A")
           or r.get("status") not in WEAKEST for r in rows):
        return None
    status = max((r["status"] for r in rows), key=WEAKEST.index)
    tags = {r["tag"] for r in rows}
    if "A" in tags:
        return "A", status
    if len(rows) > 1:                              # code subtracts one from the other
        return "D", max(status, "derived", key=WEAKEST.index)
    return tags.pop(), status


def _rows(figs, table: str, period: str) -> list[dict]:
    t = figs.rows.get(table)
    return list((t or {}).get(period) or []) if isinstance(t, Mapping) else []


def cells_of(figs, currency: str | None) -> dict[str, Cell]:
    out: dict[str, Cell] = {}

    def add(fid, period, value, metrics, year, where, basis) -> None:
        if value is not None and basis is not None and currency:
            out[f"{fid}@{period}"] = Cell(_figure(fid, period, value, currency, *basis), metrics, year, where)

    for year in figs.rows.get("month_wise") or {}:
        if year == "ALL":                                  # the same months are in their own year
            continue
        for r in _rows(figs, "month_wise", year):
            for col in MONTH_COLUMNS if r.get("key") else ():
                ms = PARTS.get(col, (col,))
                add(col, r["key"], r.get(col), ms, year, {"month": r["key"]}, _basis(figs, ms, year))
    for year in figs.rows.get("top_customers") or {}:
        rows = [r for r in _rows(figs, "top_customers", year) if r.get("key")]
        ms, basis = ("revenue_invoiced",), _basis(figs, ("revenue_invoiced",), year)
        for r in rows:
            add(f"revenue_invoiced[{r['key']}]", year, r.get("revenue_invoiced"), ms, year, {"party": r["key"]}, basis)
        if rows and basis and all(r.get("revenue_invoiced") is not None for r in rows):
            rest = Decimal(figs.by_ref[("revenue_invoiced", year)]["value"])
            rest -= sum((Decimal(r["revenue_invoiced"]) for r in rows), Decimal(0))
            if rest != 0:
                add("revenue_invoiced[all_other]", year, str(rest), ms, year,
                    {"not_parties": tuple(r["key"] for r in rows)},
                    basis if basis[0] == "A" else ("D", "derived"))
    for year in figs.rows.get("sources_uses") or {}:   # one cell per money group: its bank lines, by category
        if year == "ALL":
            continue
        for r in _rows(figs, "sources_uses", year):
            group, side = r.get("group"), r.get("side")
            if not group or group in SU_BALANCES or side not in SU_SIDES:
                continue
            ms = (SU_SIDES[side],)                     # where its bank lines are found: the side's every-line total
            add(f"sources_uses[{group}]", year, r.get("amount"), ms, year, {"category": group},
                _basis(figs, _group_metrics(group, side), year) or _basis(figs, ms, year))
    for year in figs.rows.get("biggest_payments") or {}:
        for r in _rows(figs, "biggest_payments", year):    # one locked bank line, found in the year's money out;
            # tagged by its own category, as the flow is (an assumed label: A; a confirmed one: its category's tag)
            add(f"biggest_payments[{r['record_id']}]", year, r.get("amount"), ("money_out",), year,
                {"record": r["record_id"]},
                _basis(figs, _group_metrics(str(r.get("category") or "unknown"), "use"), year)
                or _basis(figs, ("money_out",), year))
    return out


def month_label(pid: str) -> str:
    return f"{MONTHS[int(pid[6:8]) - 1]} {pid[1:5]}"


def ticks(values: list[Decimal], currency: str | None) -> dict:
    """Axis ticks at round numbers, always with zero; positions are exact decimals, labels are code's strings."""
    from pg.core.format import fmt

    hi, lo = max([*values, Decimal(0)]), min([*values, Decimal(0)])
    at = [Decimal(0)]
    if hi != lo:
        raw = (hi - lo) / 4
        ten = Decimal(1).scaleb(raw.adjusted())
        step = next(ten * m for m in (1, 2, 5, 10) if ten * m >= raw)
        first = int((lo / step).to_integral_value(rounding=ROUND_FLOOR))
        last = int((hi / step).to_integral_value(rounding=ROUND_CEILING))
        at = [step * n for n in range(first, last + 1)]
    return {"ticks": [{"at": format(a, "f"), "display": fmt(a, "money_short", currency=currency)} for a in at]}


def _ok(period: str, data: dict) -> dict:
    return {"period": period, "state": "ok", "data": data}


def _none(period: str, note: str) -> dict:
    return {"period": period, "state": "not_available", "note": note}


def _fig(cells: Mapping[str, Cell], ref: str) -> dict | None:
    return cells[ref].figure if ref in cells else None


def _months(figs, period: str, cells: Mapping[str, Cell], cols: tuple[str, ...]) -> list[str]:
    """The year's months in order, when there are enough of them and every printed column has a figure in one."""
    months = sorted(r["key"] for r in _rows(figs, "month_wise", period) if r.get("key"))
    if len(months) < MIN_MONTHS or any(not any(f"{c}@{m}" in cells for m in months) for c in cols):
        return []
    return months


def _monthly_bars(figs, period, currency, names, cells) -> dict:
    months = _months(figs, period, cells, tuple(c for c, _, _ in SERIES))
    if not months:
        return _none(period, NOT_FOR_PERIOD)
    series = [{"name": name, "style": style, "points": [_fig(cells, f"{col}@{m}") for m in months]}
              for col, name, style in SERIES]
    values = [Decimal(p["amount"]) for s in series for p in s["points"] if p]
    return _ok(period, {"kind": "bars", "labels": [month_label(m) for m in months], "series": series,
                        "axis": ticks(values, currency)})


def _cell(fig: dict | None) -> dict:
    return {"fig": fig} if fig else {"t": "Not measurable"}


def _table(columns: list[str], rows: list[list[dict]], shown: list[list[dict]]) -> dict:
    return {"kind": "table", "columns": columns, "rows": shown, "more_rows": str(len(rows) - len(shown))}


def _month_table(figs, period, currency, names, cells) -> dict:
    months = _months(figs, period, cells, MONTH_COLUMNS)
    if not months:
        return _none(period, NOT_FOR_PERIOD)
    rows = [[{"t": month_label(m)}, *(_cell(_fig(cells, f"{c}@{m}")) for c in MONTH_COLUMNS)] for m in months]
    return _ok(period, _table(["Month", "Sales invoiced", "Running costs", "What was left"], rows, rows[-ROWS_SHOWN:]))


def _top_customers(figs, period, currency, names, cells) -> dict:
    from pg.prescribe.dashspec import figure

    got = [r for r in _rows(figs, "top_customers", period) if f"revenue_invoiced[{r.get('key')}]@{period}" in cells]
    if not got:
        return _none(period, NOT_FOR_PERIOD)
    if any(not names.get(r["key"]) for r in got):
        return _none(period, "Not available: a customer in this list has no name to print.")
    rest = _fig(cells, f"revenue_invoiced[all_other]@{period}")
    rows = [{"label": names[r["key"]], "figure": cells[f"revenue_invoiced[{r['key']}]@{period}"].figure} for r in got]
    values = [Decimal(f["amount"]) for f in [r["figure"] for r in rows] + ([rest] if rest else [])]
    data = {"kind": "hbars", "rows": rows, "diverging": any(v < 0 for v in values), "axis": ticks(values, currency),
            "total": {"label": "Sales invoiced",
                      "figure": figure(SimpleNamespace(figs=figs), "revenue_invoiced", period, currency)}}
    if rest:
        data["rest"] = {"label": "All other customers", "figure": rest}
    return _ok(period, data)


SU_BALANCES = ("opening_cash", "closing_cash")             # the balances, not money that moved
SU_SIDES = {"source": "bank_in_total", "use": "bank_out_total"}   # every bank line, own transfers included
SU_ASSUMED = ("unsorted_assumed", "unknown")       # money whose label is an assumption (labels.yaml)


@lru_cache(maxsize=1)
def _single_category_metrics() -> dict[tuple[str, str], str]:
    """(direction, category) -> the registry metric that sums exactly that category's bank and card lines."""
    from pg.render.placeholders import registry_metric_defs

    pat = re.compile(r"sum\(records where doc_type in \[bank, card\] and direction = (in|out) and category = (\w+)\)")
    out = {}
    for mid, m in registry_metric_defs().items():
        hit = pat.fullmatch(str(m.get("formula") or "").strip())
        if hit:
            out[(hit.group(1), hit.group(2))] = mid
    return out


def _group_metrics(group: str, side: str) -> tuple[str, ...]:
    """Whose tag a money group of the flow carries (J-2026-41D95A's tester: every use was tagged A because the
    money-out total is, while the same money was tagged V elsewhere). Assumed labels: the side's total (A).
    A category with its own registry metric: that metric. Any other confirmed category: the bank lines in (V)."""
    if group in SU_ASSUMED:
        return (SU_SIDES[side],)
    own = _single_category_metrics().get(("in" if side == "source" else "out", group))
    return (own,) if own else ("bank_in_total",)


def _sources_uses(figs, period, currency, names, cells) -> dict:
    """base.sources_uses as a flow: every money group in (left) and out (right) of the period, each a cell traced to
    its bank lines by category, with the change in the bank balance in the middle (J-2026-41D95A, 2026-12-04: the
    main picture printed 'not built yet')."""
    from pg.prescribe.dashspec import figure
    from pg.render.placeholders import category_labels

    label = category_labels()            # without the team's note in brackets, as the playbook prints them
    sources, sinks = [], []
    for r in _rows(figs, "sources_uses", period):
        group, side = r.get("group"), r.get("side")
        if not group or group in SU_BALANCES or side not in SU_SIDES:
            continue
        fig = _fig(cells, f"sources_uses[{group}]@{period}")
        if fig is None:
            return _none(period, NOT_FOR_PERIOD)
        row = {"label": label.get(group, group.replace("_", " ")), "figure": fig}
        (sources if side == "source" else sinks).append(row)
    if not sources or not sinks:
        return _none(period, NOT_FOR_PERIOD)
    # the balances close the flow (SELF-31: in = out): the start balance is a source, the end balance a use; each is
    # the locked model's own figure, never a balancing line (N6)
    start, end = (figure(SimpleNamespace(figs=figs), m, period, currency) for m in SU_BALANCES)
    if not start or start.get("amount") is None or not end or end.get("amount") is None:
        return _none(period, NOT_FOR_PERIOD)
    key = lambda r: -Decimal(r["figure"]["amount"])      # noqa: E731 - largest first
    data = {"kind": "flow",
            "sources": [{"label": "Bank balance at the start", "figure": start}] + sorted(sources, key=key),
            "sinks": sorted(sinks, key=key) + [{"label": "Bank balance at the end", "figure": end}]}
    # the change in the bank balance is printed under the flow, so "adds up to the change" can be read off the chart
    change = figure(SimpleNamespace(figs=figs), "net_cash_change", period, currency)
    if change and change.get("amount") is not None:
        data["middle"] = {"label": "Change in the bank balance", "figure": change}
    return _ok(period, data)


def _payee(text: str, names: Mapping[str, str]) -> str | None:
    if text.startswith("{{p:") and text.endswith("}}"):
        return names.get(text[4:-2]) or None
    return text


NAME_WITHHELD = "Name not shown (may be a person)"
_VOUCHER = re.compile(r"[A-Za-z0-9][A-Za-z0-9/-]{0,19}")


def _voucher(raw) -> str:
    """The cheque or reference number, or blank (registry biggest_payments: "the cheque number or blank"). A value that
    is a piece of bank narration (words, a person's name, an account number) prints blank, never as it is
    (J-2026-41D95A: the column printed a related party's full name and account number)."""
    text = str(raw or "").strip().strip("/").strip()
    if not _VOUCHER.fullmatch(text) or re.fullmatch(r"\d{9,}", text):
        return ""
    return text


def _biggest_payments(figs, period, currency, names, cells) -> dict:
    from pg.render.placeholders import category_labels

    label = category_labels()            # "Unsorted, assumed", never the team's note in brackets
    rows = []
    for r in _rows(figs, "biggest_payments", period):
        fig = _fig(cells, f"biggest_payments[{r['record_id']}]@{period}")
        if fig is None:
            continue
        payee = _payee(str(r.get("payee_display") or ""), names)
        if not payee:
            return _none(period, "Not available: a payee in this list has no name to print.")
        kind = label.get(r["category"], r["category"])
        # a payee that may be a person is never named (D-63): the locked row then carries the kind's label, which
        # printed the same words in two columns (J-2026-41D95A's tester); say plainly that the name is not shown
        if payee.strip().lower() == str(kind).strip().lower():
            payee = NAME_WITHHELD
        rows.append([{"t": str(r["date"])}, {"t": payee}, {"t": kind}, _cell(fig), {"t": _voucher(r.get("voucher"))}])
    if not rows:
        return _none(period, NOT_FOR_PERIOD)
    heads = ["Date", "Paid to", "Kind", "Amount", "Voucher"]
    if not any(row[-1]["t"] for row in rows):          # no cheque or reference number at all: leave the column out
        heads, rows = heads[:-1], [row[:-1] for row in rows]
    return _ok(period, _table(heads, rows, rows[:ROWS_SHOWN]))


BUILDERS = {"base.monthly_revenue_spend": _monthly_bars, "base.month_wise_table": _month_table,
            "base.top_customers": _top_customers, "base.biggest_payments": _biggest_payments,
            "base.sources_uses": _sources_uses}


def view_of(module_id: str, figs, period: str, currency: str | None, names: Mapping[str, str],
            cells: Mapping[str, Cell]) -> dict:
    builder = BUILDERS.get(module_id)
    return builder(figs, period, currency, names, cells) if builder else _none(period, NOT_BUILT)
