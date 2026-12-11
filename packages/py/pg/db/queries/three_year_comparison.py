"""SQL for Task 3, three-year comparison (packages/py/pg/analysis/three_year_comparison.py). Reads only: a Task 2
run and its result rows, the job's client form, the latest analysis-input-gate decision, and the job's checked
files. Writes nothing (no gate decision, no audit row), so it can run inside any caller transaction."""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


def _one(conn, sql: str, params: tuple) -> dict[str, Any] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchone()


def _all(conn, sql: str, params: tuple) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def metric_run(conn, run_id: str) -> dict[str, Any] | None:
    return _one(conn, """SELECT r.id::text AS run_id, r.job_id::text, r.client_id::text, r.efm_version_id::text,
                                r.efm_version, r.efm_sha256, r.gate_result_id::text, r.definitions_sha256,
                                r.engine_version, m.r2_key, c.country::text AS country, c.fy_start_month,
                                c.is_synthetic, c.fy_week_end
                         FROM metric_runs r JOIN efm_versions m ON m.id = r.efm_version_id
                         JOIN clients c ON c.id = r.client_id
                         WHERE r.id = %s""", (run_id,))


def metric_results(conn, run_id: str) -> list[dict[str, Any]]:
    return _all(conn, """SELECT id::text, ordinal, period, metric_id, display_name, formula_version, value_text,
                                unit, currency, scale, calculation_status, figure_status, tag, reason_code
                         FROM metric_results WHERE run_id = %s ORDER BY ordinal""", (run_id,))


def latest_input_gate(conn, job_id: str, gate_key: str) -> dict[str, Any] | None:
    """Task 1's latest recorded decision on the job's step-10 row, and whether its version is still current."""
    return _one(conn, """SELECT g.id::text AS gate_result_id, g.outcome, g.efm_version_id::text, g.checks,
                                (j.current_efm_id = g.efm_version_id) AS is_current,
                                (SELECT max(version) FROM efm_versions WHERE job_id = j.id) =
                                  (SELECT version FROM efm_versions WHERE id = g.efm_version_id) AS is_latest
                         FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                         JOIN jobs j ON j.id = s.job_id
                         WHERE s.job_id = %s AND s.step_no = 10 AND s.sub_step IS NULL AND s.file_id IS NULL
                           AND s.area_key IS NULL AND g.gate_key = %s
                         ORDER BY g.attempt DESC LIMIT 1""", (job_id, gate_key))


def checked_file_periods(conn, job_id: str) -> list[dict[str, Any]]:
    """Date coverage of the job's files whose reading passed and that no person excluded (as Task 1's P04)."""
    return _all(conn, """SELECT f.id::text, f.period_from, f.period_to FROM files f
                         WHERE f.job_id = %s AND f.status = 'checked'
                           AND NOT EXISTS (SELECT 1 FROM job_steps s WHERE s.file_id = f.id
                                             AND s.status IN ('excluded','excluded_unproven'))
                         ORDER BY f.id""", (job_id,))
