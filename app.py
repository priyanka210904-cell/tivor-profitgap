r"""Run Tivor locally (Windows PowerShell, Mac or Linux).

Activate the virtual environment first:  .venv\Scripts\activate   (Mac/Linux: source .venv/bin/activate)

    python app.py            start the API, console and dashboard (the console answers from SAMPLE data: mock mode)
    python app.py live       real jobs: API + console on the real API + the job engine + the MCP server
    python app.py doctor     check this laptop is set up
    python app.py test       run the saved tests (development-and-testing/tests/)
    python app.py setup      install the Python and front-end libraries
    python app.py init-env   make .env and fill its required secrets and key files (never overwrites)
    python app.py db         start Postgres in Docker (skip if Postgres is installed directly)
    python app.py migrate    create or update the database tables
    python app.py seed       load the synthetic demo data
  Checking the work
    python app.py test       run the saved tests (development-and-testing/tests/)
    python app.py rules      the rule checks (same as `make rules`)
    python app.py lint       lint report (ruff; settings in pyproject.toml). Report-only for now
    python app.py typecheck  type-check report (mypy; settings in pyproject.toml). Report-only for now
    python app.py phase-check 3  a phase's acceptance tests; writes build/reports/phase-3-check.md
    python app.py pipeline sample us   run steps 4 to Prepare on a sample, step by step (also: files <paths>, list)
    python app.py sample     steps 6-8 on the synthetic sample's pre-read files (freeze, label, compute twice)
    python app.py steps      show where the demo job stands, step by step

  Servers
    python app.py api        start only the API
    python app.py mcp        start only the MCP server (http://127.0.0.1:8001/mcp; add --reload to restart on save)
    python app.py rerun --job J --from N [--through M]  re-run a job from step N, keeping earlier steps
    python app.py orchestrator  run the job engine loop over the database (every 15 s and on job changes)
    python app.py intake-files  fill in kind, period and currency now for every file that has none (add --job <id>)
    python app.py stuck      why each open job is not moving and who acts next (--job <code>, --all)
    python app.py drive      run a job's AI work in every worker folder at once until a person is needed
                             (--job <code> [--until 12] [--folder "<dir>|<email>|<role>"] [--max-minutes 180])
    python app.py recipe-case    keep a file and its proved reading plan as a regression case (--file <id>)
    python app.py accuracy       where accuracy is lost: first-try passes, tries and failure reasons per step
    python app.py use-template  read a file's format with a saved recipe pair, skipping steps 3-4 AI work
                             (--file <id> [--template <name>] [--check]; no --template lists the pairs that pass;
                             --job <code> does every file of a job)
    python app.py monitor    print the lane table: AI sessions online, AI work waiting per job (read only)

  MCP and queue developer tools
    python app.py token      print a dev sign-in token for the MCP server (add --user / --client)
    python app.py dev-logins give the synthetic people a fresh web password + 6-digit-code secret (shown once)
    python app.py dev-code [email]  the current 6-digit sign-in code of a synthetic person (local only)
    python app.py presence   mark the demo analyst present for 15 minutes (dev stand-in for the web tab)
    python app.py post-task  put one sample AI task on the demo job (add --kind read_b|scope|extraction_test)
    python app.py demo-job   start a new synthetic job; the engine posts its real step-2 (scope) work
    python app.py add-file   store a synthetic file into a job (--job <id> --path <file>; dev stand-in for upload)
    python app.py scripted   do queued AI work from recorded answers, no AI (--fixtures <dir> --user <email>)
    python app.py record-replay  save a synthetic job's accepted AI answers as fixtures (--job <id> --out <dir>)
    python app.py contract-lock  after ADDING MCP tools or fields, update contract.lock.json (add-only)
    python app.py worker-setup   prepare a Claude Code work folder (--dir <folder> --role analyst)
    python app.py worker-refresh renew the sign-in of every work folder in TIVOR_WORKER_FOLDERS (8 h each)
    python app.py attended       write attended-run evidence (--test --job --who --result --env)

Settings are read from .env (make it with: python app.py init-env).
"""

from __future__ import annotations

import os
import re
import runpy
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = [sys.executable, "-m", "uvicorn", "services.api.main:app", "--reload", "--port", "8000"]
MCP = [sys.executable, "-m", "uvicorn", "services.mcp.main:app", "--host", "127.0.0.1", "--port", "8001"]


