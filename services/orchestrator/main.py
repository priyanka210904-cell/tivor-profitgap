"""The orchestrator process (02 §9.3).

    python app.py orchestrator    run the loop: every 15 s (and on NOTIFY job_changed), tick every active job
    python app.py steps           the real job engine: which steps are built, and where the latest job stands
    python app.py steps --job J-… the same for one job (by code or id); read only, the orchestrator does the ticking
    python app.py steps --offline the console's walk with no database (only steps 6-8 can run there)

Only one orchestrator acts at a time: the leader holds a Postgres advisory lock for as long as it runs.
"""

from __future__ import annotations

import time

from pg.core.log import get_logger
from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine, monitor
from services.orchestrator.steps import STEPS

log = get_logger(__name__)

TICK_SECONDS = 15
LEADER_LOCK = 4243                     # 4242 is the audit chain's lock
RERUN_WORDS = {"late_file": "for a late file", "send_back": "sent back", "efm_changed": "the locked numbers changed",
               "refreeze": "after a re-freeze", "check_every_number": "check every number",
               "known_event": "a known event changed", "finding_changed": "a finding changed",
               "answers_applied": "answers applied"}
NAMES = {f"{s.no}": s.name for s in STEPS} | {"8a": "Compute: 2 matches and check", "10a": "Opportunity radar", "10b": "Solutions",
                                             "10c": "What's coming", "12b": "Dashboard"}


def engine_built() -> set[str]:
    """The steps the database engine has a definition for (steps_registry.py); the rest are not built yet."""
    return set(engine.default_defs())


def run_job(job: dict) -> list[dict]:
    """Run every step in order and stop at the first one that neither passes nor is skipped (not built yet).
    `engine` says the step is built in the job engine even when this walk (no database, no files) cannot run it."""
    built = engine_built()
    results = []
    for step in STEPS:
        status, note = step.run(job)
        results.append({"step": step.no, "name": step.name, "stage": step.stage, "status": status, "note": note,
                        "real": step.real, "engine": str(step.no) in built})
        if status not in ("passed", "skipped"):
            break
    return results


def active_jobs(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT id::text FROM jobs WHERE status = ANY(%s::job_status_t[]) ORDER BY created_at",
        (list(engine.ACTIVE_JOB),)).fetchall()]


def tick_all() -> int:
    """One pass over every active job; each job ticks until nothing changes. Returns the number of jobs."""
    with connect() as conn:
        jobs = active_jobs(conn)
    try:                                              # a task whose AI session died stays "claimed" until its hold is
        from services.orchestrator.queue.leases import expire_leases   # ended; only MCP calls and `drive` ended
        with connect() as conn:                       # them, so a step waited hours (J-2026-41D95A step 8, 2026-12-02)
            expire_leases(conn)
    except Exception:
        log.exception("expired AI task holds could not be ended; the loop goes on")
    with connect() as conn:
        monitor.run_once(conn)                        # alerts M4/M5 (07 §6.3): waiting for an AI helper
    for job_id in jobs:
        try:                                          # one failing job is logged and skipped; it never stops the
            _tick_job(job_id)                         # other jobs (its own steps keep their state for next pass)
        except Exception:
            log.exception("job %s could not be ticked; the other jobs go on", job_id)
    from services.orchestrator.ship_step import run_waiting   # step 15: publish + outside probes outside any tick,
    run_waiting()                                             # then follow-up plans of delivered jobs (never raises)
    try:                                                      # quarterly re-check plans (change request 2026-11-22
        from pg.rediagnosis.plans import sync                 # A1): code only, one client never stops the others
        from pg.rediagnosis.report import make_pending        # D-14: the report of each approved re-check job
        sync()
        make_pending()
    except Exception:
        log.exception("quarterly re-check plans could not be updated; the loop goes on")
    try:                                                      # outside sources (change request 2026-11-22 B1-B4;
        from pg.ext.actions import refresh_due                # add-on C-10 §5): requests people made, then the
        from pg.ext.compare import recheck_for_review         # scheduled refresh; then H-11 for jobs waiting
        refresh_due()                                         # for their reviewer; code only, never an AI (W8)
        recheck_for_review()
    except Exception:
        log.exception("outside sources could not be refreshed; the loop goes on")
    try:                                                      # viewers not signed in for 90 days (§9.2 item 74, F3)
        from pg.auth.viewers import suspend_inactive
        with connect() as conn:
            suspend_inactive(conn)
            conn.commit()
    except Exception:
        log.exception("inactive viewers could not be suspended; the loop goes on")
    return len(jobs)


def _tick_job(job_id: str) -> None:
    with connect() as conn:                           # jobs started on the web have no step rows yet (tivor_api
        if not conn.execute("SELECT 1 FROM job_steps WHERE job_id = %s LIMIT 1", (job_id,)).fetchone():
            engine.start_job(conn, job_id)            # cannot write job_steps); the orchestrator creates them
    for _ in range(50):
        with connect() as conn:
            if not engine.tick(conn, job_id):
                break


