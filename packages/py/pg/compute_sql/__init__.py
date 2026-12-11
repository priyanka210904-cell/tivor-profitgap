"""Step 8 (Analysing stage). Compute engine 2 (SQL). Written separately from engine 1, by a different person.

`pg.compute_sql.engine.run(inputs) -> dict` evaluates every registry formula as DuckDB SQL over the frozen
Parquet (exact HUGEINT arithmetic, explicit half-even division) and returns the CONTRACT.md §7 payload.
Owner: Dev 4.
"""
