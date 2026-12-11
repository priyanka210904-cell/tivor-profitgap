"""Home and jobs (03 §8.3): #8 pg_home, #10 pg_job_get. Read-only; only clients the person may see."""

from __future__ import annotations

from typing import TypedDict

from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from services.mcp.caller import current_caller, require_client
from services.mcp.server import mcp

STAGES = ["Intake and scope", "Read, verify and lock", "Build financial model", "Diagnose and produce", "Review and publish"]   # the 5 stages (owner, 2026-12-09)


class JobCard(TypedDict):
    job_id: str
    code: str
    client: str
    stage: str
    status: str
    trust: str
    my_part: str


class Home(TypedDict):
    needs_you: list[str]
    jobs: list[JobCard]
    heads_up: list[str]


@mcp.catalog_tool
def pg_home() -> Home:
    me = current_caller()
    with connect() as conn:
        rows = conn.execute(
            """SELECT j.id::text, j.code, c.name, j.stage, j.status::text, j.trust::text,
                      CASE WHEN j.owner_id = %(me)s THEN 'owner' ELSE 'reviewer' END
               FROM jobs j JOIN clients c ON c.id = j.client_id
               WHERE (j.owner_id = %(me)s OR j.reviewer_id = %(me)s) AND j.client_id = ANY(%(clients)s::uuid[])
                 AND j.status NOT IN ('archived','purged','cancelled')
               ORDER BY j.created_at DESC""",
            {"me": me.user_id, "clients": list(me.client_ids)},
        ).fetchall()
    jobs = [{"job_id": r[0], "code": r[1], "client": r[2], "stage": STAGES[r[3]], "status": r[4],
             "trust": r[5], "my_part": r[6]} for r in rows]
    return {"needs_you": [], "jobs": jobs, "heads_up": []}


class Stage(TypedDict):
    name: str
    state: str          # done | current | not_started


class JobDetail(TypedDict):
    job_id: str
    code: str
    client: str
    owner: str
    reviewer: str | None
    job_ai: str | None
    cross_check: bool
    check_every_number: bool
    status: str
    trust: str
    stages: list[Stage]
    steps: list[dict]


@mcp.catalog_tool
def pg_job_get(job_id: str) -> JobDetail:
    me = current_caller()
    with connect() as conn:
        try:
            job = conn.execute(
                """SELECT j.id::text, j.code, j.client_id::text, c.name, o.display_name, r.display_name,
                          j.ai_vendor::text, j.ai_mode, j.check_every_number, j.status::text, j.trust::text, j.stage
                   FROM jobs j JOIN clients c ON c.id = j.client_id JOIN users o ON o.id = j.owner_id
                   LEFT JOIN users r ON r.id = j.reviewer_id WHERE j.id = %s::uuid""",
                (job_id,),
            ).fetchone()
        except Exception:
            job = None
        if job is None:
            raise not_found("job")
        require_client(conn, me, job[2])
        steps = conn.execute(
            """SELECT step_no, sub_step, status::text FROM job_steps WHERE job_id = %s AND file_id IS NULL
               ORDER BY step_no, sub_step NULLS FIRST""", (job_id,),
        ).fetchall()
    current = job[11]
    stages = [{"name": name, "state": "done" if i < current else "current" if i == current else "not_started"}
              for i, name in enumerate(STAGES)]
    return {
        "job_id": job[0], "code": job[1], "client": job[3], "owner": job[4], "reviewer": job[5],
        "job_ai": job[6], "cross_check": job[7] == "cross_vendor", "check_every_number": job[8],
        "status": job[9], "trust": job[10], "stages": stages,
        "steps": [{"step": s[0], "sub_step": s[1], "status": s[2]} for s in steps],
    }


__all__ = ["pg_home", "pg_job_get", "TivorError"]
