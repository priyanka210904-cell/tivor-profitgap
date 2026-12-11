"""The compute contract has one version (2026-12-02): both step-8 engines and the newest section of CONTRACT.md agree.

Read from the source, not imported, so it runs with no database or libraries (the CI `structure` job, every push).
Two branches once both made a different v38; this catches a merge that leaves the engines or the contract text apart.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PG = ROOT / "packages" / "py" / "pg"


def _engine_version(path: Path) -> str:
    m = re.search(r'^CONTRACT_VERSION = "(\d+)"', path.read_text(encoding="utf-8"), re.M)
    assert m, f"{path} has no CONTRACT_VERSION"
    return m.group(1)


def test_both_engines_and_the_contract_text_name_one_version():
    py = _engine_version(PG / "compute_py" / "engine.py")
    sql = _engine_version(PG / "compute_sql" / "engine.py")
    sections = [int(v) for v in re.findall(r"^Version (\d+) \(", (PG / "compute" / "CONTRACT.md").read_text(encoding="utf-8"), re.M)]
    assert py == sql == str(max(sections)), (py, sql, max(sections))


def test_no_contract_version_is_written_twice():
    sections = re.findall(r"^Version (\d+) \(", (PG / "compute" / "CONTRACT.md").read_text(encoding="utf-8"), re.M)
    assert len(sections) == len(set(sections)), sorted(v for v in set(sections) if sections.count(v) > 1)
