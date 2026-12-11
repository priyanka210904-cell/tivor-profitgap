"""The dev commands people type (python app.py presence / post-task / token) must keep working."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from pg.db.connect import connect
from tests.mcp.test_queue import _clean_queue

REPO = Path(__file__).resolve().parents[3]


def _app(*args: str) -> str:
    done = subprocess.run([sys.executable, str(REPO / "app.py"), *args], cwd=REPO, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_presence_post_task_and_token() -> None:
    _clean_queue()
    try:
        assert "marked present" in _app("presence")
        out = _app("post-task", "--kind", "scope")
        task_id = out.split()[3]
        with connect() as conn:
            n = conn.execute("SELECT cardinality(input_slice_ids) FROM tasks WHERE id = %s", (task_id,)).fetchone()[0]
        assert n == 3                                  # problem, file list, area list (03 §6.4)
        assert _app("token").count(".") == 2          # a JWT: header.claims.signature
    finally:
        _clean_queue()
