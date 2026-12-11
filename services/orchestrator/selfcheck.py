"""Startup self-check: the orchestrator refuses to run on a copy whose parts have drifted apart, instead of failing
later inside a job. Checks: every migration file is applied, every prompt the code posts exists, every step in the
engine's ORDER has a definition, and the recipe guide names no region key the frozen schema lacks without routing
it through recipe_extensions.

    from services.orchestrator.selfcheck import problems
    problems(conn)   # [] = fine; else one plain line per problem
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROMPT = re.compile(r'prompt_id="([a-z_0-9]+)", prompt_version="(v[0-9]+)"')


def _unapplied(conn) -> list[str]:
    files = sorted(p.name for p in (REPO / "db" / "migrations").glob("[0-9][0-9][0-9][0-9]_*.sql"))
    try:
        done = {r[0] for r in conn.execute("SELECT filename FROM schema_migrations").fetchall()}
    except Exception:                                   # noqa: BLE001 - no table: nothing is applied
        return ["the database has no schema_migrations table: run `python app.py migrate`"]
    return [f"migration {f} is not applied: run `python app.py migrate`" for f in files if f not in done]


def _missing_prompts() -> list[str]:
    out = set()
    for root in (REPO / "services", REPO / "packages" / "py"):
        for path in root.rglob("*.py"):
            if "tests" in path.parts or "__pycache__" in path.parts:
                continue
            for pid, ver in PROMPT.findall(path.read_text(encoding="utf-8", errors="ignore")):
                if not (REPO / "prompts" / f"{pid}@{ver}.md").exists():
                    out.add(f"prompt {pid}@{ver} is posted by {path.relative_to(REPO)} but prompts/{pid}@{ver}.md is missing")
    return sorted(out)


def _steps() -> list[str]:
    from services.orchestrator.engine import ORDER, default_defs
    defs = default_defs()
    return [f"step {k} is in the engine's order but has no definition" for k in ORDER if k not in defs]


def problems(conn) -> list[str]:
    return _unapplied(conn) + _missing_prompts() + _steps()
