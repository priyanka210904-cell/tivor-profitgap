"""Merged migrations never drop an allowed value (found 2026-11-03: 0024 dropped 0017's 'leave_unmatched' and
'reject_match', so a person's step-8a choice was refused by the database; 0026 put them back).

For each CHECK list that migrations rebuild, the last file to set it must still allow every value any earlier file
allowed. Reads the migration files only: no database needed."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[3] / "db" / "migrations"


def _lists(constraint: str) -> list[tuple[str, set[str]]]:
    out = []
    for path in sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        for m in re.finditer(rf"ADD CONSTRAINT {constraint} CHECK \(kind IN \((.*?)\)\)", path.read_text("utf-8"), re.S):
            out.append((path.name, set(re.findall(r"'([a-z0-9_]+)'", m.group(1)))))
    return out


@pytest.mark.parametrize("constraint", ["human_decisions_kind_check", "tasks_kind_check"])
def test_the_latest_kind_list_keeps_every_value_an_earlier_migration_allowed(constraint):
    lists = _lists(constraint)
    assert lists, f"no migration sets {constraint}"
    every = set().union(*(values for _, values in lists))
    last_file, last = lists[-1]
    assert every - last == set(), f"{last_file} drops {sorted(every - last)} from {constraint}"
