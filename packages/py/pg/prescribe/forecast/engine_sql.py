"""Engine B of the forecasts: DuckDB SQL (build/15-FORECAST-TEAM.md §5.13).

    out = engine_sql.run(series_input, cfg)     # the canonical forecast object of one series (backtest.py)

Every figure is computed inside DuckDB. DuckDB's DECIMAL division and round_even return DOUBLE, so they are
never used: each value is a HUGEINT holding the decimal at a fixed scale (money 6, everything else 10; smoothing
parameters 2), products are exact integer products, and every rounding is the half-even integer division of the
macro `rhe` (`div10` for quotients at scale 10, in two exact 5-digit steps so no product overflows). Figures go
in and come out as decimal strings (`to_int`, `fmt`); Python here only moves rows, names tables and assembles
the canonical object. The SQL `WITH RECURSIVE` blocks are the smoothing recursions.
"""

from __future__ import annotations

import json
from typing import Any

import duckdb

from pg.prescribe.forecast import backtest as bt
from pg.prescribe.forecast.backtest import Config, SeriesInput

MACROS = """
CREATE MACRO p10(k) AS CAST(('1' || repeat('0', CAST(k AS INTEGER))) AS HUGEINT);
CREATE MACRO fdiv(n, d) AS (CAST(n AS HUGEINT) // CAST(d AS HUGEINT))
    - (CASE WHEN CAST(n AS HUGEINT) % CAST(d AS HUGEINT) < 0 THEN 1 ELSE 0 END);
CREATE MACRO fmod(n, d) AS CAST(n AS HUGEINT) - CAST(d AS HUGEINT) * fdiv(n, d);
CREATE MACRO rhe0(n, d) AS fdiv(n, d) + (CASE WHEN 2 * fmod(n, d) > CAST(d AS HUGEINT)
    OR (2 * fmod(n, d) = CAST(d AS HUGEINT) AND fdiv(n, d) % 2 <> 0) THEN 1 ELSE 0 END);
CREATE MACRO rhe(n, d) AS CASE WHEN d = 0 THEN NULL WHEN d < 0 THEN rhe0(-(n), -(d)) ELSE rhe0(n, d) END;
CREATE MACRO div10p(n, d) AS fdiv(n, d) * p10(10) + ((fmod(n, d) * 100000) // CAST(d AS HUGEINT)) * 100000
    + rhe0(((fmod(n, d) * 100000) % CAST(d AS HUGEINT)) * 100000, d);
CREATE MACRO div10(n, d) AS CASE WHEN d = 0 THEN NULL WHEN d < 0 THEN div10p(-(n), -(d)) ELSE div10p(n, d) END;
CREATE MACRO to_int(s, sc) AS CAST(split_part(s, '.', 1) || rpad(split_part(s, '.', 2), sc, '0') AS HUGEINT);
CREATE MACRO fmt(n, s) AS CASE WHEN n IS NULL THEN NULL WHEN s = 0 THEN CAST(n AS VARCHAR)
    ELSE (CASE WHEN n < 0 THEN '-' ELSE '' END) || CAST(abs(n) // p10(s) AS VARCHAR) || '.'
         || lpad(CAST(abs(n) % p10(s) AS VARCHAR), s, '0') END;
"""


class _DB:
    def __init__(self) -> None:
        self.con = duckdb.connect(":memory:")
        self.con.execute(MACROS)

    def x(self, sql: str, params: list | None = None) -> None:
        self.con.execute(sql, params or [])

    def q(self, sql: str, params: list | None = None) -> list[tuple]:
        return self.con.execute(sql, params or []).fetchall()

    def one(self, sql: str, params: list | None = None) -> Any:
        r = self.q(sql, params)
        return r[0][0] if r else None


# --- loading ----------------------------------------------------------------------------------------------------

def _load(db: _DB, inp: SeriesInput, cfg: Config) -> None:
    V = inp.scale
    db.x("CREATE TABLE ys (t INTEGER, s VARCHAR)")
    db.con.executemany("INSERT INTO ys VALUES (?, ?)", list(enumerate(inp.values)))
    db.x(f"CREATE TABLE y AS SELECT t, to_int(s, {V}) AS v FROM ys")
    db.x("CREATE TABLE mt (m VARCHAR, mt INTEGER, simp INTEGER)")
    db.con.executemany("INSERT INTO mt VALUES (?, ?, ?)",
                       [(m, inp.mt(m), inp.simp(m)) for m in inp.candidates])
    db.x("CREATE TABLE cats_s (name VARCHAR, t INTEGER, s VARCHAR)")
    rows = [(n, t, v) for n, vs in (inp.categories or ()) for t, v in enumerate(vs)]
    if rows:
        db.con.executemany("INSERT INTO cats_s VALUES (?, ?, ?)", rows)
    db.x(f"CREATE TABLE cats AS SELECT name, t, to_int(s, {V}) AS v FROM cats_s")
    db.x("CREATE TABLE sched_s (cat VARCHAR, t INTEGER, s VARCHAR, k INTEGER)")
    if inp.scheduled:
        db.con.executemany("INSERT INTO sched_s VALUES (?, ?, ?, ?)", list(inp.scheduled))
    db.x(f"CREATE TABLE sched AS SELECT cat, t, to_int(s, {V}) AS v, k FROM sched_s")
    db.x(f"""CREATE TABLE sk AS SELECT o.range AS o, s.t, sum(s.v) AS v FROM sched s, range(1, {inp.T + 1}) o
             WHERE s.k <= o.range - 1 AND s.t >= o.range GROUP BY ALL""")
    db.x("CREATE TABLE cfgs (k VARCHAR, s VARCHAR)")
    db.con.executemany("INSERT INTO cfgs VALUES (?, ?)", [
        ("level", cfg.range_level), ("floor", cfg.gate_param("G-F4", "floor")),
        ("screen", str(cfg.selection["interval_screen"])), ("band", str(cfg.selection["parsimony_band"])),
        ("zeros", cfg.gate_param("G-F7", "zero_share_max")), ("miss", cfg.gate_param("G-F5", "miss_share_max")),
        ("factor", str(cfg.break_check["factor"])), ("rough", cfg.rough_share),
        ("max_mae", inp.max_mae if inp.max_mae is not None else "0")])
    db.x("CREATE TABLE k AS SELECT k, to_int(s, 10) AS v FROM cfgs")


def _kv(name: str) -> str:
    return f"(SELECT v FROM k WHERE k = '{name}')"