def refresh_windows_path() -> None:
    """Add the system and user PATH from the registry. Terminals opened before an install
    (e.g. inside VS Code) otherwise can't see newly installed tools like node and pnpm."""
    if os.name != "nt":
        return
    import winreg
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            (winreg.HKEY_CURRENT_USER, "Environment")]
    current = os.environ.get("PATH", "").split(os.pathsep)
    for root, sub in keys:
        try:
            with winreg.OpenKey(root, sub) as key:
                value = os.path.expandvars(winreg.QueryValueEx(key, "Path")[0])
        except OSError:
            continue
        current += [p for p in value.split(os.pathsep) if p and p not in current]
    os.environ["PATH"] = os.pathsep.join(current)


def find_tool(name: str) -> str | None:
    # On Windows, look for name.exe/.cmd first: shutil.which can return an extensionless
    # shell script (e.g. npm's "pnpm" shim) that Windows cannot run.
    if os.name == "nt":
        # Standard install folders, in case PATH misses them: Node, npm -g tools (pnpm), Docker.
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        extra = os.pathsep.join([rf"{program_files}\nodejs", rf"{os.environ.get('APPDATA', '')}\npm",
                                 rf"{program_files}\Docker\Docker\resources\bin", rf"{program_files}\Tesseract-OCR"])
        for search in (None, extra):
            for ext in (".exe", ".cmd", ".bat"):
                if path := shutil.which(name + ext, path=search):
                    return path
    return shutil.which(name)


def tool(name: str) -> str:
    return find_tool(name) or sys.exit(f"'{name}' is not installed. Run:  python app.py doctor")


def read_env() -> dict[str, str]:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return {}
    pairs = {}
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():  # -sig: tolerate Notepad's BOM
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            pairs[key.strip()] = value.strip().strip('"').strip("'")
    return pairs


def load_env() -> None:
    if not (ROOT / ".env").exists():
        sys.exit("No .env file. Run:  python app.py init-env")
    for key, value in read_env().items():
        os.environ.setdefault(key, value)


def require_database() -> None:
    from pg.db.connect import ping
    if not ping():
        sys.exit("Can't reach the database in DATABASE_URL (.env). Is Postgres running?")


def doctor() -> None:
    problems = 0

    def check(ok: bool, good: str, bad: str, fix: str) -> None:
        nonlocal problems
        problems += not ok
        print(f"  ok    {good}" if ok else f"  FIX   {bad}\n        -> {fix}")

    def version(name: str) -> str | None:
        exe = find_tool(name)
        try:
            return subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20).stdout.strip() if exe else None
        except Exception:
            return None

    print("Tivor setup check\n")
    in_venv = sys.prefix != sys.base_prefix
    check(sys.version_info >= (3, 12), f"Python {sys.version.split()[0]}", "Python is older than 3.12",
          "Install Python 3.12 from https://www.python.org/downloads/")
    check(in_venv, "Virtual environment active", "Virtual environment not active",
          r"python -m venv .venv  (once), then .venv\Scripts\activate  (Mac/Linux: source .venv/bin/activate)")
    if in_venv:
        try:
            import clevercsv, cryptography, docx2python, duckdb, fastapi, jsonschema, jwt, lxml  # noqa: F401
            import mcp, openpyxl, pdfminer, psycopg, pyarrow, pypdfium2, pytesseract, python_calamine  # noqa: F401
            import uvicorn, yaml  # noqa: F401
            check(True, "Python libraries installed", "", "")
        except ImportError as e:
            check(False, "", f"Python libraries not installed ({e.name})", "python app.py setup")
    tesseract = version("tesseract")
    check(bool(tesseract), f"Tesseract {tesseract.splitlines()[0] if tesseract else ''}", "Tesseract (OCR) not found",
          "Install it (documentation/guides/SETUP.md step 1). Until then PDFs are read without the render check (RENDER_CHECK=off in .env)")
    node = version("node")
    node_major = re.search(r"\d+", node or "")
    check(node_major is not None and int(node_major.group()) >= 20, f"Node {node}", "Node 20+ not found",
          "Install Node 24 LTS from https://nodejs.org")
    pnpm = version("pnpm")
    check(bool(pnpm), f"pnpm {pnpm}", "pnpm not found", "npm install -g pnpm")
    env = read_env()
    found = f" (found: {', '.join(env) or 'no settings'} in {ROOT / '.env'})" if (ROOT / ".env").exists() else ""
    check(bool(env.get("DATABASE_URL")), ".env has DATABASE_URL", f".env with DATABASE_URL not found{found}",
          "python app.py init-env, then check DATABASE_URL in .env")
    from scripts.init_env import missing
    gaps = missing(ROOT / ".env")
    check(not gaps, ".env has its secrets and key files", f".env is missing: {', '.join(gaps)}", "python app.py init-env")
    if "onedrive" in str(ROOT).lower():
        print("  note  The repo is inside OneDrive. Pause OneDrive sync while you work.")
    print(f"\n{problems} thing(s) to fix." if problems else "\nAll good.")


