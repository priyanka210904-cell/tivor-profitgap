"""Sub-step 10c-1 compute (build/15-FORECAST-TEAM.md §5, §10.2): two forecast engines, back-tests, gates.

backtest  the shared contract: parsed registry, prepared input, G-F3, canonical JSON
engine_py engine A (Python Decimal)
engine_sql engine B (DuckDB SQL)
compute   `compute(conn, job_id, efm_version)`: both engines, G-F9 byte comparison, forecasts rows
"""
