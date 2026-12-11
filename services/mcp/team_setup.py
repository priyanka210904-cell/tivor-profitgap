"""Team set-up and attended-run evidence (KM-18).

    python app.py worker-setup --dir C:\\Projects\\Altiq\\worker --role analyst [--user you@tivor.local]
        writes <dir>\\CLAUDE.md with the pack's project instructions (file named in services/mcp/dev_config.json; the paste
        block, role filled in, nothing else changed) and prints the one command that connects Claude Code.
    python app.py attended --test AT-3.8 --job <job_id> --who "<name>" --result pass|fail|blocked --env local|staging
        writes development-and-testing/test-results/attended/<test>[.<env>].json (CLAUDE.md §9.2 item 68): who, ai_vendor,
        model_self_report, date, job_code, audit_export_sha256, result, notes. Only an env=staging file counts for
        the phase check; a local run is recorded as local evidence and never as a pass.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
from services.mcp.dev_config import DEV_CLIENT, PROJECT_INSTRUCTIONS  # noqa: E402

PACK_TEXT = REPO / PROJECT_INSTRUCTIONS
ROLES = ("analyst", "reviewer", "admin", "builder")


def paste_block(role: str) -> str:
    if role not in ROLES:
        raise SystemExit(f"--role must be one of {', '.join(ROLES)}")
    text = PACK_TEXT.read_text(encoding="utf-8")
    block = re.search(r"<!-- PASTE START -->\n(.*?)<!-- PASTE END -->", text, flags=re.S)
    if block is None:
        raise SystemExit(f"No paste block found in {PACK_TEXT}")
    return block.group(1).replace("<your role>", role)


def worker_setup(folder: str, role: str, user: str, url: str, ttl: int, dev_token: bool = False) -> str:
    """Writes the work folder's CLAUDE.md and returns the one command that adds Tivor to Claude Code.

    Default (03 §4): no token in the command. Claude Code signs in through Tivor's OAuth sign-in page the first time
    (`/mcp` -> tivor -> Authenticate: email, password, 6-digit code) and refreshes its own token after that.
    `dev_token=True` returns the old dev shortcut WITH a live token in it: never print it or hand it to a person (a
    command is kept in shell history, the process list, screens and logs; note-dev-authors-2026-11-25). The command
    line uses it only through `connect_with_dev_token`, which runs it itself and prints no token."""
    if not dev_token:
        _write_claude_md(folder, role)
        return f"claude mcp add --transport http tivor {url}"
    return f'claude mcp add --transport http tivor {url} --header "Authorization: Bearer {_prepare(folder, role, user, ttl)}"'


def connect_with_dev_token(folder: str, role: str, user: str, url: str, ttl: int) -> str:
    """The dev shortcut without showing the token: mints it, then runs `claude mcp remove/add` in the folder itself
    (as worker-refresh does). Returns a plain line with no token in it."""
    return worker_refresh([f"{folder}|{user}|{role}"], url, ttl)[0]


def _write_claude_md(folder: str, role: str) -> None:
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    (target / "CLAUDE.md").write_text(
        f"# Tivor work folder\n\nProject instructions from {PROJECT_INSTRUCTIONS} (version in that "
        "file). Do not edit; re-run `python app.py worker-setup` when the pack changes.\n\n" + paste_block(role),
        encoding="utf-8")


def _prepare(folder: str, role: str, user: str, ttl: int) -> str:
    """Writes the folder's CLAUDE.md (the pack's paste block) and returns a new token for the person."""
    from services.mcp.dev_tokens import mint_dev_token

    _write_claude_md(folder, role)
    token = mint_dev_token(user, DEV_CLIENT, ttl_seconds=ttl)
    from pg.db.connect import connect
    with connect() as conn:                     # a new sign-in: a connection disconnected earlier is connected again
        conn.execute("""UPDATE ai_connections SET status = 'connected' WHERE oauth_client_id = %s
                        AND user_id = (SELECT id FROM users WHERE email = %s)""", (DEV_CLIENT, user))
    return token


def worker_refresh(entries: list[str], url: str, ttl: int) -> list[str]:
    """Each entry "<folder>|<email>|<role>": a new token, connected in that folder (claude mcp remove, then add), so
    the 8-hour sign-ins of every work folder are renewed by one command. The token is never printed."""
    import shutil
    import subprocess

    claude = shutil.which("claude")
    if claude is None:
        raise SystemExit("Claude Code (`claude`) is not on PATH: run worker-setup and paste its command instead.")
    out = []
    for entry in entries:
        folder, user, role = (x.strip() for x in entry.split("|"))
        token = _prepare(folder, role, user, ttl)
        subprocess.run([claude, "mcp", "remove", "tivor"], cwd=folder, capture_output=True)
        done = subprocess.run([claude, "mcp", "add", "--transport", "http", "tivor", url,
                               "--header", f"Authorization: Bearer {token}"], cwd=folder, capture_output=True)
        out.append(f"{folder}: {user} ({role}) " + ("connected for %d h" % (ttl // 3600) if done.returncode == 0
                                                     else "NOT connected: run worker-setup there by hand"))
    return out


def audit_export_sha256(conn, job_id: str) -> str:
    """Hash of the job's audit rows in chain order (row hashes): ties the evidence to exactly what was logged."""
    rows = conn.execute("SELECT seq, encode(row_hash, 'hex') FROM audit_events WHERE job_id = %s ORDER BY seq",
                        (job_id,)).fetchall()
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def attended(test: str, job_id: str, who: str, result: str, env: str, notes: str) -> Path:
    from pg.db.connect import connect

    if result not in ("pass", "fail", "blocked"):
        raise SystemExit("--result must be pass, fail or blocked")
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()
        if code is None:
            raise SystemExit("No such job.")
        model = conn.execute(
            """SELECT DISTINCT s.self_reported_model, s.vendor::text FROM submissions s JOIN tasks t ON t.id = s.task_id
               WHERE t.job_id = %s AND s.self_reported_model IS NOT NULL""", (job_id,)).fetchall()
        evidence = {"test": test, "env": env, "who": who, "ai_vendor": sorted({m[1] for m in model}),
                    "model_self_report": sorted({m[0] for m in model}), "date": dt.date.today().isoformat(),
                    "job_code": code[0], "audit_export_sha256": audit_export_sha256(conn, job_id),
                    "result": result if env == "staging" else f"{result} (local run: does not count for {test})",
                    "notes": notes}
    out = REPO / "development-and-testing" / "test-results" / "attended" / (f"{test}.json" if env == "staging" else f"{test}.{env}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker-setup")
    w.add_argument("--dir", required=True)
    w.add_argument("--role", default="analyst")
    w.add_argument("--user", default="analyst@tivor.local")
    w.add_argument("--url", default="http://127.0.0.1:8001/mcp")
    w.add_argument("--ttl", type=int, default=8 * 3600)
    w.add_argument("--dev-token", action="store_true",
                   help="dev shortcut: connect this folder with an 8-hour token now (the token is never printed)")
    r = sub.add_parser("worker-refresh")
    r.add_argument("--folder", action="append", default=[], help='"<folder>|<email>|<role>"; default: TIVOR_WORKER_FOLDERS')
    r.add_argument("--url", default="http://127.0.0.1:8001/mcp")
    r.add_argument("--ttl", type=int, default=8 * 3600)
    a = sub.add_parser("attended")
    a.add_argument("--test", required=True)
    a.add_argument("--job", required=True)
    a.add_argument("--who", required=True)
    a.add_argument("--result", required=True)
    a.add_argument("--env", choices=("local", "staging"), required=True)
    a.add_argument("--notes", default="")
    args = parser.parse_args()
    if args.cmd == "worker-refresh":
        import os
        entries = args.folder or [e for e in os.environ.get("TIVOR_WORKER_FOLDERS", "").split(";") if e.strip()]
        if not entries:
            raise SystemExit('Name the folders: --folder "C:\\path\\worker|analyst@tivor.local|analyst" (repeat), '
                             "or set TIVOR_WORKER_FOLDERS in .env (entries separated by ;).")
        print("\n".join(worker_refresh(entries, args.url, args.ttl)))
    elif args.cmd == "worker-setup":
        if args.dev_token:
            print(f"Wrote {Path(args.dir) / 'CLAUDE.md'}.\n"
                  + connect_with_dev_token(args.dir, args.role, args.user, args.url, args.ttl)
                  + "\nNext time: python app.py worker-refresh renews it (no token is shown).")
            return
        command = worker_setup(args.dir, args.role, args.user, args.url, args.ttl)
        print(f"Wrote {Path(args.dir) / 'CLAUDE.md'}.\nNow run this once in that folder:\n\n{command}\n\n"
              "Then open Claude Code in that folder, type /mcp, pick tivor and choose Authenticate: a browser page "
              "asks for your Tivor email, password and 6-digit code. Claude Code keeps itself signed in after that.\n")
    else:
        print(f"wrote {attended(args.test, args.job, args.who, args.result, args.env, args.notes)}")


if __name__ == "__main__":
    main()
