"""`make rules` / `python app.py rules`: the rule checks of CLAUDE.md §4.3 item 4 (06 §4.2, C-1 static).

    no floats in money paths (PG001) · fixed decimal context (PG002) · model names only in registry (PG003)
    no typed numbers in AI outputs · no banned words on screens · no colour · no secrets · no fallback secrets
    no absolute paths · no AI SDK imports

Each check prints its violations as `file:line  what`; the exit code is 1 when any check fails, 0 when all pass.
A check that has nothing to look at yet says so ("nothing to check yet") and counts as passed only for that reason,
never silently. Results go to development-and-testing/test-results/rules.json (06 §2.4 shape).

Owner decision 20 (2026-10-15): this command must exist before any phase is called done.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

try:                                   # imported as scripts.rules (tests) or run as a script (make rules)
    from scripts import check_rules as ci
except ImportError:
    import check_rules as ci  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".venv", "node_modules", "__pycache__", ".git", "private-files", "testdata-private", "data", "dist",
             "test-results"}

# 06 §4.2 PG001: money code. The repo's packages that handle money (packages/py/pg/*).
MONEY_PACKAGES = ["core", "compute", "compute_py", "compute_sql", "labels", "freeze", "efm", "xtests", "verify",
                  "audit", "parsers", "checks", "render", "money"]
FLOAT_ALLOWED = {"packages/py/pg/core/format.py"}   # takes Decimal or str only (development-and-testing/tests/steps78/test_no_float.py)
FLOAT_SCOPE = ("packages/py/pg", "services")        # PG001 covers all of it (calls, literals, type hints, fsum, SQL)

# 05-UI.md §3.2: the only banned-word list (main screens). Whole words, any case.
BANNED = ["gate", "layer", "check layer", "tester", "test agent", "route", "vendor", "model", "llm", "lane", "recipe",
          "template", "parser", "locator", "schema", "extraction", "extract", "reconciliation", "reconcile", "mcp",
          "connector", "task queue", "task", "lease", "worker", "provenance", "pipeline", "step 5", "g5", "g14",
          "unproven", "proved", "needs review", "confidence score", "accuracy", "agent", "orchestrator", "hash", "efm",
          "freeze", "override", "accept anyway"]

SECRET_PATTERNS = [
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("API key (sk-)", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("Slack token", re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
]
SECRET_NAME = re.compile(r"(SECRET|PASSWORD|PASSWD|TOKEN|API_?KEY|PRIVATE_?KEY|JWT|SIGNING|CREDENTIAL)", re.I)
MODEL_NAME = re.compile(r"\b(opus|sonnet|haiku|fable|claude-[0-9a-z][0-9a-z.-]*|gpt-[0-9a-z.-]+|o[134]-mini)\b", re.I)
ABSOLUTE = re.compile(r"(?<![A-Za-z0-9_])(?:[A-Za-z]:[\\/]+Users[\\/]|/Users/[A-Za-z]|/home/[A-Za-z])")
COLOUR = re.compile(r"(?<![\w#])#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|\b(?:red|green|blue|orange|yellow|purple|pink|teal|"
                    r"cyan|magenta|lime|navy|maroon|olive)\b")
AI_SDK = re.compile(r"^\s*(?:import|from)\s+(anthropic|openai|google\.generativeai|google\.genai|mistralai|cohere|"
                    r"langchain\w*)\b", re.M)


def files(*roots: str, suffixes: tuple[str, ...]) -> list[Path]:
    out = []
    for root in roots:
        base = ROOT / root
        if base.is_file():
            out.append(base)
            continue
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.is_file() and p.suffix in suffixes and not (set(p.relative_to(ROOT).parts) & SKIP_DIRS):
                out.append(p)
    return sorted(out)


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------- the checks

def pg001_floats() -> list[str]:
    """No float in money code: float() calls, float literals and float type hints (development-and-testing/scripts/check_rules.py), math.fsum,
    and floating SQL types. A line marked `# float-ok: <reason>` (page geometry, render scale) is allowed."""
    bad = []
    for p in files(*FLOAT_SCOPE, suffixes=(".py",)):
        if rel(p) in FLOAT_ALLOWED:
            continue
        text = p.read_text(encoding="utf-8")
        allowed = {n for n, line in enumerate(text.splitlines(), 1) if "float-ok:" in line}
        bad += [f"{rel(p)}:{v.split(':', 2)[1]}  {v.split(':', 2)[2].strip()}" for v in ci.float_problems(text, rel(p))]
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Attribute) and node.attr == "fsum" and node.lineno not in allowed:
                bad.append(f"{rel(p)}:{node.lineno}  math.fsum")
        docs = docstring_lines(text)
        for m in re.finditer(r"\b(DOUBLE|REAL|FLOAT[48]?)\b", text):
            if re.search(r"""['"]""", text[max(0, m.start() - 200):m.start()]):   # inside SQL text
                line = text.count("\n", 0, m.start()) + 1
                if line in docs:                       # prose that names the type (e.g. "returns DOUBLE, never used")
                    continue
                src = text.splitlines()[line - 1]
                if not src.lstrip().startswith("#") and "never" not in src.lower() and line not in allowed:
                    bad.append(f"{rel(p)}:{line}  floating SQL type {m.group(1)}")
    return bad


def docstring_lines(text: str) -> set[int]:
    """Line numbers inside module, class and function docstrings: prose, not code."""
    out: set[int] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return out


def pg002_decimal_context() -> list[str]:
    bad = []
    for pkg in MONEY_PACKAGES:
        for p in files(f"packages/py/pg/{pkg}", suffixes=(".py",)):
            if rel(p) == "packages/py/pg/core/decimal_ctx.py":
                continue
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
                if re.search(r"\b(getcontext\(\)\.(prec|rounding)\s*=|setcontext\(|localcontext\(|Context\()", line):
                    bad.append(f"{rel(p)}:{n}  decimal context set outside pg.core.decimal_ctx")
    return bad


def pg003_model_names() -> list[str]:
    bad = []
    for p in files("packages/py", "services", "apps/web/src", "apps/dashboard/src", "apps/panels/src", "app.py",
                   suffixes=(".py", ".ts")):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
            code = line.split("#", 1)[0] if p.suffix == ".py" else line.split("//", 1)[0]
            for m in MODEL_NAME.finditer(code):
                bad.append(f"{rel(p)}:{n}  model name {m.group(0)!r} outside registry/models.yaml")
    return bad


def _database_ready() -> bool:
    """A database to read stored AI outputs from: DATABASE_URL is set (`python app.py rules` loads .env) and answers."""
    import os

    if not os.environ.get("DATABASE_URL", "").strip():
        return False
    sys.path.insert(0, str(ROOT / "packages" / "py"))
    from pg.db.connect import ping
    return ping()


def stored_ai_outputs(conn, job_ids: list[str] | None = None) -> list[dict]:
    """Every ACCEPTED AI submission of the steps and kinds the submit path runs the numeral scan on (steps 0 and 9-15,
    and NUMERAL_SCAN_KINDS), read back from storage the way the platform reads it (pg.crypto.sealed: decrypted with the
    client's key). A rejected submission never went on, so it is not an AI output of the job."""
    from pg.crypto import sealed
    from services.mcp.submit import NUMERAL_SCAN_KINDS, NUMERAL_SCAN_STEPS

    sql = """SELECT t.id::text, t.job_id::text, t.step_no, t.kind, t.schema_id, s.payload_r2_key
               FROM submissions s JOIN tasks t ON t.id = s.task_id
              WHERE s.verdict = 'accepted' AND (t.step_no = ANY(%s) OR t.kind = ANY(%s))"""
    params: list = [sorted(NUMERAL_SCAN_STEPS), sorted(NUMERAL_SCAN_KINDS)]
    if job_ids is not None:
        sql += " AND t.job_id = ANY(%s::uuid[])"
        params.append(list(job_ids))
    out = []
    for task_id, job_id, step_no, kind, schema_id, key in conn.execute(sql + " ORDER BY s.received_at, s.id", params).fetchall():
        where = f"job {job_id} task {task_id} ({kind}, step {step_no})"
        try:
            payload = json.loads(sealed.get(conn, key))
        except Exception as exc:                          # an output that can't be read was not checked: say so
            out.append({"where": where, "error": type(exc).__name__})
            continue
        out.append({"where": where, "step_no": step_no, "kind": kind, "job_id": job_id, "schema_id": schema_id,
                    "payload": payload})
    return out


def prose_fields_by_schema() -> dict[str, tuple[str, ...]]:
    """Which fields each submit tool scans, read from the tools' own SubmitSpec objects (a tester's findings, the
    scope, recipes and intake checks quote printed values on purpose and are not scanned, 04 §14.3). A contract no
    spec names goes through a hook tool whose spec keeps the default, every prose field ("*")."""
    from services.mcp.submit import SubmitSpec
    from services.mcp.tools import matching, submit as tools

    out = {}
    for module in (tools, matching):
        for spec in vars(module).values():
            if isinstance(spec, SubmitSpec) and spec.schema:
                out[spec.schema.split("/", 1)[1].rsplit(".", 1)[0]] = tuple(spec.prose_fields)
    return out


def scan_ai_outputs(outputs: list[dict], corpus_of, fields_of: dict[str, tuple[str, ...]] | None = None) -> list[str]:
    """The submit path's own numeral scan (services.mcp.submit.scan_prose, with each tool's own prose fields) on each
    output. Reports where and how many, never the typed figure itself (it may be a client's number)."""
    from services.mcp.submit import scan_prose

    fields_of = prose_fields_by_schema() if fields_of is None else fields_of
    bad = []
    for o in outputs:
        if "error" in o:
            bad.append(f"{o['where']}  could not be read ({o['error']}), so it was not checked")
            continue
        fields = fields_of.get(str(o.get("schema_id") or ""), ("*",))
        hits = scan_prose(o["step_no"], o["payload"], fields, o["kind"], corpus_of(o)) if fields else []
        if hits:
            bad.append(f"{o['where']}  {len(hits)} typed number{'s' if len(hits) != 1 else ''} in AI prose")
    return bad


def typed_numbers_in_ai_outputs(job_ids: list[str] | None = None) -> list[str] | str:
    """N2 on the AI outputs that were really stored (G7, 2026-12-02): every accepted submission of steps 0 and 9-15
    in the database, scanned with the submit path's numeral scan (a step-12 writer task with its job's quote corpus,
    04 §14.3 step 1). Without a database there is nothing to read here; CI's tests job covers the check itself
    (development-and-testing/tests/tools/test_rules_ai_outputs.py)."""
    if not _database_ready():
        return ("nothing to check here: no database holds stored AI outputs (set DATABASE_URL, or run "
                "`python app.py rules`, which reads .env)")
    sys.path.insert(0, str(ROOT / "packages" / "py"))
    sys.path.insert(0, str(ROOT))
    from pg.db.connect import connect
    from services.mcp.submit import writer_quote_corpus

    with connect() as conn:
        outputs = stored_ai_outputs(conn, job_ids)
        if not outputs:
            return "nothing to check yet: the database holds no accepted AI prose"
        corpora: dict[tuple, tuple] = {}

        def corpus_of(o: dict) -> tuple:
            k = (o["job_id"], o["step_no"], o["kind"])
            if k not in corpora:
                corpora[k] = tuple(writer_quote_corpus(conn, {"job_id": o["job_id"], "step_no": o["step_no"],
                                                              "kind": o["kind"]}))
            return corpora[k]

        return scan_ai_outputs(outputs, corpus_of)


def _span(text: str, name: str) -> tuple[int, int]:
    start = text.find(f"export const {name}")
    if start < 0:
        return 0, 0
    end = text.find("\nexport ", start + 1)
    return start, len(text) if end < 0 else end


def technical_span(text: str) -> tuple[int, int]:
    """Where the copy's `technical` block is (05 §6.4.7: the data-technical regions, "Technical words are allowed
    here, each with a plain explanation"), up to the next export; (0, 0) when the file has none."""
    return _span(text, "technical")


def dev_copy_span(text: str) -> tuple[int, int]:
    """The copy's `devCopy` block: the words of the developer pages (/dev), which are not product screens (05 §6),
    the same exemption as apps/web/src/dev/ itself."""
    return _span(text, "devCopy")


def banned_words() -> list[str]:
    """Strings in the console and dashboard sources (U2; 05 §3.2). Rendered pages are also scanned by the tests."""
    bad = []
    pattern = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(BANNED, key=len, reverse=True)) + r")\b", re.I)
    for p in files("apps/web/src", "apps/dashboard/src", "apps/panels/src", "packages/js/ui-kit",
                   suffixes=(".ts", ".html")):
        if rel(p).startswith("apps/web/src/dev/"):   # developer pages (/dev): not product screens (05 §6)
            continue
        text = p.read_text(encoding="utf-8")
        technical, dev = technical_span(text), dev_copy_span(text)
        for m in re.finditer(r'"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`', text):
            if technical[0] <= m.start() < technical[1]:   # the copy's `technical` block: allowed, each explained
                continue
            if dev[0] <= m.start() < dev[1]:               # the developer pages' words (devCopy): not product screens
                continue
            s = m.group(1) if m.group(1) is not None else m.group(2)
            if m.group(2) is not None:
                s = re.sub(r"\$\{[^}]*\}", " ", s)    # a template's ${…} is code, not text a person reads
            if " " not in s.strip() and len(s) < 25:  # identifiers, paths, ids: not text a person reads
                continue
            if s.startswith("/api/") or s.startswith("@") or re.fullmatch(r"https?://\S+", s):   # an address
                continue
            for w in pattern.finditer(s):
                line = text.count("\n", 0, m.start()) + 1
                bad.append(f"{rel(p)}:{line}  banned word {w.group(0)!r} in {s[:60]!r}")
    return bad


