"""One problem shape for every step-12 check (placeholders, lints, assembly).

`reason` is always from the closed reason list of 02-ARCHITECTURE.md §19.4 (the 422 `invalid` row): SCHEMA,
NUMERAL_SCAN, EVIDENCE_UNCONFIRMED, SOLUTION_NOT_TESTED, ASSUMPTION_IN_HEADLINE, INTERNAL_ID_IN_TEXT,
OPEN_READING_AS_FACT, ABSENCE_CLAIM_FALSE. `kind` is the finer name (where the spec has one, the step-12 tester's
finding kind of `write_test@v2`, e.g. `selling_out_of_place`, `story_rule`, `missing_target_or_date`), so a person
and the writer see exactly which rule failed. `message` is plain English, safe to show.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

REASONS = frozenset({"SCHEMA", "NUMERAL_SCAN", "EVIDENCE_UNCONFIRMED", "SOLUTION_NOT_TESTED", "ASSUMPTION_IN_HEADLINE",
                     "INTERNAL_ID_IN_TEXT", "OPEN_READING_AS_FACT", "ABSENCE_CLAIM_FALSE"})


@dataclass(frozen=True)
class Problem:
    reason: str
    kind: str
    message: str
    section_id: str | None = None
    sentence: int | None = None          # markdown_with_placeholders:<n> (04 §6.7 sentence counting)
    excerpt: str | None = None

    def __post_init__(self) -> None:
        if self.reason not in REASONS:
            raise ValueError(f"reason {self.reason!r} is not in the closed list of 02 §19.4")

    def as_dict(self) -> dict:
        return asdict(self)