def run_forever() -> None:
    with connect(autocommit=True) as leader:
        if not leader.execute("SELECT pg_try_advisory_lock(%s)", (LEADER_LOCK,)).fetchone()[0]:
            print("Another orchestrator is already running; this one will not act.")
            return
        from services.orchestrator.selfcheck import problems
        found = problems(leader)
        if found:
            print("The orchestrator will not start; fix these first:")
            for p in found:
                print(f"  - {p}")
            return
        leader.execute("LISTEN job_changed")
        print(f"Orchestrator running: every {TICK_SECONDS} s and on job changes. Ctrl+C to stop.")
        while True:
            count = tick_all()
            print(f"{time.strftime('%H:%M:%S')}  ticked {count} active job(s)")
            for _ in leader.notifies(timeout=1):  # drop the notices our own tick just sent
                pass
            for _ in leader.notifies(timeout=TICK_SECONDS, stop_after=1):
                time.sleep(1)                       # someone else changed a job; batch a burst, then tick


def show_demo() -> None:
    with connect() as conn:
        engine.start_job(conn, mock.JOB_ID)
    for _ in range(50):
        with connect() as conn:
            if not engine.tick(conn, mock.JOB_ID):
                break
    with connect() as conn:
        print_status(conn, mock.JOB_ID, "Demo job")


def print_status(conn, job_id: str, title: str) -> None:
    report = engine.status(conn, job_id)
    print(f"{title}: {report['job']}")
    for s in report["steps"]:
        rerun = f"  re-run: {RERUN_WORDS.get(s['rerun_reason'], s['rerun_reason'])}" if s.get("rerun_reason") else ""
        print(f"  step {s['step']:>3}  {NAMES.get(s['step'], ''):<30} {s['status']:<15} try {s['attempt']}/{s['max_attempts']}"
              f"{rerun}")
    for s in report["stale"]:
        if s["file_id"]:
            print(f"  stale: step {s['step']} file {s['file_id']} ({RERUN_WORDS.get(s['reason'], s['reason'])})")
    for b in report["blocked"]:
        print(f"  waiting: step {b['step']} is {b['why']}")


def find_job(conn, ref: str | None) -> tuple[str, str] | None:
    """(id, code) of the job named by code or id; when none is named, the newest active job started on the web or
    over MCP (code J-YYYY-XXXXXX, routes/jobs.py and tools/jobwork.py; test jobs use other codes), else the newest
    job. Never the demo job."""
    if ref:
        row = conn.execute("SELECT id::text, code FROM jobs WHERE code = %s OR id::text = %s", (ref, ref)).fetchone()
    else:
        row = conn.execute("""SELECT id::text, code FROM jobs WHERE id <> %s
                              ORDER BY status = ANY(%s::job_status_t[]) DESC,
                                       code ~ '^J-[0-9]{4}-[0-9A-F]{6}$' DESC,
                                       created_at DESC LIMIT 1""",
                           (mock.JOB_ID, list(engine.ACTIVE_JOB))).fetchone()
    return (row[0], row[1]) if row else None


def show_engine(ref: str | None) -> None:
    """Read only: which steps the engine has built, then where one job stands (nothing is ticked here)."""
    built = engine_built()
    print("Steps in the job engine (services/orchestrator/steps_registry.py):")
    print("  built:         " + ", ".join(k for k in engine.ORDER if k in built))
    print("  not built yet: " + ", ".join(f"{k} {NAMES.get(k, '')}".strip() for k in engine.ORDER if k not in built))
    with connect() as conn:
        found = find_job(conn, ref)
        if found is None:
            print(f"\nNo job {ref} in the database." if ref else "\nNo jobs yet: start one on the web or with "
                  "`python app.py demo-job`.")
            return
        print()
        print_status(conn, found[0], f"Job {found[1]}")


def show_offline() -> None:
    demo_job = {"id": "00000000-0000-4000-8000-0000000000a1", "code": "J-DEMO-0001",
                "steps": {s.no: "locked" for s in STEPS}}
    current_stage = None
    for r in run_job(demo_job):
        if r["stage"] != current_stage:
            current_stage = r["stage"]
            print(f"\n{current_stage}")
        tag = "" if r["real"] else "(runs in the job engine only)" if r["engine"] else "(not built yet)"
        print(f"  step {r['step']:>2}  {r['name']:<30} {r['status']:<15} {tag}")
    print("\nThis walk has no database or files, so only steps 6-8 run here. "
          "`python app.py steps` shows the real engine.")


if __name__ == "__main__":
    import sys

    from pg.db.connect import ping

    args = sys.argv[1:]
    if "--loop" in args:
        run_forever()                 # kamal/mcp: the database engine loop
    elif "--db" in args:
        show_demo()                   # kamal/mcp: the demo job through the database engine
    elif "--offline" in args:
        show_offline()                # the console's walk of the 16 steps (no database)
    elif ping():
        show_engine(args[args.index("--job") + 1] if "--job" in args and args.index("--job") + 1 < len(args) else None)
    else:
        print("The database does not answer, so this is the offline walk.")
        show_offline()
