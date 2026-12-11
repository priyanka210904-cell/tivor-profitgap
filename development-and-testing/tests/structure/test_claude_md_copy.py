"""CLAUDE.md lives at the repo root and, as the spec pack requires (build/00-START-HERE.md), in build/ too.
The two must stay the same file (2026-12-02: a guard instead of a second source of truth)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_the_build_copy_of_claude_md_is_identical_to_the_root_one():
    assert (ROOT / "build" / "CLAUDE.md").read_bytes() == (ROOT / "CLAUDE.md").read_bytes()
