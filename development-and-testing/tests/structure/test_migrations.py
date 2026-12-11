"""db/migrations follows its numbering rules (db/migrations/README.md; audit P1-1): one number per file and the same
SQL never twice, so a merge cannot apply one change at two places in the order."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[3] / "db" / "migrations"
NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
GRANDFATHERED = {"0004"}   # 0004_analysis_input_gate and 0004_signoff_links: applied before the rule existed


def _files() -> list[Path]:
    return sorted(MIGRATIONS.glob("*.sql"))


def test_every_file_is_named_number_then_snake_case():
    assert [p.name for p in _files() if not NAME.match(p.name)] == []


def test_no_number_is_used_twice():
    by_number = defaultdict(list)
    for p in _files():
        by_number[p.name[:4]].append(p.name)
    reused = {n: names for n, names in by_number.items() if len(names) > 1 and n not in GRANDFATHERED}
    assert reused == {}, f"take the next free number (db/migrations/README.md rule 2): {reused}"


def test_the_same_sql_is_never_in_two_files():
    by_sql = defaultdict(list)
    for p in _files():
        normalised = "\n".join(line.strip() for line in p.read_text(encoding="utf-8").splitlines() if line.strip())
        by_sql[hashlib.sha256(normalised.encode()).hexdigest()].append(p.name)
    assert [names for names in by_sql.values() if len(names) > 1] == []
