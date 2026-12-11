"""Start a real job from the command line, and the reviewer's release (synthetic clients only, CLAUDE.md S6).

    python app.py new-job --client in --file bank.csv [--file bank.pdf] [--problem "..."]
    python app.py new-job --client C-DEMO --file a.pdf
    python app.py release <job id or code> [--as reviewer@tivor.local]
    python app.py clear-jobs     every synthetic client's job off Home (cancelled, never deleted; local only)

new-job does what the web's New job does (02 §19.5 jobs.create + jobs.filesComplete): it picks or adds the client
(`in` = the Indian demo client, `us` = the US demo client, or a client code), creates the job with the analyst as
owner and a different person as reviewer, stores each file as the upload page does (encrypted with the client's
key), says all the files are in (the clock starts) and lets the engine run steps 0 and 1 at once. Everything after
that is the normal flow: AI work goes on the queue for a connected Claude, and a person's decisions wait on the Job
page (python app.py why <job> says what each job is waiting for).

release records the reviewer's release of the job's latest locked model version for analysis (the analysis input
gate's A01). The web and panel controls for it are not built yet (pg.analysis.input_gate.release_for_analysis):
this calls the same action they will call, with via="web".
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine

DEFAULT_PROBLEM = "We sell a lot but there is no cash at the end of the year. (synthetic)"
LOCALES = {"IN": {"decimal": ".", "grouping": "2-2-3", "date_order": "DMY"},
           "US": {"decimal": ".", "grouping": "3-3", "date_order": "MDY"}}


def _client(conn, ref: str) -> str:
    """The client to run the job for: the demo clients by `in` / `us`, or a client by its code. Synthetic only."""
    if ref.lower() in ("in", "us"):
        cid = mock.CLIENT_IN_ID if ref.lower() == "in" else mock.CLIENT_ID
        c = mock.CLIENTS[cid]
        conn.execute("""INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month,
                                             locale, is_synthetic, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, true, %s)
                        ON CONFLICT (id) DO UPDATE SET locale = excluded.locale""",
                     (c["id"], c["code"], c["name"], c["country"], c["industry_group"], c["currency"],
                      c["fy_start_month"], json.dumps(LOCALES[c["country"]]), mock.ADMIN_ID))
    else:
        row = conn.execute("SELECT id::text FROM clients WHERE code = %s", (ref,)).fetchone()
        if row is None:
            raise SystemExit(f"No client with code {ref!r}. Use --client in, --client us, or an existing code.")
        cid = row[0]
    if not conn.execute("SELECT is_synthetic FROM clients WHERE id = %s", (cid,)).fetchone()[0]:
        raise SystemExit("This command runs jobs for test clients (sample data) only (CLAUDE.md S6).")
    return cid


def _user(conn, email: str) -> str:
    row = conn.execute("SELECT id::text FROM users WHERE email = %s AND status = 'active'", (email,)).fetchone()
    if row is None:
        raise SystemExit(f"No active user {email!r} (python app.py seed makes the demo people).")
    return row[0]


def new_job(client: str, files: list[str], problem: str = DEFAULT_PROBLEM, owner: str = "analyst@tivor.local",
            reviewer: str = "reviewer@tivor.local", vendor: str = "claude") -> tuple[str, str]:
    from services.api.routes.jobs import _new_code
    from services.api.routes.settings import snapshot_values
    from services.orchestrator.queue.dev import add_file

    paths = [Path(f) for f in files]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        raise SystemExit(f"No such file: {', '.join(missing)}")
    with connect() as conn:
        cid = _client(conn, client)
        owner_id, reviewer_id = _user(conn, owner), _user(conn, reviewer)
        if owner_id == reviewer_id:
            raise SystemExit("The reviewer must be someone other than the job owner (rule W3).")
        for uid in (owner_id, reviewer_id):
            conn.execute("""INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)
                            ON CONFLICT DO NOTHING""", (cid, uid, mock.ADMIN_ID))
        job_id, code = conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot)
               VALUES (%s, %s, %s, %s, %s, %s, 'waiting_files', %s::jsonb) RETURNING id::text, code""",
            (cid, _new_code(conn), owner_id, reviewer_id, problem.encode("utf-8"), vendor,
             json.dumps(snapshot_values(conn)))).fetchone()
        engine.start_job(conn, job_id)
    for p in paths:
        file_id, fmt = add_file(job_id, str(p))
        print(f"  added {p.name} as {fmt} ({file_id})")
    with connect() as conn:                       # "That's all the files": the clock starts (item 28)
        conn.execute("""UPDATE jobs SET files_complete_at = now(), clock_started_at = coalesce(clock_started_at, now()),
                               status = 'running' WHERE id = %s""", (job_id,))
        conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    for _ in range(40):
        with connect() as conn:
            if not engine.tick(conn, job_id):
                break
    return job_id, code


