"""The shared contract of the two forecast engines (build/15-FORECAST-TEAM.md §5; registry/forecast_rules.yaml).

Both engines read the same parsed registry (`Config`) and the same prepared input (`SeriesInput`), and each
writes the same canonical JSON (`canonical_bytes`), which compute compares byte for byte (gate G-F9, §5.13).
Nothing in this module does figure arithmetic for an engine: it parses the registry, checks and shapes the
input (G-F3 clean inputs, the cash categories rule of §5.12), and serialises. Every figure an engine computes
is made inside engine_py (Python Decimal) or engine_sql (DuckDB SQL) on its own.

The back-test procedure both engines follow, read from §5.2-§5.10 (one reading, written once here):
- Origin o (0-based) trains on y[0..o-1]; horizon h targets period o+h-1. T = number of periods.
- Forecasts exist for o in [min_train(m), T]. Every smoothing state, forecast, error and range end is rounded
  half-even to its stored scale as soon as it is made (money 6, everything else 10; errors and measures 10).
- Eligible: T - min_train >= test_origins.min, and every forecast and error of the method is defined.
- Test origins: [max(o_start, T - max), T-1], o_start = the largest min_train among eligible methods.
- Error pool for a range at origin j, horizon h: the method's errors from origins >= its min_train whose target
  is <= j-1, the most recent `max`. Order statistics k_lo = floor((n+1)(1-L)/2), k_hi = ceil((n+1)(1+L)/2),
  middle = the ceil(n/2)-th; when k_lo < 1 the ends are the smallest and largest and the period is rough.
- A check (held / interval score) is counted only with at least warm_up errors in the pool.
- Selection uses the average MAE over the evaluation horizons in place of the average MASE: every candidate of
  a series shares one MASE scale, so the band test and the order are the same, and no division by a zero scale
  can occur on a flat series. MASE is still reported (null when the scale is zero).
- Medians (bias, change check) are the ceil(n/2)-th smallest value: deterministic, no averaging.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

REGISTRY = Path(__file__).resolve().parents[5] / "registry" / "forecast_rules.yaml"
DEC = re.compile(r"^-?\d+(\.\d+)?$")
SCHEDULED = frozenset({"receipts", "supplier_payments", "loan_payments", "statutory", "known_events"})
PATTERNED = frozenset({"fixed_recurring", "other"})
BALANCE_SERIES = frozenset({"fc_cash_available_w", "fc_cash_m"})
SEASON = {"month": 12, "week": 52}
QUARTER_LEN = {"week": 13, "month": 3}

# Code text of "What would let us forecast it" per reason (15 §5.9); counts go in fix_params, never in the text.
FIX = {
    "short_history": "more months of records, so that the method can be tested on your own past",
    "few_tests": "more months of records, so there are enough past months to test a forecast on",
    "assumption_input": "verified figures in place of the assumptions it rests on",
    "missing_months": "the missing months of records",
    "stale": "the latest records",
    "range_missed": "more months of records with a steadier pattern to test on",
    "misses_too_big": "more months of records with a steadier pattern to test on",
    "changed_recently": "more months of records since the change",
    "patchy": "a list of each item with the date it was due and the date it was paid",
}


class InputRefused(ValueError):
    """The input breaks the contract (not a forecast gate): a malformed figure or categories that do not add up."""


# --- the parsed registry ---------------------------------------------------------------------------------------

class Config:
    """forecast_rules.yaml as both engines read it (strings for decimals, ints for counts)."""

    def __init__(self, raw: dict, sha: str) -> None:
        self.raw, self.sha = raw, sha
        self.defaults = raw["defaults"]
        self.methods = {m["id"]: m for m in raw["methods"]}
        self.series = {s["id"]: s for s in raw["series"]}
        self.selection = raw["selection"]
        self.backtest = raw["backtest"]
        self.gates = raw["gates"]
        self.break_check = raw["break_check"]["params"]
        self.range_level = str(self.defaults["range_level"])
        self.rough_checks, self.rough_share = 4, "0.5"          # intervals.rough_after (15 §5.7)
        for m in self.methods.values():
            for name, grid in (m.get("params") or {}).items():
                if isinstance(grid, list) and grid and isinstance(grid[0], str):
                    for g in grid:
                        if not DEC.match(g) or len(g.split(".")[1]) > 2:
                            raise InputRefused(f"grid value {g!r} of {m['id']}.{name} must have at most 2 decimals")

    def warm_up(self, grain: str) -> int:
        return int(self.backtest["warm_up"][grain])

    def gate_param(self, gate: str, name: str) -> str:
        return str(self.gates[gate]["params"][name])


def load_config(path: Path | None = None) -> Config:
    p = path or REGISTRY
    data = p.read_bytes()
    return Config(yaml.safe_load(data), hashlib.sha256(data).hexdigest())


# --- the input -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SeriesInput:
    series_id: str
    subject_key: str
    grain: str                                   # month | week | quarter
    periods: tuple[str, ...]
    values: tuple[str, ...]                      # exact decimal strings at `scale`
    scale: int                                   # 6 money, 10 everything else
    future: tuple[str, ...]                      # labels of the horizon's periods
    candidates: tuple[str, ...]
    min_train: tuple[tuple[str, int], ...]       # resolved per candidate (combo: largest component; driver: §5.2)
    simplicity: tuple[tuple[str, int], ...]
    combo: tuple[str, ...]
    benchmark: str
    error_form: str                              # additive | relative
    horizon: int                                 # G-F8 applied
    max_mae: str | None
    clip: str | None                             # share | days | None
    balance: bool
    lags: tuple[int, ...] = ()
    categories: tuple[tuple[str, tuple[str, ...]], ...] | None = None
    scheduled: tuple[tuple[str, int, str, int], ...] | None = None    # (category, period index, amount, known_from)
    driver: "SeriesInput | None" = None
    meta: dict = field(default_factory=dict, compare=False)

    @property
    def T(self) -> int:
        return len(self.values)

    def mt(self, method: str) -> int:
        return dict(self.min_train)[method]

    def simp(self, method: str) -> int:
        return dict(self.simplicity)[method]

    def sliced(self, start: int) -> "SeriesInput":
        """The series from period `start` on (the refit after a change, G-F6)."""
        cats = None if self.categories is None else tuple((n, v[start:]) for n, v in self.categories)
        sched = None if self.scheduled is None else tuple(
            (c, t - start, a, max(0, k - start)) for c, t, a, k in self.scheduled if t >= start)
        driver = None if self.driver is None else self.driver.sliced(start)
        T = self.T - start
        return replace(self, periods=self.periods[start:], values=self.values[start:], categories=cats,
                            scheduled=sched, driver=driver, horizon=_cap(self.meta["registry_horizon"], T),
                            meta=dict(self.meta, offset=self.meta.get("offset", 0) + start))


def _cap(h: int, T: int) -> int:
    """G-F8: never more than the series' horizon and never more than half the usable history."""
    return max(0, min(h, T // 2))


def _norm(v: Any, scale: int, where: str) -> str:
    if isinstance(v, float) or not isinstance(v, str) or not DEC.match(v):
        raise InputRefused(f"{where} must be an exact decimal string, not {v!r}")
    whole, _, frac = v.partition(".")
    if len(frac) > scale:
        if set(frac[scale:]) != {"0"}:
            raise InputRefused(f"{where} has more than {scale} decimals: {v}")
        frac = frac[:scale]
    out = f"{whole}.{frac.ljust(scale, '0')}" if scale else whole
    return "0" + out[2:] if out.startswith("-0") and set(out[1:]) <= {"0", "."} else out


def _month_index(pid: str) -> int | None:
    m = re.match(r"^M(\d{4})-(\d{2})$", pid)
    return int(m.group(1)) * 12 + int(m.group(2)) - 1 if m else None


def _quarter_index(pid: str) -> int | None:
    m = re.match(r"^FY(\d{4})Q([1-4])$", pid) or re.match(r"^FY(\d{2})-\d{2}Q([1-4])$", pid)
    return int(m.group(1)) * 4 + int(m.group(2)) - 1 if m else None


def next_periods(last: str, grain: str, n: int) -> tuple[str, ...]:
    if grain == "month" and (i := _month_index(last)) is not None:
        return tuple(f"M{(i + k) // 12:04d}-{(i + k) % 12 + 1:02d}" for k in range(1, n + 1))
    if grain == "quarter" and (i := _quarter_index(last)) is not None:
        four = last.startswith("FY") and "-" not in last
        out = []
        for k in range(1, n + 1):
            fy, q = divmod(i + k, 4)
            out.append(f"FY{fy:04d}Q{q + 1}" if four else f"FY{fy % 100:02d}-{(fy + 1) % 100:02d}Q{q + 1}")
        return tuple(out)
    raise InputRefused(f"cannot name the periods after {last!r}; pass `future`")


def series_input(series_id: str, periods: list[str], values: list[str], scale: int, cfg: Config, *,
                 subject_key: str = "", driver: SeriesInput | None = None,
                 categories: dict[str, list[str]] | tuple | None = None,
                 scheduled: list[tuple] | tuple | None = None, future: list[str] | None = None) -> SeriesInput:
    entry = cfg.series[series_id]
    grain = entry["grain"]
    if len(periods) != len(values):
        raise InputRefused("periods and values differ in length")
    vals = tuple(_norm(v, scale, f"{series_id}[{p}]") for p, v in zip(periods, values))
    cands = tuple(m for m in entry["candidates"] if grain in cfg.methods[m]["grains"])
    combo = tuple(entry.get("combo") or ())
    mins: dict[str, int] = {}
    for m in cands:
        if m == "combo_mean":
            mins[m] = max(int(cfg.methods[c]["min_train"][grain]) for c in combo)
        elif m == "driver_ratio":
            d_entry = cfg.series[entry["driver"]]
            mins[m] = max(int(cfg.methods[m]["min_train"][grain]),
                          int(cfg.methods[d_entry["benchmark"]]["min_train"][grain]))
        else:
            mins[m] = int(cfg.methods[m]["min_train"][grain])
    if "driver_ratio" in cands and (driver is None or driver.periods != tuple(periods)):
        cands = tuple(m for m in cands if m != "driver_ratio")          # no driver on the same periods: not a candidate
    mins = {m: mins[m] for m in cands}
    horizon_reg = min(int(entry["horizon"]), int(cfg.defaults["horizon"][grain]["max"]))
    H = _cap(horizon_reg, len(vals))
    fut = tuple(future) if future is not None else (next_periods(periods[-1], grain, horizon_reg) if periods else ())
    balance = series_id in BALANCE_SERIES
    cats = sched = None
    if categories is not None:
        items = categories.items() if isinstance(categories, dict) else categories
        cats = tuple(sorted((n, tuple(_norm(v, scale, f"{series_id}.{n}") for v in vs)) for n, vs in items))
        _check_categories(vals, cats)
    if scheduled is not None:
        sched = tuple(sorted((c, int(t), _norm(a, scale, f"{series_id}.scheduled"), int(k)) for c, t, a, k in scheduled))
        for c, t, _, k in sched:
            if c not in SCHEDULED or k > t or k < 0:
                raise InputRefused(f"scheduled item {c} at {t} (known from {k}) is not a scheduled payment")
    if "cash_roll_forward" in cands and cats is None:
        cands = tuple(m for m in cands if m != "cash_roll_forward")
        mins.pop("cash_roll_forward", None)
    metric = str(entry.get("metric", ""))
    clip = "share" if "share" in metric else ("days" if "days" in metric else None)
    return SeriesInput(
        series_id=series_id, subject_key=subject_key, grain=grain, periods=tuple(periods), values=vals, scale=scale,
        future=fut, candidates=cands, min_train=tuple(sorted(mins.items())),
        simplicity=tuple(sorted((m, int(cfg.methods[m]["simplicity"])) for m in cands)), combo=combo,
        benchmark=entry["benchmark"], error_form=entry["error_form"], horizon=H,
        max_mae=str(entry["max_mae"]) if entry.get("max_mae") is not None else None, clip=clip, balance=balance,
        lags=tuple(int(x) for x in entry.get("lags") or ()), categories=cats, scheduled=sched, driver=driver,
        meta={"registry_horizon": horizon_reg, "offset": 0})


def _check_categories(vals: tuple[str, ...], cats: tuple) -> None:
    """15 §5.12 / FC-51: every period's categories add up exactly to the change in the balance (no plug, N6)."""
    names = {n for n, _ in cats}
    if "other" not in names or not names <= (SCHEDULED | PATTERNED):
        raise InputRefused(f"cash categories must include 'other' and come from the closed list, got {sorted(names)}")
    for n, vs in cats:
        if len(vs) != len(vals):
            raise InputRefused(f"category {n} has {len(vs)} periods, the balance has {len(vals)}")
    for t in range(1, len(vals)):
        if sum(Decimal(vs[t]) for _, vs in cats) != Decimal(vals[t]) - Decimal(vals[t - 1]):
            raise InputRefused(f"the cash categories do not add up to the change in period {t}; nothing is plugged")


# --- G-F3 clean inputs (before either engine runs) -------------------------------------------------------------

def input_gate(periods: list[str], values: list[str | None], tags: list[str | None], grain: str, *,
               clock_period: str | None, freshness: int = 3) -> tuple[str, dict] | None:
    """(reason, params) when G-F3 fails, else None. Order: assumption_input, missing_months, stale."""
    if any(t not in ("V", "D") for t, v in zip(tags, values) if v is not None):
        return "assumption_input", {}
    index = _month_index if grain == "month" else (_quarter_index if grain == "quarter" else None)
    missing = [p for p, v in zip(periods, values) if v is None]
    if index is not None and periods:
        idx = [index(p) for p in periods]
        if all(i is not None for i in idx):
            have = set(idx)
            for i in range(min(idx), max(idx) + 1):
                if i not in have:
                    missing.append(_label(i, grain))
    if missing:
        return "missing_months", {"missing": sorted(set(missing), key=lambda p: (index(p) if index else 0, p))}
    if grain == "month" and clock_period is not None and periods:
        c, last = _month_index(clock_period), _month_index(periods[-1])
        if c is not None and last is not None and c - last - 1 > freshness:
            return "stale", {"last": periods[-1]}
    return None


def _label(i: int, grain: str) -> str:
    return f"M{i // 12:04d}-{i % 12 + 1:02d}" if grain == "month" else f"FY{i // 4:04d}Q{i % 4 + 1}"


# --- canonical JSON (G-F9) --------------------------------------------------------------------------------------

def _no_float(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float):
        raise TypeError(f"{path} is a float; every figure is an exact decimal string (N3)")
    if isinstance(obj, dict):
        for k, v in obj.items():
            _no_float(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _no_float(v, f"{path}[{i}]")


def canonical_bytes(obj: Any) -> bytes:
    _no_float(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def first_difference(a: Any, b: Any) -> str:
    """Where two canonical serialisations first differ (byte offset and a short context), for the bug report."""
    x, y = canonical_bytes(a), canonical_bytes(b)
    if x == y:
        return "identical"
    i = next((k for k in range(min(len(x), len(y))) if x[k] != y[k]), min(len(x), len(y)))
    return f"byte {i}: A …{x[max(0, i - 60):i + 40]!r}… B …{y[max(0, i - 60):i + 40]!r}…"


def cant(inp_or_meta: SeriesInput, reason: str, params: dict | None = None) -> dict:
    """The canonical object of a series that cannot be forecast before any back-test ran (FP6)."""
    inp = inp_or_meta
    return {"series_id": inp.series_id, "subject_key": inp.subject_key, "grain": inp.grain,
            "status": "cant_forecast", "cant_reason": reason, "fix_needed": FIX[reason],
            "fix_params": {k: v for k, v in (params or {}).items()}, "method": None, "params": {}, "points": [],
            "basis_from": inp.periods[0] if inp.periods else None,
            "basis_to": inp.periods[-1] if inp.periods else None, "horizon": str(inp.horizon),
            "track": None, "nested_methods": {}, "nested": {"choices": []}, "test_origins": None,
            "backtests": {}, "replays": None, "gates": [], "change_at": None, "clips": []}
