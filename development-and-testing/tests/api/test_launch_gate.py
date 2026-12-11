"""Launch gate (owner decision 2026-11-23): production refuses real client jobs until (1) accepted sections, and every
other stored submission, are encrypted with the client's key (PROGRESS D4; build/reports/step12-gap-audit.md O-5) and
(2) the CI job `playbook-docs` has passed. Each gate is closed only by the owner, in registry/launch_gates.yaml, with
its evidence; for (1) code must also agree (services.mcp.submit.STORED_PAYLOADS_ENCRYPTED), so the file cannot open a
gate the code has not built. Both ways to start a job (web jobs.create, chat pg_job_create) ask the same function.
"""

from __future__ import annotations

import pytest

from pg.core import launch_gate as LG
from pg.core.errors import TivorError

CLOSED = {"gates": [
    {"id": "stored_payloads_encrypted", "what": "x", "closed": True, "evidence": "commit abc1234"},
    {"id": "playbook_docs_ci", "what": "y", "closed": True, "evidence": "CI run 123 on commit abc1234"},
]}


def _with(monkeypatch, doc, encrypted: bool):
    monkeypatch.setattr(LG, "_load", lambda: doc)
    monkeypatch.setattr(LG, "_payloads_encrypted", lambda: encrypted)


def test_the_gate_file_in_the_repo_keeps_both_gates_open_today():
    ids = {g["id"] for g in LG.open_gates()}
    assert ids == {"stored_payloads_encrypted", "playbook_docs_ci"}


def test_code_now_stores_submissions_encrypted_but_only_the_owner_closes_the_gate():
    """The code is built (tests/security/crypto/test_stored_payloads.py); the gate stays open until the owner closes
    it in registry/launch_gates.yaml with its evidence."""
    from services.mcp import submit
    assert submit.STORED_PAYLOADS_ENCRYPTED is True
    assert "stored_payloads_encrypted" in {g["id"] for g in LG.open_gates()}


def test_every_gate_closed_with_evidence_and_built_in_code_opens_the_way(monkeypatch):
    _with(monkeypatch, CLOSED, True)
    assert LG.open_gates() == []
    LG.check()                                                        # no refusal


def test_a_gate_closed_without_evidence_stays_open(monkeypatch):
    doc = {"gates": [dict(CLOSED["gates"][0]), dict(CLOSED["gates"][1], evidence="  ")]}
    _with(monkeypatch, doc, True)
    assert [g["id"] for g in LG.open_gates()] == ["playbook_docs_ci"]


def test_the_file_cannot_close_the_encryption_gate_before_code_builds_it(monkeypatch):
    _with(monkeypatch, CLOSED, False)
    gates = LG.open_gates()
    assert [g["id"] for g in gates] == ["stored_payloads_encrypted"]
    assert "code" in gates[0]["why"]


def test_a_gate_missing_from_the_file_is_open(monkeypatch):
    _with(monkeypatch, {"gates": [CLOSED["gates"][0]]}, True)
    assert [g["id"] for g in LG.open_gates()] == ["playbook_docs_ci"]


@pytest.mark.parametrize("doc", [None, "not a mapping", {"gates": "nope"}])
def test_an_unreadable_gate_file_fails_closed(monkeypatch, doc):
    _with(monkeypatch, doc, True)
    assert {g["id"] for g in LG.open_gates()} >= {"stored_payloads_encrypted", "playbook_docs_ci"}


def test_the_refusal_is_preflight_in_plain_words_and_names_each_open_gate(monkeypatch):
    with pytest.raises(TivorError) as e:
        LG.check()
    err = e.value
    assert err.reason == "REFUSED_PREFLIGHT" and err.details["check"] == "launch_gate"
    assert err.message.startswith("Tivor is not ready for real client jobs yet")
    assert "stored_payloads_encrypted" in err.fix and "playbook_docs_ci" in err.fix


def test_the_encryption_gate_text_matches_the_code():
    """Owner answer G5 (approval pack 2026-12-02): the gate's own words must not say payloads are stored as plain
    bytes once the code stores them sealed; the gate itself stays open until the owner closes it with evidence."""
    import yaml

    from pg.core.registry import ROOT
    from services.mcp import submit

    gate = {g["id"]: g for g in yaml.safe_load((ROOT / "registry" / "launch_gates.yaml").read_text("utf-8"))["gates"]}
    what = gate["stored_payloads_encrypted"]["what"]
    assert submit.STORED_PAYLOADS_ENCRYPTED is True
    assert "plain bytes" not in what and "fd7bcbcf" in what
    assert gate["stored_payloads_encrypted"]["closed"] is False