def colour() -> list[str]:
    """U4: monochrome. Colours come only from the token file; the apps' CSS and code use var(--…) tokens."""
    bad = []
    for p in files("apps/web/src", "apps/dashboard/src", "apps/panels/src", "packages/js/ui-kit",
                   suffixes=(".css", ".ts", ".html")):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
            code = re.sub(r"/\*.*?\*/|//.*$", "", line)
            for m in COLOUR.finditer(code):
                bad.append(f"{rel(p)}:{n}  colour {m.group(0)!r} (use a token from tokens.css)")
    return bad


def tracked_files() -> list[Path]:
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
        names = [n for n in out.decode("utf-8").split("\0") if n]
    except (OSError, subprocess.CalledProcessError):
        return files(".", suffixes=(".py", ".ts", ".json", ".yaml", ".yml", ".md", ".env", ".toml", ".txt", ".csv", ""))
    return [ROOT / n for n in names if not (set(Path(n).parts) & SKIP_DIRS) and (ROOT / n).is_file()]


RULE_EXAMPLES = {"development-and-testing/scripts/check_rules.py", "development-and-testing/tests/tools/test_check_rules.py"}  # hold planted violations on purpose


def secrets() -> list[str]:
    bad = []
    for p in tracked_files():
        if rel(p) in RULE_EXAMPLES:
            continue
        if p.suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg", ".parquet", ".xlsx", ".xls", ".docx", ".doc", ".gif",
                                ".ico", ".woff", ".woff2", ".zip", ".heic", ".tif", ".tiff"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for name, rx in SECRET_PATTERNS:
            for m in rx.finditer(text):
                bad.append(f"{rel(p)}:{text.count(chr(10), 0, m.start()) + 1}  looks like a {name}")
    return bad


