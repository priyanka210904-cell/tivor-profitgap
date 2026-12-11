"""Owner decision 20 (2026-10-15): Python 3.14 pinned in the devcontainer, Docker and CI; `make phase-check` and
`make rules` exist (CLAUDE.md §4.3, §11; 06 §2.4, §4.2, §19).

Each rule check is proved on a planted violation in a throwaway folder, and `phase-check` is proved never to call a
phase done without a passing, fully mapped test for every acceptance ID.
"""

import json
import re
import sys
from pathlib import Path

import pytest

from scripts import phase_check, rules

ROOT = Path(__file__).resolve().parents[3]
PIN = (ROOT / ".python-version").read_text(encoding="utf-8").strip()


# ---------------------------------------------------------------- the pin

def test_the_python_pin_is_one_value_everywhere():
    assert re.fullmatch(r"3\.14\.\d+", PIN)
    for dockerfile in (".devcontainer/Dockerfile", "infra/docker/Dockerfile.server"):
        text = (ROOT / dockerfile).read_text(encoding="utf-8")
        assert f"FROM python:{PIN}-" in text, dockerfile
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert ci.count("python-version-file: .python-version") >= 2 and "Dockerfile.server" in ci and ".devcontainer/Dockerfile" in ci


def test_the_suite_runs_on_the_pinned_minor_version():
    assert sys.version_info[:2] == tuple(int(x) for x in PIN.split(".")[:2])


def test_the_makefile_has_every_target_of_claude_md_section_11():
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    for target in ("setup", "dev", "check-inputs", "test-fast", "test-golden", "test-mutation", "test-e2e", "test-ui",
                   "test-load", "test-all", "rules", "clean-rerun", "phase-check", "accept", "attended-%",
                   "infra-plan", "rollback", "test", "regression", "e2e", "ui-qa"):
        assert re.search(rf"^{re.escape(target)}:", text, re.M), target
    assert "development-and-testing/scripts/rules.py" in text and "development-and-testing/scripts/phase_check.py $(N)" in text


# ---------------------------------------------------------------- make rules: every check catches its violation

PLANTED = {
    "packages/py/pg/compute_py/bad.py": "x = float('1.5')\ny = 0.25\n",
    "packages/py/pg/compute/ctx.py": "from decimal import getcontext\ngetcontext().prec = 10\n",
    "packages/py/pg/labels/model.py": "MODEL = 'sonnet'\n",
    "apps/web/src/bad.ts": 'el("p", {}, "The pipeline has started for this client");\n',
    "apps/web/src/bad.css": ".x { color: #ff0000; }\n",
    "development-and-testing/scripts/keys.py": "KEY = 'AKIA" + "ABCDEFGHIJKLMNOP'\n",
    "services/api/conf.py": "import os\nJWT = os.environ.get('JWT_SECRET', 'devsecret')\n",
    "development-and-testing/tests/fixture.py": "BASE = '" + "/" + "Users/someone/data'\n",     # built here so this file holds no such path
    "packages/py/pg/efm/ai.py": "import anthropic\n",
    "services/mcp/hint.py": "def f(a: float) -> None: ...\n",                 # a float type hint
    ".env": "DATABASE_URL=x\n",
    "registry/keys.yaml": "OPENAI" + "_API_KEY: abc\n",
    "development-and-testing/tests/fixtures/sdae_bank.csv": "Date,Amount\n",
}
WANT = {"PG001 no floats in money paths": 3, "no .env committed": 1, "no AI provider keys": 1,
        "no reference-client files": 1, "PG002 decimal context fixed": 1, "PG003 model names only in registry": 1,
        "no banned words on screens": 1, "no colour": 1, "no secrets": 1, "no fallback secrets": 1,
        "no absolute paths": 1, "no AI SDK imports": 1}


def test_every_rule_check_catches_its_planted_violation(tmp_path, monkeypatch):
    for name, body in PLANTED.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(body, encoding="utf-8")
    monkeypatch.setattr(rules, "ROOT", tmp_path)
    monkeypatch.setattr(rules, "_database_ready", lambda: False)   # files only: the stored-output half is
                                                                    # tests/tools/test_rules_ai_outputs.py (G7)
    report = {r["check"]: r for r in rules.run()["results"]}
    for check, count in WANT.items():
        assert not report[check]["passed"] and len(report[check]["violations"]) == count, (check, report[check])


def test_a_clean_tree_passes_every_rule(tmp_path, monkeypatch):
    (tmp_path / "packages/py/pg/compute_py").mkdir(parents=True)
    (tmp_path / "packages/py/pg/compute_py/ok.py").write_text("from decimal import Decimal\nx = Decimal('1.5')\n",
                                                               encoding="utf-8")
    # the grammar drift rule (Task A) compares config/*_grammar.v1.json with their definition: a clean tree has them
    (tmp_path / "config").mkdir()
    for name in ("grammar_source.v1.yaml", "placeholder_grammar.v1.json", "period_grammar.v1.json"):
        (tmp_path / "config" / name).write_bytes((ROOT / "config" / name).read_bytes())
    monkeypatch.setattr(rules, "ROOT", tmp_path)
    monkeypatch.setattr(rules, "_database_ready", lambda: False)   # files only: the stored-output half is
                                                                    # tests/tools/test_rules_ai_outputs.py (G7)
    assert rules.run()["failed"] == 0


