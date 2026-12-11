"""The two generated grammar files (02-ARCHITECTURE.md §12.1), read once:

    from pg.core import grammar
    grammar.placeholder()   # config/placeholder_grammar.v1.json (04-PIPELINE.md §14.2)
    grammar.period()        # config/period_grammar.v1.json (CLAUDE.md §9.3)

Both are generated from config/grammar_source.v1.yaml by development-and-testing/scripts/make_grammars.py; `make
rules` fails when a file drifts from its definition. Nothing here holds a rule of its own.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CONFIG_DIR = Path(__file__).resolve().parents[4] / "config"


def _load(name: str) -> dict[str, Any]:
    with (CONFIG_DIR / name).open(encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def placeholder() -> dict[str, Any]:
    return _load("placeholder_grammar.v1.json")


@lru_cache(maxsize=1)
def period() -> dict[str, Any]:
    return _load("period_grammar.v1.json")
