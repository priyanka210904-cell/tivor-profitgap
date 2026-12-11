"""Sub-step 10c-1 compute: the two forecast engines (build/15-FORECAST-TEAM.md §5, §10.2; 04 step 10c).

Synthetic data only (CLAUDE.md S6): every series below is made by integer arithmetic in this file.

What is proved here (chapter-15 test ids where one applies):
- FC-03 / G-F9: engine A (Python Decimal) and engine B (DuckDB SQL) give byte-equal canonical JSON on trend,
  seasonal, flat, noisy and level-shift series, an additive ratio series, a days series, a driver series and a
  weekly cash roll-forward series.
- FC-04 / P10c-1: a one-byte difference between the engines stops compute; nothing is written.
- FC-05, FC-06: method maths by hand, in both engines; equal fits go to the earlier grid value.
- FC-07, FC-09: no peeking; a later value or a later-known scheduled item never changes an earlier origin.
- FC-08, FC-52: test origins, tests per horizon, nested checks, replay origins and independent windows.
- FC-10, FC-11, FC-45, FC-46, FC-47, FC-48: order statistics, totals from replays, the nested record, the
  selection rule, the combination candidate, the interval score.
- FC-12, FC-13, FC-14, FC-17, FC-18: can't-forecast gates with their reasons and the fix needed.
- Every figure is an exact decimal string; no float anywhere.
"""

from __future__ import annotations

import copy
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from pg.prescribe.forecast import backtest as bt
from pg.prescribe.forecast import engine_py, engine_sql
from tests.registry_copy import registry_gap

CFG = bt.load_config()
NUM = re.compile(r"^-?\d+(\.\d+)?$")


# --- synthetic series (integers only) --------------------------------------------------------------------------