def _grid_table(db: _DB, name: str, cfg: Config, method: str, override: dict | None) -> list[str]:
    params = override or cfg.methods[method]["params"]
    names = [n for n in ("alpha", "beta", "gamma", "phi") if n in params]
    rows: list[tuple] = [()]
    for n in names:
        rows = [r + (v,) for r in rows for v in params[n]]
    cols = ", ".join(f"{n}_s VARCHAR" for n in names)
    db.x(f"CREATE TABLE {name}_s (gi INTEGER, {cols})")
    db.con.executemany(f"INSERT INTO {name}_s VALUES (?{', ?' * len(names)})", [(i,) + r for i, r in enumerate(rows)])
    sel = ", ".join(f"{n}_s, to_int({n}_s, 2) AS {n}" for n in names)
    db.x(f"CREATE TABLE {name} AS SELECT gi, {sel} FROM {name}_s")
    return names


def _dsum(db: _DB, grid: str, H: int) -> None:
    """ds(phi, h) = round(phi + ... + phi^h, 10), phi at scale 2: N_h / 100^h exactly, rounded once."""
    db.x(f"""CREATE TABLE ds_{grid} AS WITH RECURSIVE r AS (
               SELECT DISTINCT phi AS p, 1 AS h, CAST(phi AS HUGEINT) AS pw, CAST(phi AS HUGEINT) AS n,
                      CAST(100 AS HUGEINT) AS den FROM {grid}
               UNION ALL SELECT p, h + 1, pw * p, n * 100 + pw * p, den * 100 FROM r WHERE h < {max(H, 1)})
             SELECT p, h, rhe0(n * p10(10), den) AS v FROM r""")


# --- the methods (15 §5.2, §5.3): F(m, o, h, f, params) --------------------------------------------------------

