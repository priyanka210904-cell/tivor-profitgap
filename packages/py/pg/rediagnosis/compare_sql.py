"""Engine 2 for the quarterly comparison: the change and percentage of every comparable row computed in DuckDB SQL,
and the both-engines check (H-5, N12).

    from pg.rediagnosis.compare_sql import both_engines
    rows = both_engines(compare_sets(before, after, pairs, polarity).rows)   # raises EnginesDiffer on any mismatch

The SQL never sees compare.py's results: it gets only the two values and the change kind, and works on exact HUGEINT
counts of 10^-10 units with the same round-half-even macro as the step-8 SQL engine (pg/compute_sql/engine.py). No
binary floating point anywhere.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Sequence

import duckdb

from pg.rediagnosis.compare import PCT_SCALE, DiffRow, _plain

SCALE = 10
UNIT = 10 ** SCALE
LIMIT = 10 ** 27          # |value| × 10^10 × 10^10 must stay inside HUGEINT (2^127 ≈ 1.7 × 10^38)

_MACRO = """
CREATE MACRO pg_rhe(n, d) AS (
  CASE WHEN n IS NULL OR d IS NULL OR d = 0 THEN NULL
  ELSE (CASE WHEN (n < 0) <> (d < 0) THEN -1 ELSE 1 END)
       * ((abs(n) // abs(d))
          + (CASE WHEN 2 * (abs(n) % abs(d)) > abs(d) THEN 1
                  WHEN 2 * (abs(n) % abs(d)) = abs(d) AND (abs(n) // abs(d)) % 2 = 1 THEN 1
                  ELSE 0 END))
  END
)
"""

_SQL = f"""
SELECT i,
       a_u - b_u AS delta_u,
       CASE WHEN kind = 'change' AND b_u > 0 AND a_u >= 0
            THEN pg_rhe((a_u - b_u) * CAST({10 ** PCT_SCALE} AS HUGEINT), b_u) END AS pct_u,
       CASE WHEN kind <> 'change' THEN NULL
            WHEN b_u = 0 AND a_u = 0 THEN NULL
            WHEN b_u = 0 THEN 'new'
            WHEN b_u < 0 THEN 'negative_base'
            WHEN a_u < 0 THEN 'changed_sign' END AS pct_note
FROM rows ORDER BY i
"""


class EnginesDiffer(RuntimeError):
    """The two engines disagree on a comparison number (H-5): the step is blocked and a person sees the row."""


def _units(value: str) -> int:
    d = Decimal(value)
    u = d.scaleb(SCALE)
    if u != u.to_integral_value():
        raise ValueError(f"{value!r} has more than {SCALE} decimal places")
    u = int(u)
    if abs(u) > LIMIT:
        raise ValueError(f"{value!r} is too large for an exact comparison")
    return u


def _from_units(u: int | None) -> str | None:
    return None if u is None else _plain(Decimal(u).scaleb(-SCALE))


def sql_numbers(rows: Sequence[DiffRow]) -> list[tuple[str | None, str | None, str | None]]:
    """(change, pct_change, pct_note) for each row, from DuckDB. Non-comparable rows give (None, None, None)."""
    data = [(i, r.change_kind, _units(r.value_before), _units(r.value_after))
            for i, r in enumerate(rows) if r.comparable]
    out: list[tuple[str | None, str | None, str | None]] = [(None, None, None)] * len(rows)
    if not data:
        return out
    con = duckdb.connect(":memory:")
    try:
        con.execute(_MACRO)
        con.execute("CREATE TABLE rows (i INTEGER, kind VARCHAR, b_u HUGEINT, a_u HUGEINT)")
        con.executemany("INSERT INTO rows VALUES (?, ?, ?, ?)", [(i, k, str(b), str(a)) for i, k, b, a in data])
        for i, delta_u, pct_u, note in con.execute(_SQL).fetchall():
            out[i] = (_from_units(int(delta_u)), _from_units(None if pct_u is None else int(pct_u)), note)
    finally:
        con.close()
    return out


def both_engines(rows: Iterable[DiffRow]) -> tuple[DiffRow, ...]:
    """Return the rows when engine 1 (compare.py) and engine 2 (this file) agree exactly on every number; else raise
    EnginesDiffer naming each row that differs."""
    rows = tuple(rows)
    diffs = []
    for r, (change, pct, note) in zip(rows, sql_numbers(rows)):
        if (r.change_dec, r.pct_change, r.pct_note) != (change, pct, note):
            diffs.append(f"{r.metric_id} {r.period_before}→{r.period_after}: python "
                         f"{(r.change_dec, r.pct_change, r.pct_note)} sql {(change, pct, note)}")
    if diffs:
        raise EnginesDiffer("the two engines disagree: " + "; ".join(diffs))
    return rows


def sql_broken_carry_overs(items) -> list[str]:
    """H-4 on engine 2: the accounts whose opening differs from last quarter's closing, compared as exact integers."""
    items = list(items)
    if not items:
        return []
    con = duckdb.connect(":memory:")
    try:
        con.execute("CREATE TABLE bal (account VARCHAR, c_u HUGEINT, o_u HUGEINT)")
        units = lambda v: None if v is None else str(_units(v))      # noqa: E731  a missing side stays NULL
        con.executemany("INSERT INTO bal VALUES (?, ?, ?)",
                        [(c.account, units(c.closing_before), units(c.opening_after)) for c in items])
        return [r[0] for r in con.execute(
            "SELECT account FROM bal WHERE c_u IS DISTINCT FROM o_u OR c_u IS NULL ORDER BY account").fetchall()]
    finally:
        con.close()


def carry_overs_both_engines(items):
    """H-4 and H-5 together: the broken balances, when both engines name the same ones; else EnginesDiffer."""
    from pg.rediagnosis.compare import broken_carry_overs

    items = list(items)
    py = broken_carry_overs(items)
    if sorted(c.account for c in py) != sql_broken_carry_overs(items):
        raise EnginesDiffer("the two engines disagree on which balances carry over")
    return py
