"""Load `registry/labels.yaml`: categories with their flags, name rules, hard rules, X-17 lexicon."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from pg.core.registry import as_bool, load_yaml


@dataclass(frozen=True)
class Category:
    key: str
    direction: str     # in | out | both
    operating: bool
    variable: bool
    sensitive: bool
    label: str

    def allows(self, direction: str) -> bool:
        return self.direction in ("both", direction)


@dataclass(frozen=True)
class Rule:
    id: str
    direction: str
    category: str | None   # None for an `ask: person` rule
    regex: re.Pattern | None
    fact: str | None   # "lender" | "related_party" | None
    ask: bool = False  # owner answers 5c, 5b-us (2026-11-27): the wording is unclear, so a person decides
    options: tuple[str, ...] = ()   # the categories an `ask` rule's question always offers


@dataclass(frozen=True)
class AccountClass:
    key: str
    statement: str     # pl | bs
    label: str


@dataclass
class LabelsRegistry:
    status: str
    categories: dict[str, Category]
    narration_prefixes: list[str]
    memo_keywords: list[str]
    legal_suffixes: list[str]
    rules: list[Rule]
    lexicon: dict[str, list[str]]
    x17_scope: list[str] = field(default_factory=list)
    account_classes: dict[str, AccountClass] = field(default_factory=dict)   # owner decision A1 (a), 2026-10-16

    def flags(self) -> dict[str, dict[str, str]]:
        """category -> {"operating": "yes"|"no", "variable": ..., "sensitive": ...} (engine input)."""
        yn = lambda b: "yes" if b else "no"  # noqa: E731
        return {k: {"operating": yn(c.operating), "variable": yn(c.variable), "sensitive": yn(c.sensitive)}
                for k, c in self.categories.items()}

    def lexicon_for(self, country: str) -> list[str]:
        return list(self.lexicon.get("common", [])) + list(self.lexicon.get(country, []))


def load_labels(directory: Path | None = None) -> LabelsRegistry:
    raw = load_yaml("labels.yaml", directory)
    cats = {}
    for key, c in raw["categories"].items():
        if c["direction"] not in ("in", "out", "both"):
            raise ValueError(f"labels.yaml: {key} has direction {c['direction']!r}")
        cats[key] = Category(key, c["direction"], as_bool(c["operating"]), as_bool(c["variable"]),
                             as_bool(c["sensitive"]), c["label"])
    for required in ("unsorted_assumed", "unknown", "own_transfer_in", "own_transfer_out"):
        if required not in cats:
            raise ValueError(f"labels.yaml must define {required!r}")
    rules = []
    for r in raw["rules"]:
        ask = r.get("ask") is not None
        if ask and (r["ask"] != "person" or "category" in r):
            raise ValueError(f"rule {r['id']}: an ask rule says `ask: person` and names no category")
        if not ask and r.get("category") not in cats:
            raise ValueError(f"rule {r['id']}: unknown category {r.get('category')!r}")
        options = tuple(r.get("options") or ())
        if not ask and options:
            raise ValueError(f"rule {r['id']}: only an ask rule has options")
        for o in options:
            if o not in cats or not cats[o].allows(r["direction"]):
                raise ValueError(f"rule {r['id']}: option {o!r} is not a category for money {r['direction']}")
        if len(options) > 3:
            raise ValueError(f"rule {r['id']}: at most 3 options (a question has 2 to 4, option A included)")
        rx = re.compile(r["description_regex"], re.IGNORECASE) if r.get("description_regex") else None
        rules.append(Rule(r["id"], r["direction"], r.get("category"), rx, r.get("fact"), ask, options))
    classes = {}
    for key, c in (raw.get("account_classes") or {}).items():
        if key in cats or key in ("unclassified", "n/a"):
            raise ValueError(f"labels.yaml: account class {key!r} repeats a category id or a reserved word")
        if c["statement"] not in ("pl", "bs"):
            raise ValueError(f"labels.yaml: account class {key} has statement {c['statement']!r}")
        classes[key] = AccountClass(key, c["statement"], c["label"])
    names = raw["names"]
    return LabelsRegistry(
        status=raw["status"], categories=cats,
        narration_prefixes=[p.upper() for p in names["narration_prefixes"]],
        memo_keywords=[k.upper() for k in names["memo_keywords"]],
        legal_suffixes=[s.lower() for s in names["legal_suffixes"]],
        rules=rules, lexicon=raw["x17_lexicon"], x17_scope=list(raw.get("x17_scope_categories", [])),
        account_classes=classes,
    )
