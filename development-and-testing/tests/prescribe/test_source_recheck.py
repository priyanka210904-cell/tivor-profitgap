"""Owner answer 2f (2026-11-27, confirmed 2026-11-28): the benchmark sources behind the lever ranges are re-checked
yearly. Every source in registry/solution_patterns.yaml that was read on a date carries `recheck_by` exactly one year
later; sources with no reading date are the client's choice or Tivor's assumption and carry none. The sign-off list
flags a source past its date and says nothing before it. Independent truth: the `accessed` date of each source."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml

from pg.signoff.looklist import recheck_note

REPO = Path(__file__).resolve().parents[3]


def sources() -> dict:
    return yaml.safe_load((REPO / "registry" / "solution_patterns.yaml").read_text(encoding="utf-8"))["sources"]


def test_every_dated_source_is_rechecked_one_year_after_it_was_read() -> None:
    wrong, undated = [], []
    for sid, s in sources().items():
        if not s.get("accessed"):
            undated.append(sid)
            assert "recheck_by" not in s, sid
            continue
        read = dt.date.fromisoformat(str(s["accessed"]))
        if str(s.get("recheck_by")) != read.replace(year=read.year + 1).isoformat():
            wrong.append(sid)
    assert wrong == []
    assert sorted(undated) == ["SRC-CLIENT-CHOICE", "SRC-CLIENT-OWN", "SRC-TIVOR-ASSUMPTION"]


def test_the_sign_off_list_flags_only_a_source_past_its_date() -> None:
    s = {"publisher": "Sample Publisher", "accessed": "2026-10-02", "recheck_by": "2027-10-02"}
    assert recheck_note(s, dt.date(2027, 10, 2)) == ""
    assert recheck_note(s, dt.date(2027, 10, 3)) == " (due for a re-check since 2027-10-02)"
    assert recheck_note({"publisher": "Your own records"}, dt.date(2030, 1, 1)) == ""