def test_the_repo_passes_every_rule(monkeypatch):
    """Today's state, so a new violation anywhere fails here. The handover paths to the former developer's own folder
    were made relative (2026-10-15); the tester-trial entries that pointed at the real client's original files (SDAE)
    moved with their two scoring scripts to `private-files/` (owner decision B1 (a), 2026-10-16; CLAUDE.md §9.2 items 8
    and 56; the private store of deviation D10), which the rule checks skip."""
    monkeypatch.setattr(rules, "_database_ready", lambda: False)   # files only: the stored-output half is
                                                                    # tests/tools/test_rules_ai_outputs.py (G7)
    report = {r["check"]: r for r in rules.run()["results"]}
    assert sorted(c for c, r in report.items() if not r["passed"]) == []


def test_the_public_tester_trial_list_holds_no_real_client_entry():
    entries = json.loads((rules.ROOT / "development-and-testing" / "testdata" / "tester-trial" / "manifest.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in entries] == ["s01", "s02", "s03", "s04", "s05", "s06", "s07", "s12", "s13", "s14"]
    assert not any(e["schema"].endswith("SCHEMA_sdae.md") for e in entries)
    private = rules.ROOT / "private-files" / "testdata" / "tester-trial"
    moved = json.loads((private / "manifest.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in moved] == ["s08", "s09", "s10", "s11", "s15", "s16", "s17"]
    assert sorted(x.name for x in (private / "grade").iterdir()) == ["check_dates.py", "check_s10.py"]
    assert not (rules.ROOT / "development-and-testing" / "testdata" / "tester-trial" / "grade" / "check_dates.py").exists()
    assert not (rules.ROOT / "development-and-testing" / "testdata" / "tester-trial" / "grade" / "check_s10.py").exists()


# ---------------------------------------------------------------- make phase-check never says done without proof

def _check(monkeypatch, mapping, runs=(True, "3 passed")):
    monkeypatch.setattr(phase_check, "load_map", lambda: mapping)
    monkeypatch.setattr(phase_check, "run_tests", lambda nodes: runs)
    return phase_check.check(5)


def test_phase_5_lists_the_08_acceptance_ids_and_is_not_done(monkeypatch):
    rep = _check(monkeypatch, {})
    ids = [r["id"] for r in rep["results"] if r["source"] == "08"]
    assert ids[:4] == ["AT-5.1", "AT-5.2", "AT-5.3", "AT-5.4"] and len(ids) == 15
    assert rep["done"] is False and rep["counts"]["NOT BUILT"] > 0


def test_an_attended_test_without_evidence_is_blocked(monkeypatch):
    rep = _check(monkeypatch, {})
    assert next(r for r in rep["results"] if r["id"] == "AT-5.11")["state"] == "BLOCKED"


def test_a_partial_mapping_never_passes(monkeypatch):
    rep = _check(monkeypatch, {"AT-5.5": {"coverage": "partial", "tests": ["x"], "missing": "golden data"}})
    r = next(r for r in rep["results"] if r["id"] == "AT-5.5")
    assert r["state"] == "PARTIAL" and "golden data" in r["detail"]


def test_a_failing_test_is_a_failure(monkeypatch):
    rep = _check(monkeypatch, {"AT-5.5": {"coverage": "full", "tests": ["x"]}}, runs=(False, "1 failed"))
    assert next(r for r in rep["results"] if r["id"] == "AT-5.5")["state"] == "FAIL"


def test_the_phase_is_done_only_when_every_id_passes(monkeypatch):
    ids = [r["id"] for r in _check(monkeypatch, {})["results"]]
    full = {i: {"coverage": "full", "tests": ["x"]} for i in ids}
    rep = _check(monkeypatch, full)
    assert rep["done"] is False                                         # attended ones stay blocked without evidence
    attended = [r["id"] for r in rep["results"] if r["state"] == "BLOCKED"]
    assert attended and all(r["state"] == "PASS" for r in rep["results"] if r["id"] not in attended)


def test_the_06_exit_cell_is_split_into_real_ids_and_an_id_named_twice_is_checked_once(monkeypatch):
    six = {i["id"]: i for i in phase_check.exit_ids(6)}
    assert "K-1" in six and "W-16..W-20" in six                        # "the K-1 table (§9.3) fully green; attended: …"
    assert six["AT-6.9"]["attended"] and not six["K-1"]["attended"]
    assert [i["id"] for i in phase_check.exit_ids(7)].count("E-02") == 1 and "E-02b" in [i["id"] for i in phase_check.exit_ids(7)]
    monkeypatch.setattr(phase_check, "load_map", lambda: {})
    rep = phase_check.check(6)
    assert [r["id"] for r in rep["results"]].count("AT-6.9") == 1
    assert next(r for r in rep["results"] if r["id"] == "AT-6.9")["state"] == "BLOCKED"


@pytest.mark.parametrize("argv", [[], ["x"], ["1", "2"]])
def test_phase_check_needs_one_phase_number(argv):
    assert phase_check.main(argv) == 2