def _methods(db: _DB, inp: SeriesInput, cfg: Config, H: int, only: dict | None = None) -> None:
    T, V = inp.T, inp.scale
    db.x("CREATE TABLE F (m VARCHAR, o INTEGER, h INTEGER, f HUGEINT, params VARCHAR)")
    wanted = list(inp.candidates)
    for c in inp.combo:
        if "combo_mean" in wanted and c not in wanted:
            wanted.append(c)
    mins = dict(inp.min_train)
    if only is not None:                                   # method_forecasts: one method at one origin
        wanted, mins = [only["method"]], {only["method"]: T}
    for m in wanted:
        if m == "combo_mean":
            continue
        lo = mins.get(m, mins.get("combo_mean", T))
        if lo > T:
            continue
        org = f"(SELECT range AS o FROM range({lo}, {T + 1}))"
        hz = f"(SELECT range AS h FROM range(1, {H + 1}))"
        if m == "naive":
            add = "coalesce((SELECT sum(s.v) FROM sk s WHERE s.o = og.o AND s.t BETWEEN og.o AND og.o + hz.h - 1), 0)" \
                if inp.balance else "0"
            db.x(f"""INSERT INTO F SELECT 'naive', og.o, hz.h, yy.v + {add}, '{{}}'
                     FROM {org} og CROSS JOIN {hz} hz JOIN y yy ON yy.t = og.o - 1""")
        elif m == "seasonal_naive":
            s = bt.SEASON[inp.grain]
            db.x(f"""INSERT INTO F SELECT 'seasonal_naive', og.o, hz.h, yy.v, '{{}}' FROM {org} og CROSS JOIN {hz} hz
                     JOIN y yy ON yy.t = og.o - 1 + hz.h - {s} * ((hz.h + {s - 1}) // {s})""")
        elif m == "seasonal_naive_growth":
            db.x(f"""INSERT INTO F WITH s0 AS (
                       SELECT og.o, (SELECT sum(v) FROM y WHERE t BETWEEN og.o - 12 AND og.o - 1) AS sa,
                              (SELECT sum(v) FROM y WHERE t BETWEEN og.o - 24 AND og.o - 13) AS sb FROM {org} og),
                     g AS (SELECT o, div10(sa, sb) AS g FROM s0)
                     SELECT 'seasonal_naive_growth', g.o, hz.h, rhe0(yy.v * g.g, p10(10)),
                            CASE WHEN g.g IS NULL THEN NULL ELSE '{{"g":"' || fmt(g.g, 10) || '"}}' END
                     FROM g CROSS JOIN {hz} hz JOIN y yy ON yy.t = g.o - 1 + hz.h - 12 * ((hz.h + 11) // 12)""")
        elif m == "linear_trend":
            kk = int(cfg.methods[m]["params"]["k"][inp.grain])
            db.x(f"""INSERT INTO F WITH s AS (
                       SELECT og.o, sum(yy.t - (og.o - {kk})) AS sx, sum((yy.t - (og.o - {kk})) * (yy.t - (og.o - {kk}))) AS sxx,
                              sum(yy.v) AS sy, sum((yy.t - (og.o - {kk})) * yy.v) AS sxy
                       FROM {org} og JOIN y yy ON yy.t BETWEEN og.o - {kk} AND og.o - 1 GROUP BY og.o),
                     b AS (SELECT o, sx, sy, rhe(({kk} * sxy - sx * sy) * p10({10 - V}), {kk} * sxx - sx * sx) AS b FROM s),
                     a AS (SELECT o, b, rhe0(sy * p10({10 - V}) - b * sx, {kk}) AS a FROM b)
                     SELECT 'linear_trend', a.o, hz.h, rhe0(a.a + a.b * ({kk} - 1 + hz.h), p10({10 - V})),
                            CASE WHEN a.b IS NULL THEN NULL ELSE '{{"a":"' || fmt(a.a, 10) || '","b":"' || fmt(a.b, 10) || '"}}' END
                     FROM a CROSS JOIN {hz} hz""")
        elif m == "ets_level":
            _grid_table(db, "g_ses", cfg, m, (only or {}).get("grid"))
            db.x(f"""CREATE TABLE r_ses AS WITH RECURSIVE r AS (
                       SELECT gi, 0 AS t, (SELECT v FROM y WHERE t = 0) AS l, CAST(0 AS HUGEINT) AS sse FROM g_ses
                       UNION ALL
                       SELECT r.gi, r.t + 1, rhe0(g.alpha * yy.v + (100 - g.alpha) * r.l, 100),
                              r.sse + (yy.v - r.l) * (yy.v - r.l)
                       FROM r JOIN g_ses g ON g.gi = r.gi JOIN y yy ON yy.t = r.t + 1)
                     SELECT * FROM r""")
            db.x(f"""INSERT INTO F WITH pick AS (
                       SELECT og.o, r.gi, r.l, row_number() OVER (PARTITION BY og.o ORDER BY r.sse, r.gi) AS rn
                       FROM {org} og JOIN r_ses r ON r.t = og.o - 1)
                     SELECT 'ets_level', p.o, hz.h, p.l, '{{"alpha":"' || g.alpha_s || '"}}'
                     FROM pick p JOIN g_ses g ON g.gi = p.gi CROSS JOIN {hz} hz WHERE p.rn = 1""")
        elif m == "ets_trend_damped":
            _grid_table(db, "g_holt", cfg, m, (only or {}).get("grid"))
            _dsum(db, "g_holt", H)
            if T < 2:
                continue
            ln = "rhe0(g.alpha * yy.v * 100 + (100 - g.alpha) * (100 * r.l + g.phi * r.b), 10000)"
            db.x(f"""CREATE TABLE r_holt AS WITH RECURSIVE r AS (
                       SELECT gi, 0 AS t, (SELECT v FROM y WHERE t = 0) AS l,
                              (SELECT v FROM y WHERE t = 1) - (SELECT v FROM y WHERE t = 0) AS b,
                              CAST(0 AS HUGEINT) AS sse FROM g_holt
                       UNION ALL
                       SELECT r.gi, r.t + 1, {ln},
                              rhe0(g.beta * ({ln} - r.l) * 100 + (100 - g.beta) * g.phi * r.b, 10000),
                              r.sse + (100 * yy.v - (100 * r.l + g.phi * r.b)) * (100 * yy.v - (100 * r.l + g.phi * r.b))
                       FROM r JOIN g_holt g ON g.gi = r.gi JOIN y yy ON yy.t = r.t + 1)
                     SELECT * FROM r""")
            db.x(f"""INSERT INTO F WITH pick AS (
                       SELECT og.o, r.gi, r.l, r.b, row_number() OVER (PARTITION BY og.o ORDER BY r.sse, r.gi) AS rn
                       FROM {org} og JOIN r_holt r ON r.t = og.o - 1 WHERE og.o >= 2)
                     SELECT 'ets_trend_damped', p.o, hz.h, rhe0(p.l * p10(10) + d.v * p.b, p10(10)),
                            '{{"alpha":"' || g.alpha_s || '","beta":"' || g.beta_s || '","phi":"' || g.phi_s || '"}}'
                     FROM pick p JOIN g_holt g ON g.gi = p.gi CROSS JOIN {hz} hz
                     JOIN ds_g_holt d ON d.p = g.phi AND d.h = hz.h WHERE p.rn = 1""")
        elif m == "ets_seasonal":
            _grid_table(db, "g_hw", cfg, m, (only or {}).get("grid"))
            _dsum(db, "g_hw", H)
            if T < 24:
                continue
            db.x("""CREATE TABLE hw0 AS SELECT rhe0(sum(v) FILTER (WHERE t < 12), 12) AS l0,
                           rhe0(sum(v) FILTER (WHERE t BETWEEN 12 AND 23) - sum(v) FILTER (WHERE t < 12), 144) AS b0
                    FROM y""")
            db.x("CREATE TABLE hw_ring AS SELECT list(y.v - hw0.l0 ORDER BY y.t) AS ring FROM y, hw0 WHERE y.t < 12")
            if only and only.get("start_only"):
                db.x(f"""INSERT INTO F SELECT 'ets_seasonal', {T}, 1, 0,
                           '{{"l0":"' || fmt(l0, {V}) || '","b0":"' || fmt(b0, {V}) || '","s0":"' || fmt(ring[1], {V}) || '"}}'
                         FROM hw0, hw_ring""")
                continue
            db.x(f"""CREATE TABLE r_hw AS WITH RECURSIVE r AS (
                       SELECT gi, 11 AS t, l0 AS l, b0 AS b, ring, CAST(0 AS HUGEINT) AS sse FROM g_hw, hw0, hw_ring
                       UNION ALL
                       SELECT gi, t, ln, rhe0(beta * (ln - l) * 100 + (100 - beta) * phi * b, 10000),
                              list_append(ring[2:12], rhe0(gamma * (yv - ln) + (100 - gamma) * so, 100)),
                              sse + (100 * yv - (100 * l + phi * b + 100 * so)) * (100 * yv - (100 * l + phi * b + 100 * so))
                       FROM (SELECT r.gi, r.t + 1 AS t, r.l, r.b, r.ring, r.sse, yy.v AS yv, r.ring[1] AS so,
                                    g.alpha, g.beta, g.gamma, g.phi,
                                    rhe0(g.alpha * (yy.v - r.ring[1]) * 100 + (100 - g.alpha) * (100 * r.l + g.phi * r.b), 10000) AS ln
                             FROM r JOIN g_hw g ON g.gi = r.gi JOIN y yy ON yy.t = r.t + 1) z)
                     SELECT * FROM r""")
            db.x(f"""INSERT INTO F WITH pick AS (
                       SELECT og.o, r.gi, r.l, r.b, r.ring, row_number() OVER (PARTITION BY og.o ORDER BY r.sse, r.gi) AS rn
                       FROM {org} og JOIN r_hw r ON r.t = og.o - 1 WHERE og.o >= 24)
                     SELECT 'ets_seasonal', p.o, hz.h,
                            rhe0(p.l * p10(10) + d.v * p.b, p10(10)) + p.ring[hz.h - 12 * ((hz.h + 11) // 12 - 1)],
                            '{{"alpha":"' || g.alpha_s || '","beta":"' || g.beta_s || '","gamma":"' || g.gamma_s
                              || '","phi":"' || g.phi_s || '"}}'
                     FROM pick p JOIN g_hw g ON g.gi = p.gi CROSS JOIN {hz} hz
                     JOIN ds_g_hw d ON d.p = g.phi AND d.h = hz.h WHERE p.rn = 1""")
        elif m == "driver_ratio":
            lags = ", ".join(f"({L})" for L in inp.lags) or "(0)"
            db.x(f"""INSERT INTO F WITH lg AS (SELECT * FROM (VALUES {lags}) v(L)),
                     s AS (SELECT og.o, lg.L, count(*) AS k, sum(xx.v) AS sx, sum(yy.v) AS sy, sum(xx.v * xx.v) AS sxx,
                                  sum(xx.v * yy.v) AS sxy
                           FROM {org} og CROSS JOIN lg JOIN y yy ON yy.t BETWEEN lg.L AND og.o - 1
                           JOIN x xx ON xx.t = yy.t - lg.L WHERE og.o - lg.L >= 2 GROUP BY og.o, lg.L),
                     b AS (SELECT o, L, k, sx, sy, div10(k * sxy - sx * sy, k * sxx - sx * sx) AS b FROM s),
                     a AS (SELECT o, L, b, rhe0(sy * p10(10) - b * sx, k * p10(10)) AS a FROM b WHERE b IS NOT NULL),
                     fit AS (SELECT a.o, a.L, a.a, a.b,
                                    sum((yy.v - rhe0(a.a * p10(10) + a.b * xx.v, p10(10)))
                                        * (yy.v - rhe0(a.a * p10(10) + a.b * xx.v, p10(10)))) AS sse
                             FROM a JOIN y yy ON yy.t BETWEEN a.L AND a.o - 1 JOIN x xx ON xx.t = yy.t - a.L GROUP BY ALL),
                     pick AS (SELECT *, row_number() OVER (PARTITION BY o ORDER BY sse, L) AS rn FROM fit),
                     og2 AS {org}
                     SELECT 'driver_ratio', og2.o, hz.h,
                            CASE WHEN p.o IS NULL THEN NULL ELSE rhe0(p.a * p10(10) + p.b *
                              (CASE WHEN og2.o - 1 + hz.h - p.L <= og2.o - 1
                                    THEN (SELECT v FROM x WHERE t = og2.o - 1 + hz.h - p.L)
                                    ELSE (SELECT v FROM dfc WHERE dfc.o = og2.o AND dfc.h = hz.h - p.L) END), p10(10)) END,
                            CASE WHEN p.o IS NULL THEN NULL ELSE '{{"a":"' || fmt(p.a, {V}) || '","b":"' || fmt(p.b, 10)
                              || '","lag":"' || CAST(p.L AS VARCHAR) || '"}}' END
                     FROM og2 CROSS JOIN {hz} hz LEFT JOIN pick p ON p.o = og2.o AND p.rn = 1""")
        elif m == "cash_roll_forward":
            q = bt.QUARTER_LEN[inp.grain]
            db.x(f"""INSERT INTO F WITH s0 AS (
                       SELECT og.o, (SELECT sum(v) FROM cats WHERE name = 'other' AND t BETWEEN og.o - {q} AND og.o - 1) AS sa,
                              (SELECT sum(v) FROM cats WHERE name = 'other'
                                 AND t BETWEEN og.o - {2 * q} AND og.o - {q} - 1) AS sb FROM {org} og),
                     g AS (SELECT o, div10(sa, sb) AS g FROM s0),
                     fb AS (SELECT g.o, i.range AS i, g.g FROM g CROSS JOIN range(1, {H + 1}) i),
                     cs AS (SELECT fb.o, fb.i, sum(c.v) FILTER (WHERE c.name = 'fixed_recurring') AS sf,
                                   count(*) FILTER (WHERE c.name = 'fixed_recurring') AS nf,
                                   sum(c.v) FILTER (WHERE c.name = 'other') AS so
                            FROM fb CROSS JOIN range(0, 4) j JOIN cats c
                              ON c.t = fb.o - 1 + fb.i - {q} * ((fb.i + {q - 1}) // {q} + j.range)
                             AND c.name IN ('fixed_recurring', 'other') GROUP BY fb.o, fb.i),
                     fl AS (SELECT fb.o, fb.i, fb.g,
                              coalesce((SELECT v FROM sk WHERE sk.o = fb.o AND sk.t = fb.o - 1 + fb.i), 0)
                              + (CASE WHEN cs.nf > 0 THEN rhe0(cs.sf, 4) ELSE 0 END)
                              + rhe0(rhe0(cs.so, 4) * fb.g, p10(10)) AS flow
                            FROM fb JOIN cs ON cs.o = fb.o AND cs.i = fb.i)
                     SELECT 'cash_roll_forward', fl.o, fl.i,
                            CASE WHEN fl.g IS NULL THEN NULL ELSE (SELECT v FROM y WHERE t = fl.o - 1)
                                 + sum(fl.flow) OVER (PARTITION BY fl.o ORDER BY fl.i) END,
                            CASE WHEN fl.g IS NULL THEN NULL ELSE '{{"g":"' || fmt(fl.g, 10) || '"}}' END
                     FROM fl""")
    db.x("""UPDATE F SET f = NULL, params = NULL WHERE EXISTS
            (SELECT 1 FROM F g WHERE g.m = F.m AND g.o = F.o AND g.f IS NULL)""")       # an origin is whole or undefined
    if "combo_mean" in inp.candidates and only is None:
        comps = ", ".join(f"'{c}'" for c in inp.combo)
        lo = mins["combo_mean"]
        db.x(f"""INSERT INTO F SELECT 'combo_mean', og.o, hz.h,
                   (SELECT CASE WHEN count(f) = {len(inp.combo)} THEN rhe0(sum(f), {len(inp.combo)}) END FROM F
                    WHERE m IN ({comps}) AND o = og.o AND h = hz.h), '{{}}'
                 FROM range({lo}, {T + 1}) og(o) CROSS JOIN range(1, {H + 1}) hz(h)""")
    db.x(f"DELETE FROM F WHERE m NOT IN (SELECT m FROM mt)" if only is None else "SELECT 1")


