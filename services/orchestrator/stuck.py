"""Why a job is not moving, and who acts next (the operator playbook: documentation/guides/RUNNING-A-JOB.md).

    python app.py stuck                    every open job run by a real person; test leftovers are only counted
    python app.py stuck --job J-2026-…     one job (code or id): every open row, not just the first
    python app.py stuck --all              test leftovers listed too

Read-only: it changes nothing. Each line names who must act next:
    AI      a Claude session in the work folder takes the queued work (no AI runs by itself: CLAUDE.md W8)
    YOU     a person acts on the job page (all files in, scope, a decision card)
    SETUP   something outside the job is missing (client details, a stored file, working hours)
    CODE    the step is not built in this copy, or the engine is not running
    WAIT    nothing to do: the engine moves it on its next tick
"""

from __future__ import annotations

import re
import sys

from services.orchestrator.engine import ACTIVE_JOB, DONE, FILE_DONE, ORDER, PREREQS
from services.orchestrator.main import LEADER_LOCK

NAMES = {"0": "Start the job: 1 checklist", "1": "Start the job: 2 files", "2": "Start the job: 3 scope", "3": "Read the file: 1 reading plan",
         "4": "Read the file: 2 second reading", "5": "Read the file: 3 proof", "6": "Lock the numbers", "7": "Label transactions",
         "8": "Compute: 1 both engines", "8a": "Compute: 2 matches and check", "9": "Your questions", "10": "Analyse", "10a": "Opportunity radar",
         "10b": "Solutions", "10c": "Forecast", "11": "Attack (red team)", "12": "Write", "12b": "Dashboard",
         "13": "Deliver: 1 final checks", "14": "Deliver: 2 sign-off", "15": "Deliver: 3 publish"}
# Jobs the automated tests leave in the dev database (they share it: see the playbook, "Test leftovers").
TEST_OWNER = re.compile(r"@test\.tivor\.local$|^(gate|crypto|bc|pipeline-analyst)-[0-9a-f]+@tivor\.local$")
QUIET = ("locked", "excluded", "excluded_unproven")

# Known blocked notes -> (actor, what to do). First match wins; the note itself is always printed too.
BLOCKED = [
    (r"client's systems and bank accounts", "SETUP",
     "Clients -> this client -> add its accounting system and bank accounts. Step 0 then writes the checklist."),
    (r"locked model file is not in storage", "SETUP",
     "The locked model that step 8 built is gone from storage, so analysis cannot start. On a test leftover this is "
     "expected (its storage was deleted); on a real job, report it."),
    (r"locked numbers are not ready|step 8 has built no model|step 5's outputs, which are not in the database", "WAIT",
     "An earlier step's output is not there yet: run `python app.py stuck --job <code>` to see which step."),
    (r"page images .* not available", "SETUP",
     "The page-picture engine is not installed here (Chromium / pdf renderer). See the playbook, 'Tools'."),
    (r"waiting for the job owner to say all the files are in", "YOU",
     "Job page -> 'All files are in'. Until then the job clock does not start."),
    (r"^blocked: (waiting for|Waiting for)|work is posted on the next pass", "AI",
     "Waiting for AI work or its separate check. Open Claude in the work folder and say: take the next Tivor task."),
    (r"not built yet|is not stored|missing", "CODE",
     "A part this step needs is not in this copy. Check dev-copy (git log origin/dev-copy) for it."),
]
ESCALATION = {
    "stagnation": "The same checks failed twice in a row, so another try would fail the same way.",
    "retry_limit": "Every try is used up.",
    "stop_failure": "A check that never gets a second try failed.",
}
FILE_PROBLEMS = [
    (r"FileNotFoundError", "The stored copy of this file is gone. Upload the file again, or leave it out."),
    (r"KeyMismatchError", "This file was stored with another key and cannot be opened here. Upload it again, "
                          "or leave it out."),
    (r"one_transaction_per_row|Monthly totals", "The file has monthly totals, not transactions. Leave it out and "
                                                "ask the client for the transaction-level export."),
]


