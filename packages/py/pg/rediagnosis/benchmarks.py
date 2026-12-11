"""Industry comparison lines for "Since last time" (change request Part B, B3; add-on C-00.4, C-10).

    from pg.rediagnosis.benchmarks import comparison_lines
    comparison_lines(conn, job_id)       # [] until the external-data store holds a like-for-like line for this job

The lines themselves are made by pg.ext.compare (slice 4) and stored in ext_comparison; this module only reads them
for the views. Each is context, never a target or a score, and always carries its source and "as of".
"""

from __future__ import annotations


def comparison_lines(conn, job_id: str) -> list[dict]:
    if conn.execute("SELECT to_regclass('ext_comparison')").fetchone()[0] is None:
        return []
    from pg.ext.compare import stored_lines
    return stored_lines(conn, job_id)
