"""Task C3: no step-12 refusal uses a reason outside the closed list of 02-ARCHITECTURE.md §19.4.

The independent truth is the pack itself: the reason values are read from the §19.4 table in build/02-ARCHITECTURE.md.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def _pack_reasons() -> set[str]:
    text = (ROOT / "build" / "02-ARCHITECTURE.md").read_text(encoding="utf-8")
    part = text[text.index("### 19.4 Errors"):text.index("### 19.5")]
    rows = [ln for ln in part.splitlines() if ln.startswith("| ") and "`" in ln]
    out = set()
    for ln in rows:
        last = ln.rstrip(" |").rsplit("|", 1)[-1]
        out |= set(re.findall(r"`([A-Z][A-Z_]+)`", last))
    return out


def test_the_pack_list_is_read():
    reasons = _pack_reasons()
    assert {"SCHEMA", "NUMERAL_SCAN", "REFUSED_MAKER_CHECKER", "INTERNAL"} <= reasons
    assert "alias_missing" not in reasons


def test_the_render_reason_set_is_inside_the_pack_list():
    from pg.render.problems import REASONS

    assert REASONS <= _pack_reasons()


def test_every_writer_rules_reason_is_inside_the_pack_list():
    from pg.render.lints import writer_rules

    for key, reason in writer_rules()["reasons"].items():
        assert reason in _pack_reasons(), key


def test_a_problem_with_a_reason_outside_the_list_cannot_be_made():
    from pg.render.problems import Problem

    with pytest.raises(ValueError):
        Problem("alias_missing", "unknown_id", "x", "s1", None, None)


def test_no_step_12_problem_kind_is_used_as_a_reason():
    """The step-12 code passes kinds and reasons separately; no source line passes a lower-case kind as a reason."""
    src = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "packages/py/pg/render").glob("*.py"))
    assert not re.search(r"Problem\(\s*[\"'][a-z]", src)
    assert not re.search(r"(?<!party_)alias_missing", src)