def run_all(live: bool = False) -> None:
    """live=False: the console answers from sample data (mock mode). live=True: the console calls the real API, and
    the job engine and the MCP server run too, so a real job moves step by step (Progress page: /jobs/<id>/progress)."""
    pnpm = tool("pnpm")
    if not (ROOT / "node_modules").exists():
        sys.exit("Front-end libraries are not installed. Run:  python app.py setup")
    if live:
        require_database()
    cmds = [API, [pnpm, "--filter", "@tivor/web", "dev:api" if live else "dev"],
            [pnpm, "--filter", "@tivor/dashboard", "dev"]]
    if live:
        cmds += [[sys.executable, "-m", "services.orchestrator.main", "--loop"], MCP]
    names = ["API", "Console", "Dashboard", "Engine", "MCP"][:len(cmds)]
    # A server already answering on its port (e.g. `python app.py mcp` started in another terminal) is used as it is:
    # starting a second one only fails with "[Errno 10048] only one usage of each socket address".
    skipped = {i for i, cmd in enumerate(cmds) if cmd in (API, MCP) and port_in_use(8000 if cmd is API else 8001)}
    for i in sorted(skipped):
        print(f"  {names[i]} is already running on port {8000 if cmds[i] is API else 8001}: using that one.")
    procs: list[subprocess.Popen | None] = [None if i in skipped else start(cmd) for i, cmd in enumerate(cmds)]
    print("\n  API        http://localhost:8000/docs\n  Console    http://localhost:5173"
          + ("  (real data)" if live else "  (sample data: mock mode; use `python app.py live` for real jobs)")
          + "\n  Dashboard  http://localhost:5174"
          + ("\n  Engine     running (every 15 s and on job changes)\n  MCP        http://127.0.0.1:8001/mcp"
             "\n  A saved change to packages/py or services restarts the engine and the MCP server."
             if live else "") + "\n  Ctrl+C stops everything.\n")
    restartable = [i for i in (len(cmds) - 2, len(cmds) - 1) if i not in skipped] if live else []
    failures = {i: 0 for i in restartable}   # restarts in a row of a server that keeps stopping
    stamp, checked = code_stamp(), time.monotonic()
    try:
        # One server stopping no longer stops the others: the engine and the MCP server are started again (up to
        # MAX_RESTARTS in a row); the rest keep running until Ctrl+C or until every server has stopped.
        while any(p is not None and p.poll() is None for p in procs):
            time.sleep(0.5)
            for i, p in enumerate(procs):
                if p is None or p.poll() is None:
                    continue
                code = p.returncode
                if i in failures and failures[i] < MAX_RESTARTS:
                    if i == len(cmds) - 1 and port_in_use(8001):
                        print(f"  {names[i]} stopped (exit {code}): port 8001 is held by another MCP server; "
                              "using that one.")
                        procs[i] = None
                        continue
                    failures[i] += 1
                    print(f"  {names[i]} stopped (exit {code}): starting it again "
                          f"({failures[i]} of {MAX_RESTARTS}).")
                    time.sleep(2)
                    procs[i] = start(cmds[i])
                else:
                    print(f"  {names[i]} stopped (exit {code}). The other servers keep running; "
                          "Ctrl+C stops everything.")
                    procs[i] = None
            if restartable and time.monotonic() - checked > 3:
                checked = time.monotonic()
                if (now := code_stamp()) != stamp:
                    stamp = now
                    print("  Code changed: restarting the engine and the MCP server.")
                    for i in restartable:
                        if (old := procs[i]) is not None:
                            stop_tree(old)
                        procs[i] = start(cmds[i])
                        failures[i] = 0
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p is not None:
                stop_tree(p)


