"""Step 5 diagnosis patches (04 §3 step 5 "Diagnosis on failure", §4.8; brief diagnose@v1; schema recon_diagnosis.v1).

When step 5's code layers fail (reader A or B fails its own checks, or the two readings differ), a fresh AI session
proposes a RULE patch to a reading plan, never an amount. This module holds the pure parts:

- `apply_patch`: RFC 6902 add / replace / remove on a stored (merged) plan, allowed sections only;
- `check_patched`: the patched plan must still be a valid plan (recipe.v1 core, grammar rules, no numbers but
  positions and counts);
- `patched_pair`: both plans after the submission's `patch` (reader A's plan) and `patch_b` (reader B's plan);
- `accept`: the acceptance rule of 04 §3 step 5: every code check passes after the re-read, no check that passed
  before fails now, and coverage stays complete. Code decides; the patch only proposes.
- `handle_diagnosis`: the submit-time checks of pg_submit_diagnosis (#93). The re-read itself runs in the step-5
  gate (services/orchestrator/diagnose_step.py), on the whole file with both engines.

A patch never touches a value: recipes hold no amounts (pg.recipes COUNTS), and the readings are always re-made from
the original file by code.
"""

from __future__ import annotations

import json
from typing import Any

from pg.core.errors import TivorError

# The plan sections a patch may change: recipe.v1's rule sections (the schema's path pattern) plus the layout
# extensions stored beside them (pg.recipes.KEYS; a plan is stored merged). Never schema, recipe_id, version,
# format, doc_type, format_fingerprint or confirmed_by.
SECTIONS = {"regions", "columns", "sign", "scale", "date_blocks", "row_classes", "foots", "controls", "skip", "text",
            "word", "pdf", "xml", "voucher_series", "control_rows", "continuation", "line_patterns", "wide", "year",
            "context", "constants", "column_output"}


class PatchError(ValueError):
    pass


