"""Which tools a person's AI may see and call (03 §4.6). The server checks again on every call.

The catalogue's `roles` field is plain words ("members", "owner", "lease holder (reader)", "admin (send_back
only)" ...). Each phrase is read by its first word; the finer conditions (whose job, which lease, which client)
are checked inside the tool itself.
"""

from __future__ import annotations

from typing import Any, Iterable

# A builder-only person sees only the identity tools plus tools whose roles name the builder (03 AI-45).
BUILDER_IDENTITY_TOOLS = {1, 2, 3, 4, 5, 6, 7, 81, 82}

# First word of a catalogue role phrase -> the people roles it admits.
_ADMITS = {
    "all": {"admin", "analyst", "reviewer", "builder"},
    "members": {"admin", "analyst", "reviewer"},
    "self": {"admin", "analyst", "reviewer", "builder"},
    "lease": {"admin", "analyst", "reviewer"},          # lease holder: reviewers do tester work (CLAUDE.md §9.2 #38)
    "owner": {"admin", "analyst"},
    "analyst": {"admin", "analyst"},
    "reviewer": {"admin", "reviewer"},
    "eligible": {"admin", "reviewer"},                    # eligible approver
    "admin": {"admin"},
    "builder": {"admin", "builder"},                      # an admin may also act as builder
}


def _admits(phrase: str) -> set[str]:
    words = phrase.lower().replace("(", " ").replace(":", " ").split()
    admitted = set(_ADMITS.get(words[0], set())) if words else set()
    if "others" in words:     # "admin (others read-only)", "admin (others: own rows)": the team may read (03 §8.9)
        admitted |= _ADMITS["members"]
    return admitted


def visible(entry: dict[str, Any], roles: Iterable[str]) -> bool:
    roles = set(roles)
    if roles == {"builder"}:
        return entry["number"] in BUILDER_IDENTITY_TOOLS or any(
            "builder" in phrase.lower() for phrase in entry["roles"])
    return any(roles & _admits(phrase) for phrase in entry["roles"])
