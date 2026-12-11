"""development-and-testing/scripts/phase_check_prescribe.py rules (CLAUDE.md §4.3 item 1, §9.2 item 68): attended evidence, missing tests, verdicts."""

from __future__ import annotations

import json

import pytest

from scripts import phase_check_prescribe as pc

GOOD = {"who": "Owner", "ai_vendor": "claude", "model_self_report": "m", "date": "2026-10-15", "job_code": "D-1",
        "audit_export_sha256": "ab" * 32, "result": "pass", "notes": "staging run", "env": "staging"}


@pytest.fixture()
def attended(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "ATTENDED_DIR", tmp_path)
    return tmp_path


def test_no_file_is_blocked_and_local_evidence_never_counts(attended) -> None:
    (attended / "AT-9.9.local.json").write_text(json.dumps({**GOOD, "env": "local"}), encoding="utf-8")
    status, why = pc.attended_verdict("AT-9.9")
    assert status == "BLOCKED" and "attended run not done" in why and "AT-9.9.local.json" in why


@pytest.mark.parametrize("change, expect", [({}, "PASS"), ({"result": "fail"}, "FAIL"), ({"result": "blocked"}, "BLOCKED"),
                                            ({"env": "local"}, "BLOCKED"), ({"audit_export_sha256": ""}, "FAIL")])
def test_staging_evidence(attended, change, expect) -> None:
    (attended / "AT-9.9.json").write_text(json.dumps({**GOOD, **change}), encoding="utf-8")
    assert pc.attended_verdict("AT-9.9")[0] == expect


def test_a_renamed_test_fails_its_at_without_stopping_the_others() -> None:
    at = pc.AT("AT-9.1", "x", ["development-and-testing/tests/gates/test_phase_check.py::test_that_does_not_exist"])
    assert pc._missing(at.tests[0])
    assert pc.verdict(at, {}, {})["status"] == "FAIL"


def test_verdicts_from_results() -> None:
    at = pc.AT("AT-9.2", "x", ["development-and-testing/tests/gates/test_phase_check.py::test_verdicts_from_results", "development-and-testing/tests/gates"])
    node = "development-and-testing/tests/gates/test_phase_check.py::test_verdicts_from_results"
    other = "development-and-testing/tests/gates/test_phase3.py::test_x[a]"
    ok = {node: {"outcome": "passed", "reason": ""}, other: {"outcome": "xfailed", "reason": ""}}
    assert pc.verdict(at, ok, {})["status"] == "PASS"
    bad = {**ok, other: {"outcome": "failed", "reason": "boom"}}
    assert pc.verdict(at, bad, {})["status"] == "FAIL"
    only_skips = pc.AT("AT-9.3", "x", [node])
    assert pc.verdict(only_skips, {node: {"outcome": "skipped", "reason": "no db"}}, {})["status"] == "FAIL"


def test_a_command_that_cannot_run_blocks() -> None:
    at = pc.AT("AT-9.4", "x", commands=[["no-such-tool-xyz", "test"]])
    commands = {"no-such-tool-xyz test": pc.run_command(["no-such-tool-xyz", "test"])}
    assert pc.verdict(at, {}, commands)["status"] == "BLOCKED"