def fallback_secrets() -> list[str]:
    """S1: a missing secret must stop the service; never a built-in default (`get("JWT_SECRET", "dev")`)."""
    bad = []
    call = re.compile(r"""(?:environ\.get|getenv|setting)\(\s*['"]([A-Z0-9_]+)['"]\s*,\s*(?!None\b)([^)\s][^)]*)\)""")
    for p in files("packages/py", "services", "development-and-testing/scripts", "app.py", suffixes=(".py",)):
        if rel(p) in RULE_EXAMPLES:
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
            for m in call.finditer(line):
                if SECRET_NAME.search(m.group(1)) and m.group(2).strip() not in ('""', "''"):
                    bad.append(f"{rel(p)}:{n}  secret {m.group(1)} falls back to a default")
            if ci.FALLBACK_SECRET.search(line) and not any(b.startswith(f"{rel(p)}:{n} ") for b in bad):
                bad.append(f"{rel(p)}:{n}  secret read with a default value")
    return bad


def committed_env() -> list[str]:
    """S1: no .env file is committed (.env.example is fine)."""
    return [f"{rel(p)}  .env must never be committed" for p in tracked_files() if p.name == ".env"]


def ai_provider_keys() -> list[str]:
    """D-12: no AI provider key setting (an OPENAI_API_KEY or ANTHROPIC_API_KEY with a value) outside the spec text."""
    bad = []
    for p in tracked_files():
        if rel(p).startswith(ci.SPEC_DIRS) or rel(p) in RULE_EXAMPLES or p.suffix.lower() not in ci.TEXT_SUFFIXES:
            continue
        try:
            lines = p.read_text(encoding="utf-8-sig").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        bad += [f"{rel(p)}:{n}  AI provider key setting" for n, line in enumerate(lines, 1) if ci.AI_KEY_SETTING.search(line)]
    return bad