COUNTRY_DATES = {"US": "MDY"}               # every other country prints day first
COUNTRY_CURRENCY = {"IN": "INR", "US": "USD", "GB": "GBP", "AE": "AED", "SG": "SGD", "AU": "AUD", "CA": "CAD"}


def client_problems(country: str | None, currency: str | None, locale: dict | None) -> list[str]:
    """Set-up that will misread a client's files: a date order or currency that does not fit the client's country
    (an Indian client set to month-first dates reads 03/04/2024 as 4 March). Plain words; empty when it fits."""
    out, locale = [], locale or {}
    order = locale.get("date_order")
    if country and order and order != COUNTRY_DATES.get(country, "DMY"):
        out.append(f"date order is {order}, but {country} prints {COUNTRY_DATES.get(country, 'DMY')}")
    if country in COUNTRY_CURRENCY and currency and currency != COUNTRY_CURRENCY[country]:
        out.append(f"currency is {currency}, but a {country} business usually keeps {COUNTRY_CURRENCY[country]}")
    return out


def engine_running(conn) -> bool:
    """The orchestrator leader holds its advisory lock while it runs (services/orchestrator/main.py)."""
    return conn.execute("""SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted
                                            AND objid = %s AND classid = 0)""", (LEADER_LOCK,)).fetchone()[0]


def ai_can_claim(conn, email: str | None) -> tuple[bool, str]:
    """A claim needs the person inside their working hours with a recent presence signal (CLAUDE.md §9.2 item 11)."""
    row = conn.execute(
        """SELECT u.working_hours, (now() AT TIME ZONE (u.working_hours->>'tz'))::time,
                  floor(extract(epoch FROM now() - p.last_human_signal_at) / 60)::int
           FROM users u LEFT JOIN presence p ON p.user_id = u.id WHERE u.email = %s""", (email,)).fetchone()
    if row is None or not row[0]:
        return True, ""
    hours, now, idle = row
    start, end = hours["start"], hours["end"]
    inside = start <= now.strftime("%H:%M") <= end if start <= end else not end < now.strftime("%H:%M") < start
    if not inside:
        return False, (f"{email} works {start}-{end} ({hours['tz']}); it is {now:%H:%M} there, so no AI task is "
                       "handed out until then. There is no screen for working hours yet: see the playbook, section 3.")
    return True, "" if idle is not None and idle <= 15 else f"{email}: no presence signal for {idle} min (open the web page)"


def worker_signins() -> list[str]:
    """SETUP lines for the work folders (TIVOR_WORKER_FOLDERS) whose Tivor sign-in this server refuses: missing,
    expired, or signed by another copy of Tivor (another .env's DEV_JWT_SECRET; its worker-refresh rewrote the
    folder). The token is the one Claude Code holds for the folder (`claude mcp add` writes it to ~/.claude.json)."""
    import json
    import os
    from pathlib import Path

    from services.mcp.auth import Refused, check_token

    entries = [e.split("|")[0].strip() for e in os.environ.get("TIVOR_WORKER_FOLDERS", "").split(";") if e.strip()]
    try:
        projects = json.loads((Path.home() / ".claude.json").read_text(encoding="utf-8")).get("projects", {})
    except (OSError, ValueError):
        return []
    by_folder = {os.path.normcase(os.path.normpath(k)): v for k, v in projects.items()}
    out = []
    for folder in entries:
        server = by_folder.get(os.path.normcase(os.path.normpath(folder)), {}).get("mcpServers", {}).get("tivor", {})
        token = (server.get("headers", {}).get("Authorization") or "").removeprefix("Bearer ").strip()
        try:
            if not token:
                raise Refused("no Tivor sign-in in this folder")
            check_token(token)
        except Refused as refused:
            out.append(f"SETUP  work folder {folder}: its Tivor sign-in is refused ({refused.reason}), so no AI task "
                       "can be taken there. Run: python app.py worker-refresh")
    return out


