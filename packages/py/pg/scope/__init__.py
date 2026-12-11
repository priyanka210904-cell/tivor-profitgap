"""Step 2 (Checking stage). Scope: restate the problem and choose the analysis areas (04 §3 step 2).

    leading_phrases("Prove that the plant is profitable")   # -> ["prove"]: the sentence must be rewritten
    compare(worker_areas, blind_areas)                      # -> agreed / worker_only / blind_only
    confirmed_areas(worker, blind, choices, add)            # the person's one-click decision -> final area ids

Owner: Dev 4 (Kamalam).
"""

from __future__ import annotations

import re

AREA_IDS = tuple(f"M{n}" for n in range(1, 14))
MAX_AREAS = 6                    # CLAUDE.md §9.2 item 67: 1-3 proposed, the person may add up to 3 more
MAX_ADDED = 3

# 04 §3 step 2 gate: the problem sentence contains no desired conclusion (W7, R-045).
LEADING = (
    ("prove", re.compile(r"\bprov(e|es|ing)\b", re.I)),
    ("show that", re.compile(r"\bshow(s|ing)?\s+that\b", re.I)),
    ("make … debt-free", re.compile(r"\bmak(e|es|ing)\b.{0,60}?\bdebt[\s-]*free\b", re.I)),
)


def leading_phrases(sentence: str) -> list[str]:
    return [name for name, pattern in LEADING if pattern.search(sentence or "")]


def _ids(areas: list[dict]) -> list[str]:
    return [a["area_id"] for a in areas]


def compare(worker: list[dict], blind: list[dict]) -> dict[str, list[str]]:
    w, b = _ids(worker), _ids(blind)
    return {"agreed": [a for a in w if a in b],
            "worker_only": [a for a in w if a not in b],
            "blind_only": [a for a in b if a not in w]}


def weak_agreed(worker: list[dict], blind: list[dict]) -> list[str]:
    """Agreed areas the worker marked weak: shown unticked; included only when the person ticks them."""
    agreed = set(compare(worker, blind)["agreed"])
    return [a["area_id"] for a in worker if a["area_id"] in agreed and a["fit"] == "weak"]


def confirmed_areas(worker: list[dict], blind: list[dict], choices: dict[str, str], add: list[str]) -> list[str]:
    """The person's decision -> the final area ids. Raises ValueError with a plain message when incomplete."""
    diff = compare(worker, blind)
    differences = diff["worker_only"] + diff["blind_only"]
    weak = weak_agreed(worker, blind)
    missing = [a for a in differences if a not in choices]
    if missing:
        raise ValueError(f"Choose include or leave out for each difference: {', '.join(missing)}.")
    unknown = [a for a in choices if a not in differences + weak]
    if unknown:
        raise ValueError(f"These areas need no choice: {', '.join(unknown)}.")
    bad = [v for v in choices.values() if v not in ("include", "leave_out")]
    if bad:
        raise ValueError("Each choice is include or leave_out.")
    if len(add) > MAX_ADDED or any(a not in AREA_IDS for a in add):
        raise ValueError(f"Add at most {MAX_ADDED} areas, from M1 to M13.")
    chosen = [a for a in diff["agreed"] if a not in weak or choices.get(a) == "include"]
    chosen += [a for a in differences + weak if choices.get(a) == "include" and a not in chosen]
    chosen += [a for a in add if a not in chosen]
    if not 1 <= len(chosen) <= MAX_AREAS:
        raise ValueError(f"The scope needs between 1 and {MAX_AREAS} areas.")
    return chosen
