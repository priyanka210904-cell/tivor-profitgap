"""Contract v35 (§2.2 point 4; owner 2026-11-14): whether each ageing row's band lies wholly past its party's payment
terms, worked out once by shared code so neither engine reads a band or a term.

A band's first day a is 0 for the first band and the previous edge + 1 after it; its last day b is its edge (none for
`over-N`, whose first day is N + 1). With t = the party's terms in whole days: `yes` when a > t, `no` when b is not
none and b <= t, `""` otherwise (the band straddles the terms). No terms, or a band shared code could not map (`""`,
`bucket_unmapped`), gives `""`. Never split or guessed.
"""

from __future__ import annotations

from typing import Iterable


def _days(band: str) -> tuple[int, int | None] | None:
    if band.startswith("over-"):
        return int(band[5:]) + 1, None
    lo, _, hi = band.partition("-")
    return (int(lo), int(hi)) if lo.isdigit() and hi.isdigit() else None


def mark(band: str, terms: int | None) -> str:
    """"yes", "no" or "" for one row."""
    span = _days(band) if band else None
    if span is None or terms is None:
        return ""
    a, b = span
    if a > terms:
        return "yes"
    if b is not None and b <= terms:
        return "no"
    return ""


def read(rows: Iterable[tuple[str, str, str]], payment_terms: dict[str, int]) -> dict[str, str]:
    """{record_id: "yes" | "no" | ""} for ageing rows given as (record_id, party_key, age_band)."""
    return {rid: mark(band, payment_terms.get(pk) if pk else None) for rid, pk, band in sorted(rows)}