def release(ref: str, reviewer: str = "reviewer@tivor.local") -> dict:
    from pg.analysis.input_gate import release_for_analysis

    with connect() as conn:
        row = conn.execute("SELECT id::text FROM jobs WHERE id::text = %s OR code = %s", (ref, ref)).fetchone()
        if row is None:
            raise SystemExit(f"No job {ref!r}.")
        version = conn.execute("SELECT max(version) FROM efm_versions WHERE job_id = %s", (row[0],)).fetchone()[0]
        if version is None:
            raise SystemExit("This job has no locked model yet (step 8 has not passed).")
        out = release_for_analysis(conn, row[0], version, _user(conn, reviewer), via="web")
        conn.execute("SELECT pg_notify('job_changed', %s)", (row[0],))
    return out


def clear_jobs() -> int:
    """Take every job of a synthetic client off Home and out of the engine: status `cancelled` (Home hides it) and its
    open AI work cancelled. Nothing is deleted (the audit log and the files stay, CLAUDE.md C7 #32); a real client's
    jobs are never touched. Local and test stacks only."""
    from pg.auth.config import is_local

    if not is_local():
        raise SystemExit("Refused: clear-jobs runs only on a local stack (PG_ENV local or test).")
    with connect() as conn:
        ids = [r[0] for r in conn.execute(
            """SELECT j.id FROM jobs j JOIN clients c ON c.id = j.client_id
               WHERE c.is_synthetic AND j.status::text NOT IN ('draft', 'cancelled', 'purged', 'archived')""").fetchall()]
        # a draft is already hidden from Home and never run by the engine, and the jobs table only lets a job leave
        # `draft` once it has a reviewer, a problem and an AI (0001 CHECK; CLAUDE.md §9.2 item 85): drafts stay as they are
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE job_id = ANY(%s)
                          AND status IN ('queued', 'claimed')""", (ids,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = ANY(%s)", (ids,))
    return len(ids)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="app.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new-job")
    n.add_argument("--client", default="in")
    n.add_argument("--file", action="append", required=True)
    n.add_argument("--problem", default=DEFAULT_PROBLEM)
    n.add_argument("--owner", default="analyst@tivor.local")
    n.add_argument("--reviewer", default="reviewer@tivor.local")
    sub.add_parser("clear-jobs")
    rr = sub.add_parser("rerun")
    rr.add_argument("--job", required=True)
    rr.add_argument("--from", dest="from_step", required=True)
    rr.add_argument("--through", dest="through_step")
    r = sub.add_parser("release")
    r.add_argument("job")
    r.add_argument("--as", dest="reviewer", default="reviewer@tivor.local")
    args = parser.parse_args(argv)
    if args.cmd == "clear-jobs":
        print(f"Cleared {clear_jobs()} job(s): they no longer show on Home and the engine leaves them alone. "
              "Nothing was deleted.")
        return 0
    if args.cmd == "rerun":
        from services.orchestrator.rerun import rerun_from
        with connect() as conn:
            row = conn.execute("SELECT id::text FROM jobs WHERE id::text = %s OR code = %s",
                               (args.job, args.job)).fetchone()
            if row is None:
                raise SystemExit(f"No job {args.job!r}.")
            marked = rerun_from(conn, row[0], args.from_step, args.through_step)
        print(f"{len(marked)} step row(s) will re-run from step {args.from_step}; earlier steps are kept. "
              "Keep the orchestrator running.")
        return 0
    if args.cmd == "new-job":
        job_id, code = new_job(args.client, args.file, args.problem, args.owner, args.reviewer)
        print(f"Job {code} ({job_id}) started. Next: keep `python app.py orchestrator` (or `live`) running, open "
              f"Claude Code with Tivor added and say 'pick up my Tivor work'. `python app.py why {code}` says what "
              "it is waiting for.")
    else:
        out = release(args.job, args.reviewer)
        print(f"Released version {out['efm_version']} for analysis.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
