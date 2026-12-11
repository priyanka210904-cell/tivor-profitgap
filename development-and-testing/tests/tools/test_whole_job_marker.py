"""Owner answer G9 (approval pack 2026-12-02): tests that run a whole job (G-US, the Crown Crafts rehearsal) are
marked `whole_job` and left out of the normal run, CI's included, the way `slow` is (owner rule: no whole-job runs for
now). `-m whole_job` runs them on purpose."""

from __future__ import annotations

import ast
import tomllib

from pg.core.registry import ROOT

WHOLE_JOB_FILES = ("development-and-testing/tests/e2e/test_job_g_us.py",
                   "development-and-testing/tests/e2e/test_crown_rehearsal.py")


def _options() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"]


def test_the_marker_is_registered_and_left_out_of_the_normal_run():
    opts = _options()
    assert any(m.startswith("whole_job:") for m in opts["markers"])
    assert opts["addopts"] == '-m "not slow and not whole_job"'


def test_each_whole_job_file_is_marked_as_a_whole():
    for rel in WHOLE_JOB_FILES:
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        marks = [ast.unparse(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in n.targets)]
        assert marks == ["pytest.mark.whole_job"], (rel, marks)
