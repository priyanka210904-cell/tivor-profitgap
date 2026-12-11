"""Stubs stay in the tests (Task G2): no runtime code can reach a test stand-in.

The stand-ins of PROGRESS.md "Stubs" for step 13:
- the dashboard data (tests/stubs/dashboard_stub.py): tests only; at runtime step 13 gets no dashboard and lists
  every dashboard part as pending;
- step 12b marked passed: an SQL statement inside tests/orchestrator/test_write_step.py only;
- no visual-tester task: an absence in runtime code (FinalCheckStep.make_tasks returns none), reported as pending
  S-2 and S-3, never as a pass.

Runtime code is every Python file under packages/py and services. Each is parsed and every import is checked: none
may import the tests package (tests.*) or a stub module, and none may hold the old runtime stub's name. The checker
is proved on planted sources first, so a broken checker cannot pass silently.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = (ROOT / "packages" / "py", ROOT / "services")
STUB_MODULES = ("tests", "dashboard_stub")                  # the tests package and any module named like the stub
MARK_12B_PASSED = re.compile(r"""step_no\s*=\s*12\s+AND\s+sub_step\s*=\s*'b'""", re.I)


def runtime_files() -> list[Path]:
    return sorted(p for base in RUNTIME for p in base.rglob("*.py")
                  if "__pycache__" not in p.parts and "node_modules" not in p.parts)


def problems(source: str, name: str = "<source>") -> list[str]:
    out = []
    tree = ast.parse(source, filename=name)
    for node in ast.walk(tree):
        mods: list[str] = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            mods = [base] + [f"{base}.{a.name}" if base else a.name for a in node.names]
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module", "__import__") and node.args and isinstance(node.args[0], ast.Constant):
            mods = [str(node.args[0].value)]
        for m in mods:
            parts = m.split(".")
            if parts[0] == "tests" or any(p in STUB_MODULES[1:] for p in parts):
                out.append(f"{name}:{node.lineno}: imports {m}")
    if MARK_12B_PASSED.search(source) and "passed" in source:
        out.append(f"{name}: marks step 12b passed directly")
    return out


@pytest.mark.parametrize("planted", [
    "from tests.stubs import dashboard_stub\n",
    "from tests.stubs.dashboard_stub import build\n",
    "import tests.render.render_world\n",
    "def f():\n    from pg.render.crosscheck import dashboard_stub\n",
    "import importlib\nimportlib.import_module('tests.stubs.dashboard_stub')\n",
    "SQL = \"UPDATE job_steps SET status = 'passed' WHERE step_no = 12 AND sub_step = 'b'\"\n",
])
def test_the_checker_catches_each_planted_stub_import(planted):
    assert problems(planted), planted


def test_the_checker_passes_ordinary_runtime_imports():
    assert problems("from pg.render import crosscheck\nimport pg.auth.dev_stub\nfrom services.orchestrator "
                    "import engine\n") == []


def test_no_runtime_module_imports_a_stub_or_the_tests_package():
    files = runtime_files()
    assert len(files) > 100                                           # the walk really covers the runtime code
    found = [p for f in files for p in problems(f.read_text(encoding="utf-8"), str(f.relative_to(ROOT)))]
    assert found == []


def test_the_dashboard_stub_lives_only_in_the_tests():
    assert not (ROOT / "packages" / "py" / "pg" / "render" / "crosscheck" / "dashboard_stub.py").exists()
    assert (ROOT / "development-and-testing" / "tests" / "stubs" / "dashboard_stub.py").exists()
    import pg.render.crosscheck as X

    assert not hasattr(X, "dashboard_stub")
    import inspect

    from services.orchestrator import final_step

    # Task VT: the PDF part is served page images of step 12's copy only; the dashboard part is 12b's real layout
    # built again with aliases, never a stand-in dashboard (tests/orchestrator/test_rehearsal_10_to_13.py)
    assert "dashboard" not in inspect.getsource(final_step._page_slices)
    dash = inspect.getsource(final_step._dashboard_slices)
    assert "aliased_files" in dash and "stub" not in dash
