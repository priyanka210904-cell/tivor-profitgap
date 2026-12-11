"""Contract v39 (§2 `inputs.month_metrics`, `inputs.month_periods`): which metrics both engines also compute for each
calendar month, worked out once by shared code so neither engine reads the forecast or radar registries.

A metric is computed by month when a registry reads it by month:

- a series of `registry/forecast_rules.yaml` with `grain: month` names it as its `metric` (15 §4); the pack margin
  placeholder `$pack.margin_metric` stands for every pack's margin metric (`PACK_MARGIN_METRICS`, the values of
  pg.prescribe.forecast.compute.MARGIN plus its default);
- a rule of `registry/radar_rules.yaml` with `grain: month` lists it in its `inputs` (11 §3).

Only ids of the compute registry count: a series metric that is not defined yet (for example `payables_due`,
`party_days_to_pay[...]`) is left out, and those series stay "not attempted" as before. Every other metric keeps the
fiscal years, quarters and `ALL` only, so the locked model does not grow by every metric times every month.

    from pg.compute.month_metrics import month_metrics, month_periods
    month_metrics(registry)            # sorted metric ids
    month_periods(first, last)         # ["M2023-04", ..., "M2026-06"]: every calendar month of the files' dates
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pg.core.registry import load_yaml

PACK_MARGIN = "$pack.margin_metric"
PACK_MARGIN_METRICS = ("contribution_pct", "gross_margin_pct")   # 15 §4.1: the default and the wholesale pack's


def _load(name: str, directory: Path | None) -> dict:
    """A registry file, or {} when a test's registry folder does not hold it (that folder then asks for no months)."""
    if directory is not None and not (Path(directory) / name).exists():
        return {}
    return load_yaml(name, directory) or {}


def _month_reads(directory: Path | None) -> set[str]:
    out: set[str] = set()
    forecast = _load("forecast_rules.yaml", directory)
    for s in forecast.get("series") or []:
        if s.get("grain") != "month":
            continue
        metric = str(s.get("metric") or "")
        out.update(PACK_MARGIN_METRICS if metric == PACK_MARGIN else (metric,))
    radar = _load("radar_rules.yaml", directory)
    for r in radar.get("rules") or []:
        if r.get("grain") == "month":
            out.update(str(x) for x in r.get("inputs") or [])
    return out


def month_metrics(registry, directory: Path | None = None) -> list[str]:
    """The compute registry's metrics a forecast series or a radar rule reads by month, sorted."""
    return sorted(m for m in _month_reads(directory) if m in registry.metrics)


def month_periods(first: date, last: date) -> list[str]:
    """Every calendar month from the month of `first` to the month of `last`, as `M<yyyy>-<mm>`."""
    out, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        out.append(f"M{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


__all__ = ["PACK_MARGIN_METRICS", "month_metrics", "month_periods"]
