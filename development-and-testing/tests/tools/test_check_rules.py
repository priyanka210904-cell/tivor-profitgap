"""The CI rule checks (development-and-testing/scripts/check_rules.py): each rule catches a planted violation, and the repo is clean.
No database needed."""

from __future__ import annotations

import pytest

from scripts import check_rules as rules


@pytest.mark.parametrize("source", [
    "x = float('1.5')",
    "RATE = 0.05",
    "def f(a: float) -> int: ...",
    "def f(a) -> float: ...",
    "x: list[float] = []",
    "def f(a: 'float'): ...",
])
def test_floats_in_money_code_are_caught(source):
    assert rules.float_problems(source, "packages/py/pg/x.py")


def test_a_guard_that_rejects_floats_is_allowed():
    assert rules.float_problems("def ok(v):\n    if isinstance(v, float):\n        raise ValueError(v)", "x.py") == []


@pytest.mark.parametrize("line,name", [
    ("OPENAI_API_KEY=x", "services/api/settings.py"),
    ("ANTHROPIC_API_KEY: abc", ".env.example"),
    ("token = 'sk-ant-api03-" + "a" * 30 + "'", "packages/py/pg/x.py"),
    ("aws = 'AKIA" + "A" * 16 + "'", "documentation/reference/notes.md"),
    ("-----BEGIN RSA PRIVATE KEY-----", "build/key.md"),
    ('secret = os.getenv("JWT_SECRET", "dev")', "services/mcp/auth.py"),
    ('secret = setting("DEV_JWT_SECRET", "x")', "packages/py/pg/core/env.py"),
])
def test_keys_and_fallback_secrets_are_caught(line, name):
    assert rules.text_problems(line, name)


def test_the_spec_may_mention_a_key_setting_and_prototypes_may_read_folders():
    assert rules.text_problems("a test PR adding OPENAI_API_KEY=x fails no-ai-keys", "build/08-BUILD-PLAN.md") == []
    assert rules.text_problems('KEY = os.environ.get("GEN_KEY", "fixtures_key")', "development-and-testing/prototypes/x/run.py") == []


def test_committed_env_and_reference_client_files_are_caught(tmp_path, monkeypatch):
    monkeypatch.setattr(rules, "ROOT", tmp_path)
    problems = rules.check([".env", "development-and-testing/tests/fixtures/sdae_bank.csv", "private-files/sdae.json", ".env.example"])
    assert any(p.startswith(".env:") for p in problems)
    assert any("development-and-testing/tests/fixtures/sdae_bank.csv" in p for p in problems)
    assert not any("private-files" in p or ".env.example" in p for p in problems)


def test_the_repo_passes_its_own_rules():
    assert rules.check(rules.tracked_files()) == []