MAX_RESTARTS = 3


def port_in_use(port: int) -> bool:
    """True when something on this laptop already accepts connections on the port."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def start(cmd: list) -> subprocess.Popen:
    """Start one server. On Windows the API gets a console of its own (hidden; its output still comes here): its
    reloader restarts the worker with a Ctrl+C, and Windows sends that to every program sharing the console, so a
    saved .py file stopped the engine, the MCP server, both vite servers and this launcher too."""
    if os.name == "nt" and cmd is API:
        return subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    return subprocess.Popen(cmd, cwd=ROOT)


def code_stamp() -> float:
    """The newest change to the server code the engine and the MCP server import (they load it once at start)."""
    return max((p.stat().st_mtime for d in ("packages/py", "services") for p in (ROOT / d).rglob("*.py")),
               default=0.0)


def stop_tree(p: subprocess.Popen) -> None:
    """Stop a server and everything it started. On Windows, terminate() ends only pnpm itself and leaves its vite
    child holding port 5173/5174, so the next start fails with "Port 5173 is already in use"."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    elif p.poll() is None:
        p.terminate()


def use_project_venv() -> None:
    """Re-run with the project's .venv Python when started from another Python (e.g. a system install),
    so `python app.py ...` works without activating the virtual environment first."""
    venv_python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not venv_python.exists() or os.environ.get("TIVOR_APP_REEXEC"):
        return
    if Path(sys.prefix).resolve() == (ROOT / ".venv").resolve():
        return
    os.environ["TIVOR_APP_REEXEC"] = "1"
    sys.exit(subprocess.run([str(venv_python), str(ROOT / "app.py"), *sys.argv[1:]]).returncode)


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "dev"
    refresh_windows_path()
    if command != "setup":
        use_project_venv()

    # Make `pg` (packages/py), `services` (the root) and the development tools (`scripts`, `tests` under development-and-testing/) importable.
    paths = [str(ROOT), str(ROOT / "packages" / "py"), str(ROOT / "development-and-testing")]
    sys.path[:0] = paths
    os.environ["PYTHONPATH"] = os.pathsep.join(paths)

    if command == "doctor":
        return doctor()
    if command == "init-env":  # before load_env: it is what makes .env
        from scripts.init_env import main as init_env_main
        sys.exit(init_env_main(sys.argv[2:]))
    if command == "sample":  # no database or .env needed: works on files under data/
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        runpy.run_module("scripts.sample_steps", run_name="__main__")
        return None
    if command == "rules":    # no database or .env needed
        sys.exit(subprocess.run([sys.executable, str(ROOT / "development-and-testing" / "scripts" / "rules.py")], cwd=ROOT).returncode)
    if command in ("lint", "typecheck"):   # report-only (pyproject.toml); no database or .env needed
        tool_cmd = ["ruff", "check", "."] if command == "lint" else ["mypy"]
        sys.exit(subprocess.run([sys.executable, "-m", *tool_cmd, *sys.argv[2:]], cwd=ROOT).returncode)
    if command == "phase-check":
        sys.exit(subprocess.run([sys.executable, str(ROOT / "development-and-testing" / "scripts" / "phase_check.py"), *sys.argv[2:]],
                                cwd=ROOT).returncode)
    if command == "test":  # the saved tests (development-and-testing/tests/), on the synthetic files only
        sys.exit(subprocess.run([sys.executable, "-m", "pytest", "-q", "development-and-testing/tests", *sys.argv[2:]], cwd=ROOT).returncode)
    if command == "setup":
        if sys.prefix == sys.base_prefix:
            sys.exit(r"Activate the virtual environment first:  .venv\Scripts\activate")
        subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements-dev.txt"], cwd=ROOT, check=True)
        subprocess.run([tool("pnpm"), "install"], cwd=ROOT, check=True)
        return print("Done. Next:  python app.py init-env, then python app.py migrate")

    load_env()
    if command == "pipeline":  # steps 4 to Prepare on synthetic files; step 10 needs the database (DATABASE_URL)
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        runpy.run_module("pg.pipeline", run_name="__main__")
        return None
    if command == "dev":
        run_all()
    elif command == "live":
        run_all(live=True)
    elif command == "api":
        subprocess.run(API, cwd=ROOT)
    elif command == "db":
        docker = tool("docker")
        if subprocess.run([docker, "info"], capture_output=True).returncode != 0:
            sys.exit("Docker is not running. Open Docker Desktop and wait for 'Engine running'.")
        subprocess.run([docker, "compose", "up", "-d", "--wait", "db"], cwd=ROOT, check=True)
    elif command == "migrate":
        require_database()
        from pg.db.migrate import migrate
        print("\n".join(f"applied  {name}" for name in migrate()) or "database is up to date")
    elif command == "seed":
        require_database()
        runpy.run_module("scripts.seed", run_name="__main__")
    elif command == "steps":
        runpy.run_module("services.orchestrator.main", run_name="__main__")
    # ---- the MCP server, queue and orchestrator commands (copied from kamal/mcp, 2026-10-21) ----
    elif command == "mcp":
        # No auto-reload by default: on Windows a reload can leave the old server answering on the port.
        subprocess.run(MCP + (["--reload"] if "--reload" in sys.argv[2:] else []), cwd=ROOT)
    elif command == "dev-logins":
        require_database()
        from pg.auth.dev_logins import main as dev_logins
        sys.exit(dev_logins(sys.argv[2:]))
    elif command == "dev-code":             # the current 6-digit sign-in code of a synthetic person (SETUP.md)
        require_database()
        from pg.auth.dev_logins import code_main
        sys.exit(code_main(sys.argv[2:]))
    elif command == "token":
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        runpy.run_module("services.mcp.dev_tokens", run_name="__main__")
    elif command in ("presence", "post-task", "demo-job", "add-file"):
        sys.argv = [sys.argv[0], command, *sys.argv[2:]]
        runpy.run_module("services.orchestrator.queue.dev", run_name="__main__")
    elif command in ("worker-setup", "worker-refresh", "attended"):
        sys.argv = [sys.argv[0], command, *sys.argv[2:]]
        runpy.run_module("services.mcp.team_setup", run_name="__main__")
    elif command == "contract-lock":
        runpy.run_module("services.mcp.contract_lock", run_name="__main__")
    elif command in ("scripted", "record-replay"):
        require_database()
        sys.argv = [sys.argv[0], command, *sys.argv[2:]]
        runpy.run_module("services.mcp.scripted", run_name="__main__")
    elif command == "orchestrator":
        require_database()
        sys.argv = [sys.argv[0], "--loop"]
        runpy.run_module("services.orchestrator.main", run_name="__main__")
    elif command == "rerun":            # python app.py rerun --job J-... --from 9 [--through 12]
        require_database()
        from services.orchestrator.jobctl import main as jobctl
        sys.exit(jobctl(sys.argv[1:]))
    elif command == "drive":
        require_database()
        from services.orchestrator.drive import main as drive
        sys.exit(drive(sys.argv[2:]))
    elif command == "use-template":
        require_database()
        from services.orchestrator.use_template import main as use_template
        sys.exit(use_template(sys.argv[2:]))
    elif command == "recipe-case":
        require_database()
        from scripts.recipe_cases import main as recipe_case
        sys.exit(recipe_case(sys.argv[2:]))
    elif command == "accuracy":
        require_database()
        from services.orchestrator.accuracy import main as accuracy
        sys.exit(accuracy(sys.argv[2:]))
    elif command == "stuck":
        require_database()
        from services.orchestrator.stuck import main as stuck
        sys.exit(stuck(sys.argv[2:]))
    elif command == "intake-files":
        require_database()
        from pg.db.connect import connect
        from services.orchestrator.intake_step import identify_missing
        job = sys.argv[sys.argv.index("--job") + 1] if "--job" in sys.argv else None
        with connect() as conn:
            done = identify_missing(conn, job)
        for file_id, f in done:
            print(f"  {file_id[:8]}  {f.get('kind') or '(kind not found)':<22} {f.get('period_from') or '–'} to "
                  f"{f.get('period_to') or '–'}  {f.get('currency') or '–'}" + (f"  {f['problem']}" if f.get("problem") else ""))
        print(f"{len(done)} file(s) identified.")
    elif command == "monitor":
        require_database()
        from pg.db.connect import connect
        from services.orchestrator import monitor
        with connect() as conn:
            print(monitor.table(monitor.snapshot(conn)))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
