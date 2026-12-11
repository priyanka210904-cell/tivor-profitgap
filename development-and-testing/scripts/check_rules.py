"""Building blocks of the rule checks (07 §4.2 subset). The one runner is development-and-testing/scripts/rules.py (`make rules`,
`python app.py rules`), which calls these; running this file runs it too.

1. no-float      money code (`packages/py/pg`, `services`) never makes a float: no float() call, no float literal,
                 no float type hint. `isinstance(x, float)` (a guard that rejects floats) is allowed, and so is a
                 line marked `# float-ok: <reason>` (page geometry, render scale: never a money value).
2. no-env        no `.env` file is committed (`.env.example` is fine).
3. no-ai-keys    no AI provider key setting (OPENAI_API_KEY=..., ANTHROPIC_API_KEY=...) outside the spec text
                 (`build/`, `documentation/`), and no key-shaped secret (sk-..., AKIA..., private key block) anywhere.
4. no-fallback   no secret read with a default value in product code, e.g. getenv("JWT_SECRET", "dev").
5. no-real-data  no tracked file named after the reference client outside build/, documentation/reference/ and
                 private-files/ (owner decision 2026-10-08). The content deny-list scan needs the owner's
                 REAL_DATA_SCAN_KEY (CLAUDE.md §9.2 item 83) and is not part of this script yet.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MONEY_CODE = ("packages/py/pg", "services")
PRODUCT_CODE = ("packages/", "services/", "development-and-testing/scripts/", "apps/", "app.py")     # not development-and-testing/prototypes/ (reference code)
SELF = ("development-and-testing/scripts/check_rules.py", "development-and-testing/tests/tools/test_check_rules.py")    # hold the planted examples on purpose
SPEC_DIRS = ("build/", "documentation/")
REAL_DATA_ALLOWED = ("build/", "documentation/reference/", "private-files/")
TEXT_SUFFIXES = {".py", ".ts", ".js", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".md", ".txt", ".sql",
                 ".sh", ".html", ".css", ".csv", ".xml", ".example", ""}

AI_KEY_SETTING = re.compile(r"\b(OPENAI|ANTHROPIC|GEMINI|GOOGLE_AI|MISTRAL|COHERE)_API_KEY\s*[=:]\s*\S")
KEY_SHAPES = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}|\bsk-[A-Za-z0-9]{32,}|\bAKIA[0-9A-Z]{16}\b"
                        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----")
FALLBACK_SECRET = re.compile(r"""(getenv|environ\.get|setting)\(\s*["'][A-Z0-9_]*(SECRET|KEY|TOKEN|PASSWORD)"""
                             r"""[A-Z0-9_]*["']\s*,""")
REAL_DATA_NAME = re.compile(r"(?i)sdae|sdew|sri[ _-]?durga")


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def float_problems(source: str, name: str) -> list[str]:
    """float() calls, float literals and float type hints in one Python source."""
    problems = []
    tree = ast.parse(source)
    lines = source.splitlines()
    allowed = {n for n, line in enumerate(lines, 1) if "float-ok:" in line}   # geometry etc., reason on the line
    hints = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float":
            problems.append(f"{name}:{node.lineno}: float() call")
        elif isinstance(node, ast.Constant) and isinstance(node.value, float):
            problems.append(f"{name}:{node.lineno}: float literal {node.value!r}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            hints += [a.annotation for a in node.args.args + node.args.kwonlyargs + node.args.posonlyargs]
            hints.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            hints.append(node.annotation)
    for hint in filter(None, hints):
        for sub in ast.walk(hint):
            if (isinstance(sub, ast.Name) and sub.id == "float") or (
                    isinstance(sub, ast.Constant) and isinstance(sub.value, str) and re.search(r"\bfloat\b", sub.value)):
                problems.append(f"{name}:{hint.lineno}: float type hint")
    return [p for p in problems if int(p.split(":")[1]) not in allowed]


def text_problems(text: str, name: str) -> list[str]:
    problems = []
    for n, line in enumerate(text.splitlines(), 1):
        if not name.startswith(SPEC_DIRS) and AI_KEY_SETTING.search(line):
            problems.append(f"{name}:{n}: AI provider key setting (no AI keys in Tivor, D-12)")
        if KEY_SHAPES.search(line):
            problems.append(f"{name}:{n}: key-shaped secret")
        if name.endswith(".py") and name.startswith(PRODUCT_CODE) and FALLBACK_SECRET.search(line):
            problems.append(f"{name}:{n}: secret read with a default value")
    return problems


def check(files: list[str]) -> list[str]:
    problems = []
    for name in files:
        path = ROOT / name
        if Path(name).name == ".env":
            problems.append(f"{name}: .env must never be committed")
        if REAL_DATA_NAME.search(name) and not name.startswith(REAL_DATA_ALLOWED):
            problems.append(f"{name}: reference-client file outside the allowed folders")
        if name in SELF or not path.is_file() or (
                path.suffix.lower() not in TEXT_SUFFIXES and path.name != ".env.example"):
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (UnicodeDecodeError, OSError):
            continue
        problems += text_problems(text, name)
        if name.endswith(".py") and name.startswith(MONEY_CODE):
            problems += float_problems(text, name)
    return problems


def main() -> int:
    """Kept so `python development-and-testing/scripts/check_rules.py` still works: it runs the one rule runner, development-and-testing/scripts/rules.py."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import rules
    return rules.main()


if __name__ == "__main__":
    sys.exit(main())
