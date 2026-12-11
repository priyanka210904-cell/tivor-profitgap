"""Contract v34 (§2 `inputs.age_bands`; choice A4b, owner 2026-11-14): the band each printed ageing bucket names, read
once by shared code so neither engine parses a bucket label.

The bands are those of the setting `receivable_age_bands` (contract v23): edges [30, 60, 90] give `0-30`, `31-60`,
`61-90` and `over-90`. A printed bucket maps to a band only when it prints that band's day range exactly: "<a>-<b>"
(a hyphen or a dash, an optional "days") with a = the band's first day (0 for the first band) and b = its last day; or
"over <n>", "> <n>", "<n>+", "more than <n>" (optional "days") with n = the last edge. Every other label ("Current",
"Not due", "1-30", "91-120", "Total") maps to nothing (""), and a metric that needs bands over that file is not
measurable (`bucket_unmapped`): never split or guessed.
"""

from __future__ import annotations

import re
from typing import Any

_RANGE = re.compile(r"(\d+)\s*[-–—]\s*(\d+)")
_OVER = re.compile(r"(?:over|more than|>)\s*(\d+)|(\d+)\s*\+")


def band(label: Any, edges: list[int]) -> str:
    """The band name the printed bucket names exactly, or ""."""
    if not isinstance(label, str):
        return ""
    text = re.sub(r"\s*days?$", "", label.strip().lower())
    m = _RANGE.fullmatch(text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        starts = [0] + [e + 1 for e in edges[:-1]]
        for start, end in zip(starts, edges):
            if (lo, hi) == (start, end):
                return f"{start}-{end}"
        return ""
    m = _OVER.fullmatch(text)
    if m and int(m.group(1) or m.group(2)) == edges[-1]:
        return f"over-{edges[-1]}"
    return ""


def read(files: dict[str, list[str]], edges: list[int]) -> dict[str, dict[str, str]]:
    """{file_id: {printed bucket: band name or ""}} for the buckets printed in each `ageing` file."""
    return {fid: {b: band(b, edges) for b in sorted(set(buckets))} for fid, buckets in sorted(files.items())}
