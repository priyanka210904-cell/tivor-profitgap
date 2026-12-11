"""The change breakdown (owner, 2026-12-09): what moved each headline figure from one fiscal year to the next.

Built by shared code from the values both engines agreed, never by an engine, as `sources_uses` and `margin_ladder`
are. For each fiscal year that has a fiscal year before it, keyed by the later year, the rows are:
  - kind `figure`: each headline figure (HEADLINE), its value the year before, this year, and the change;
  - kind `spend`: each spending category (table `category_out`), the same three, biggest change first;
  - kind `money_in`: each money-in category (table `bank_in_by_category`), the same three, biggest change first.
A change is exact (this year − the year before); it is None when either value is not measurable. A category that is
absent in one of the two years counts as zero there (the table lists only categories with money). Nothing is netted
or plugged (N6): the rows only show what moved, so the analyst cites them instead of working the changes out itself.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pg.core.decimal_ctx import D

HEADLINE = ("revenue_invoiced", "customer_collections", "operating_spend", "operating_margin",
            "interest_cost", "pl_after_interest", "money_in", "money_out", "closing_cash", "owner_draws",
            "receivables_open", "days_sales_outstanding", "payables_open")


def _change(before: str | None, now: str | None) -> str | None:
    if before is None or now is None:
        return None
    return format(D(now) - D(before), "f")


def _tag(*tags: str | None) -> str | None:
    """The weaker of the two values' trust tags (A over D over V), so a finding citing a row gets the right tag."""
    seen = {t for t in tags if t in ("V", "D", "A")}
    return None if not seen else "A" if "A" in seen else "V" if seen == {"V"} else "D"


def _abs(v: str | None) -> Decimal:
    return abs(D(v)) if v is not None else Decimal(-1)


def _table_rows(kind: str, before: list[dict], now: list[dict]) -> list[dict[str, Any]]:
    b = {r["key"]: r for r in before or []}
    n = {r["key"]: r for r in now or []}
    rows = []
    for key in sorted(set(b) | set(n)):
        frm = b[key].get("amount") if key in b else "0"
        to = n[key].get("amount") if key in n else "0"
        row = {"kind": kind, "key": key, "from": frm, "to": to, "change": _change(frm, to)}
        tag = _tag(*(r.get("tag") for r in (b.get(key), n.get(key)) if r))
        rows.append(row | ({"tag": tag} if tag else {}))
    return sorted(rows, key=lambda r: (-_abs(r["change"]), r["key"]))


def build(payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Later fiscal year id -> rows `{kind, key, from, to, change}` (amounts: the agreed strings, or None)."""
    metrics = {(m["id"], m["period"]): m["value"] for m in payload["metrics"]}
    tags = {(m["id"], m["period"]): m.get("tag") for m in payload["metrics"]}
    spend = payload["tables"].get("category_out") or {}
    money_in = payload["tables"].get("bank_in_by_category") or {}
    years = [p for p in payload["periods"] if p != "ALL" and p in spend]
    known = {mid for mid, _ in metrics}
    out: dict[str, list[dict[str, Any]]] = {}
    for before, now in zip(years, years[1:]):
        rows = []
        for mid in HEADLINE:
            if mid not in known:
                continue
            row = {"kind": "figure", "key": mid, "from": metrics.get((mid, before)), "to": metrics.get((mid, now)),
                   "change": _change(metrics.get((mid, before)), metrics.get((mid, now)))}
            tag = _tag(tags.get((mid, before)), tags.get((mid, now)))
            rows.append(row | ({"tag": tag} if tag else {}))
        rows += _table_rows("spend", spend.get(before, []), spend.get(now, []))
        rows += _table_rows("money_in", money_in.get(before, []), money_in.get(now, []))
        out[now] = rows
    return out
