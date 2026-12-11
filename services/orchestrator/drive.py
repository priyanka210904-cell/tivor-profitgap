"""Drive one job's AI work with local Claude Code worker folders, in parallel, until a person is needed.

    python app.py drive --job J-2026-F221E9                  every worker folder in TIVOR_WORKER_FOLDERS
    python app.py drive --job J-2026-F221E9 --until 12       stop once step 12 (Write) has passed
    python app.py drive --job ... --folder "D:\\w|analyst@tivor.local|analyst"   (repeatable; overrides the .env list)
    python app.py drive --job ... --max-minutes 90 --dry-run

Development / MVP testing aid (2026-11-19). Each round it:
  1. stops when the job needs a person (an open decision card, an open question, or a step waiting for a person)
     and no AI work is queued: queued work runs first, since it does not wait on that answer; or when step --until
     has passed; or when the job has had no AI work for --idle-minutes;
  2. ends expired holds (queue.leases.expire_leases) and renews presence for every worker folder's person
     (queue.dev.record_presence: the dev stand-in for the web tab, as `app.py presence`), because Tivor hands out
     AI work only while that person is present;
  3. starts one fresh Claude Code session (`claude -p`, Tivor tools only) in as many worker folders as there are
     queued tasks, all at once, and waits for them. Each session takes one task, submits it and stops: the fresh
     chat per task that Tivor's independence rules require.
Nothing here passes a gate or decides for a person; the engine and the person do that, as always.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from pg.db.connect import connect

PROMPT = ("take the next Tivor task. Do only that one task, submit it, then stop. If the queue is empty, say "
          "QUEUE EMPTY and stop. For a label check (label_test): every finding's 'rule' must read exactly "
          "description contains '<text>' => <category key>, or be left out; never a free-text rule. "
          "For analysis, red-team and writing work (steps 9-15): never type a number in any text you write, not even "
          "in words: never zero, one, two, three ... ninety, half, halved, double, doubled, twice, triple, dozen, "
          "hundred, thousand, lakh, crore or percent (write 'a pair', 'both', 'more than once', 'repeated', "
          "'several' instead); every value is a placeholder from the brief such as "
          "{{m:<metric>@<period>}}, {{t:<table>@<period>}}, {{f:F01}} (finding ids exactly as the brief lists them, e.g. F01) or {{x:X-06@<period>}}. Before you submit, "
          "re-read every text field and replace any digit that is not inside an id, a placeholder or a period label: "
          "the server refuses the whole submission (NUMERAL_SCAN) and the try is lost.")
# 2026-12-02: 15 minutes cut off judgment tasks (design_solution, attack_story) of J-2026-41D95A just before they
# submitted; the lease is renewed by heartbeats, so a longer local limit loses nothing.
SESSION_SECONDS = 2400
DONE = ("passed", "passed_marked", "skipped")


def _say(text: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {text}", flush=True)


def _folders(entries: list[str]) -> list[tuple[str, str]]:
    raw = entries or [e for e in os.environ.get("TIVOR_WORKER_FOLDERS", "").split(";") if e.strip()]
    out = []
    for e in raw:
        parts = [x.strip() for x in e.split("|")]
        if len(parts) >= 2 and os.path.isdir(parts[0]):
            out.append((parts[0], parts[1]))
    return out


def state(conn, job_code: str, until: str) -> dict:
    """What the job waits for: queued AI work, a person, or nothing (done)."""
    row = conn.execute("SELECT id::text, status::text FROM jobs WHERE code = %s OR id::text = %s",
                       (job_code, job_code)).fetchone()
    if row is None:
        raise SystemExit(f"No job {job_code!r}.")
    job_id, job_status = row
    step_no, sub = (int(until.rstrip("abc")), until[len(str(int(until.rstrip("abc")))):] or None)
    target = conn.execute("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = %s
                             AND sub_step IS NOT DISTINCT FROM %s AND file_id IS NULL AND area_key IS NULL""",
                          (job_id, step_no, sub)).fetchone()
    cards = [r[0] for r in conn.execute(
        """SELECT s.step_no::text || coalesce(s.sub_step, '') FROM escalations e JOIN job_steps s ON s.id = e.job_step_id
           WHERE e.job_id = %s AND e.closed_at IS NULL""", (job_id,))]
    questions = conn.execute("SELECT count(*) FROM questions WHERE job_id = %s AND status = 'open'",
                             (job_id,)).fetchone()[0]
    waiting = [r[0] for r in conn.execute(
        """SELECT DISTINCT step_no::text || coalesce(sub_step, '') FROM job_steps
           WHERE job_id = %s AND status = 'waiting_person'""", (job_id,))]
    queued, claimed = conn.execute(
        """SELECT count(*) FILTER (WHERE status = 'queued'), count(*) FILTER (WHERE status = 'claimed')
           FROM tasks WHERE job_id = %s""", (job_id,)).fetchone()
    now = conn.execute(
        """SELECT string_agg(DISTINCT step_no::text || coalesce(sub_step, ''), ', ') FROM job_steps
           WHERE job_id = %s AND status NOT IN ('passed', 'passed_marked', 'skipped', 'locked', 'excluded',
                                               'excluded_unproven')""", (job_id,)).fetchone()[0]
    return {"job_id": job_id, "job_status": job_status, "target_done": bool(target and target[0] in DONE),
            "cards": cards, "questions": questions, "waiting_person": waiting, "queued": queued,
            "claimed": claimed, "now": now or "-"}


