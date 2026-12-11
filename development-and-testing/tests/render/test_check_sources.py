"""06 X-11 (R-043, X-17, N9) for step 13, the playbook's final checks: no circular verification.

Every check step 13 runs or holds pending declares the independent source it compares against (a printed total,
another document, the original cell, or a fixed rule; pg.render.crosscheck.sources). A check whose source is its own
output fails registration, and a check id with no declared source cannot be recorded at all. The static part reads
the code of step 13 (pg.render.crosscheck and services.orchestrator.final_step) for every check id it records.

Scope: step 13 only. The gates of steps 5 to 8 and 10 to 12b belong to their owners (recorded in PROGRESS).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from pg.render.crosscheck import sources
from pg.render.crosscheck.checks import Report

REPO = Path(__file__).resolve().parents[3]
CODE = [REPO / "packages/py/pg/render/crosscheck/__init__.py", REPO / "services/orchestrator/final_step.py"]


def _recorded_ids() -> set[str]:
    """Every literal check id passed to rep.add / rep.wait, and the ids of the always-pending list and the visual
    tester's parts, as the code of step 13 writes them."""
    ids: set[str] = set()
    for path in CODE:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        consts = {t.id: n.value.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
                  for t in n.targets if isinstance(t, ast.Name)
                  and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
        for n in ast.walk(tree):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("add", "wait")
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "rep" and n.args):
                a = n.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    ids.add(a.value)
                elif isinstance(a, ast.Name) and a.id in consts:
                    ids.add(consts[a.id])
    from pg.render.crosscheck import PENDING_ALWAYS
    return ids | {cid for cid, _ in PENDING_ALWAYS}


def test_x11_the_static_scan_finds_step_13s_checks():
    ids = _recorded_ids()
    assert {"O1", "O2", "N-1", "G6-1", "G6-2", "S-7", "O7", "final_visual_test (dashboard screenshots)"} <= ids


def test_x11_every_step_13_check_declares_an_independent_source():
    missing = sorted(i for i in _recorded_ids() if sources.source_of(i) is None)
    assert missing == [], f"step-13 checks with no declared independent source: {missing}"


def test_x11_no_declared_source_is_the_checks_own_output():
    for cid, s in sources.SOURCES.items():
        assert s.kind in sources.KINDS, cid
        assert s.checks.strip() and s.against.strip(), cid
        assert s.against.strip().lower() != s.checks.strip().lower(), cid


def test_x11_a_circular_check_fails_registration():
    with pytest.raises(ValueError, match="circular"):
        sources.Source("other_document", checks="the playbook text", against="the playbook text")
    with pytest.raises(ValueError, match="kind"):
        sources.Source("its_own_output", checks="the playbook text", against="the locked model")


def test_x11_a_check_with_no_declared_source_cannot_be_recorded():
    rep = Report()
    with pytest.raises(ValueError, match="no declared independent source"):
        rep.add("O99", [], "ok")
    with pytest.raises(ValueError, match="no declared independent source"):
        rep.wait("O99", "why")
    rep.add("O1", [], "ok")                               # a declared one records as before
    rep.add("O1 (data.json)", [], "ok")                   # a part of a declared check takes its check's source
    assert [c["check_id"] for c in rep.checks] == ["O1", "O1 (data.json)"]
