"""Local-dev helpers for trying the queue with a real Claude Code worker. Synthetic demo job only.

    python app.py presence                      # "I'm at my desk" for the demo analyst (15 minutes)
    python app.py post-task --kind read_b       # put one sample task on the demo job's queue
    python app.py demo-job                      # a new synthetic running job; the engine posts its step-2 work

`presence` stands in for the web tab's heartbeat (03 §7.2) until the web app sends it.
"""

from __future__ import annotations

import argparse

from pg.db.connect import connect
from services.api import mock
from services.orchestrator.areas import area_list_text
from services.orchestrator.queue import post_task
from services.orchestrator.queue.slices import add_slice

SAMPLE_TASKS = {
    "read_b": dict(step_no=4, role_class="worker", schema_id="reading", model_tier="standard"),
    "scope": dict(step_no=2, role_class="worker", schema_id="scoping", model_tier="judgment"),
    "extraction_test": dict(step_no=5, role_class="tester", schema_id="test_findings", model_tier="standard"),
}


def record_presence(email: str, kind: str = "web_heartbeat") -> None:
    with connect() as conn:
        conn.execute(
            """INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
               SELECT id, now(), %s FROM users WHERE email = %s
               ON CONFLICT (user_id) DO UPDATE SET last_human_signal_at = now(),
                                                   last_signal_kind = EXCLUDED.last_signal_kind""",
            (kind, email),
        )


def _sample_inputs(conn, kind: str) -> list[str]:
    """Synthetic inputs so a worker can fetch something real (scope: problem, file list, area list; 03 §6.4)."""
    if kind != "scope":
        return []
    job = mock.JOBS[mock.JOB_ID]
    names = "\n".join(f["name"] for f in mock.FILES.values())
    return [add_slice(conn, job_id=mock.JOB_ID, kind="problem", route="blind", content=job["problem"]),
            add_slice(conn, job_id=mock.JOB_ID, kind="file_list", route="blind", content=names),
            add_slice(conn, job_id=mock.JOB_ID, kind="area_list", route="blind", content=area_list_text())]


def post_sample(kind: str) -> str:
    spec = SAMPLE_TASKS[kind]
    with connect() as conn:
        return post_task(conn, job_id=mock.JOB_ID, kind=kind, vendor_required="claude",
                         input_slice_ids=_sample_inputs(conn, kind), prompt_id=kind, prompt_version="v1",
                         schema_version="v1", priority=100, **spec)


DEMO_PROBLEM = "We work hard all year but there is no profit and no cash left at the end. (synthetic demo)"


def demo_job() -> tuple[str, str, list[tuple[str, str]]]:
    """A new synthetic job with the clock started and no files. The demo starts at step 2, so steps 0-1 (the
    checklist and intake) are marked skipped with that reason; the engine then runs step 2 for real."""
    import uuid

    from services.orchestrator import engine

    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, %s, 'claude', 'running', '{}'::jsonb, now(), now()) RETURNING id, code""",
            (mock.CLIENT_ID, f"D-{uuid.uuid4().hex[:6]}", mock.ANALYST_ID, mock.REVIEWER_ID,
             DEMO_PROBLEM.encode())).fetchone()[0])
        engine.start_job(conn, job)
        conn.execute("""UPDATE job_steps SET status = 'skipped',
                               skip_reason = 'dev demo job: starts at step 2'
                        WHERE job_id = %s AND step_no IN (0, 1) AND sub_step IS NULL""", (job,))
    for _ in range(10):
        with connect() as conn:
            if not engine.tick(conn, job):
                break
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job,)).fetchone()[0]
        tasks = [(r[0], r[1]) for r in conn.execute(
            "SELECT id::text, kind FROM tasks WHERE job_id = %s ORDER BY created_at", (job,)).fetchall()]
    return job, code, tasks


def add_file(job_id: str, path: str) -> tuple[str, str]:
    """Store a synthetic file into a job, as the upload page does (dev stand-in): encrypted with the client key."""
    from pathlib import Path as _Path

    from pg.crypto.files import store_file
    from pg.intake.fingerprint import detect_format

    data = _Path(path).read_bytes()
    with connect() as conn:
        file_id = store_file(conn, job_id, _Path(path).name, data, "web", None)
    return file_id, detect_format(data, path)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("presence")
    p.add_argument("--user", default="analyst@tivor.local")
    t = sub.add_parser("post-task")
    t.add_argument("--kind", default="read_b", choices=sorted(SAMPLE_TASKS))
    sub.add_parser("demo-job")
    f = sub.add_parser("add-file")
    f.add_argument("--job", required=True)
    f.add_argument("--path", required=True)
    args = parser.parse_args()
    if args.cmd == "presence":
        record_presence(args.user)
        print(f"{args.user} is marked present for 15 minutes")
    elif args.cmd == "add-file":
        file_id, fmt = add_file(args.job, args.path)
        print(f"added {fmt} file {file_id} to job {args.job}")
    elif args.cmd == "demo-job":
        job, code, tasks = demo_job()
        print(f"demo job {code} ({job}) is running")
        for task_id, kind in tasks:
            print(f"  {kind:<12} task {task_id}")
    else:
        print(f"posted {args.kind} task {post_sample(args.kind)} on the demo job")


if __name__ == "__main__":
    main()
