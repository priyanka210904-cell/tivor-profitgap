"""Every repo path that code run in the server image reads is copied into the image (CI run #282, 2026-11-23).

The server image puts the code under /app (PYTHONPATH=/app/packages/py:/app), so every path the runtime code builds
from its own location (Path(__file__) ... / "config" / ...) resolves under /app, also in the CI jobs that mount the
repo at /repo and run tests there. A path that is not copied by infra/docker/Dockerfile.server fails only inside the
image: run #282 failed that way on config/period_grammar.v1.json.

The scan reads every Python file under packages/py and services, and app.py, and finds:
- a name bound to Path(__file__).resolve().parents[n] (or .parent), then every NAME / "a" / "b" chain built on it;
- an inline Path(__file__).resolve().parents[n] / "a" / "b" chain, or .parent / "a", or .with_name("a").
Each result is a repo path. It must lie inside a path the Dockerfile copies, or be in ALLOWED_OUTSIDE with the reason
the image never needs it. The scanner is proved on planted sources first, so a broken scanner cannot pass.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = ROOT / "infra" / "docker" / "Dockerfile.server"
RUNTIME = [ROOT / "packages" / "py", ROOT / "services", ROOT / "app.py"]

# Repo paths runtime code may name although the image does not copy them, each with the reason.
ALLOWED_OUTSIDE = {
    # app.py is also the local launcher (python app.py ...): these reads run only on a developer's machine.
    ".env": "app.py local launcher: the image gets its settings from the environment, never a file",
    ".venv": "app.py local launcher: re-runs itself in the project venv",
    "node_modules": "app.py local launcher: checks the front-end install",
    "development-and-testing": "app.py local launcher: test paths for `python app.py test`",
    "development-and-testing/scripts/rules.py": "app.py local launcher: `python app.py rules`",
    "development-and-testing/scripts/phase_check.py": "app.py local launcher: `python app.py phase-check`",
    # The demo console's one synthetic client (services/api/mock.py): test data stays out of the production image
    # (Dockerfile header; CLAUDE.md S6). The files are read only when the demo endpoints are used.
    "development-and-testing/testdata/synthetic/corpus": "demo console only (services/api/mock.py); not in production",
    "development-and-testing/testdata/synthetic/csv": "demo console only (services/api/mock.py); not in production",
    # services/mcp/team_setup.py is a local command (`python app.py team-setup`); it writes attended-test evidence.
    "development-and-testing/test-results/attended": "team_setup local command writes attended-test evidence",
    # pg.publish.probe falls back to the dashboard's sources only when no bundle was built (a developer's machine);
    # the image always has the built bundle apps/dashboard/dist (Dockerfile.server stage `dashboard`).
    "apps/dashboard": "step-15 probe fallback to the shell's sources; the image has the built apps/dashboard/dist",
}

_SEG = r"""\s*/\s*["']([^"'{}]+)["']"""
_ANCHOR = re.compile(r"""^\s*([A-Za-z_]\w*)\s*(?::\s*[\w\[\], |]+)?=\s*(?:str\()?Path\(__file__\)\.resolve\(\)"""
                     r"""(?:\.parents\[(\d)\]|\.parent)((?:""" + _SEG + r""")*)""", re.M)
_INLINE = re.compile(r"""Path\(__file__\)(?:\.resolve\(\))?(?:\.parents\[(\d)\]|\.parent)((?:""" + _SEG + r""")+)""")
_WITH_NAME = re.compile(r"""Path\(__file__\)(?:\.resolve\(\))?\.with_name\(["']([^"']+)["']\)""")


def _segs(chain: str) -> list[str]:
    return re.findall(_SEG, chain)


def _base(file: Path, n: str | None) -> Path:
    return file.parent if n is None else file.parents[int(n)]


def reads(source: str, file: Path) -> set[str]:
    """Repo-relative paths a source file builds from its own location."""
    out: set[Path] = set()
    for m in _ANCHOR.finditer(source):
        name, base = m.group(1), _base(file, m.group(2)).joinpath(*_segs(m.group(3)))
        if m.group(3):                                                   # the anchor itself names a folder
            out.add(base)
        for chain in re.finditer(r"""(?<![\w.])""" + re.escape(name) + r"""((?:""" + _SEG + r""")+)""", source):
            out.add(base.joinpath(*_segs(chain.group(1))))
    for m in _INLINE.finditer(source):
        out.add(_base(file, m.group(1)).joinpath(*_segs(m.group(2))))
    for m in _WITH_NAME.finditer(source):
        out.add(file.parent / m.group(1))
    return {p.resolve().relative_to(ROOT).as_posix() for p in out if p.resolve().is_relative_to(ROOT)}


def _final_stage(dockerfile: str) -> str:
    """The lines of the last FROM stage (the image itself); a build stage's COPY lines put nothing into /app."""
    return re.split(r"(?m)^FROM\s", dockerfile)[-1]


def copied(dockerfile: str) -> set[str]:
    """Repo paths the Dockerfile copies into /app (COPY <src...> <dest> in the final stage; sources only, no --from
    stages)."""
    out = set()
    for line in _final_stage(dockerfile).splitlines():
        parts = line.split()
        if parts[:1] == ["COPY"] and not any(p.startswith("--from") for p in parts):
            out.update(p.rstrip("/") for p in parts[1:-1] if not p.startswith("--"))
    return out


def built(dockerfile: str) -> set[str]:
    """Paths under /app that the final stage fills from a build stage (COPY --from=<stage> <src> <relative dest>):
    made in the image, so they are not repo sources and need not exist in the repo."""
    out = set()
    for line in _final_stage(dockerfile).splitlines():
        parts = line.split()
        if parts[:1] == ["COPY"] and any(p.startswith("--from") for p in parts) and not parts[-1].startswith("/"):
            out.add(parts[-1].rstrip("/"))
    return out


def missing(paths: set[str], sources: set[str]) -> list[str]:
    return sorted(p for p in paths if p not in ALLOWED_OUTSIDE
                  and not any(p == s or p.startswith(s + "/") for s in sources))


def runtime_files() -> list[Path]:
    files = []
    for base in RUNTIME:
        files += [base] if base.is_file() else [p for p in base.rglob("*.py") if "__pycache__" not in p.parts]
    return sorted(files)


# --- the scanner is proved first -----------------------------------------------------------------------------------

FAKE = ROOT / "packages" / "py" / "pg" / "fake" / "mod.py"          # parents[4] = the repo root


@pytest.mark.parametrize("planted, want", [
    ('X = Path(__file__).resolve().parents[4] / "config" / "g.json"\n', "config/g.json"),
    ('REPO = Path(__file__).resolve().parents[4]\nP = REPO / "prompts"\n', "prompts"),
    ('ROOT: Path = Path(__file__).resolve().parents[4]\nD = ROOT / "db" / "migrations"\n', "db/migrations"),
    ('A = Path(__file__).resolve().parent / "assets" / "x.svg"\n', "packages/py/pg/fake/assets/x.svg"),
    ('L = Path(__file__).with_name("lock.json")\n', "packages/py/pg/fake/lock.json"),
    ('REG = Path(__file__).resolve().parents[4] / "registry"\nx = REG / "radar.yaml"\n', "registry/radar.yaml"),
])
def test_the_scanner_finds_each_planted_read(planted, want):
    assert want in reads("from pathlib import Path\n" + planted, FAKE)


def test_a_planted_uncopied_read_is_reported_and_a_copied_one_is_not():
    found = reads('R = Path(__file__).resolve().parents[4]\na = R / "nowhere" / "x"\nb = R / "registry" / "m.yaml"\n',
                  FAKE)
    assert missing(found, {"registry", "packages/py"}) == ["nowhere/x"]


def test_copy_lines_are_parsed():
    assert copied("COPY a b\nCOPY --chown=x c/d c/d\nCOPY --from=build /x /y\nRUN COPY no\n") == {"a", "c/d"}


def test_only_the_final_stage_counts_and_a_built_path_is_not_a_source():
    two = "FROM node AS ui\nCOPY apps apps\nRUN make\nFROM python\nCOPY registry registry\n" \
          "COPY --from=ui /src/apps/ui/dist apps/ui/dist\nCOPY --from=ui /x /abs\n"
    assert copied(two) == {"registry"}                                     # the build stage's `apps` is not in /app
    assert built(two) == {"apps/ui/dist"}
    assert missing({"apps/ui/dist/index.html", "apps/ui/src"}, copied(two) | built(two)) == ["apps/ui/src"]


# --- the real check ------------------------------------------------------------------------------------------------

def test_every_repo_path_image_code_reads_is_copied_into_the_image():
    text = DOCKERFILE.read_text(encoding="utf-8")
    sources = copied(text) | built(text)
    assert {"packages/py", "services", "registry", "schemas", "config"} <= sources
    files = runtime_files()
    assert len(files) > 100                                              # the walk really covers the runtime code
    found = {p: str(f.relative_to(ROOT)) for f in files for p in reads(f.read_text(encoding="utf-8"), f)}
    assert len(found) > 20
    gaps = missing(set(found), sources)
    assert gaps == [], "read by image code but not copied by Dockerfile.server: " + ", ".join(
        f"{p} ({found[p]})" for p in gaps)


def test_every_copied_source_exists_and_every_allowed_path_is_still_read():
    sources = copied(DOCKERFILE.read_text(encoding="utf-8"))
    assert [s for s in sources if not (ROOT / s).exists()] == []
    read_now = {p for f in runtime_files() for p in reads(f.read_text(encoding="utf-8"), f)}
    assert sorted(set(ALLOWED_OUTSIDE) - read_now) == []               # no stale allow-list entry


def test_prompts_and_the_grammars_are_in_the_image():
    sources = copied(DOCKERFILE.read_text(encoding="utf-8"))
    assert {"prompts", "config", "db/migrations", "build/registry-drafts"} <= sources


def test_the_built_dashboard_bundle_is_in_the_image_and_node_is_not():
    """pg.render.pageshot draws the page with apps/dashboard/dist (O5, O7); Node stays in the build stage."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "apps/dashboard/dist" in built(text)
    final = _final_stage(text)
    assert not re.search(r"(?im)^\s*(RUN|FROM)\b.*\b(node|npm|pnpm)\b", final), "Node in the final image"
