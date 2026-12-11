"""Model tiers from registry/models.yaml (03 §10.3; CLAUDE.md W12): configuration, not code.

    from services.orchestrator.models import tier_for
    tier_for("scope")      # -> "judgment"

`tier_for` maps a task kind to its tier (the 03 §10.4 brief catalogue); an unknown kind is refused.
`model_name` gives the default model name of a tier for a vendor (what the brief asks for).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

REGISTRY = Path(__file__).resolve().parents[2] / "registry" / "models.yaml"
TIERS = ("judgment", "standard", "light")
VENDORS = ("claude", "chatgpt")


@lru_cache(maxsize=1)
def registry() -> dict[str, Any]:
    doc = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    if set(doc.get("tiers") or {}) != set(TIERS):
        raise ValueError("registry/models.yaml must list exactly the tiers judgment, standard and light")
    for tier, names in doc["tiers"].items():
        if set(names or {}) != set(VENDORS):
            raise ValueError(f"registry/models.yaml tier {tier} must name a model for claude and chatgpt")
    bad = {k: v for k, v in (doc.get("kinds") or {}).items() if v not in TIERS}
    if bad:
        raise ValueError(f"registry/models.yaml kinds with an unknown tier: {bad}")
    return doc


def tier_for(kind: str) -> str:
    tier = (registry().get("kinds") or {}).get(kind)
    if tier is None:
        raise ValueError(f"no model tier for task kind {kind!r} in registry/models.yaml; add it before posting")
    return tier


def model_name(tier: str, vendor: str) -> str:
    try:
        return registry()["tiers"][tier][vendor]
    except KeyError:
        raise ValueError(f"no model for tier {tier!r} and vendor {vendor!r} in registry/models.yaml") from None
