"""Adapter: the product's locked model file (04 §10.3, read through the analysis input gate) seen through the
interface pg.diagnose's checks use (`efm.Model`: get / value / resolve / periods / efm).

    from pg.diagnose.locked_view import LockedView
    view = LockedView(doc, country="US", fy_start_month=1)     # doc = read_admitted_model(admitted)
    placeholders.check(text, view)                             # the diagnose placeholder + numeral checks, unchanged

Differences from `efm.Model` (the standalone engine's own model file):
- figure ids are the ids the locked model holds, the ids of registry/metrics.yaml;
- a figure's tag comes from its status (STATUS_TAG of 04 §7.3); `not_measurable` is "N" (no value);
- period kinds come from the period id (CLAUDE.md §9.3): "fy" for a fiscal year, "quarter", "month"; a quarter or
  month is a part-year period (the input gate admits part-year periods only after the last full year, P06);
- tables are the model's `tables` section ({table_id: {period_id: rows}}), x-tests its `xtests` list.
Read-only; values stay decimal strings (Decimal on request, never a float).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from pg.analysis.input_gate import contract

KIND = {"year": "fy", "quarter": "quarter", "month": "month", "all": "all"}


def _months_inside(year: dict, months: list[dict]) -> int:
    """How many listed month periods fall inside the fiscal year."""
    return sum(1 for m in months if year["start"] <= m["start"] and m["end"] <= year["end"])


def tag_of(metric: dict) -> str:
    """V | D | A from the figure's status (04 §7.3); N for not measurable (or an unknown status)."""
    if metric.get("status") == "not_measurable" or metric.get("value") is None:
        return "N"
    return contract.STATUS_TAG.get(metric.get("status")) or "N"


class LockedView:
    def __init__(self, doc: dict, *, country: str, fy_start_month: int, fy_week_end: str | None = None) -> None:
        self.efm = doc
        self.by: dict[tuple[str, str], dict] = {}
        for m in doc.get("metrics") or []:
            self.by[(m["id"], m["period"])] = {**m, "tag": tag_of(m), "caveats": m.get("caveats") or []}
        self.periods: dict[str, dict[str, Any]] = {}
        for pid in doc.get("periods") or []:
            p = contract.parse_period(pid, country=country, fy_start_month=fy_start_month, fy_week_end=fy_week_end)
            if p is None:
                continue
            kind = KIND[p.kind]
            self.periods[pid] = {"id": pid, "kind": kind, "partial": kind in ("quarter", "month"), "label": pid,
                                 "start": p.start, "end": p.end}
        self.metric_ids = frozenset(mid for mid, _ in self.by)

    # --- efm.Model interface ---------------------------------------------------------------------------------
    def get(self, mid: str, pid: str) -> dict | None:
        return self.by.get((mid, pid))

    def value(self, mid: str, pid: str) -> Decimal | None:
        m = self.get(mid, pid)
        if m is None or not isinstance(m.get("value"), str):
            return None
        try:
            return Decimal(m["value"])
        except InvalidOperation:
            return None

    def resolve(self, fid: str):
        """(kind, object) or (None, reason) for m:<metric>@<period>, t:<table>@<period>, x:<id>@<period>."""
        if fid.startswith("m:"):
            body = fid[2:]
            if "@" not in body:
                return None, "a metric figure needs @<period>"
            mid, pid = body.rsplit("@", 1)
            if mid not in self.metric_ids:
                return None, f"{mid} is not a figure of this locked model"
            if pid not in self.periods:
                return None, f"{pid} is not a period of this locked model"
            m = self.get(mid, pid)
            return ("metric", m) if m is not None else (None, f"{mid} has no figure for {pid}")
        if fid.startswith("t:"):
            body = fid[2:]
            if "@" not in body:
                return None, "a table figure needs @<period>"
            tid, pid = body.rsplit("@", 1)
            t = ((self.efm.get("tables") or {}).get(tid) or {}).get(pid)
            return ("table", t) if t not in (None, {}, []) else (None, f"the model has no table {tid} for {pid}")
        if fid.startswith("x:"):
            body = fid[2:]
            hit = [x for x in self.efm.get("xtests") or [] if f"{x.get('id')}@{x.get('period')}" == body]
            return ("xtest", hit[0]) if hit else (None, f"the model has no cross-check {body}")
        return None, f"not a figure id: {fid}"

    # --- extras the step-10 checks use -----------------------------------------------------------------------
    def tag(self, mid: str, pid: str) -> str | None:
        m = self.get(mid, pid)
        return None if m is None else m["tag"]

    def has_metric(self, mid: str) -> bool:
        return mid in self.metric_ids

    def keyed_family(self, base: str, pid: str) -> dict[str, Decimal | None]:
        """{key: value} of every figure `base[key]` the model holds for the period."""
        out = {}
        for mid, p in self.by:
            if p == pid and mid.startswith(base + "[") and mid.endswith("]"):
                out[mid[len(base) + 1:-1]] = self.value(mid, pid)
        return out

    def main_period(self) -> str | None:
        """The latest full fiscal year the model declares (None when it declares none). When the model lists months,
        a year is full only when every month inside it is listed: records from Aug 2024 to Jul 2026 make FY26-27 a
        four-month year, and steps 10-11 then measured levers against it (J-2026-41D95A, 2026-12-02). With no full
        year, or no months listed at all, the latest year as before."""
        years = [p for p in self.periods.values() if p["kind"] == "fy"]
        if not years:
            return None
        months = [p for p in self.periods.values() if p["kind"] == "month"]
        full = [y for y in years if months and _months_inside(y, months) >= 12] or years
        return max(full, key=lambda p: p["end"])["id"]

    def table_tags(self, tid: str, pid: str) -> list[str]:
        rows = ((self.efm.get("tables") or {}).get(tid) or {}).get(pid)
        if not isinstance(rows, list):
            return []
        return [r["tag"] for r in rows if isinstance(r, dict) and r.get("tag") in ("V", "D", "A")]
