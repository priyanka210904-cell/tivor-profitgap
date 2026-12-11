"""PG001-style lint (06 §4.2; CLAUDE.md N3): no float in money paths, no DOUBLE/REAL in SQL text."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PACKAGES = ["core", "compute", "compute_py", "compute_sql", "labels", "freeze", "efm", "xtests", "verify", "audit"]
ALLOWED = {("core", "format.py")}  # formatter takes Decimal or str only; no float use


def _files():
    for pkg in PACKAGES:
        for path in (ROOT / "packages" / "py" / "pg" / pkg).rglob("*.py"):
            yield pkg, path


def test_no_float_calls_or_literals():
    problems = []
    for pkg, path in _files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float":
                problems.append(f"{path}:{node.lineno} float(")
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                problems.append(f"{path}:{node.lineno} float literal {node.value}")
    assert not problems, problems


def test_no_floating_sql_types():
    pattern = re.compile(r"\b(DOUBLE|FLOAT[48]?|REAL)\b")
    problems = []
    for pkg, path in _files():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = line.split("#", 1)[0]
            if pattern.search(code) and ('"' in code or "'" in code):
                problems.append(f"{path}:{n}: {line.strip()}")
    assert not problems, problems


def test_ai_schemas_have_no_number_type():
    import json
    for path in (ROOT / "schemas" / "ai").glob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert '"number"' not in text, path
        json.loads(text)
