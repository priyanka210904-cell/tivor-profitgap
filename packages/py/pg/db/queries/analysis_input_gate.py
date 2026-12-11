"""SQL for the analysis input gate (packages/py/pg/analysis/input_gate).

Reads only, except the gate's own rows: the step-10 job row it decides for, its gate_results row, and that
row's move from `locked` to `ready` on a pass (02 §9.2: one transition = job_steps + gate_results + audit).
Nothing here writes efm_versions, fact_store_versions, or any record the locked model is built from.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Sequence

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

GATE_LOCK = 4243                 # pg_advisory_xact_lock(GATE_LOCK, hashtext(job_id)): one decision per job at a time
ANALYSIS_STEP = 10               # 04 step 10, Analyse
OPEN_QUESTION = ("draft", "neutral_ok", "open")
OPEN_FINDING = ("open", "confirmed", "sent_to_third_method")
_JOB_LEVEL = "sub_step IS NULL AND file_id IS NULL AND area_key IS NULL"


def _one(conn, sql: str, params: Sequence[Any]) -> dict[str, Any] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchone()


def _all(conn, sql: str, params: Sequence[Any]) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


# --- reads -----------------------------------------------------------------------------------------------

def lock_job(conn, job_id: str) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (GATE_LOCK, job_id))


def db_now(conn) -> datetime:
    return conn.execute("SELECT now()").fetchone()[0]


def job(conn, job_id: str) -> dict[str, Any] | None:
    return _one(conn, """SELECT id::text, client_id::text, code, owner_id::text, status::text,
                                current_efm_id::text, registry_sha, gaps_accepted_at
                         FROM jobs WHERE id = %s""", (job_id,))


def client(conn, client_id: str) -> dict[str, Any] | None:
    return _one(conn, "SELECT country::text, currency, fy_start_month, fy_week_end FROM clients WHERE id = %s", (client_id,))


def model_versions(conn, job_id: str, version: int) -> list[dict[str, Any]]:
    return _all(conn, """SELECT id::text, job_id::text, client_id::text, version, fact_store_id::text, sha256,
                                r2_key, engine_py_sha, engine_sql_sha, engines_equal, xtests_passed,
                                registry_sha, built_at
                         FROM efm_versions WHERE job_id = %s AND version = %s ORDER BY id""", (job_id, version))


def model_version_summary(conn, job_id: str) -> tuple[int, int | None]:
    count, latest = conn.execute("SELECT count(*), max(version) FROM efm_versions WHERE job_id = %s",
                                 (job_id,)).fetchone()
    return count, latest


def fact_store(conn, fact_store_id: str) -> dict[str, Any] | None:
    return _one(conn, """SELECT id::text, job_id::text, version, merkle_root, trace_sample_passed
                         FROM fact_store_versions WHERE id = %s""", (fact_store_id,))


def job_level_steps(conn, job_id: str, step_nos: Sequence[int]) -> dict[int, dict[str, Any]]:
    rows = _all(conn, f"""SELECT step_no, id::text, status::text, attempt, efm_version, finished_at
                          FROM job_steps WHERE job_id = %s AND step_no = ANY(%s) AND {_JOB_LEVEL}""",
                (job_id, list(step_nos)))
    return {row["step_no"]: row for row in rows}


def latest_step_gate(conn, job_step_id: str) -> dict[str, Any] | None:
    """The step's own exit gate (gate_key NULL), latest attempt of its latest run. A re-run starts the try count
    again (CLAUDE.md §9.2 item 93), so the highest attempt alone can be an earlier run's: order by run first."""
    return _one(conn, """SELECT id::text, attempt, passed,
                                CASE jsonb_typeof(checks) WHEN 'array' THEN jsonb_array_length(checks) ELSE 0 END
                                  AS check_count,
                                decided_at
                         FROM gate_results WHERE job_step_id = %s AND gate_key IS NULL
                         ORDER BY run DESC, attempt DESC, decided_at DESC LIMIT 1""", (job_step_id,))


# Questions whose answer never changes the locked model: a required figure with no value (hold / send back / go
# ahead without it; it stays not measurable either way), so V07 does not ask for a rebuild after one (2026-11-20).
NO_REBUILD_FORKS = "8:S09:required_missing@%"


def question_state(conn, job_id: str) -> dict[str, Any]:
    return _one(conn, """SELECT count(*) FILTER (WHERE status = ANY(%s)) AS open_questions,
                                count(*) FILTER (WHERE kind = 'gap' AND status = ANY(%s)) AS open_gap_questions,
                                greatest(max(answered_at) FILTER (WHERE fork_key NOT LIKE %s),
                                         max(finished_at) FILTER (WHERE fork_key NOT LIKE %s)) AS last_answer_at
                         FROM questions WHERE job_id = %s""",
                (list(OPEN_QUESTION), list(OPEN_QUESTION), NO_REBUILD_FORKS, NO_REBUILD_FORKS, job_id))


