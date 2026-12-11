"""SQL for Task 2, financial metrics (packages/py/pg/analysis/financial_metrics.py). Writes only metric_runs and
metric_results; reads the job's client and settings. Never writes the locked model."""

from __future__ import annotations

from typing import Any, Sequence

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

METRICS_LOCK = 4244          # pg_advisory_xact_lock(METRICS_LOCK, hashtext(job_id)): one run per job at a time


def lock_job(conn, job_id: str) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (METRICS_LOCK, job_id))


def client_of_job(conn, job_id: str) -> dict[str, Any] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute("""SELECT c.id::text AS client_id, c.is_synthetic, c.currency, c.country::text AS country,
                                     c.fy_start_month, c.fy_week_end
                              FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s""",
                           (job_id,)).fetchone()


def model_registry_sha(conn, efm_version_id: str) -> str:
    return conn.execute("SELECT registry_sha FROM efm_versions WHERE id = %s", (efm_version_id,)).fetchone()[0]


def setting(conn, key: str) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    return None if row is None else row[0]


def existing_run(conn, efm_version_id: str, definitions_sha256: bytes, engine_version: str,
                 request_sha256: bytes) -> dict[str, Any] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute("""SELECT id::text, result_sha256, calculated_at FROM metric_runs
                              WHERE efm_version_id = %s AND definitions_sha256 = %s AND engine_version = %s
                                AND request_sha256 = %s""",
                           (efm_version_id, definitions_sha256, engine_version, request_sha256)).fetchone()


def insert_run(conn, **row: Any) -> tuple[str, Any]:
    columns = list(row)
    placeholders = ", ".join("%s::actor_t" if c == "actor_kind" else "%s" for c in columns)
    out = conn.execute(f"INSERT INTO metric_runs ({', '.join(columns)}) VALUES ({placeholders}) "
                       "RETURNING id::text, calculated_at", [row[c] for c in columns]).fetchone()
    return out[0], out[1]


def insert_results(conn, run_id: str, rows: Sequence[dict[str, Any]]) -> None:
    for ordinal, r in enumerate(rows):
        conn.execute("""INSERT INTO metric_results (run_id, ordinal, period, metric_id, display_name, formula,
                                                    formula_version, inputs, value, value_text, display_text, unit,
                                                    currency, scale, rounding, calculation_status, figure_status,
                                                    tag, reason_code, explanation, review_flags)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::numeric, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                                %s, %s, %s)""",
                     (run_id, ordinal, r["period"], r["metric_id"], r["display_name"], r["formula"],
                      r["formula_version"], Jsonb(r["inputs"]), r["value"], r["value"], r["display_text"],
                      r["unit"], r["currency"], r["scale"], r["rounding"], r["calculation_status"],
                      r["figure_status"], r["tag"], r["reason_code"], r["explanation"], list(r["review_flags"])))

