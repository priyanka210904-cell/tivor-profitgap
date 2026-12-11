"""Every import of our own code points at something that exists (pg, services, scripts, ops).

Checked by reading the source, not by importing it, so it needs none of the libraries and catches a moved or
renamed module anywhere in the repo, including code paths no other test runs."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OURS = {"pg": ROOT / "packages" / "py" / "pg", "services": ROOT / "services", "scripts": ROOT / "development-and-testing" / "scripts",
        "ops": ROOT / "ops"}
SOURCES = ["packages/py", "services", "development-and-testing/scripts", "ops", "development-and-testing/tests", "app.py"]


def _file(module: str) -> Path | None:
    head, *rest = module.split(".")
    base = OURS[head].joinpath(*rest)
    for p in (base.with_suffix(".py"), base / "__init__.py"):
        if p.is_file():
            return p
    return base if base.is_dir() else None  # a namespace folder


def _names(path: Path) -> set[str] | None:
    """Top-level names a module defines; None when it can export anything (star import or __getattr__)."""
    if path.is_dir():
        return set()
    names: set[str] = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == "__getattr__":
                return None
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                names |= {n.id for n in ast.walk(t) if isinstance(n, ast.Name)}
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if any(a.name == "*" for a in node.names):
                return None
            names |= {(a.asname or a.name).split(".")[0] for a in node.names}
        elif isinstance(node, (ast.If, ast.Try)):  # names defined under `if`/`try` at module level
            for sub in ast.walk(node):
                if isinstance(sub, (ast.FunctionDef, ast.ClassDef)):
                    names.add(sub.name)
                elif isinstance(sub, (ast.Import, ast.ImportFrom)):
                    names |= {(a.asname or a.name).split(".")[0] for a in sub.names}
                elif isinstance(sub, ast.Assign):
                    names |= {n.id for t in sub.targets for n in ast.walk(t) if isinstance(n, ast.Name)}
    return names


def _optional(tree: ast.AST) -> set[int]:
    """Line numbers of imports inside `try: ... except ImportError` (optional on purpose: they have a fallback)."""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(
                isinstance(h.type, ast.Name) and h.type.id in ("ImportError", "ModuleNotFoundError")
                for h in node.handlers):
            lines |= {n.lineno for stmt in node.body for n in ast.walk(stmt) if isinstance(n, (ast.Import, ast.ImportFrom))}
    return lines


def _problems() -> list[str]:
    out = []
    files = [ROOT / "app.py"] + [p for s in SOURCES[:-1] for p in (ROOT / s).rglob("*.py")]
    for path in files:
        if "node_modules" in path.parts or "__pycache__" in path.parts:
            continue
        where = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        optional = _optional(tree)
        for node in ast.walk(tree):
            if getattr(node, "lineno", None) in optional:
                continue
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] in OURS and _file(a.name) is None:
                        out.append(f"{where}:{node.lineno} import {a.name}: no such module")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module \
                    and node.module.split(".")[0] in OURS:
                target = _file(node.module)
                if target is None:
                    out.append(f"{where}:{node.lineno} from {node.module}: no such module")
                    continue
                defined = _names(target)
                for a in node.names:
                    if a.name == "*" or defined is None or a.name in defined:
                        continue
                    if _file(f"{node.module}.{a.name}") is None:
                        out.append(f"{where}:{node.lineno} from {node.module} import {a.name}: not found")
    return out


def test_every_import_of_our_code_resolves():
    assert _problems() == []
