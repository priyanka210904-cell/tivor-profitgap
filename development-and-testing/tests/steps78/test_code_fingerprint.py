"""The model's code fingerprint `built_from.code_sha` (04 §10.3).

Audit defect A5: it was `git rev-parse HEAD` only, so a model built from uncommitted code claimed a commit it was
not built from. Each test builds a throwaway git repository in a temp folder.
"""

import json
import shutil
import subprocess

import pytest

from helpers import job_through_step7
from pg.efm.build import code_fingerprint
from pg.efm.step8 import run_step8
from scripts import sample_steps as S

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root,
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    code = tmp_path / "packages" / "py" / "pg"
    code.mkdir(parents=True)
    (code / "engine.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("readme\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "first")
    return tmp_path, code


def test_clean_code_gives_the_commit(repo):
    root, _ = repo
    assert code_fingerprint(root) == _git(root, "rev-parse", "HEAD")


def test_edited_code_is_marked_dirty_with_its_content(repo):
    root, code = repo
    head = _git(root, "rev-parse", "HEAD")
    (code / "engine.py").write_text("X = 2\n", encoding="utf-8")
    a = code_fingerprint(root)
    assert a.startswith(f"{head}+dirty.") and len(a.split(".", 1)[1]) == 64
    (code / "engine.py").write_text("X = 3\n", encoding="utf-8")
    b = code_fingerprint(root)
    assert b != a                                   # two different uncommitted versions never share a value
    (code / "engine.py").write_text("X = 2\n", encoding="utf-8")
    assert code_fingerprint(root) == a              # the same uncommitted code gives the same value


@pytest.mark.parametrize("change", ["new_file", "deleted_file"])
def test_new_or_deleted_code_files_are_marked_dirty(repo, change):
    root, code = repo
    if change == "new_file":
        (code / "extra.py").write_text("Y = 1\n", encoding="utf-8")
    else:
        (code / "engine.py").unlink()
    assert "+dirty." in code_fingerprint(root)


def test_changes_outside_the_code_do_not_count(repo):
    root, _ = repo
    (root / "README.md").write_text("changed\n", encoding="utf-8")
    (root / "notes.txt").write_text("new\n", encoding="utf-8")
    assert code_fingerprint(root) == _git(root, "rev-parse", "HEAD")


def test_line_endings_do_not_change_the_content_value(repo):
    root, code = repo
    (code / "engine.py").write_bytes(b"X = 5\nY = 6\n")
    lf = code_fingerprint(root)
    (code / "engine.py").write_bytes(b"X = 5\r\nY = 6\r\n")
    assert code_fingerprint(root) == lf


def test_without_git_the_content_is_still_recorded(tmp_path):
    code = tmp_path / "packages" / "py" / "pg"
    code.mkdir(parents=True)
    (code / "engine.py").write_text("X = 1\n", encoding="utf-8")
    v = code_fingerprint(tmp_path)
    assert v.startswith("nogit.") and len(v) == len("nogit.") + 64


def test_the_model_records_the_fingerprint(tmp_path):
    job_dir, job, _, _ = job_through_step7(tmp_path)
    r8 = run_step8(job_dir, replay_dir=S.SAMPLE / "replay")
    assert r8["status"] == "passed"
    efm = json.loads((job_dir / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    assert efm["built_from"]["code_sha"] == code_fingerprint()