def months(n: int, start: str = "M2021-01") -> list[str]:
    y, m = int(start[1:5]), int(start[6:8])
    out = []
    for _ in range(n):
        out.append(f"M{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def money(units: list[int]) -> list[str]:
    """Whole currency units → money strings at scale 6."""
    return [f"{u}.000000" for u in units]


def ratio(tenk: list[int]) -> list[str]:
    """Values in ten-thousandths → ratio strings at scale 10."""
    out = []
    for v in tenk:
        sign = "-" if v < 0 else ""
        v = abs(v)
        out.append(f"{sign}{v // 10000}.{v % 10000:04d}000000")
    return out


def lcg(n: int, seed: int, spread: int) -> list[int]:
    out, x = [], seed
    for _ in range(n):
        x = (x * 1103515245 + 12345) % 2147483648
        out.append(x % (2 * spread + 1) - spread)
    return out


PATTERN = [-12, -8, -3, 0, 4, 9, 12, 10, 5, 0, -6, -11]


def trend(n=36):
    return [1000000 + 25000 * t + w for t, w in enumerate(lcg(n, 3, 9000))]


def seasonal(n=36):
    return [1000000 + 8000 * t + PATTERN[t % 12] * 15000 + w for t, w in enumerate(lcg(n, 5, 6000))]


def flat(n=36):
    return [500000] * n


def noisy(n=36):
    return [900000 + w for w in lcg(n, 11, 250000)]


def shift(n=36, at=24):
    return [(800000 if t < at else 1250000) + w for t, w in enumerate(lcg(n, 7, 15000))]


def revenue_input(units: list[int], series_id: str = "fc_revenue_m", **kw) -> bt.SeriesInput:
    return bt.series_input(series_id, months(len(units)), money(units), 6, CFG, **kw)


def margin_input(n: int = 36) -> bt.SeriesInput:
    vals = [720 - 2 * t + w for t, w in enumerate(lcg(n, 13, 9))]          # 7.2% drifting down, ten-thousandths
    return bt.series_input("fc_margin_pct_m", months(n), ratio(vals), 10, CFG)


def days_input(n: int = 36) -> bt.SeriesInput:
    vals = [(40 + t // 3 + w) * 10000 for t, w in enumerate(lcg(n, 17, 3))]
    return bt.series_input("fc_party_days_to_pay_m[*]", months(n), ratio(vals), 10, CFG, subject_key="party:PK-0001")


def collections_input(n: int = 36) -> bt.SeriesInput:
    rev = seasonal(n)
    col = [rev[0] * 9 // 10] + [rev[t - 1] * 9 // 10 + w for t, w in zip(range(1, n), lcg(n - 1, 19, 4000))]
    driver = revenue_input(rev)
    return bt.series_input("fc_collections_m", months(n), money(col), 6, CFG, driver=driver)


def cash_input(n: int = 156, *, plant: bool = False) -> bt.SeriesInput:
    """Weekly money available with categories that add up exactly to each week's change (no plug)."""
    periods = [f"wk{t:03d}" for t in range(n)]
    other = [20000 + (t % 13) * 1500 + w for t, w in enumerate(lcg(n, 23, 6000))]
    fixed = [-(30000 if t % 4 == 0 else 2000) for t in range(n)]
    loans = [-(15000 if t % 13 == 6 else 0) for t in range(n)]
    bal = [4000000]
    for t in range(1, n):
        bal.append(bal[-1] + other[t] + fixed[t] + loans[t])
    cats = {"other": money([0] + other[1:]), "fixed_recurring": money([0] + fixed[1:]),
            "loan_payments": money([0] + loans[1:])}
    sched = [("loan_payments", t, f"{loans[t]}.000000", max(0, t - 26)) for t in range(1, n) if loans[t]]
    sched += [("loan_payments", n - 1 + h, "-15000.000000", n - 20) for h in (7,)]           # future, known
    if plant:   # a one-off known only from period n-3 on, payable in period n-2 (inside the history)
        sched.append(("known_events", n - 2, "-90000.000000", n - 3))
        cats["known_events"] = money([0] * n)
    return bt.series_input("fc_cash_available_w", periods, money(bal), 6, CFG, categories=cats, scheduled=sched,
                           future=[f"wk{t:03d}" for t in range(n, n + 13)])


def run_both(inp: bt.SeriesInput) -> tuple[dict, dict]:
    return engine_py.run(inp, CFG), engine_sql.run(inp, CFG)


def leaves(obj, path="$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from leaves(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from leaves(v, f"{path}[{i}]")
    else:
        yield path, obj


# --- 1. the two engines agree byte for byte (FC-03, G-F9) ------------------------------------------------------

SERIES = {
    "trend": lambda: revenue_input(trend()),
    "seasonal": lambda: revenue_input(seasonal()),
    "flat": lambda: revenue_input(flat()),
    "noisy": lambda: revenue_input(noisy()),
    "level_shift": lambda: revenue_input(shift()),
    "margin_additive": margin_input,
    "days_to_pay": days_input,
    "driver_ratio": collections_input,
    "cash_roll_forward": cash_input,
}


@pytest.mark.parametrize("name", sorted(SERIES))
def test_fc03_engines_are_byte_equal(name: str) -> None:
    a, b = run_both(SERIES[name]())
    assert bt.canonical_bytes(a) == bt.canonical_bytes(b), bt.first_difference(a, b)


@pytest.mark.parametrize("name", ["seasonal", "margin_additive", "cash_roll_forward"])
def test_every_figure_is_an_exact_decimal_string(name: str) -> None:
    out = engine_py.run(SERIES[name](), CFG)
    assert out["status"] == "forecast", out.get("cant_reason")
    for path, v in leaves(out):
        assert not isinstance(v, float), path
        assert v is None or isinstance(v, (str, bool)), f"{path} is {type(v).__name__}"
    for p in out["points"]:
        for k in ("low", "middle", "high"):
            assert NUM.match(p[k]), (p, k)
        assert Decimal(p["low"]) <= Decimal(p["middle"]) <= Decimal(p["high"])


# --- 2. method maths by hand (FC-05, FC-06) --------------------------------------------------------------------

def hand(method: str, values: list[str], horizon: int, scale: int, grain: str = "month", **kw) -> list[dict]:
    """The same method through both engines: [{params, forecasts}] from engine A and engine B."""
    return [eng.method_forecasts(method, values, horizon, scale, grain, CFG, **kw) for eng in (engine_py, engine_sql)]


def test_fc05_naive_and_seasonal_naive() -> None:
    vals = money(list(range(100, 126)))                                  # 26 months: 100 … 125
    for got in hand("naive", vals, 3, 6):
        assert got["forecasts"] == ["125.000000"] * 3
    for got in hand("seasonal_naive", vals, 13, 6):
        assert got["forecasts"][:12] == money(list(range(114, 126)))     # the same month last year
        assert got["forecasts"][12] == "114.000000"                       # k = ceil(13/12) = 2 → y(T+13-24)


def test_fc05_growth_factor_at_scale_ten() -> None:
    vals = money([100] * 12 + [110] * 12)                                 # g = 1320 / 1200 = 1.1
    for got in hand("seasonal_naive_growth", vals, 2, 6):
        assert got["params"] == {"g": "1.1000000000"}
        assert got["forecasts"] == ["121.000000", "121.000000"]


def test_fc05_simple_smoothing_one_step_written_out() -> None:
    vals = money([10, 20])                                               # only alpha matters
    for got in hand("ets_level", vals, 1, 6, grid={"alpha": ["0.5"]}):
        assert got["forecasts"] == ["15.000000"]                          # l(2) = .5*20 + .5*10


def test_fc05_damped_holt_one_recursion_step() -> None:
    # l(1) = 10, b(1) = 20 - 10 = 10; t = 2 (y = 20): l = .5*20 + .5*(10 + .9*10) = 19.5, b = .1*9.5 + .81*10 = 9.05
    # t = 3 (y = 25): l = 12.5 + .5*(19.5 + .9*9.05) = 26.3225, b = .1*6.8225 + .81*9.05 = 8.01275
    # h = 1: 26.3225 + .9*8.01275 = 33.533975; h = 2: 26.3225 + 1.71*8.01275 = 40.0243025 -> 40.024302 (half-even)
    vals = money([10, 20, 25])
    for got in hand("ets_trend_damped", vals, 2, 6, grid={"alpha": ["0.5"], "beta": ["0.1"], "phi": ["0.9"]}):
        assert got["forecasts"] == ["33.533975", "40.024302"]


def test_fc05_holt_winters_start_values() -> None:
    vals = money([10 + (i % 12) for i in range(12)] + [22 + (i % 12) for i in range(12)])   # mean 15.5 then 27.5
    for got in hand("ets_seasonal", vals, 1, 6, grid={"alpha": ["0.1"], "beta": ["0.05"], "gamma": ["0.05"],
                                                       "phi": ["0.8"]}, start_only=True):
        assert got["params"]["l0"] == "15.500000"
        assert got["params"]["b0"] == "1.000000"                         # (27.5 - 15.5) / 12
        assert got["params"]["s0"] == "-5.500000"                        # y(1) - l0


def test_fc05_least_squares_slope() -> None:
    vals = money([5 + 3 * x for x in range(12)])                         # exactly y = 5 + 3x
    for got in hand("linear_trend", vals, 2, 6):
        assert got["params"] == {"a": "5.0000000000", "b": "3.0000000000"}
        assert got["forecasts"] == ["41.000000", "44.000000"]


def test_fc06_equal_fits_take_the_earlier_grid_value() -> None:
    for got in hand("ets_level", money([7] * 14), 1, 6):                 # every alpha fits a flat series perfectly
        assert got["params"] == {"alpha": "0.1"}


# --- 3. no peeking (FC-07, FC-09) -------------------------------------------------------------------------------

def _detail(out: dict) -> dict:
    return {(m, d["origin"], d["h"]): d for m, b in out["backtests"].items() for d in b["detail"]}


def test_fc07_a_later_value_never_reaches_an_earlier_origin() -> None:
    base = seasonal()
    later = list(base)
    later[-1] += 400000                                                   # only the last period changes
    a, b = engine_py.run(revenue_input(base), CFG), engine_py.run(revenue_input(later), CFG)
    da, db = _detail(a), _detail(b)
    last = len(base) - 1
    for key, row in da.items():
        _, origin, h = key
        target = int(origin) + int(h) - 1
        if target < last:
            assert db[key] == row, key                                    # forecast, error and range verdict
        assert db[key]["forecast"] == row["forecast"]                     # the forecast itself never moves
    assert a["nested"]["choices"] == b["nested"]["choices"]               # every nested choice was made earlier


def test_fc07_a_fact_known_after_the_origin_is_not_used_there() -> None:
    a, b = engine_py.run(cash_input(), CFG), engine_py.run(cash_input(plant=True), CFG)
    da, db = _detail(a), _detail(b)
    known_from = 156 - 3
    same = [k for k in da if int(k[1]) <= known_from]
    assert same and all(db[k]["forecast"] == da[k]["forecast"] for k in same)
    assert any(db[k]["forecast"] != da[k]["forecast"] for k in db if int(k[1]) > known_from)


# --- 4. counting (FC-08, FC-52) and the nested record (FC-45) ---------------------------------------------------

def test_fc52_test_and_replay_origins_monthly_sales() -> None:
    out = engine_py.run(revenue_input(seasonal()), CFG)
    assert out["test_origins"]["count"] == "12"                          # o_start = 24: two candidates need 24
    held = out["backtests"][out["method"]]["held_by_h"]
    assert int(held["1"][1]) <= 12 and int(held["6"][1]) <= 7           # never more checks than tests
    tests = out["backtests"][out["method"]]["tests_by_h"]
    assert tests["1"] == "12" and tests["6"] == "7"
    mt = int(out["backtests"][out["method"]]["min_train"])
    replays = 36 - 6 - max(mt, 36 - 6 - 24 + 1) + 1                     # o + W - 1 <= T - 1, most recent 24
    assert out["replays"]["count"] == str(replays)
    assert out["replays"]["windows"] == str(-(-replays // 6))
    assert out["track"]["h1_tested"] == "6"                              # nested from the 7th test origin


def test_fc52_margin_days_and_cash_counts() -> None:
    m = engine_py.run(margin_input(), CFG)
    assert (m["test_origins"]["count"], m["track"]["h1_tested"]) == ("24", "18")
    assert (m["replays"]["count"], m["replays"]["windows"]) == ("19", "4")
    d = engine_py.run(days_input(), CFG)
    assert (d["replays"]["count"], d["replays"]["windows"]) == ("22", "8")
    c = engine_py.run(cash_input(), CFG)
    assert (c["test_origins"]["count"], c["track"]["h1_tested"]) == ("52", "46")
    assert (c["replays"]["count"], c["replays"]["windows"]) == ("52", "4")


def test_fc45_track_record_is_the_nested_score() -> None:
    out = engine_py.run(margin_input(), CFG)
    choices = out["nested"]["choices"]
    assert sum(int(v) for v in out["nested_methods"].values()) == len(choices)
    detail = _detail(out)
    # recount from the method chosen AT each origin (with only earlier tests), never the final winner's checks
    verdicts = [detail[(c["method"], c["origin"], "1")]["inside"] for c in choices]
    held, tested = sum(v is True for v in verdicts), sum(v is not None for v in verdicts)
    assert out["track"]["by_h"]["1"] == [str(held), str(tested)] == [out["track"]["h1_held"], out["track"]["h1_tested"]]


# --- 5. ranges, totals, selection, combination, interval score (FC-10, FC-11, FC-46, FC-47, FC-48) --------------

@pytest.mark.parametrize("n,lo,hi,rough", [(12, 1, 12, False), (19, 2, 18, False), (24, 2, 23, False),
                                           (8, 1, 8, True), (9, 1, 9, False)])
def test_fc10_order_statistics(n: int, lo: int, hi: int, rough: bool) -> None:
    assert engine_py.ranks(n, CFG) == (lo, hi, (n + 1) // 2, rough)


def test_fc11_totals_come_from_the_replays_not_from_adding_ends() -> None:
    out = engine_py.run(revenue_input(seasonal()), CFG)
    totals = sorted(Decimal(t) for t in out["replays"]["totals"])
    assert out["replays"]["total"]["low"] == str(totals[0]) and out["replays"]["total"]["high"] == str(totals[-1])
    assert out["replays"]["total"]["rough"] is True                       # 7 replays < 9
    ends = sum(Decimal(p["low"]) for p in out["points"])
    assert Decimal(out["replays"]["total"]["low"]) != ends


def _cand(mid: str, simplicity: int, mae: str, is1: str, held=("10", "10")) -> dict:
    return {"method": mid, "simplicity": simplicity, "avg_mae": mae, "is1": is1, "held": held[0], "tested": held[1]}


def test_fc46_parsimony_band_and_range_screen() -> None:
    bench = _cand("naive", 1, "5.0000000000", "10.0000000000")
    simple, better = _cand("ets_level", 4, "1.0800000000", "8.0000000000"), _cand("ets_seasonal", 6, "1.0000000000", "8.0000000000")
    assert engine_py.choose([bench, simple, better], "naive", CFG)["winner"] == "ets_level"
    far = _cand("ets_level", 4, "1.1200000000", "8.0000000000")
    assert engine_py.choose([bench, far, better], "naive", CFG)["winner"] == "ets_seasonal"
    wide = _cand("ets_level", 4, "1.0500000000", "8.8800000000")           # 11% worse range score inside the band
    assert engine_py.choose([bench, wide, better], "naive", CFG)["winner"] == "ets_seasonal"
    missed = _cand("ets_seasonal", 6, "1.0000000000", "8.0000000000", held=("5", "10"))   # held < 6 in 10
    assert engine_py.choose([bench, missed], "naive", CFG)["dropped"]["ets_seasonal"] == "2"


def test_fc47_combination_is_the_mean_of_its_components() -> None:
    out = engine_py.run(revenue_input(seasonal()), CFG)
    comps = CFG.series["fc_revenue_m"]["combo"]
    bts = out["backtests"]
    for row in bts["combo_mean"]["detail"]:
        parts = [next(d for d in bts[c]["detail"] if d["origin"] == row["origin"] and d["h"] == row["h"])
                 for c in comps]
        total = sum(Decimal(p["forecast"]) for p in parts)
        assert Decimal(row["forecast"]) == (total / 3).quantize(Decimal("0.000001"), rounding="ROUND_HALF_EVEN")


def test_fc48_interval_score_by_hand() -> None:
    assert engine_py.winkler(Decimal("10"), Decimal("20"), Decimal("15"), 6, CFG) == Decimal("10.000000")
    assert engine_py.winkler(Decimal("10"), Decimal("20"), Decimal("8"), 6, CFG) == Decimal("30.000000")   # 10 + 10*2
    assert engine_py.winkler(Decimal("10"), Decimal("20"), Decimal("23"), 6, CFG) == Decimal("40.000000")  # 10 + 10*3


# --- 6. can't-forecast gates, each with its reason and the fix needed --------------------------------------------

def test_fc12_short_history() -> None:
    out = engine_py.run(revenue_input(trend(11)), CFG)
    assert (out["status"], out["cant_reason"]) == ("cant_forecast", "short_history")
    assert out["fix_needed"] and out["fix_params"]["have"] == "11"
    assert out["points"] == [] and out["method"] is None
    assert bt.canonical_bytes(out) == bt.canonical_bytes(engine_sql.run(revenue_input(trend(11)), CFG))


def test_fc13_too_few_nested_checks() -> None:
    cfg = copy.deepcopy(CFG)
    cfg.backtest["min_tests_h1"]["month"] = 7                             # 24 months give 6 nested checks
    out = engine_py.run(bt.series_input("fc_margin_pct_m", months(24), margin_input(24).values, 10, cfg), cfg)
    assert out["cant_reason"] == "few_tests" and out["fix_needed"]


def test_fc14_inputs_assumption_missing_month_and_stale() -> None:
    per, vals = months(36), money(trend())
    tags = ["V"] * 36
    tags[5] = "A"
    got = bt.input_gate(per, vals, tags, "month", clock_period="M2024-01")
    assert got and got[0] == "assumption_input"
    gap = per[:10] + per[11:]
    got = bt.input_gate(gap, vals[:35], ["V"] * 35, "month", clock_period="M2024-01")
    assert got[0] == "missing_months" and got[1]["missing"] == ["M2021-11"]
    none_value = list(vals)
    none_value[7] = None
    assert bt.input_gate(per, none_value, ["V"] * 36, "month", clock_period="M2024-01")[0] == "missing_months"
    assert bt.input_gate(per, vals, ["V"] * 36, "month", clock_period="M2024-05")[0] == "stale"   # 4 months on
    assert bt.input_gate(per, vals, ["V"] * 36, "month", clock_period="M2024-04") is None


def test_fc17_change_check() -> None:
    assert engine_py.break_check([Decimal(x) for x in ("1", "-1", "2", "-2", "1", "-1", "9", "8", "7", "9")], CFG) == 6
    assert engine_py.break_check([Decimal(x) for x in ("1", "-1", "2", "-2", "1", "-1", "2", "3", "2", "3")], CFG) is None
    assert engine_py.break_check([Decimal(x) for x in ("1", "2", "3", "4", "5", "6", "7", "8", "9")], CFG) is None   # too few


def test_fc17_a_recent_change_with_too_few_months_since() -> None:
    vals = [1000000 + w for w in lcg(40, 29, 2000)] + [1600000 + 30000 * k for k in range(6)]
    inp = revenue_input(vals, series_id="fc_operating_spend_m")
    out, other = run_both(inp)
    assert bt.canonical_bytes(out) == bt.canonical_bytes(other)
    if out["change_at"] is not None:
        assert out["status"] == "cant_forecast" and out["cant_reason"] == "changed_recently"


def test_fc18_patchy() -> None:
    vals = [0 if t % 10 < 7 else 50000 for t in range(36)]
    out, other = run_both(revenue_input(vals))
    assert out["cant_reason"] == "patchy" and bt.canonical_bytes(out) == bt.canonical_bytes(other)


def test_cash_categories_must_add_up_exactly() -> None:
    good = cash_input()
    cats = dict(good.categories)
    bad = list(cats["other"])
    bad[50] = f"{Decimal(bad[50]) + 1:.6f}"
    cats["other"] = tuple(bad)
    with pytest.raises(bt.InputRefused) as err:
        bt.series_input("fc_cash_available_w", good.periods, good.values, 6, CFG, categories=cats,
                        scheduled=good.scheduled, future=good.future)
    assert "add up" in str(err.value)


# --- 7. compute(): both engines, G-F9, rows written only when they agree ----------------------------------------

def _monthly_doc() -> dict:
    from tests.analysis import model_builder as mb

    per = months(36)
    extra = tuple(mb.proven("revenue_invoiced", p, v) for p, v in zip(per, money(seasonal())))
    extra += tuple(mb.derived("gross_margin_pct", p, v, ["revenue_invoiced"], "ratio")
                   for p, v in zip(per, margin_input().values))
    doc = mb.base_doc(extra_metrics=extra)
    doc["periods"] = list(doc["periods"]) + per
    return doc


@pytest.fixture()
def fc_world(tmp_path: Path, monkeypatch):
    import tests.mcp.conftest  # noqa: F401  (loads .env)
    from pg.analysis.input_gate import evidence
    from pg.db.connect import connect
    from tests.analysis import model_builder as mb
    from tests.analysis.conftest import build_world, remove_world

    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    from tests.registry_copy import use_real_registry

    reg = use_real_registry(tmp_path, monkeypatch)   # the real registry (Task G3)
    with connect() as conn:
        w = build_world(conn)
        conn.execute("UPDATE clients SET dashboard_pack = 'wholesale' WHERE id = %s", (w.client_id,))  # a wholesale client's confirmed style (09 §4.5)
        conn.execute("UPDATE jobs SET clock_started_at = '2024-01-20T00:00:00Z' WHERE id = %s", (w.job_id,))
    # The analysis input gate today sends monthly figures inside full fiscal years to a person
    # (PARTIAL_PERIOD_INCONSISTENT), so the locked model with 36 months is handed over directly here; the
    # gate itself is the inputs module's own test. Reported as an open point for P4-b.
    from pg.prescribe import inputs

    doc = _monthly_doc()
    model = inputs.LockedModel(job_id=w.job_id, efm_version_id=w.model_id, efm_version=1, efm_sha256=w.sha,
                               gate_result_id="test", currency="USD", periods=tuple(doc["periods"]),
                               figures=inputs._figures(doc))
    monkeypatch.setattr(inputs, "read_inputs",
                        lambda conn, job_id, v, **kw: inputs.PrescribeInputs(model, (), None, ("step 10",)))
    yield w
    with connect() as conn:
        conn.execute("DELETE FROM forecasts WHERE job_id = %s", (w.job_id,))
        remove_world(conn, w)


def _rows(job_id: str) -> tuple[list, list]:
    from pg.db.connect import connect

    with connect() as conn:
        f = conn.execute("""SELECT series_id, status, method, engine_a_sha, engine_b_sha, track_h1_tested, points_enc
                            FROM forecasts WHERE job_id = %s ORDER BY series_id""", (job_id,)).fetchall()
        b = conn.execute("""SELECT f.series_id, b.method, b.chosen FROM forecast_backtests b
                            JOIN forecasts f ON f.id = b.forecast_id WHERE f.job_id = %s""", (job_id,)).fetchall()
    return f, b


# The world is a wholesale client: its margin series is gross_margin_pct (15 §4.1, compute.MARGIN), which
# registry/metrics.yaml lists as blocked (no definition yet): a registry gap (D137), never a stand-in metric.
@registry_gap("gross_margin_pct")
def test_compute_writes_forecasts_and_backtests_when_engines_agree(fc_world) -> None:
    from pg.db.connect import connect
    from pg.prescribe.forecast import compute

    with connect() as conn:
        result = compute.compute(conn, fc_world.job_id, 1)
    assert {s["series_id"] for s in result.series} >= {"fc_revenue_m", "fc_margin_pct_m"}
    f, b = _rows(fc_world.job_id)
    by = {r[0]: r for r in f}
    assert by["fc_revenue_m"][1] == "forecast" and by["fc_revenue_m"][3] == by["fc_revenue_m"][4]
    assert json.loads(bytes(by["fc_revenue_m"][6]))[0]["period"] == "M2024-01"
    assert sum(1 for r in b if r[0] == "fc_revenue_m" and r[2]) == 1        # exactly one chosen method
    assert result.not_attempted                                              # e.g. weekly cash: no weekly records


def test_p10c1_one_byte_difference_stops_and_writes_nothing(fc_world, monkeypatch) -> None:
    from pg.db.connect import connect
    from pg.prescribe.forecast import compute

    real = engine_sql.run

    def tampered(inp, cfg):
        out = real(inp, cfg)
        if out["status"] == "forecast":
            p = out["points"][0]
            p["middle"] = p["middle"][:-1] + ("1" if p["middle"][-1] != "1" else "2")   # one byte
        return out

    monkeypatch.setattr(engine_sql, "run", tampered)
    with connect() as conn, pytest.raises(compute.EnginesDiffer) as err:
        compute.compute(conn, fc_world.job_id, 1)
    assert err.value.reason == "INTERNAL" and err.value.details["gate"] == "G-F9"
    assert err.value.retryable is False
    assert _rows(fc_world.job_id) == ([], [])
