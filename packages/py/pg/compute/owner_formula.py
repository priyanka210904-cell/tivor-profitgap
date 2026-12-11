"""The owner's own P/L formula (04 §8: a `kind: formula` fact whose value is a `formula_ast`, entered by picking metric
ids and + / − from lists; 04 §12 `owner_formula_result`, "computed by code next to the standard margin ladder"; R-103)
and the owner's answers of 2026-10-23 (`build/DECISIONS.md`).

    of = read(job_dir, registry)
    of["state"]     "ok" | "none" | "two" | "invalid"
    of["ast"]       the formula (state ok): only metric(id) nodes joined by add / sub, in the 04 §10.2a grammar's AST
    of["periods"]   the fact's scope.periods ([] = every period)
    of["fact_id"]

A fact counts when it is active and recorded by a person (the rule every fact code reads follows). Two or more such
formula facts: state "two" (not measurable until a person settles it; nothing is picked by code). A value that is not
a formula over metric ids with + and −, or names a metric the registry does not have: state "invalid".
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _valid(node: Any, registry) -> bool:
    if not isinstance(node, dict):
        return False
    if node.get("op") == "metric":
        return node.get("id") in registry.metrics and node.get("key") is None and node.get("period") is None \
            and node["id"] != "owner_formula_result"
    if node.get("op") in ("add", "sub"):
        args = node.get("args")
        return isinstance(args, list) and len(args) == 2 and all(_valid(a, registry) for a in args)
    return False


def read(job_dir: Path, registry) -> dict[str, Any]:
    path = job_dir / "facts.json"
    facts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    found = [f for f in facts if f.get("kind") == "formula" and f.get("status") == "active" and f.get("recorded_by")]
    if not found:
        return {"state": "none"}
    if len(found) > 1:
        return {"state": "two", "fact_ids": sorted(f["fact_id"] for f in found)}
    f = found[0]
    value = f.get("value") or {}
    if value.get("type") != "formula_ast" or not _valid(value.get("v"), registry):
        return {"state": "invalid", "fact_id": f["fact_id"]}
    return {"state": "ok", "fact_id": f["fact_id"], "ast": value["v"],
            "periods": list((f.get("scope") or {}).get("periods") or [])}
