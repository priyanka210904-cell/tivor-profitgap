"""The JSON Schemas under schemas/ (04 §6.7; CLAUDE.md §9.2 items 96, 97).

    from pg.schemas import bundled, validate
    validate("ai/scoping.v1", payload)   # -> [] or a list of plain problems, each with its path

A schema may point at another file by its `$id` (`{"$ref": "urn:tivor:schema:recipe.v1"}`). `bundled()` inlines
those references into one self-contained document, so what a brief shows, what a tool advertises and what the
server checks are the same schema.
"""

from __future__ import annotations

import copy
import functools
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

REPO = Path(__file__).resolve().parents[4]
SCHEMAS = REPO / "schemas"
URN = "urn:tivor:schema:"
MAX_PROBLEMS = 10


def exists(name: str) -> bool:
    return (SCHEMAS / f"{name}.json").is_file()


def _load(name: str) -> dict[str, Any]:
    path = SCHEMAS / f"{name}.json"
    if not path.is_file():
        raise KeyError(f"schema {name} not found at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _inline(node: Any, defs: dict[str, Any], seen: tuple[str, ...]) -> Any:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith(URN):
            name = ref[len(URN):]
            if name in seen:
                raise ValueError(f"schema reference loop through {name}")
            other = _load(name)
            for key, sub in other.get("$defs", {}).items():
                if key in defs and defs[key] != sub:
                    raise ValueError(f"$defs name {key!r} differs between bundled schemas")
                defs[key] = _inline(sub, defs, seen + (name,))
            body = _inline({k: v for k, v in other.items() if k not in ("$schema", "$id", "$defs")}, defs, seen + (name,))
            siblings = {k: _inline(v, defs, seen) for k, v in node.items() if k != "$ref"}
            return {"allOf": [body, siblings]} if siblings else body      # keep limits written next to the $ref
        return {k: _inline(v, defs, seen) for k, v in node.items()}
    if isinstance(node, list):
        return [_inline(v, defs, seen) for v in node]
    return node


@functools.lru_cache(maxsize=None)
def _bundled(name: str) -> dict[str, Any]:
    schema = _load(name)
    defs: dict[str, Any] = {}
    for key, sub in schema.get("$defs", {}).items():               # a file's own $defs may point at other files too
        defs[key] = _inline(sub, defs, (name,))
    body = _inline({k: v for k, v in schema.items() if k != "$defs"}, defs, (name,))
    if defs:
        body["$defs"] = defs
    Draft202012Validator.check_schema(body)
    return body


def bundled(name: str) -> dict[str, Any]:
    """The schema with every cross-file reference inlined (a fresh copy, safe to change)."""
    return copy.deepcopy(_bundled(name))


@functools.lru_cache(maxsize=None)
def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(_bundled(name))


def validate(name: str, payload: Any) -> list[str]:
    """Plain problems, at most 10, each starting with the path of the bad value ('areas/0/area_id: …')."""
    errors = sorted(_validator(name).iter_errors(payload), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    problems = []
    for err in errors[:MAX_PROBLEMS]:
        where = "/".join(str(p) for p in err.absolute_path) or "(top level)"
        problems.append(f"{where}: {_short(err)}")
    return problems


def _short(err) -> str:
    """jsonschema repeats the whole bad value in its message; keep the message short and free of client text."""
    if err.validator in ("anyOf", "oneOf"):
        return "does not match any allowed shape"
    message = err.message
    return message if len(message) <= 160 else message[:157] + "..."
