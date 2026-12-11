"""Engine A of the forecasts: Python Decimal (build/15-FORECAST-TEAM.md §5.13).

    out = engine_py.run(series_input, cfg)      # the canonical forecast object of one series (backtest.py)

Every figure is exact: products and sums run in a Decimal context of 34 digits that traps Inexact (so nothing
is ever rounded silently), and every rounding is one explicit half-even step on exact integers (`_r`, `_div`),
made as soon as a stored state is computed (money scale 6, everything else 10). No float anywhere (N3).
The procedure is the one written at the top of backtest.py; engine_sql follows the same text on its own.
"""

from __future__ import annotations

from decimal import (ROUND_HALF_EVEN, Context, Decimal, DivisionByZero, Inexact, InvalidOperation, Overflow,
                     localcontext)
from typing import Any

from pg.prescribe.forecast import backtest as bt
from pg.prescribe.forecast.backtest import Config, SeriesInput

CTX = Context(prec=34, rounding=ROUND_HALF_EVEN, traps=[InvalidOperation, DivisionByZero, Inexact, Overflow])
ONE = Decimal(1)


# --- exact rounding -------------------------------------------------------------------------------------------

def _rhe(n: int, d: int) -> int:
    q, r = divmod(n, d)
    if 2 * r > d or (2 * r == d and q % 2 == 1):
        q += 1
    return q


def _r(x: Decimal, s: int) -> Decimal:
    n, d = x.as_integer_ratio()
    return Decimal(_rhe(n * 10 ** s, d)).scaleb(-s, CTX)


def _div(a: Decimal | int, b: Decimal | int, s: int) -> Decimal | None:
    n1, d1 = Decimal(a).as_integer_ratio()
    n2, d2 = Decimal(b).as_integer_ratio()
    num, den = n1 * d2, d1 * n2
    if den == 0:
        return None
    if den < 0:
        num, den = -num, -den
    return Decimal(_rhe(num * 10 ** s, den)).scaleb(-s, CTX)


def _s(x: Decimal | None, s: int) -> str | None:
    return None if x is None else format(_r(x, s), "f")


def _i(x: Decimal, s: int) -> int:
    n, d = x.as_integer_ratio()
    v, rest = divmod(n * 10 ** s, d)
    assert rest == 0, "not exact at this scale"
    return v


def _floor(x: Decimal) -> int:
    n, d = x.as_integer_ratio()
    return n // d