def _rows(conn, job_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT s.id::text, s.step_no::text || coalesce(s.sub_step, ''), s.file_id::text, s.status::text,
                  coalesce(s.escalation_note, ''), s.attempt, s.max_attempts, s.rerun_reason
           FROM job_steps s WHERE s.job_id = %s AND s.area_key IS NULL""", (job_id,)).fetchall()
    out = [dict(zip(("id", "key", "file_id", "status", "note", "attempt", "max", "rerun"), r)) for r in rows]
    return sorted(out, key=lambda r: (ORDER.index(r["key"]), r["file_id"] is not None))


def _file_name(conn, file_id: str) -> str:
    row = conn.execute("SELECT format::text FROM files WHERE id = %s", (file_id,)).fetchone()
    return f"file {file_id[:8]} ({row[0] if row else '?'})"


def _last_failures(conn, step_id: str) -> list[str]:
    row = conn.execute("""SELECT checks FROM gate_results WHERE job_step_id = %s AND NOT passed
                          ORDER BY attempt DESC, ctid DESC LIMIT 1""", (step_id,)).fetchone()
    return [f"{c['check_id']}: {c.get('note', '')}"[:160] for c in (row[0] if row else []) if not c.get("pass")]


def explain(conn, row: dict, built: set[str]) -> tuple[str, str]:
    """(actor, plain words) for one open row."""
    status, note = row["status"], row["note"]
    if status in ("waiting_ai", "testing") or (status == "working" and not note):
        kinds = conn.execute("""SELECT kind, count(*) FROM tasks WHERE job_step_id = %s AND status = 'queued'
                                GROUP BY kind""", (row["id"],)).fetchall()
        if kinds:
            return "AI", ("queued: " + ", ".join(f"{n} {k}" for k, n in kinds) +
                          ". Open Claude in the work folder and say: take the next Tivor task.")
        if status == "working" and row["file_id"] is None and row["key"] in ("1", "3", "4", "5"):
            return "WAIT", "waits for its files' rows (listed below)"
        return "WAIT", "an AI is working on it, or the engine is between steps"
    if status == "escalated":
        esc = conn.execute("""SELECT reason, choices FROM escalations WHERE job_step_id = %s AND closed_at IS NULL
                              ORDER BY opened_at DESC LIMIT 1""", (row["id"],)).fetchone()
        reason, choices = (esc or (note, []))
        fails = _last_failures(conn, row["id"])
        hint = next((h for p, h in FILE_PROBLEMS if any(re.search(p, f) for f in fails)), None)
        text = f"{ESCALATION.get(reason, reason)} Decision card choices: {', '.join(choices or []) or 'send_back'}."
        if fails:
            text += f" Failed: {fails[0]}"
        return "YOU", text + (f" -> {hint}" if hint else "")
    if status == "waiting_person":
        return "YOU", {"1": "Job page -> 'All files are in'.", "2": "Job page -> confirm the scope (this also says all the files are in).",
                       "5": "Job page -> confirm the reading plan for this file format."}.get(
            row["key"], "a person must decide on the job page")
    if status == "working" and note:
        actor, todo = next(((a, t) for p, a, t in BLOCKED if re.search(p, note)), ("SETUP", "see the note"))
        return actor, f"{todo} [{note.removeprefix('blocked: ')[:200]}]"
    if status == "stale":
        return "WAIT", f"will run again ({row['rerun']}) once the steps before it pass"
    if status in ("ready", "retrying"):
        if row["key"] not in built:
            return "CODE", "not built in this copy (look in dev-copy)"
        return "WAIT", f"try {row['attempt'] + (status == 'retrying')} of {row['max']} starts on the next tick"
    return "WAIT", status


def _locked_reason(conn, job_id: str, built: set[str]) -> str:
    """Nothing open: the first locked step, and the step before it that has no row or has not passed."""
    rows = {r["key"]: r for r in _rows(conn, job_id) if r["file_id"] is None}
    first = next((k for k in ORDER if k in rows and rows[k]["status"] == "locked"), None)
    if first is None:
        return "   WAIT   nothing open: the engine moves it on"
    gaps = [p for p in PREREQS[first] if p not in rows or rows[p]["status"] not in DONE]
    if first not in built:
        return f"   CODE   step {first} {NAMES[first]}: not built in this copy (look in dev-copy)"
    if any(p not in rows for p in gaps):
        return (f"   CODE   step {first} {NAMES[first]} stays locked: this job has no row for step "
                f"{', '.join(p for p in gaps if p not in rows)} (a job seeded part-way; it can never move on)")
    if not gaps:                                               # its steps before passed a moment ago
        return f"   WAIT   step {first} {NAMES[first]}: opens on the engine's next pass"
    return f"   WAIT   step {first} {NAMES[first]}: unlocks when step {', '.join(gaps)} passes"


def job_report(conn, job: tuple, built: set[str], every: bool) -> list[str]:
    job_id, code, status, client = job[:4]
    rows = [r for r in _rows(conn, job_id) if r["status"] not in QUIET and
            r["status"] not in (FILE_DONE if r["file_id"] else DONE)]
    lines = [f"{code}  {client}  [{status}]"]
    country, currency, locale = conn.execute(
        """SELECT c.country::text, c.currency, c.locale FROM jobs j JOIN clients c ON c.id = j.client_id
           WHERE j.id = %s""", (job_id,)).fetchone()
    lines += [f"   SETUP  client: {p} -> Clients -> this client -> fix it before the files are read"
              for p in client_problems(country, currency, locale)]
    if not rows:
        lines.append(_locked_reason(conn, job_id, built))
        return lines
    first = ORDER.index(rows[0]["key"])
    for r in rows if every else [r for r in rows if ORDER.index(r["key"]) == first]:
        actor, text = explain(conn, r, built)
        where = f"step {r['key']} {NAMES.get(r['key'], '')}" + (f", {_file_name(conn, r['file_id'])}" if r["file_id"] else "")
        lines.append(f"   {actor:<6} {where}: {text}")
    return lines


def main(argv: list[str]) -> int:
    from pg.db.connect import connect
    from services.orchestrator.steps_registry import STEP_DEFS

    # a Windows console (cp1252) cannot print the arrows and rupee signs in step notes: print them as UTF-8, and
    # replace what still cannot be shown instead of stopping with UnicodeEncodeError
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    built = set(STEP_DEFS)
    every = "--job" in argv
    with connect() as conn:
        print("Engine:", "running" if engine_running(conn) else
              "NOT RUNNING -> start it: python app.py live (nothing moves without it)")
        jobs = conn.execute(
            """SELECT j.id::text, j.code, j.status::text, c.name, u.email FROM jobs j
               JOIN clients c ON c.id = j.client_id LEFT JOIN users u ON u.id = j.owner_id
               WHERE (%(one)s::text IS NULL AND j.status = ANY(%(active)s::job_status_t[]))
                  OR j.code = %(one)s OR j.id::text = %(one)s
               ORDER BY j.created_at""",
            {"one": argv[argv.index("--job") + 1] if every else None, "active": list(ACTIVE_JOB)}).fetchall()
        leftovers = [j for j in jobs if j[4] and TEST_OWNER.search(j[4])]
        shown = jobs if every or "--all" in argv else [j for j in jobs if j not in leftovers]
        owners = sorted({j[4] for j in shown if j[4]})
        for email in owners:
            ok, why = ai_can_claim(conn, email)
            if why:
                print(("AI blocked: " if not ok else "Note: ") + why)
        queued = conn.execute("""SELECT count(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
                                 WHERE t.status = 'queued' AND j.id = ANY(%s::uuid[])""",
                              ([j[0] for j in shown],)).fetchone()[0]
        print(f"AI work queued for these jobs: {queued}")
        if queued:
            for line in worker_signins():
                print(line)
        if leftovers and not every and "--all" not in argv:
            print(f"Test leftovers: {len(leftovers)} open jobs made by the automated tests (hidden; --all lists them). "
                  "They slow every engine tick. See the playbook, 'Test leftovers'.")
        print()
        for job in shown:
            print("\n".join(job_report(conn, job, built, every)))
        if not shown:
            print("No open jobs." if not every else "No job with that code or id.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