def open_escalations(conn, job_id: str) -> int:
    return conn.execute("SELECT count(*) FROM escalations WHERE job_id = %s AND closed_at IS NULL",
                        (job_id,)).fetchone()[0]


def open_blocking_findings(conn, job_id: str) -> int:
    return conn.execute("""SELECT count(*) FROM findings
                           WHERE job_id = %s AND severity = 'blocking' AND status = ANY(%s)""",
                        (job_id, list(OPEN_FINDING))).fetchone()[0]


def in_scope_files(conn, job_id: str) -> list[dict[str, Any]]:
    """Files whose reading passed and that no person excluded (04 §7.2; item 90)."""
    return _all(conn, """SELECT f.id::text, f.sha256, f.period_from, f.period_to
                         FROM files f
                         WHERE f.job_id = %s AND f.status = 'checked'
                           AND NOT EXISTS (SELECT 1 FROM job_steps s WHERE s.file_id = f.id
                                             AND s.status IN ('excluded','excluded_unproven'))
                         ORDER BY f.id""", (job_id,))


def setting(conn, key: str) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    return None if row is None else row[0]


def releases(conn, efm_version_id: str) -> list[dict[str, Any]]:
    """Release decisions for one exact model version, newest first."""
    return _all(conn, """SELECT d.id::text, d.decided_by::text, d.via, d.decided_at,
                                u.status AS user_status, u.roles::text[] AS roles
                         FROM human_decisions d JOIN users u ON u.id = d.decided_by
                         WHERE d.kind = 'release_for_analysis' AND d.efm_version_id = %s
                         ORDER BY d.decided_at DESC, d.id""", (efm_version_id,))


def id_confirmations(conn, efm_version_id: str) -> list[dict[str, Any]]:
    """S08: people's confirmations of the figure ids of one exact model version, newest first."""
    return _all(conn, """SELECT d.id::text, d.decided_by::text, d.via, d.decided_at, d.payload_enc AS ids_sha256,
                                u.status AS user_status, u.roles::text[] AS roles
                         FROM human_decisions d JOIN users u ON u.id = d.decided_by
                         WHERE d.kind = 'confirm_metric_ids' AND d.efm_version_id = %s
                         ORDER BY d.decided_at DESC, d.id""", (efm_version_id,))


def confirmation_audit_seq(conn, job_id: str, user_id: str, ids_sha256: bytes) -> int | None:
    row = conn.execute("""SELECT seq FROM audit_events
                          WHERE action = 'metrics.confirm_ids' AND outcome = 'ok' AND job_id = %s AND user_id = %s
                            AND output_sha256 = %s
                          ORDER BY seq DESC LIMIT 1""", (job_id, user_id, ids_sha256)).fetchone()
    return None if row is None else row[0]


def release_audit_seq(conn, job_id: str, user_id: str, model_sha256: bytes) -> int | None:
    row = conn.execute("""SELECT seq FROM audit_events
                          WHERE action = 'model.release' AND outcome = 'ok' AND job_id = %s AND user_id = %s
                            AND output_sha256 = %s
                          ORDER BY seq DESC LIMIT 1""", (job_id, user_id, model_sha256)).fetchone()
    return None if row is None else row[0]


def no_update_tables(conn, tables: Sequence[str]) -> frozenset[str]:
    """Tables with an enabled BEFORE UPDATE row trigger running forbid_change() (tgtype bits: 2 BEFORE, 16 UPDATE)."""
    rows = conn.execute("""SELECT DISTINCT c.relname FROM pg_trigger t
                           JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_proc p ON p.oid = t.tgfoid
                           WHERE NOT t.tgisinternal AND t.tgenabled <> 'D' AND p.proname = 'forbid_change'
                             AND (t.tgtype::int & 2) <> 0 AND (t.tgtype::int & 16) <> 0
                             AND c.relname = ANY(%s)""", (list(tables),)).fetchall()
    return frozenset(r[0] for r in rows)


SALES_GO_AHEAD = "analysis:no_sales_records@"    # pg.facts.record_sales_go_ahead (owner rule 2026-11-19)