def method_forecasts(method: str, values: list[str], horizon: int, scale: int, grain: str, cfg: Config, *,
                     grid: dict | None = None, start_only: bool = False) -> dict:
    db = _DB()
    inp = SeriesInput(series_id="hand", subject_key="", grain=grain, periods=tuple(str(i) for i in range(len(values))),
                      values=tuple(values), scale=scale, future=(), candidates=(method,),
                      min_train=((method, len(values)),), simplicity=((method, 1),), combo=(), benchmark=method,
                      error_form="additive", horizon=horizon, max_mae=None, clip=None, balance=False)
    _load(db, inp, cfg)
    _methods(db, inp, cfg, horizon, only={"method": method, "grid": grid, "start_only": start_only})
    rows = db.q(f"SELECT h, fmt(f, {scale}), params FROM F WHERE o = {len(values)} ORDER BY h")
    return {"params": json.loads(rows[0][2]), "forecasts": [] if start_only else [r[1] for r in rows]}


# --- the back-test ----------------------------------------------------------------------------------------------

def run(inp: SeriesInput, cfg: Config) -> dict:
    return _run(inp, cfg)[0]


def _driver(db: _DB, inp: SeriesInput, cfg: Config) -> None:
    db.x("CREATE TABLE dfc_s (o INTEGER, h INTEGER, s VARCHAR)")
    db.x("CREATE TABLE xs (t INTEGER, s VARCHAR)")
    if inp.driver is not None:
        db.con.executemany("INSERT INTO xs VALUES (?, ?)", list(enumerate(inp.driver.values)))
        out, inner = _run(inp.driver, cfg)
        if out["status"] == "forecast" and inner.get("dfc"):
            db.con.executemany("INSERT INTO dfc_s VALUES (?, ?, ?)", inner["dfc"])
    db.x(f"CREATE TABLE x AS SELECT t, to_int(s, {inp.driver.scale if inp.driver else inp.scale}) AS v FROM xs")
    db.x(f"CREATE TABLE dfc AS SELECT o, h, to_int(s, {inp.driver.scale if inp.driver else inp.scale}) AS v FROM dfc_s")