def reference_client_files() -> list[str]:
    """S6 / item 56: no tracked file named after the reference client outside build/, documentation/reference/, private-files/."""
    return [f"{rel(p)}  reference-client file outside the allowed folders" for p in tracked_files()
            if ci.REAL_DATA_NAME.search(rel(p)) and not rel(p).startswith(ci.REAL_DATA_ALLOWED)]


def absolute_paths() -> list[str]:
    bad = []
    for p in files("packages", "services", "apps/web/src", "apps/dashboard/src", "apps/panels/src", "development-and-testing/scripts",
                   "development-and-testing/tests", "development-and-testing/testdata", "registry", "schemas", "app.py",
                   suffixes=(".py", ".ts", ".json", ".yaml", ".yml", ".toml", ".csv", ".txt", ".md")):
        if rel(p) == "development-and-testing/scripts/rules.py":
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), start=1):
            if ABSOLUTE.search(line):
                bad.append(f"{rel(p)}:{n}  absolute path")
    return bad


def ai_sdk_imports() -> list[str]:
    """W8 / D-12: no AI keys, no AI calls from the platform."""
    bad = []
    for p in files("packages", "services", "development-and-testing/scripts", "app.py", suffixes=(".py",)):
        for m in AI_SDK.finditer(p.read_text(encoding="utf-8")):
            bad.append(f"{rel(p)}  imports {m.group(1)}")
    for p in files("apps", "packages/js", suffixes=(".json",)):
        if p.name == "package.json":
            deps = json.loads(p.read_text(encoding="utf-8"))
            for section in ("dependencies", "devDependencies"):
                for d in deps.get(section, {}):
                    if re.match(r"(@anthropic-ai/|openai$|@google/generative-ai|langchain)", d):
                        bad.append(f"{rel(p)}  depends on {d}")
    return bad