def sales_go_ahead_years(conn, client_id: str, job_id: str) -> frozenset[str]:
    """Fiscal years of this job for which a named person recorded "go ahead without this year's sales records"
    (an active fact of this job; the subject is stored in the clear, the statement is not read here)."""
    rows = conn.execute(
        """SELECT subject FROM client_facts_current WHERE client_id = %s AND job_id = %s AND kind = 'question_answer'
             AND status = 'active' AND recorded_by IS NOT NULL AND subject LIKE %s""",
        (client_id, job_id, SALES_GO_AHEAD + "%")).fetchall()
    return frozenset(r[0][len(SALES_GO_AHEAD):] for r in rows)


def fact_codes(conn, client_id: str, codes: Sequence[str]) -> frozenset[str]:
    rows = conn.execute("SELECT DISTINCT fact_code FROM client_facts WHERE client_id = %s AND fact_code = ANY(%s)",
                        (client_id, list(codes))).fetchall()
    return frozenset(r[0] for r in rows)


def latest_decision(conn, job_id: str, gate_key: str) -> dict[str, Any] | None:
    """This gate's latest recorded decision on the job's step-10 row."""
    return _one(conn, f"""SELECT g.id::text AS gate_result_id, g.attempt, g.outcome,
                                 g.efm_version_id::text AS efm_version_id, g.checks
                          FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                          WHERE s.job_id = %s AND s.step_no = %s AND {_JOB_LEVEL} AND g.gate_key = %s
                          ORDER BY g.attempt DESC LIMIT 1""", (job_id, ANALYSIS_STEP, gate_key))


def admission_still_current(conn, job_id: str, efm_version_id: str, gate_result_id: str,
                            gate_key: str) -> dict[str, Any] | None:
    """The admitted version is still the job's current one, and the latest decision of this gate on the
    step-10 job row is that same passing decision. Returns the model's storage key and fingerprint."""
    return _one(conn, """
        SELECT m.version, m.sha256, m.r2_key
        FROM jobs j JOIN efm_versions m ON m.id = %s AND m.job_id = j.id
        WHERE j.id = %s AND j.current_efm_id = m.id
          AND m.version = (SELECT max(version) FROM efm_versions WHERE job_id = j.id)
          AND (SELECT g.id FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
               WHERE s.job_id = j.id AND s.step_no = %s
                 AND s.sub_step IS NULL AND s.file_id IS NULL AND s.area_key IS NULL
                 AND g.gate_key = %s
               ORDER BY g.attempt DESC LIMIT 1) = %s::uuid
          AND EXISTS (SELECT 1 FROM gate_results WHERE id = %s::uuid AND outcome = 'pass'
                        AND efm_version_id = m.id)""",
                (efm_version_id, job_id, ANALYSIS_STEP, gate_key, gate_result_id, gate_result_id))


# --- writes: the gate's own rows only ----------------------------------------------------------------------

def analysis_step_row(conn, job_id: str, client_id: str, max_attempts: int) -> str:
    """The step-10 job row the gate decides for. Created `locked` if no row exists yet (02 §9.2)."""
    row = conn.execute(f"""SELECT id::text FROM job_steps
                           WHERE job_id = %s AND step_no = %s AND {_JOB_LEVEL}""",
                       (job_id, ANALYSIS_STEP)).fetchone()
    if row:
        return row[0]
    return conn.execute("""INSERT INTO job_steps (job_id, client_id, step_no, status, max_attempts)
                           VALUES (%s, %s, %s, 'locked', %s) RETURNING id::text""",
                        (job_id, client_id, ANALYSIS_STEP, max_attempts)).fetchone()[0]


def next_gate_attempt(conn, job_step_id: str, gate_key: str) -> int:
    return conn.execute("""SELECT coalesce(max(attempt), 0) + 1 FROM gate_results
                           WHERE job_step_id = %s AND gate_key = %s""", (job_step_id, gate_key)).fetchone()[0]


def insert_gate_result(conn, *, job_step_id: str, attempt: int, passed: bool, checks: list[dict[str, Any]],
                       code_version: str, gate_key: str, outcome: str, efm_version_id: str | None,
                       evidence_sha256: bytes) -> tuple[str, datetime]:
    row = conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version, gate_key,
                                                    outcome, efm_version_id, evidence_sha256)
                          VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                          RETURNING id::text, decided_at""",
                       (job_step_id, attempt, passed, Jsonb(checks), code_version, gate_key, outcome,
                        efm_version_id, evidence_sha256)).fetchone()
    return row[0], row[1]


def open_analysis_step(conn, job_step_id: str, efm_version: int) -> bool:
    """On a pass: the step-10 job row moves locked (or stale) -> ready, bound to the admitted version."""
    row = conn.execute("""UPDATE job_steps SET status = 'ready', efm_version = %s
                          WHERE id = %s AND status IN ('locked','stale') RETURNING id""",
                       (efm_version, job_step_id)).fetchone()
    return row is not None