def _refresh(folders: list[tuple[str, str]]) -> None:
    from services.orchestrator.queue.dev import record_presence
    from services.orchestrator.queue.leases import expire_leases
    with connect() as conn:
        expire_leases(conn)
    for email in {e for _, e in folders}:
        record_presence(email)


def _one_session(folder: str) -> str:
    try:
        out = subprocess.run(["claude", "-p", PROMPT, "--allowedTools", "mcp__tivor"], cwd=folder,
                             capture_output=True, text=True, timeout=SESSION_SECONDS, encoding="utf-8", errors="replace",
                             shell=(os.name == "nt"))
        text = (out.stdout or out.stderr or "").strip()
    except subprocess.TimeoutExpired:
        text = f"(session timed out after {SESSION_SECONDS // 60} minutes)"
    first = next((ln for ln in text.splitlines() if ln.strip()), "(no output)")
    return f"{os.path.basename(folder.rstrip('/\\'))}: {first[:160]}"


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="app.py drive")
    p.add_argument("--job", required=True)
    p.add_argument("--until", default="12", help="stop once this step has passed (default 12: Write)")
    p.add_argument("--folder", action="append", default=[], help='"<folder>|<email>|<role>"; default: .env list')
    p.add_argument("--max-minutes", type=int, default=180)
    p.add_argument("--idle-minutes", type=int, default=10)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    folders = _folders(args.folder)
    if not folders:
        print("No worker folders: set TIVOR_WORKER_FOLDERS in .env or pass --folder.")
        return 2
    _say(f"job {args.job}: {len(folders)} worker folder(s): {', '.join(f for f, _ in folders)}")
    start, idle_since, turn = time.monotonic(), None, 0
    while time.monotonic() - start < args.max_minutes * 60:
        with connect() as conn:
            s = state(conn, args.job, args.until)
        if s["target_done"]:
            _say(f"step {args.until} has passed. Done.")
            return 0
        # A person's open item stops the driver only once no AI work is queued: work the engine already queued (step
        # 2 scope while step 1's intake questions wait, J-2026-844864) does not depend on that answer, so it runs.
        if (s["cards"] or s["questions"] or s["waiting_person"]) and not s["queued"]:
            _say("the job needs a person: " + "; ".join(
                ([f"decision card on step {', '.join(s['cards'])}"] if s["cards"] else [])
                + ([f"{s['questions']} open question(s)"] if s["questions"] else [])
                + ([f"step {', '.join(s['waiting_person'])} waits for a person"] if s["waiting_person"] else []))
                 + ". Answer on the job's Questions page, then run this again.")
            return 0
        if args.dry_run:
            _say(f"steps now: {s['now']}; {s['queued']} AI task(s) queued, {s['claimed']} in progress; "
                 f"would start {min(len(folders), s['queued'])} worker session(s) (dry run: nothing started)")
            return 0
        _refresh(folders)
        with connect() as conn:
            s = state(conn, args.job, args.until)
        if not s["queued"]:
            # work held by a session is not idle: a held task whose session died comes back only when its hold
            # expires (15 min), later than --idle-minutes, so counting it would stop the driver first (J-2026-844864)
            idle_since = None if s["claimed"] else idle_since or time.monotonic()
            if idle_since is not None and time.monotonic() - idle_since > args.idle_minutes * 60:
                _say(f"no AI work for {args.idle_minutes} min (steps now: {s['now']}; job {s['job_status']}). Stopping.")
                return 0
            _say(f"steps now: {s['now']}; no AI work queued ({s['claimed']} in progress); checking again in 30 s")
            time.sleep(30)
            continue
        idle_since = None
        use = pick(folders, s["queued"], turn)
        turn += 1
        _say(f"steps now: {s['now']}; {s['queued']} AI task(s) queued; starting {len(use)} worker session(s)")
        with ThreadPoolExecutor(max_workers=len(use)) as pool:
            lines = list(pool.map(_one_session, [f for f, _ in use]))
        for line in lines:
            _say("  " + line)
        if all("QUEUE EMPTY" in line for line in lines):
            # the work is held for someone else for now (a fresh chat, another person's first chance, 03 §5.3):
            # never spin, which would also trip the empty-claim limit (03 §4.8)
            _say("  nobody here could take it yet; waiting 60 s")
            time.sleep(60)
    _say(f"stopped after {args.max_minutes} min")
    return 0


def pick(folders: list[tuple[str, str]], n: int, turn: int) -> list[tuple[str, str]]:
    """`n` worker folders for this round, rotated each round and spread over different people first: a check that
    must be done by another person than the work it checks (prefer_other_person_from) is offered to everyone."""
    k = len(folders)
    order = [folders[(turn + i) % k] for i in range(k)]
    first, rest, seen = [], [], set()
    for f in order:
        (rest if f[1] in seen else first).append(f)
        seen.add(f[1])
    return (first + rest)[:max(1, min(n, k))]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