def _ceil(x: Decimal) -> int:
    n, d = x.as_integer_ratio()
    return -((-n) // d)


def _lower_median(xs: list[Decimal]) -> Decimal:
    return sorted(xs)[(len(xs) + 1) // 2 - 1]


def ranks(n: int, cfg: Config) -> tuple[int, int, int, bool]:
    """(k_lo, k_hi, k_mid, rough) of 15 §5.7 for n past errors (1-based ranks)."""
    with localcontext(CTX):
        L = Decimal(cfg.range_level)
        lo = _floor((n + 1) * (ONE - L) / 2)
        hi = _ceil((n + 1) * (ONE + L) / 2)
    if lo < 1:
        return 1, n, (n + 1) // 2, True
    return lo, min(hi, n), (n + 1) // 2, False


def winkler(low: Decimal, high: Decimal, actual: Decimal, scale: int, cfg: Config) -> Decimal:
    with localcontext(CTX):
        factor = _div(2, ONE - Decimal(cfg.range_level), 10)
        dist = (low - actual) if actual < low else ((actual - high) if actual > high else Decimal(0))
        return _r(high - low, scale) + _r(factor * dist, scale)


def break_check(errors: list[Decimal], cfg: Config) -> int | None:
    """15 §5.10: index (in `errors`) of the first of the last `recent` errors when a change is found."""
    recent, earlier_min = int(cfg.break_check["recent"]), int(cfg.break_check["earlier_min"])
    factor = Decimal(str(cfg.break_check["factor"]))
    if len(errors) < recent + earlier_min:
        return None
    last, before = errors[-recent:], errors[:-recent]
    if not (all(e > 0 for e in last) or all(e < 0 for e in last)):
        return None
    with localcontext(CTX):
        if _lower_median([abs(e) for e in last]) > factor * _lower_median([abs(e) for e in before]):
            return len(errors) - recent
    return None


# --- the methods (15 §5.2, §5.3) ------------------------------------------------------------------------------

def _grid(cfg: Config, method: str, override: dict | None) -> list[tuple[Decimal, ...]]:
    params = override or cfg.methods[method]["params"]
    names = [n for n in ("alpha", "beta", "gamma", "phi") if n in params]
    combos: list[tuple] = [()]
    for n in names:
        combos = [c + (Decimal(v),) for c in combos for v in params[n]]
    return combos, names


def _dsum(phi: Decimal, h: int) -> Decimal:
    return _r(sum((phi ** i for i in range(1, h + 1)), Decimal(0)), 10)


def _pick(sse_by_grid: list[list[int]], t: int) -> int:
    best, bi = None, 0
    for i, sse in enumerate(sse_by_grid):
        if best is None or sse[t] < best:
            best, bi = sse[t], i
    return bi


def _ses(y, V, origins, H, cfg, grid=None):
    combos, names = _grid(cfg, "ets_level", grid)
    runs = []
    for (a,) in combos:
        lv, sse = [y[0]], [0]
        for t in range(1, len(y)):
            e = y[t] - lv[-1]
            sse.append(sse[-1] + _i(e, V) ** 2)
            lv.append(_r(a * y[t] + (ONE - a) * lv[-1], V))
        runs.append((lv, sse))
    out = {}
    for o in origins:
        i = _pick([r[1] for r in runs], o - 1)
        out[o] = ({"alpha": format(combos[i][0], "f")}, [runs[i][0][o - 1]] * H)
    return out


def _holt(y, V, origins, H, cfg, grid=None):
    combos, names = _grid(cfg, "ets_trend_damped", grid)
    runs = []
    if len(y) < 2:
        return {o: None for o in origins}
    for a, beta, phi in combos:
        lv, tr, sse = [y[0]], [y[1] - y[0]], [0]
        for t in range(1, len(y)):
            fc1 = lv[-1] + phi * tr[-1]
            sse.append(sse[-1] + _i(y[t] - fc1, V + 2) ** 2)
            ln = _r(a * y[t] + (ONE - a) * fc1, V)
            tr.append(_r(beta * (ln - lv[-1]) + (ONE - beta) * phi * tr[-1], V))
            lv.append(ln)
        runs.append((lv, tr, sse))
    out = {}
    for o in origins:
        if o < 2:
            out[o] = None
            continue
        i = _pick([r[2] for r in runs], o - 1)
        a, beta, phi = combos[i]
        lv, tr = runs[i][0][o - 1], runs[i][1][o - 1]
        out[o] = ({"alpha": format(a, "f"), "beta": format(beta, "f"), "phi": format(phi, "f")},
                  [_r(lv + _dsum(phi, h) * tr, V) for h in range(1, H + 1)])
    return out


def _hw(y, V, origins, H, cfg, grid=None, start_only=False):
    combos, names = _grid(cfg, "ets_seasonal", grid)
    T = len(y)
    if T < 24:
        return {o: None for o in origins}
    l0 = _div(sum(y[0:12], Decimal(0)), 12, V)
    b0 = _div(sum(y[12:24], Decimal(0)) - sum(y[0:12], Decimal(0)), 144, V)
    s0 = [y[i] - l0 for i in range(12)]
    if start_only:
        p = {"l0": format(l0, "f"), "b0": format(b0, "f"), "s0": format(s0[0], "f")}
        return {o: (p, []) for o in origins}
    runs = []
    for a, beta, g, phi in combos:
        lv, tr, ss, sse = {11: l0}, {11: b0}, list(s0), {11: 0}
        for t in range(12, T):
            so = ss[t - 12]
            fc1 = lv[t - 1] + phi * tr[t - 1] + so
            sse[t] = sse[t - 1] + _i(y[t] - fc1, V + 2) ** 2
            ln = _r(a * (y[t] - so) + (ONE - a) * (lv[t - 1] + phi * tr[t - 1]), V)
            tr[t] = _r(beta * (ln - lv[t - 1]) + (ONE - beta) * phi * tr[t - 1], V)
            ss.append(_r(g * (y[t] - ln) + (ONE - g) * so, V))
            lv[t] = ln
        runs.append((lv, tr, ss, sse))
    out = {}
    for o in origins:
        if o < 24:
            out[o] = None
            continue
        i = _pick([r[3] for r in runs], o - 1)
        a, beta, g, phi = combos[i]
        lv, tr, ss = runs[i][0][o - 1], runs[i][1][o - 1], runs[i][2]
        fc = []
        for h in range(1, H + 1):
            k = (h + 11) // 12
            fc.append(_r(lv + _dsum(phi, h) * tr, V) + ss[o - 1 + h - 12 * k])
        out[o] = ({"alpha": format(a, "f"), "beta": format(beta, "f"), "gamma": format(g, "f"),
                   "phi": format(phi, "f")}, fc)
    return out


def _naive(y, V, origins, H, sched):
    out = {}
    for o in origins:
        base, fc, acc = y[o - 1], [], Decimal(0)
        for h in range(1, H + 1):
            acc += sched.get((o, o - 1 + h), Decimal(0))
            fc.append(base + acc)
        out[o] = ({}, fc)
    return out


def _snaive(y, origins, H, m):
    return {o: ({}, [y[o - 1 + h - m * ((h + m - 1) // m)] for h in range(1, H + 1)]) for o in origins}


def _growth(y, V, origins, H):
    out = {}
    for o in origins:
        g = _div(sum(y[o - 12:o], Decimal(0)), sum(y[o - 24:o - 12], Decimal(0)), 10)
        if g is None:
            out[o] = None
            continue
        out[o] = ({"g": format(g, "f")},
                  [_r(y[o - 1 + h - 12 * ((h + 11) // 12)] * g, V) for h in range(1, H + 1)])
    return out


def _ols(xs: list[Decimal], ys: list[Decimal]) -> tuple[Decimal, Decimal] | None:
    """(b at scale 10, raw sums) of y = a + b x; None when the x values do not vary."""
    k = len(xs)
    sx, sy = sum(xs, Decimal(0)), sum(ys, Decimal(0))
    sxx = sum((x * x for x in xs), Decimal(0))
    sxy = sum((x * yv for x, yv in zip(xs, ys)), Decimal(0))
    return _div(k * sxy - sx * sy, k * sxx - sx * sx, 10), sx, sy


def _linear(y, V, origins, H, k):
    out = {}
    for o in origins:
        xs = [Decimal(x) for x in range(k)]
        b, sx, sy = _ols(xs, y[o - k:o])
        if b is None:
            out[o] = None
            continue
        a = _div(sy - b * sx, k, 10)
        out[o] = ({"a": format(a, "f"), "b": format(b, "f")}, [_r(a + b * (k - 1 + h), V) for h in range(1, H + 1)])
    return out


def _driver(y, V, origins, H, x, dfc, lags):
    out = {}
    for o in origins:
        best = None
        for L in lags:
            if o - L < 2:
                continue
            xs, ys = [x[t - L] for t in range(L, o)], [y[t] for t in range(L, o)]
            b, sx, sy = _ols(xs, ys)
            if b is None:
                continue
            a = _div(sy - b * sx, len(xs), V)
            sse = sum(_i(yv - _r(a + b * xv, V), V) ** 2 for xv, yv in zip(xs, ys))
            if best is None or sse < best[0]:
                best = (sse, L, a, b)
        fut = dfc.get(o)
        if best is None or fut is None:
            out[o] = None
            continue
        _, L, a, b = best
        fc = []
        for h in range(1, H + 1):
            t = o - 1 + h - L
            xv = x[t] if t <= o - 1 else fut[t - o]
            fc.append(_r(a + b * xv, V))
        out[o] = ({"a": format(a, "f"), "b": format(b, "f"), "lag": str(L)}, fc)
    return out


def _crf(y, V, origins, H, cats, sched, q):
    fixed = cats.get("fixed_recurring")
    other = cats["other"]
    out = {}
    for o in origins:
        g = _div(sum(other[o - q:o], Decimal(0)), sum(other[o - 2 * q:o - q], Decimal(0)), 10)
        if g is None:
            out[o] = None
            continue
        bal, fc = y[o - 1], []
        for i in range(1, H + 1):
            t = o - 1 + i
            jm = (i + q - 1) // q
            idx = [t - q * j for j in range(jm, jm + 4)]
            flow = sched.get((o, t), Decimal(0))
            if fixed is not None:
                flow += _div(sum((fixed[u] for u in idx), Decimal(0)), 4, V)
            flow += _r(_div(sum((other[u] for u in idx), Decimal(0)), 4, V) * g, V)
            bal = bal + flow
            fc.append(bal)
        out[o] = ({"g": format(g, "f")}, fc)
    return out


def _sched_known(inp: SeriesInput, origins) -> dict:
    """(origin, period) -> sum of scheduled items known before the origin (as they stood then, FP4)."""
    out: dict = {}
    for c, t, a, k in inp.scheduled or ():
        for o in origins:
            if k <= o - 1 and t >= o:
                out[(o, t)] = out.get((o, t), Decimal(0)) + Decimal(a)
    return out


def _method(m, inp, y, origins, H, cfg, dfc, x):
    V = inp.scale
    if m == "naive":
        return _naive(y, V, origins, H, _sched_known(inp, origins) if inp.balance else {})
    if m == "seasonal_naive":
        return _snaive(y, origins, H, bt.SEASON[inp.grain])
    if m == "seasonal_naive_growth":
        return _growth(y, V, origins, H)
    if m == "ets_level":
        return _ses(y, V, origins, H, cfg)
    if m == "ets_trend_damped":
        return _holt(y, V, origins, H, cfg)
    if m == "ets_seasonal":
        return _hw(y, V, origins, H, cfg)
    if m == "linear_trend":
        return _linear(y, V, origins, H, int(cfg.methods[m]["params"]["k"][inp.grain]))
    if m == "driver_ratio":
        return _driver(y, V, origins, H, x, dfc, inp.lags)
    if m == "cash_roll_forward":
        cats = {n: [Decimal(v) for v in vs] for n, vs in inp.categories}
        return _crf(y, V, origins, H, cats, _sched_known(inp, origins), bt.QUARTER_LEN[inp.grain])
    raise ValueError(m)


def method_forecasts(method: str, values: list[str], horizon: int, scale: int, grain: str, cfg: Config, *,
                     grid: dict | None = None, start_only: bool = False) -> dict:
    """One method fitted on every value given, forecasting `horizon` periods (for hand-worked checks)."""
    with localcontext(CTX):
        y = [Decimal(v) for v in values]
        o = len(y)
        if method == "ets_level":
            got = _ses(y, scale, [o], horizon, cfg, grid)
        elif method == "ets_trend_damped":
            got = _holt(y, scale, [o], horizon, cfg, grid)
        elif method == "ets_seasonal":
            got = _hw(y, scale, [o], horizon, cfg, grid, start_only)
        elif method == "naive":
            got = _naive(y, scale, [o], horizon, {})
        elif method == "seasonal_naive":
            got = _snaive(y, [o], horizon, bt.SEASON[grain])
        elif method == "seasonal_naive_growth":
            got = _growth(y, scale, [o], horizon)
        elif method == "linear_trend":
            got = _linear(y, scale, [o], horizon, int(cfg.methods[method]["params"]["k"][grain]))
        else:
            raise ValueError(method)
        params, fc = got[o]
        return {"params": params, "forecasts": [format(f, "f") for f in fc]}


# --- selection (15 §5.6) --------------------------------------------------------------------------------------

def choose(cands: list[dict], benchmark: str, cfg: Config, grain: str = "month") -> dict:
    """Steps 1-6 of the selection rule on measured candidates {method, simplicity, avg_mae, is1, held, tested}."""
    with localcontext(CTX):
        warm = cfg.warm_up(grain)
        floor = Decimal(cfg.gate_param("G-F4", "floor"))
        screen = ONE + Decimal(str(cfg.selection["interval_screen"]))
        band = ONE + Decimal(str(cfg.selection["parsimony_band"]))
        dec = lambda v: None if v is None else Decimal(v)     # noqa: E731
        dropped: dict[str, str] = {}
        left = []
        for c in cands:
            held, tested = int(c["held"]), int(c["tested"])
            if tested >= warm and Decimal(held) < floor * tested:
                dropped[c["method"]] = "2"
            else:
                left.append(c)
        bench = next((dec(c["is1"]) for c in cands if c["method"] == benchmark), None)
        if bench is not None:
            keep = []
            for c in left:
                if c["is1"] is not None and dec(c["is1"]) > screen * bench:
                    dropped[c["method"]] = "3"
                else:
                    keep.append(c)
            left = keep
        scored = [c for c in left if c["avg_mae"] is not None]
        for c in left:
            if c["avg_mae"] is None:
                dropped[c["method"]] = "4"
        in_band = []
        if scored:
            mn = min(dec(c["avg_mae"]) for c in scored)
            for c in scored:
                if dec(c["avg_mae"]) <= band * mn:
                    in_band.append(c)
                else:
                    dropped[c["method"]] = "4"
        scores = [dec(c["is1"]) for c in in_band if c["is1"] is not None]
        final = []
        best = min(scores) if scores else None
        for c in in_band:
            if best is not None and c["is1"] is not None and dec(c["is1"]) > screen * best:
                dropped[c["method"]] = "5"
            else:
                final.append(c)
        final.sort(key=lambda c: (int(c["simplicity"]), c["is1"] is None, dec(c["is1"]) or Decimal(0), c["method"]))
        return {"winner": final[0]["method"] if final else None, "dropped": dropped,
                "in_band": sorted(c["method"] for c in final)}


# --- the back-test (15 §5.4-§5.9) -----------------------------------------------------------------------------

def run(inp: SeriesInput, cfg: Config) -> dict:
    return _run(inp, cfg)[0]


def _run(inp: SeriesInput, cfg: Config, refit: bool = False) -> tuple[dict, dict]:
    with localcontext(CTX):
        return _run_ctx(inp, cfg, refit)


def _driver_forecasts(inp: SeriesInput, cfg: Config) -> tuple[dict, list]:
    if inp.driver is None:
        return {}, []
    out, inner = _run(inp.driver, cfg)
    x = [Decimal(v) for v in inp.driver.values]
    if out["status"] != "forecast":
        return {}, x
    F, choices, bench = inner["F"], inner["choices"], inp.driver.benchmark
    T = inp.driver.T
    dfc = {}
    for o in range(1, T + 1):
        m = inner["final"] if o == T else choices.get(o, bench)
        got = F.get(m, {}).get(o)
        if got is not None:
            dfc[o] = got[1]
    return dfc, x


def _run_ctx(inp: SeriesInput, cfg: Config, refit: bool) -> tuple[dict, dict]:
    T, H, V, grain = inp.T, inp.horizon, inp.scale, inp.grain
    tmin, tmax = int(cfg.backtest["test_origins"]["min"][grain]), int(cfg.backtest["test_origins"]["max"][grain])
    rmax = int(cfg.backtest["replay_origins"]["max"][grain])
    warm = cfg.warm_up(grain)
    y = [Decimal(v) for v in inp.values]
    gates: list[dict] = []

    # G-F1: some candidate leaves enough test origins
    count_ok = [m for m in inp.candidates if T - inp.mt(m) >= tmin]
    if not count_ok or H < 1:
        need = min(inp.mt(m) for m in inp.candidates) + tmin if inp.candidates else tmin
        return bt.cant(inp, "short_history", {"needed": str(need), "have": str(T)}) | {"gates": [
            {"gate": "G-F1", "result": "fail"}]}, {}
    gates.append({"gate": "G-F1", "result": "pass"})
    # G-F7: not patchy
    zeros = sum(1 for v in y if v == 0)
    if Decimal(zeros) > Decimal(cfg.gate_param("G-F7", "zero_share_max")) * T:
        return bt.cant(inp, "patchy", {"zero_periods": str(zeros), "periods": str(T)}) | {
            "gates": gates + [{"gate": "G-F7", "result": "fail"}]}, {}
    gates.append({"gate": "G-F7", "result": "pass"})

    dfc, x = _driver_forecasts(inp, cfg)
    F: dict[str, dict] = {}
    order = [m for m in inp.candidates if m != "combo_mean"]
    for m in order:
        F[m] = _method(m, inp, y, list(range(inp.mt(m), T + 1)), H, cfg, dfc, x)
    if "combo_mean" in inp.candidates:
        comps = {c: (F[c] if c in F else _method(c, inp, y, list(range(inp.mt("combo_mean"), T + 1)), H, cfg, dfc, x))
                 for c in inp.combo}
        F["combo_mean"] = {}
        for o in range(inp.mt("combo_mean"), T + 1):
            parts = [comps[c].get(o) for c in inp.combo]
            F["combo_mean"][o] = None if any(p is None for p in parts) else (
                {}, [_div(sum((p[1][h] for p in parts), Decimal(0)), 3, V) for h in range(H)])

    # errors: d (series unit, for misses) and e (the registry's error form, scale 10, for ranges)
    E: dict[str, dict] = {}
    defined: dict[str, bool] = {}
    for m in inp.candidates:
        E[m], ok = {}, all(F[m].get(o) is not None for o in range(inp.mt(m), T + 1))
        for o in range(inp.mt(m), T):
            if F[m].get(o) is None:
                continue
            for h in range(1, H + 1):
                if o + h - 1 > T - 1:
                    break
                f = F[m][o][1][h - 1]
                a = y[o + h - 1]
                d = a - f
                e = _r(d, 10) if inp.error_form == "additive" else _div(d, f, 10)
                if e is None:
                    ok = False
                E[m][(o, h)] = (f, a, d, e)
        defined[m] = ok
    eligible = [m for m in count_ok if defined[m]]
    if not eligible:
        need = min(inp.mt(m) for m in inp.candidates) + tmin
        return bt.cant(inp, "short_history", {"needed": str(need), "have": str(T)}) | {
            "gates": [{"gate": "G-F1", "result": "fail"}]}, {}
    o_start = max(inp.mt(m) for m in eligible)
    TO = list(range(max(o_start, T - tmax), T))

    # pools, ranges and sequential checks
    by_mh: dict = {}
    for m in eligible:
        for (o, h), row in sorted(E[m].items()):
            by_mh.setdefault((m, h), []).append((o, row[3]))

    def rng(m, j, h):
        f = F[m][j][1][h - 1]
        pool = [e for o, e in by_mh.get((m, h), []) if o + h - 1 <= j - 1][-tmax:]
        n = len(pool)
        if n == 0:
            return None
        lo, hi, mid, rough = ranks(n, cfg)
        pool.sort()
        ap = (lambda e: _r(f + e, V)) if inp.error_form == "additive" else (lambda e: _r(f * (ONE + e), V))
        return ap(pool[lo - 1]), ap(pool[mid - 1]), ap(pool[hi - 1]), rough, n

    checks: dict = {}
    for m in eligible:
        for (o, h), (f, a, d, e) in E[m].items():
            r = rng(m, o, h)
            if r is not None and r[4] >= warm:
                checks[(m, o, h)] = (r[0] <= a <= r[2], winkler(r[0], r[2], a, V, cfg))

    evals = [h for h in cfg.selection["evaluate_horizons"][grain] if h <= H]

    def measures(m, J):
        hc = [checks[(m, o, 1)] for o in TO if o <= J - 1 and (m, o, 1) in checks]
        held, tested = sum(1 for c in hc if c[0]), len(hc)
        is1 = _div(sum((c[1] for c in hc), Decimal(0)), tested, 10) if tested else None
        maes = []
        for h in evals:
            ds = [abs(E[m][(o, h)][2]) for o in TO if o + h - 1 <= J - 1]
            if ds:
                maes.append(_div(sum(ds, Decimal(0)), len(ds), 10))
        avg = _div(sum(maes, Decimal(0)), len(maes), 10) if maes else None
        return {"method": m, "simplicity": inp.simp(m), "avg_mae": _s(avg, 10), "is1": _s(is1, 10),
                "held": str(held), "tested": str(tested)}

    min_sel = int(cfg.selection["nested"]["min_select_tests"][grain])
    choices: dict[int, str] = {}
    for j in TO:
        if sum(1 for o in TO if o <= j - 1) >= min_sel:
            w = choose([measures(m, j) for m in eligible], inp.benchmark, cfg, grain)["winner"]
            if w is not None:
                choices[j] = w
    final_sel = choose([measures(m, T) for m in eligible], inp.benchmark, cfg, grain)
    m_final = final_sel["winner"]

    # the nested track record (whole procedure)
    by_h = {}
    for h in range(1, H + 1):
        cs = [checks[(m, j, h)] for j, m in choices.items() if (m, j, h) in checks]
        by_h[str(h)] = [str(sum(1 for c in cs if c[0])), str(len(cs))]
    nd = [E[m][(j, 1)] for j, m in sorted(choices.items())]
    ws = [checks[(m, j, 1)][1] for j, m in choices.items() if (m, j, 1) in checks]
    sum_d = sum((abs(r[2]) for r in nd), Decimal(0))
    sum_a = sum((abs(r[1]) for r in nd), Decimal(0))
    sp = bt.SEASON.get(grain, 12) if inp.benchmark == "seasonal_naive" else 1
    deltas = [abs(y[t] - y[t - sp]) for t in range(sp, T)]
    sum_delta = sum(deltas, Decimal(0))
    track = {
        "by_h": by_h, "h1_held": by_h["1"][0], "h1_tested": by_h["1"][1],
        "far_held": by_h[str(H)][0], "far_tested": by_h[str(H)][1],
        "typical_miss": _s(_div(sum_d, len(nd), 10), 10) if nd else None,
        "miss_share": _s(_div(sum_d, sum_a, 10), 10) if nd else None,
        "bias": _s(_lower_median([r[2] for r in nd]), 10) if nd else None,
        "mase": _s(_div(sum_d * len(deltas), len(nd) * sum_delta, 10), 10) if nd and sum_delta else None,
        "interval_score": _s(_div(sum(ws, Decimal(0)), len(ws), 10), 10) if ws else None,
    }
    nested_methods: dict[str, str] = {}
    for m in choices.values():
        nested_methods[m] = str(int(nested_methods.get(m, "0")) + 1)

    # the comparison table (flatters the winner; shown as such) and the detail of every back-test
    backtests = {}
    for m in inp.candidates:
        el = m in eligible
        det = []
        for (o, h), (f, a, d, e) in sorted(E[m].items()):
            c = checks.get((m, o, h))
            det.append({"origin": str(o), "h": str(h), "forecast": _s(f, V), "actual": _s(a, V),
                        "error": _s(e, 10), "inside": None if c is None else c[0]})
        row = {"method": m, "eligible": el, "chosen": m == m_final, "min_train": str(inp.mt(m)),
               "simplicity": str(inp.simp(m)), "detail": det, "origins": str(len(TO) if el else max(0, T - inp.mt(m))),
               "in_band": m in final_sel["in_band"], "dropped_at": final_sel["dropped"].get(m),
               "held_by_h": {}, "tests_by_h": {}, "mase": None, "miss_share": None, "typical_miss": None,
               "interval_score": None}
        if el:
            ms = measures(m, T)
            for h in range(1, H + 1):
                cs = [checks[(m, o, h)] for o in TO if (m, o, h) in checks]
                row["held_by_h"][str(h)] = [str(sum(1 for c in cs if c[0])), str(len(cs))]
                row["tests_by_h"][str(h)] = str(sum(1 for o in TO if o + h - 1 <= T - 1))
            d1 = [E[m][(o, 1)] for o in TO]
            row["typical_miss"] = _s(_div(sum((abs(r[2]) for r in d1), Decimal(0)), len(d1), 10), 10)
            sa1 = sum((abs(r[1]) for r in d1), Decimal(0))
            row["miss_share"] = _s(_div(sum((abs(r[2]) for r in d1), Decimal(0)), sa1, 10), 10) if sa1 else None
            row["interval_score"] = ms["is1"]
            if ms["avg_mae"] is not None and sum_delta:
                row["mase"] = _s(_div(Decimal(ms["avg_mae"]) * len(deltas), sum_delta, 10), 10)
        backtests[m] = row

    base = {"series_id": inp.series_id, "subject_key": inp.subject_key, "grain": grain, "horizon": str(H),
            "basis_from": inp.periods[0], "basis_to": inp.periods[-1], "track": track,
            "nested_methods": nested_methods,
            "nested": {"choices": [{"origin": str(j), "method": m} for j, m in sorted(choices.items())]},
            "test_origins": {"from": inp.periods[TO[0]], "to": inp.periods[TO[-1]], "count": str(len(TO))},
            "backtests": backtests, "change_at": None, "clips": [], "replays": None, "points": [],
            "method": None, "params": {}, "cant_reason": None, "fix_needed": None, "fix_params": {}}
    inner = {"F": F, "choices": choices, "final": m_final}

    def fail(gate, reason, params=None):
        return base | {"status": "cant_forecast", "cant_reason": reason, "fix_needed": bt.FIX[reason],
                       "fix_params": params or {}, "gates": gates + [{"gate": gate, "result": "fail"}]}, inner

    if m_final is None:
        return fail("G-F4", "range_missed")
    # G-F6: the change check on the chosen method's one-step errors
    if not refit:
        errs = [E[m_final][(o, 1)][3] for o in TO]
        at = break_check(errs, cfg)
        if at is not None:
            c = TO[at]
            sub_out, sub_inner = _run_ctx(inp.sliced(c), cfg, True)
            label = inp.periods[c]
            if sub_out["status"] == "cant_forecast" and sub_out["cant_reason"] in ("short_history", "few_tests"):
                base["change_at"] = label
                return fail("G-F6", "changed_recently", {"change_at": label})
            sub_out["change_at"] = label
            sub_out["gates"] = gates + [{"gate": "G-F6", "result": "refit"}] + sub_out["gates"][2:]
            return sub_out, sub_inner
    gates.append({"gate": "G-F6", "result": "pass"})
    if int(track["h1_tested"]) < int(cfg.backtest["min_tests_h1"][grain]):
        return fail("G-F2", "few_tests", {"checks": track["h1_tested"]})
    gates.append({"gate": "G-F2", "result": "pass"})
    held, tested = int(track["h1_held"]), int(track["h1_tested"])
    if tested >= warm and Decimal(held) < Decimal(cfg.gate_param("G-F4", "floor")) * tested:
        return fail("G-F4", "range_missed", {"held": str(held), "tested": str(tested)})
    gates.append({"gate": "G-F4", "result": "pass"})
    if inp.max_mae is not None:
        ok = track["typical_miss"] is not None and Decimal(track["typical_miss"]) <= Decimal(inp.max_mae)
    else:
        ok = track["miss_share"] is not None and Decimal(track["miss_share"]) <= Decimal(
            cfg.gate_param("G-F5", "miss_share_max"))
    if not ok:
        return fail("G-F5", "misses_too_big")
    gates.append({"gate": "G-F5", "result": "pass"})

    # today's forecast with its ranges (15 §5.7)
    points, clips = [], []
    rough_share = Decimal(cfg.rough_share)
    for h in range(1, H + 1):
        lo, mid, hi, rough, _ = rng(m_final, T, h)
        hh, ht = int(by_h[str(h)][0]), int(by_h[str(h)][1])
        rough = rough or ht < cfg.rough_checks or Decimal(hh) < rough_share * ht
        period = inp.future[h - 1]
        vals = {"low": lo, "middle": mid, "high": hi}
        for k, v in vals.items():
            if inp.clip in ("share", "days") and v < 0:
                vals[k] = Decimal(0)
                clips.append(f"{period}:{k}")
            if inp.clip == "share" and v > 1:
                vals[k] = ONE
                clips.append(f"{period}:{k}")
        points.append({"period": period, "low": _s(vals["low"], V), "middle": _s(vals["middle"], V),
                       "high": _s(vals["high"], V), "rough": rough})

    # error replays (15 §5.8) for the window W = the horizon
    W = H
    hi_o = T - W
    lo_o = max(inp.mt(m_final), hi_o - rmax + 1)
    rows = list(range(lo_o, hi_o + 1))
    fT = F[m_final][T][1]
    errors, paths, totals, lows = [], [], [], []
    for r in rows:
        es = [E[m_final][(r, h)][3] for h in range(1, W + 1)]
        ap = [(_r(fT[h] + es[h], V) if inp.error_form == "additive" else _r(fT[h] * (ONE + es[h]), V))
              for h in range(W)]
        errors.append([_s(e, 10) for e in es])
        paths.append([_s(p, V) for p in ap])
        totals.append(sum(ap, Decimal(0)))
        lows.append(min(ap))

    def stats(vs):
        if not vs:
            return None
        lo, hi, mid, rough = ranks(len(vs), cfg)
        s = sorted(vs)
        return {"low": _s(s[lo - 1], V), "middle": _s(s[mid - 1], V), "high": _s(s[hi - 1], V), "rough": rough}

    replays = {"window": str(W), "count": str(len(rows)), "windows": str((len(rows) + W - 1) // W),
               "origins": [str(r) for r in rows], "errors": errors, "paths": paths,
               "totals": [_s(t, V) for t in totals], "lowest_points": [_s(v, V) for v in lows],
               "total": stats(totals), "lowest": stats(lows)}
    return base | {"status": "forecast", "method": m_final, "params": F[m_final][T][0], "points": points,
                   "clips": clips, "replays": replays, "gates": gates}, inner
