"""The repository layout (documentation/PATHS.md): production code stays at the root (apps, services, packages, db,
registry, schemas, prompts), development-only material lives under development-and-testing/, documentation under documentation/.

These tests keep it that way: nothing moved into development-and-testing/ or documentation/ comes back to the root (a merge from an
older branch would recreate the old folders), the production image copies nothing from development-and-testing/ or documentation/,
and the production API imports nothing from development-and-testing/ when it starts."""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MOVED = ("tests", "testdata", "scripts", "tools", "prototypes", "design", "test-results", "docs", "dev")
SEARCH = {"pg": ROOT / "packages" / "py", "services": ROOT, "scripts": ROOT / "development-and-testing", "tests": ROOT / "development-and-testing"}


def test_moved_folders_do_not_come_back_to_the_root():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    back = sorted({f.split("/")[0] for f in tracked if f.split("/")[0] in MOVED})
    assert back == [], f"these belong under development-and-testing/ or documentation/ (documentation/PATHS.md): {back}"


def test_the_production_image_copies_nothing_from_dev_or_documentation():
    dockerfile = (ROOT / "infra" / "docker" / "Dockerfile.server").read_text(encoding="utf-8")
    copied = re.findall(r"^COPY\s+(\S+)", dockerfile, flags=re.M)
    # build/registry-drafts is the one exception: the seeds are read at run time until their registry copy is approved,
    # and every answer then says so (CLAUDE.md §9.2 item 129; pg.prescribe.dashboard_spec, pg.ext.registry).
    copied = [c for c in copied if c != "build/registry-drafts"]
    assert copied and not [c for c in copied if c.startswith(("development-and-testing", "documentation", "build", "private-files"))]


def _module_file(name: str) -> Path | None:
    head = name.split(".")[0]
    if head not in SEARCH:
        return None
    base = SEARCH[head].joinpath(*name.split("."))
    for p in (base.with_suffix(".py"), base / "__init__.py"):
        if p.is_file():
            return p
    return None


def _top_level_imports(path: Path) -> set[str]:
    """Imports that run when the module loads (not the ones inside functions, which run only when called)."""
    out = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        for sub in ast.walk(node) if isinstance(node, (ast.If, ast.Try)) else [node]:
            if isinstance(sub, ast.Import):
                out |= {a.name for a in sub.names}
            elif isinstance(sub, ast.ImportFrom) and sub.level == 0 and sub.module:
                out.add(sub.module)
                out |= {f"{sub.module}.{a.name}" for a in sub.names}
    return out


def test_the_production_api_imports_nothing_from_dev_when_it_starts():
    seen, todo = set(), ["services.api.main"]
    while todo:
        name = todo.pop()
        path = _module_file(name)
        if path is None or path in seen:
            continue
        seen.add(path)
        todo += [m for m in _top_level_imports(path) if m.split(".")[0] in SEARCH]
    loaded = sorted(p.relative_to(ROOT).as_posix() for p in seen)
    assert [p for p in loaded if p.startswith("development-and-testing/")] == []
    assert not [p for p in loaded if p.startswith("services/api/demo/") or p.endswith("routes/pipeline.py")]