def grammar_files() -> list[str]:
    """config/*_grammar.v1.json equal what config/grammar_source.v1.yaml generates (02 §12.1; decision 2026-11-20)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import make_grammars
    return make_grammars.check(ROOT)


CHECKS = [
    ("PG001 no floats in money paths", pg001_floats),
    ("PG002 decimal context fixed", pg002_decimal_context),
    ("PG003 model names only in registry", pg003_model_names),
    ("no typed numbers in AI outputs", typed_numbers_in_ai_outputs),
    ("no banned words on screens", banned_words),
    ("no colour", colour),
    ("no secrets", secrets),
    ("no fallback secrets", fallback_secrets),
    ("no .env committed", committed_env),
    ("no AI provider keys", ai_provider_keys),
    ("no reference-client files", reference_client_files),
    ("no absolute paths", absolute_paths),
    ("no AI SDK imports", ai_sdk_imports),
    ("generated grammar files match their definition", grammar_files),
]


def run() -> dict:
    results = []
    for name, fn in CHECKS:
        found = fn()
        if isinstance(found, str):
            results.append({"check": name, "passed": True, "violations": [], "note": found})
        else:
            results.append({"check": name, "passed": not found, "violations": found, "note": None})
    return {"suite": "rules", "passed": sum(r["passed"] for r in results), "failed": sum(not r["passed"] for r in results),
            "results": results}


def _load_dotenv() -> None:
    """When run as a command (`make rules`, `python app.py rules`), the repo's .env names the database the stored AI
    outputs are read from; a setting already in the environment wins. Optional: with no .env the check says there is
    nothing to read here."""
    import os

    env = ROOT / ".env"
    if not env.is_file():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> int:
    _load_dotenv()
    report = run()
    for r in report["results"]:
        mark = "ok  " if r["passed"] else "FAIL"
        extra = f"  ({r['note']})" if r["note"] else f"  ({len(r['violations'])} found)" if r["violations"] else ""
        print(f"{mark} {r['check']}{extra}")
        for v in r["violations"][:25]:
            print(f"       {v}")
        if len(r["violations"]) > 25:
            print(f"       ... and {len(r['violations']) - 25} more")
    out = ROOT / "development-and-testing" / "test-results" / "rules.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"\n{report['passed']} passed, {report['failed']} failed  (details: development-and-testing/test-results/rules.json)")
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