def _run(inp: SeriesInput, cfg: Config, refit: bool = False) -> tuple[dict, dict]:
    T, H, V, grain = inp.T, inp.horizon, inp.scale, inp.grain
    tmin, tmax = int(cfg.backtest["test_origins"]["min"][grain]), int(cfg.backtest["test_origins"]["max"][grain])
    rmax = int(cfg.backtest["replay_origins"]["max"][grain])
    warm = cfg.warm_up(grain)
    db = _DB()
    _load(db, inp, cfg)
    gates: list[dict] = []

    ok = db.q(f"SELECT m FROM mt WHERE {T} - mt >= {tmin} ORDER BY m")
    if not ok or H < 1:
        need = db.one(f"SELECT min(mt) + {tmin} FROM mt")
        return bt.cant(inp, "short_history", {"needed": str(need if need is not None else tmin), "have": str(T)}) | {
            "gates": [{"gate": "G-F1", "result": "fail"}]}, {}
    gates.append({"gate": "G-F1", "result": "pass"})
    patchy, zeros = db.q(f"SELECT count(*) FILTER (WHERE v = 0) * p10(10) > {_kv('zeros')} * {T}, "
                         f"count(*) FILTER (WHERE v = 0) FROM y")[0]
    if patchy:
        return bt.cant(inp, "patchy", {"zero_periods": str(zeros), "periods": str(T)}) | {
            "gates": gates + [{"gate": "G-F7", "result": "fail"}]}, {}
    gates.append({"gate": "G-F7", "result": "pass"})

    _driver(db, inp, cfg)
    _methods(db, inp, cfg, H)
    rel = inp.error_form == "relative"
    e_expr = "div10(y.v - F.f, F.f)" if rel else f"(y.v - F.f) * p10({10 - V})"
    db.x(f"""CREATE TABLE E AS SELECT F.m, F.o, F.h, F.f, y.v AS a, y.v - F.f AS d, {e_expr} AS e
             FROM F JOIN y ON y.t = F.o + F.h - 1 WHERE F.o <= {T - 1} AND F.f IS NOT NULL""")
    db.x(f"""CREATE TABLE el AS SELECT mt.m, mt.mt, mt.simp FROM mt WHERE {T} - mt.mt >= {tmin}
             AND NOT EXISTS (SELECT 1 FROM F WHERE F.m = mt.m AND F.f IS NULL)
             AND (SELECT count(*) FROM F WHERE F.m = mt.m) = ({T} - mt.mt + 1) * {H}
             AND NOT EXISTS (SELECT 1 FROM E WHERE E.m = mt.m AND E.e IS NULL)""")
    if not db.q("SELECT 1 FROM el"):
        need = db.one(f"SELECT min(mt) + {tmin} FROM mt")
        return bt.cant(inp, "short_history", {"needed": str(need), "have": str(T)}) | {
            "gates": [{"gate": "G-F1", "result": "fail"}]}, {}
    lo_to = db.one(f"SELECT greatest(max(mt), {T - tmax}) FROM el")
    db.x(f"CREATE TABLE tor AS SELECT range AS o FROM range({lo_to}, {T})")

    # pools, ranges (order statistics) and sequential checks
    ap = (lambda f, e: f"rhe0({f} * (p10(10) + {e}), p10(10))") if rel else (
        lambda f, e: f"rhe0({f} * p10({10 - V}) + {e}, p10({10 - V}))")
    db.x(f"""CREATE TABLE P AS
             WITH js AS (SELECT DISTINCT F.m, F.o AS j FROM F JOIN el ON el.m = F.m),
             pool AS (SELECT js.m, js.j, E.h, E.e,
                             row_number() OVER (PARTITION BY js.m, js.j, E.h ORDER BY E.o DESC) AS rn
                      FROM js JOIN E ON E.m = js.m AND E.o + E.h - 1 <= js.j - 1),
             p2 AS (SELECT m, j, h, e, row_number() OVER (PARTITION BY m, j, h ORDER BY e) AS r,
                           count(*) OVER (PARTITION BY m, j, h) AS n FROM pool WHERE rn <= {tmax}),
             kk AS (SELECT DISTINCT m, j, h, n, fdiv((n + 1) * (p10(10) - {_kv('level')}), 2 * p10(10)) AS klo0,
                           -fdiv(-(n + 1) * (p10(10) + {_kv('level')}), 2 * p10(10)) AS khi0, (n + 1) // 2 AS kmid FROM p2),
             k2 AS (SELECT m, j, h, n, CASE WHEN klo0 < 1 THEN 1 ELSE klo0 END AS klo,
                           CASE WHEN klo0 < 1 THEN n ELSE least(khi0, n) END AS khi, kmid, klo0 < 1 AS rough FROM kk)
             SELECT k2.m, k2.j, k2.h, k2.n, k2.rough, max(CASE WHEN p2.r = k2.klo THEN p2.e END) AS elo,
                    max(CASE WHEN p2.r = k2.kmid THEN p2.e END) AS emid, max(CASE WHEN p2.r = k2.khi THEN p2.e END) AS ehi
             FROM k2 JOIN p2 ON p2.m = k2.m AND p2.j = k2.j AND p2.h = k2.h GROUP BY ALL""")
    db.x(f"""CREATE TABLE R AS SELECT P.m, P.j, P.h, P.n, P.rough, {ap('F.f', 'P.elo')} AS lo,
                    {ap('F.f', 'P.emid')} AS mid, {ap('F.f', 'P.ehi')} AS hi
             FROM P JOIN F ON F.m = P.m AND F.o = P.j AND F.h = P.h""")
    fac = "rhe0(2 * p10(20), p10(10) - (SELECT v FROM k WHERE k = 'level'))"
    db.x(f"""CREATE TABLE C AS SELECT E.m, E.o, E.h, R.lo <= E.a AND E.a <= R.hi AS inside,
                    (R.hi - R.lo) + rhe0({fac} * (CASE WHEN E.a < R.lo THEN R.lo - E.a WHEN E.a > R.hi THEN E.a - R.hi
                                                        ELSE 0 END), p10(10)) AS w
             FROM E JOIN R ON R.m = E.m AND R.j = E.o AND R.h = E.h WHERE R.n >= {warm}""")

    # measures and the selection rule at every level J (each test origin, and today = T)
    evals = [h for h in cfg.selection["evaluate_horizons"][grain] if h <= H] or [0]
    db.x(f"""CREATE TABLE S0 AS
             WITH lev AS (SELECT o AS J FROM tor UNION SELECT {T}),
             base AS (SELECT lev.J, el.m, el.simp FROM lev CROSS JOIN el),
             m1 AS (SELECT b.J, b.m, count(c.o) FILTER (WHERE c.inside) AS held, count(c.o) AS tested, sum(c.w) AS sw
                    FROM base b LEFT JOIN C c ON c.m = b.m AND c.h = 1 AND c.o <= b.J - 1
                         AND c.o IN (SELECT o FROM tor) GROUP BY b.J, b.m),
             mh AS (SELECT b.J, b.m, E.h, rhe0(sum(abs(E.d)) * p10({10 - V}), count(*)) AS mae
                    FROM base b JOIN E ON E.m = b.m AND E.o IN (SELECT o FROM tor) AND E.o + E.h - 1 <= b.J - 1
                    WHERE E.h IN ({', '.join(str(h) for h in evals)}) GROUP BY b.J, b.m, E.h),
             av AS (SELECT J, m, rhe0(sum(mae), count(*)) AS avg FROM mh GROUP BY J, m)
             SELECT b.J, b.m, b.simp, m1.held, m1.tested,
                    CASE WHEN m1.tested > 0 THEN rhe0(m1.sw * p10({10 - V}), m1.tested) END AS is1, av.avg
             FROM base b JOIN m1 ON m1.J = b.J AND m1.m = b.m LEFT JOIN av ON av.J = b.J AND av.m = b.m""")
    one = "p10(10)"
    db.x(f"""CREATE TABLE SEL AS
             WITH s2 AS (SELECT *, tested >= {warm} AND held * {one} < {_kv('floor')} * tested AS d2 FROM S0),
             bench AS (SELECT J, is1 AS bis FROM S0 WHERE m = '{inp.benchmark}'),
             s3 AS (SELECT s2.*, NOT d2 AND bench.bis IS NOT NULL AND is1 IS NOT NULL
                           AND is1 * {one} > ({one} + {_kv('screen')}) * bench.bis AS d3
                    FROM s2 LEFT JOIN bench ON bench.J = s2.J),
             r3 AS (SELECT * FROM s3 WHERE NOT d2 AND NOT d3),
             s4 AS (SELECT r3.*, avg IS NULL OR avg * {one} > ({one} + {_kv('band')}) * min(avg) OVER (PARTITION BY J) AS d4
                    FROM r3),
             r4 AS (SELECT * FROM s4 WHERE NOT d4),
             s5 AS (SELECT r4.*, is1 IS NOT NULL AND min(is1) OVER (PARTITION BY J) IS NOT NULL
                           AND is1 * {one} > ({one} + {_kv('screen')}) * min(is1) OVER (PARTITION BY J) AS d5 FROM r4),
             r5 AS (SELECT *, row_number() OVER (PARTITION BY J ORDER BY simp, is1 IS NULL, is1, m) AS rk
                    FROM s5 WHERE NOT d5)
             SELECT s3.J, s3.m, CASE WHEN s3.d2 THEN '2' WHEN s3.d3 THEN '3' WHEN s4.d4 THEN '4' WHEN s5.d5 THEN '5' END
                    AS dropped, r5.m IS NOT NULL AS in_band, coalesce(r5.rk = 1, false) AS winner
             FROM s3 LEFT JOIN s4 ON s4.J = s3.J AND s4.m = s3.m LEFT JOIN s5 ON s5.J = s3.J AND s5.m = s3.m
             LEFT JOIN r5 ON r5.J = s3.J AND r5.m = s3.m""")
    min_sel = int(cfg.selection["nested"]["min_select_tests"][grain])
    db.x(f"""CREATE TABLE NC AS SELECT s.J, s.m FROM SEL s WHERE s.winner AND s.J < {T}
             AND (SELECT count(*) FROM tor WHERE o <= s.J - 1) >= {min_sel}""")
    choices = {j: m for j, m in db.q("SELECT J, m FROM NC ORDER BY J")}
    final = db.q(f"SELECT m FROM SEL WHERE J = {T} AND winner")
    m_final = final[0][0] if final else None

    # the nested track record
    by_h = {}
    for h, held, tested in db.q(f"""SELECT hz.range, count(c.o) FILTER (WHERE c.inside), count(c.o)
                                    FROM range(1, {H + 1}) hz LEFT JOIN (SELECT C.h, C.o, C.inside FROM NC JOIN C
                                    ON C.m = NC.m AND C.o = NC.J) c ON c.h = hz.range GROUP BY hz.range ORDER BY hz.range"""):
        by_h[str(h)] = [str(held), str(tested)]
    sp = bt.SEASON.get(grain, 12) if inp.benchmark == "seasonal_naive" else 1
    db.x(f"""CREATE TABLE dl AS SELECT abs(a.v - b.v) AS dv FROM y a JOIN y b ON b.t = a.t - {sp}""")
    tr = db.q(f"""WITH nd AS (SELECT E.d, E.a FROM NC JOIN E ON E.m = NC.m AND E.o = NC.J AND E.h = 1),
                  st AS (SELECT count(*) AS n, sum(abs(d)) AS sd, sum(abs(a)) AS sa FROM nd),
                  md AS (SELECT d FROM (SELECT d, row_number() OVER (ORDER BY d) AS r FROM nd), st
                         WHERE r = (st.n + 1) // 2),
                  dd AS (SELECT count(*) AS c, sum(dv) AS sdv FROM dl),
                  ws AS (SELECT count(*) AS c, sum(C.w) AS sw FROM NC JOIN C ON C.m = NC.m AND C.o = NC.J AND C.h = 1)
                  SELECT CASE WHEN st.n > 0 THEN fmt(rhe0(st.sd * p10({10 - V}), st.n), 10) END,
                         CASE WHEN st.n > 0 THEN fmt(div10(st.sd, st.sa), 10) END,
                         CASE WHEN st.n > 0 THEN fmt((SELECT d FROM md) * p10({10 - V}), 10) END,
                         CASE WHEN st.n > 0 AND dd.sdv <> 0 THEN fmt(div10(st.sd * dd.c, st.n * dd.sdv), 10) END,
                         CASE WHEN ws.c > 0 THEN fmt(rhe0(ws.sw * p10({10 - V}), ws.c), 10) END
                  FROM st, dd, ws""")[0]
    track = {"by_h": by_h, "h1_held": by_h["1"][0], "h1_tested": by_h["1"][1], "far_held": by_h[str(H)][0],
             "far_tested": by_h[str(H)][1], "typical_miss": tr[0], "miss_share": tr[1], "bias": tr[2], "mase": tr[3],
             "interval_score": tr[4]}
    nested_methods = {m: str(c) for m, c in db.q("SELECT m, count(*) FROM NC GROUP BY m")}

    # the comparison table and the detail of every back-test
    backtests = {}
    elig = {m for (m,) in db.q("SELECT m FROM el")}
    sel_t = {m: (d, b) for m, d, b in db.q(f"SELECT m, dropped, in_band FROM SEL WHERE J = {T}")}
    det: dict[str, list] = {}
    for m, o, h, f, a, e, ins in db.q(f"""SELECT E.m, E.o, E.h, fmt(E.f, {V}), fmt(E.a, {V}), fmt(E.e, 10), C.inside
                                          FROM E LEFT JOIN C ON C.m = E.m AND C.o = E.o AND C.h = E.h
                                          WHERE E.m IN (SELECT m FROM mt) ORDER BY E.m, E.o, E.h"""):
        det.setdefault(m, []).append({"origin": str(o), "h": str(h), "forecast": f, "actual": a, "error": e,
                                      "inside": ins})
    n_to = T - lo_to
    meas = {m: r for m, *r in db.q(f"""
        WITH d1 AS (SELECT E.m, sum(abs(E.d)) AS sd, sum(abs(E.a)) AS sa, count(*) AS n FROM E
                    WHERE E.h = 1 AND E.o IN (SELECT o FROM tor) GROUP BY E.m),
             dd AS (SELECT count(*) AS c, sum(dv) AS sdv FROM dl)
        SELECT S0.m, fmt(rhe0(d1.sd * p10({10 - V}), d1.n), 10), CASE WHEN d1.sa <> 0 THEN fmt(div10(d1.sd, d1.sa), 10) END,
               fmt(S0.is1, 10), CASE WHEN S0.avg IS NOT NULL AND dd.sdv <> 0 THEN fmt(rhe(S0.avg * dd.c * p10({V}), dd.sdv), 10) END
        FROM S0 JOIN d1 ON d1.m = S0.m, dd WHERE S0.J = {T}""")}
    held_h: dict = {}
    for m, h, held, tested in db.q(f"""SELECT el.m, hz.range, count(C.o) FILTER (WHERE C.inside), count(C.o)
                                        FROM el CROSS JOIN range(1, {H + 1}) hz LEFT JOIN C ON C.m = el.m AND C.h = hz.range
                                        AND C.o IN (SELECT o FROM tor) GROUP BY ALL"""):
        held_h.setdefault(m, {})[str(h)] = [str(held), str(tested)]
    tests_h = {str(h): str(c) for h, c in db.q(f"""SELECT hz.range, count(t.o) FROM range(1, {H + 1}) hz
                                                     LEFT JOIN tor t ON t.o + hz.range - 1 <= {T - 1} GROUP BY ALL""")}
    for m in inp.candidates:
        el = m in elig
        row = {"method": m, "eligible": el, "chosen": m == m_final, "min_train": str(inp.mt(m)),
               "simplicity": str(inp.simp(m)), "detail": det.get(m, []),
               "origins": str(n_to if el else max(0, T - inp.mt(m))),
               "in_band": bool(sel_t.get(m, (None, False))[1]), "dropped_at": sel_t.get(m, (None, False))[0],
               "held_by_h": {}, "tests_by_h": {}, "mase": None, "miss_share": None, "typical_miss": None,
               "interval_score": None}
        if el:
            tm, ms, is1, mase = meas[m]
            row.update({"held_by_h": held_h[m], "tests_by_h": dict(tests_h), "typical_miss": tm, "miss_share": ms,
                        "interval_score": is1, "mase": mase})
        backtests[m] = row

    base = {"series_id": inp.series_id, "subject_key": inp.subject_key, "grain": grain, "horizon": str(H),
            "basis_from": inp.periods[0], "basis_to": inp.periods[-1], "track": track,
            "nested_methods": nested_methods,
            "nested": {"choices": [{"origin": str(j), "method": m} for j, m in sorted(choices.items())]},
            "test_origins": {"from": inp.periods[lo_to], "to": inp.periods[T - 1], "count": str(n_to)},
            "backtests": backtests, "change_at": None, "clips": [], "replays": None, "points": [],
            "method": None, "params": {}, "cant_reason": None, "fix_needed": None, "fix_params": {}}
    inner: dict = {"final": m_final}
    if m_final is not None:
        inner["dfc"] = [(o, h, s) for o, h, s in db.q(f"""
            WITH pick AS (SELECT range AS o, CASE WHEN range = {T} THEN '{m_final}'
                                  ELSE coalesce((SELECT m FROM NC WHERE J = range), '{inp.benchmark}') END AS m
                          FROM range(1, {T + 1}))
            SELECT F.o, F.h, fmt(F.f, {V}) FROM pick JOIN F ON F.m = pick.m AND F.o = pick.o
            WHERE F.f IS NOT NULL ORDER BY F.o, F.h""")]

    def fail(gate, reason, params=None):
        return base | {"status": "cant_forecast", "cant_reason": reason, "fix_needed": bt.FIX[reason],
                       "fix_params": params or {}, "gates": gates + [{"gate": gate, "result": "fail"}]}, inner

    if m_final is None:
        return fail("G-F4", "range_missed")
    if not refit:
        recent, earlier_min = int(cfg.break_check["recent"]), int(cfg.break_check["earlier_min"])
        found = db.one(f"""
            WITH es AS (SELECT E.o, E.e, E.o >= {T - recent} AS last FROM E WHERE E.m = '{m_final}' AND E.h = 1
                        AND E.o IN (SELECT o FROM tor)),
                 l4 AS (SELECT count(*) AS n, min(e) AS mn, max(e) AS mx FROM es WHERE last),
                 m4 AS (SELECT a FROM (SELECT abs(e) AS a, row_number() OVER (ORDER BY abs(e)) AS r FROM es WHERE last), l4
                        WHERE r = (l4.n + 1) // 2),
                 ne AS (SELECT count(*) AS n FROM es WHERE NOT last),
                 me AS (SELECT a FROM (SELECT abs(e) AS a, row_number() OVER (ORDER BY abs(e)) AS r FROM es WHERE NOT last), ne
                        WHERE r = (ne.n + 1) // 2)
            SELECT l4.n = {recent} AND ne.n >= {earlier_min} AND (l4.mn > 0 OR l4.mx < 0)
                   AND (SELECT a FROM m4) * p10(10) > {_kv('factor')} * (SELECT a FROM me)
            FROM l4, ne""")
        if found:
            c = T - recent
            sub_out, sub_inner = _run(inp.sliced(c), cfg, True)
            label = inp.periods[c]
            if sub_out["status"] == "cant_forecast" and sub_out["cant_reason"] in ("short_history", "few_tests"):
                base["change_at"] = label
                return fail("G-F6", "changed_recently", {"change_at": label})
            sub_out["change_at"] = label
            sub_out["gates"] = gates + [{"gate": "G-F6", "result": "refit"}] + sub_out["gates"][2:]
            return sub_out, sub_inner
    gates.append({"gate": "G-F6", "result": "pass"})
    if db.one(f"SELECT {int(track['h1_tested'])} < {int(cfg.backtest['min_tests_h1'][grain])}"):
        return fail("G-F2", "few_tests", {"checks": track["h1_tested"]})
    gates.append({"gate": "G-F2", "result": "pass"})
    held, tested = int(track["h1_held"]), int(track["h1_tested"])
    if db.one(f"SELECT {tested} >= {warm} AND {held} * p10(10) < {_kv('floor')} * {tested}"):
        return fail("G-F4", "range_missed", {"held": str(held), "tested": str(tested)})
    gates.append({"gate": "G-F4", "result": "pass"})
    if inp.max_mae is not None:
        g5 = track["typical_miss"] is not None and db.one(
            f"SELECT to_int(?, 10) <= {_kv('max_mae')}", [track["typical_miss"]])
    else:
        g5 = track["miss_share"] is not None and db.one(
            f"SELECT to_int(?, 10) <= {_kv('miss')}", [track["miss_share"]])
    if not g5:
        return fail("G-F5", "misses_too_big")
    gates.append({"gate": "G-F5", "result": "pass"})

    # today's points with their ranges
    db.x("CREATE TABLE bh (h INTEGER, held INTEGER, tested INTEGER)")
    db.con.executemany("INSERT INTO bh VALUES (?, ?, ?)", [(int(h), int(v[0]), int(v[1])) for h, v in by_h.items()])
    lo_c = "0" if inp.clip in ("share", "days") else None
    hi_c = f"p10({V})" if inp.clip == "share" else None
    pts = db.q(f"""SELECT R.h, R.lo, R.mid, R.hi,
                          R.rough OR bh.tested < {cfg.rough_checks} OR bh.held * p10(10) < {_kv('rough')} * bh.tested
                   FROM R JOIN bh ON bh.h = R.h WHERE R.m = '{m_final}' AND R.j = {T} ORDER BY R.h""")
    points, clips = [], []
    for h, lo, mid, hi, rough in pts:
        period = inp.future[h - 1]
        vals = {}
        for name, v in (("low", lo), ("middle", mid), ("high", hi)):
            got = db.q(f"""SELECT {'v < 0' if lo_c else 'false'}, {f'v > {hi_c}' if hi_c else 'false'}
                           FROM (SELECT CAST(? AS HUGEINT) AS v)""", [str(v)])[0]
            if got[0]:
                clips.append(f"{period}:{name}")
                v = 0
            if got[1]:
                clips.append(f"{period}:{name}")
                v = db.one(f"SELECT p10({V})")
            vals[name] = db.one(f"SELECT fmt(CAST(? AS HUGEINT), {V})", [str(v)])
        points.append({"period": period, "low": vals["low"], "middle": vals["middle"], "high": vals["high"],
                       "rough": bool(rough)})

    # error replays for the window W = the horizon
    W = H
    lo_o = max(inp.mt(m_final), T - W - rmax + 1)
    db.x(f"""CREATE TABLE RP AS SELECT E.o, E.h, E.e, {ap('ft.f', 'E.e')} AS p
             FROM E JOIN F ft ON ft.m = E.m AND ft.o = {T} AND ft.h = E.h
             WHERE E.m = '{m_final}' AND E.o BETWEEN {lo_o} AND {T - W} AND E.h <= {W}""")
    rows = [o for (o,) in db.q("SELECT DISTINCT o FROM RP ORDER BY o")]
    errors, paths = [], []
    for o in rows:
        r = db.q(f"SELECT fmt(e, 10), fmt(p, {V}) FROM RP WHERE o = {o} ORDER BY h")
        errors.append([x[0] for x in r])
        paths.append([x[1] for x in r])
    agg = db.q(f"SELECT o, fmt(sum(p), {V}), fmt(min(p), {V}) FROM RP GROUP BY o ORDER BY o")

    def stats(col: str):
        if not rows:
            return None
        r = db.q(f"""WITH v AS (SELECT {col} AS x FROM RP GROUP BY o),
                     s AS (SELECT x, row_number() OVER (ORDER BY x) AS r, count(*) OVER () AS n FROM v),
                     kk AS (SELECT DISTINCT n, fdiv((n + 1) * (p10(10) - {_kv('level')}), 2 * p10(10)) AS klo0,
                                   -fdiv(-(n + 1) * (p10(10) + {_kv('level')}), 2 * p10(10)) AS khi0 FROM s),
                     k2 AS (SELECT CASE WHEN klo0 < 1 THEN 1 ELSE klo0 END AS klo,
                                   CASE WHEN klo0 < 1 THEN n ELSE least(khi0, n) END AS khi, (n + 1) // 2 AS kmid,
                                   klo0 < 1 AS rough FROM kk)
                     SELECT fmt(max(CASE WHEN r = klo THEN x END), {V}), fmt(max(CASE WHEN r = kmid THEN x END), {V}),
                            fmt(max(CASE WHEN r = khi THEN x END), {V}), any_value(rough) FROM s, k2""")[0]
        return {"low": r[0], "middle": r[1], "high": r[2], "rough": bool(r[3])}

    n_r = len(rows)
    replays = {"window": str(W), "count": str(n_r), "windows": str(db.one(f"SELECT ({n_r} + {W} - 1) // {W}")),
               "origins": [str(o) for o in rows], "errors": errors, "paths": paths,
               "totals": [a[1] for a in agg], "lowest_points": [a[2] for a in agg],
               "total": stats("sum(p)"), "lowest": stats("min(p)")}
    params = json.loads(db.one(f"SELECT params FROM F WHERE m = '{m_final}' AND o = {T} LIMIT 1"))
    return base | {"status": "forecast", "method": m_final, "params": params, "points": points, "clips": clips,
                   "replays": replays, "gates": gates}, inner
