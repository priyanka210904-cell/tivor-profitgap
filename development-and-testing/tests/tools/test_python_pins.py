"""Owner decision 20 (2026-10-15): Python 3.14 pinned in the devcontainer, Docker and CI, with every library passing;
`make phase-check` and `make rules` exist. These tests keep every pin equal to `.python-version`, so the places
cannot drift apart unnoticed.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PIN = (ROOT / ".python-version").read_text(encoding="utf-8").strip()


def test_the_pin_is_python_3_14_exactly():
    assert re.fullmatch(r"3\.14\.\d+", PIN), PIN


def test_the_tests_run_on_the_pinned_python():
    assert ".".join(map(str, sys.version_info[:3])) == PIN


def test_both_docker_images_use_the_pin():
    """Every Python image is the pin, and the image that runs is Python. The server image may build its front ends in
    an earlier stage (8ccc000e: the dashboard and panels bundles, Node 24 LTS, CLAUDE.md §9.2 item 36); such a stage
    must be named and pinned to an exact version, and nothing else may be a second Python."""
    pinned = f"python:{PIN}-slim-bookworm"
    for dockerfile in (".devcontainer/Dockerfile", "infra/docker/Dockerfile.server"):
        stages = re.findall(r"^FROM\s+(\S+)(?:\s+AS\s+(\S+))?", (ROOT / dockerfile).read_text(encoding="utf-8"),
                            flags=re.M | re.I)
        froms = [image for image, _name in stages]
        assert [f for f in froms if f.startswith("python:")] == [pinned], (dockerfile, froms)
        assert froms and froms[-1] == pinned, (dockerfile, froms)                     # the image that runs
        builders = stages[:-1]
        if dockerfile == ".devcontainer/Dockerfile":
            assert builders == [], (dockerfile, froms)
        exact = [name and re.fullmatch(r"node:\d+\.\d+\.\d+-bookworm-slim", image) for image, name in builders]
        assert all(exact), (dockerfile, builders)


def test_every_ci_python_comes_from_the_pin_file():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert ci.count("actions/setup-python") >= 2
    assert ci.count("actions/setup-python") == ci.count("python-version-file: .python-version")
    assert not re.search(r"^\s*python-version:", ci, flags=re.M)          # no second, hard-coded version
    assert "pip check" in ci and "make rules" in ci
    assert "make test-fast" in ci or "scripts/test_shard.py" in ci        # the whole suite, in one job or in shards


def test_every_library_is_pinned():
    for name in ("requirements.txt", "requirements-dev.txt"):
        lines = [ln.split("#")[0].strip() for ln in (ROOT / name).read_text(encoding="utf-8").splitlines()]
        reqs = [ln for ln in lines if ln and ln != "-r requirements.txt"]
        assert reqs and all(re.fullmatch(r"[A-Za-z0-9_.\-\[\]]+==[\w.\-]+", r) for r in reqs), (name, reqs)


def test_test_tools_stay_out_of_the_server_image():
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert not re.search(r"^(pytest|hypothesis)==", runtime, flags=re.M)
    assert (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()[2] == "-r requirements.txt"


def test_make_rules_and_phase_check_exist_everywhere():
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^rules:", makefile, flags=re.M) and re.search(r"^phase-check:", makefile, flags=re.M)
    app = (ROOT / "app.py").read_text(encoding="utf-8")          # Windows has no make
    assert 'command == "rules"' in app and 'command == "phase-check"' in app