def _tokens(path: str) -> list[str]:
    if not path.startswith("/"):
        raise PatchError(f"{path}: a patch path starts with /")
    parts = [p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/")]
    if not parts or parts[0] not in SECTIONS:
        raise PatchError(f"{path}: a patch may change only these parts of a plan: {', '.join(sorted(SECTIONS))}")
    return parts


def apply_patch(recipe: dict, ops: list[dict]) -> dict:
    """The plan after the RFC 6902 operations (add, replace, remove). The input is not touched."""
    doc = json.loads(json.dumps(recipe))
    for i, op in enumerate(ops or []):
        kind, path = op.get("op"), op.get("path", "")
        parts = _tokens(path)
        if parts[0] == "column_output":          # stored merged: column_output/<name> is columns/<name>/output
            if len(parts) != 2:
                raise PatchError(f"{path}: column_output takes one column name")
            parts = ["columns", parts[1], "output"]
        parent = doc
        for depth, key in enumerate(parts[:-1]):
            if isinstance(parent, list):
                try:
                    parent = parent[int(key)]
                except (ValueError, IndexError):
                    raise PatchError(f"patch {i}: {path}: no item {key}") from None
            elif isinstance(parent, dict):
                if key not in parent:
                    if kind == "add":
                        parent[key] = {}
                    else:
                        raise PatchError(f"patch {i}: {path}: no {'/'.join(parts[:depth + 1])} in this plan")
                parent = parent[key]
            else:
                raise PatchError(f"patch {i}: {path}: cannot go inside a single value")
        last = parts[-1]
        if isinstance(parent, list):
            if last == "-" and kind == "add":
                parent.append(op["value"])
                continue
            try:
                idx = int(last)
            except ValueError:
                raise PatchError(f"patch {i}: {path}: a list item needs a number") from None
            if kind == "add":
                if not 0 <= idx <= len(parent):
                    raise PatchError(f"patch {i}: {path}: no place {idx}")
                parent.insert(idx, op["value"])
            elif not 0 <= idx < len(parent):
                raise PatchError(f"patch {i}: {path}: no item {idx}")
            elif kind == "replace":
                parent[idx] = op["value"]
            else:
                parent.pop(idx)
        elif isinstance(parent, dict):
            if kind == "add":
                parent[last] = op["value"]
            elif last not in parent:
                raise PatchError(f"patch {i}: {path}: nothing there to {kind}")
            elif kind == "replace":
                parent[last] = op["value"]
            else:
                del parent[last]
        else:
            raise PatchError(f"patch {i}: {path}: cannot go inside a single value")
    return doc


def check_patched(recipe: dict) -> list[str]:
    """Problems with a patched plan (empty = a valid plan): the recipe.v1 core, the grammar rules, and no number
    other than positions and counts (a patch is a rule, never an amount)."""
    from pg.recipes import _numbers, split_extensions
    from pg.recipes.grammar import check_recipe
    from pg.schemas import validate

    core, _ = split_extensions(recipe)
    problems = [f"recipe.v1: {p}" for p in validate("recipe.v1", core)]
    problems += check_recipe(recipe)
    problems += [f"{p}: a plan holds no numbers other than positions and counts" for p in _numbers(recipe)]
    return problems


def patched_pair(recipe_a: dict, recipe_b: dict | None, payload: dict) -> tuple[dict, dict | None, list[str]]:
    """(plan A, plan B, problems) after the submission's patches. A plan with no patch comes back unchanged."""
    problems: list[str] = []
    new_a, new_b = recipe_a, recipe_b
    for name, ops, base in (("reader A's plan", payload.get("patch") or [], recipe_a),
                            ("reader B's plan", payload.get("patch_b") or [], recipe_b)):
        if not ops:
            continue
        if base is None:
            problems.append(f"{name}: there is no plan to change (reader B submitted records)")
            continue
        try:
            new = apply_patch(base, ops)
        except PatchError as err:
            problems.append(f"{name}: {err}")
            continue
        problems += [f"{name}: {p}" for p in check_patched(new)]
        if name == "reader A's plan":
            new_a = new
        else:
            new_b = new
    return new_a, new_b, problems


def failing(checks: list[dict]) -> set[str]:
    return {c["check_id"] for c in checks if not c.get("pass")}


def accept(before: list[dict], after: list[dict], before_detail: dict, after_detail: dict) -> tuple[bool, str]:
    """04 §3 step 5: a patch is accepted only if the failing check now passes, no previously passing check breaks,
    and coverage stays complete. `*_detail` are the per-reader layer-(a) results ({"reader_a": .., "reader_b": ..})
    so a check inside a layer that passed before and fails now is caught too."""
    now_failing = failing(after)
    if now_failing:
        return False, "still failing after the change: " + ", ".join(sorted(now_failing))
    for role in ("reader_a", "reader_b"):
        was = {c["check_id"] for c in before_detail.get(role, {}).get("checks", []) if c.get("passed") is not False}
        now = {c["check_id"] for c in after_detail.get(role, {}).get("checks", []) if c.get("passed") is False}
        broke = sorted(was & now)
        if broke:
            return False, f"{role.replace('_', ' ')}: the change broke {', '.join(broke)}"
        cov = next((c for c in after_detail.get(role, {}).get("checks", []) if c.get("check_id") == "A-10"), None)
        if cov is not None and cov.get("passed") is False:
            return False, f"{role.replace('_', ' ')}: coverage is not complete after the change"
    return True, "every code check passes after the change and none that passed before fails"


def handle_diagnosis(conn, ctx) -> dict[str, Any]:
    """pg_submit_diagnosis (#93): the patch must apply to the file's current plans and leave valid plans. The re-read
    of the whole file and the acceptance rule run in the step-5 gate."""
    from services.orchestrator.reading import load, plans

    task, payload = ctx.task, ctx.payload
    if not task.get("file_id"):
        return {}
    p = plans(conn, task["job_id"], task["file_id"])
    recipe_a = (p or {}).get("recipe_a")
    if recipe_a is None:
        raise TivorError("invalid", "SCHEMA", "This file has no reading plan to change.",
                         "Send an empty patch with delta_signature_seen 'unexplained'.")
    recipe_b = load(task["job_id"], task["file_id"], "recipe_b")
    _, _, problems = patched_pair(recipe_a, recipe_b, payload)
    if problems:
        raise TivorError("invalid", "SCHEMA", "The change cannot be applied to the reading plans: "
                         + "; ".join(problems[:5]),
                         "Change only rule parts (paths under the allowed sections) and keep each plan valid.",
                         details={"problems": problems[:20]})
    return {}
