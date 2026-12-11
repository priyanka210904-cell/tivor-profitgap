"""Step 5 diagnosis loop (04 §3 step 5 "Retries: 3 (patch -> re-read -> re-gate)", §4.8; item #93).

When the code layers (a)-(c) fail, an AI `diagnose` task (judgment, prompt diagnose@v1, schema recon_diagnosis.v1)
reads the failing checks with amounts masked and proposes an RFC 6902 patch to a reading plan. Code, never the AI,
decides: the patch is tried on reader B's plan, then on reader A's; a patched plan is kept only when it passes the
recipe grammar, the whole file is re-read with it, and every code check (a)-(c) then passes. Otherwise nothing
changes and the try fails as before (the engine's tries, stagnation and the decision card are unchanged).
"""

from __future__ import annotations

import copy
import json
import re

from pg.recipes.grammar import check_recipe
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.reading import load, plans, reading_a, reading_b, save_readings, source, store_inventories

KIND = "diagnose"
_AMOUNT = re.compile(r"-?\d[\d,]*\.\d+|-?\d{3,}[\d,]*")      # money-like numbers; small row/col indexes stay


def result_key(attempt: int, run: int | None = 0) -> str:
    return f"diagnosis_run{run or 0}_try{attempt}"            # a re-run's tries count from 1 again


def recipe_a_for(job_id: str, file_id: str, p: dict | None) -> dict | None:
    """Reader A's plan: a patch accepted by code wins over the confirmed plan."""
    return load(job_id, file_id, "recipe_a_patched") or (p or {}).get("recipe_a")


def _mask(text: str) -> str:
    return _AMOUNT.sub("#", text)


def evidence(failing: list[dict], recipe_a: dict | None, recipe_b: dict | None, previous: dict | None) -> str:
    lines = ["Step 5 failed its code checks for this file. Amounts are masked as #.",
             "Propose a patch to a reading plan (a rule, never an amount). Code tries it on plan B, then plan A, "
             "re-reads the whole file and keeps it only if every code check then passes.", "", "Failing checks:"]
    for c in failing:
        ev = json.dumps(c.get("evidence"), ensure_ascii=False, default=str)[:2500]
        lines.append(f"- {c['check_id']}: {_mask(str(c.get('note') or ''))}\n  evidence: {_mask(ev)}")
    if previous:
        lines += ["", f"Previous try's patch was not kept: {_mask(previous.get('note', ''))}"]
    for name, recipe in (("Plan B (reader B)", recipe_b), ("Plan A (reader A)", recipe_a)):
        if recipe:
            lines += ["", f"{name}:", json.dumps(recipe, ensure_ascii=False, indent=1)[:12000]]
    return "\n".join(lines)


def task_spec(ctx, failing: list[dict], r: dict) -> dict | None:
    """The diagnose task for this try, or None when there is no plan to patch (structured formats)."""
    job_id, file_id, attempt = ctx.job["id"], ctx.step["file_id"], ctx.step["attempt"]
    p = plans(ctx.conn, job_id, file_id)
    rec_a, rec_b = recipe_a_for(job_id, file_id, p), r.get("recipe_b")
    if not rec_a and not rec_b:
        return None
    previous = load(job_id, file_id, result_key(attempt - 1, ctx.step.get("run"))) if attempt > 1 else None
    slice_id = add_slice(ctx.conn, job_id=job_id, kind="gate_evidence", route="records_of", file_id=file_id,
                         content=evidence(failing, rec_a, rec_b, previous))
    return dict(kind=KIND, role_class="worker", input_slice_ids=[slice_id], prompt_id="diagnose",
                prompt_version="v1", schema_id="recon_diagnosis", schema_version="v1", priority=165)


def _pointer(path: str) -> list[str]:
    return [p.replace("~1", "/").replace("~0", "~") for p in path.lstrip("/").split("/")]


def apply_patch(doc: dict, ops: list[dict]) -> dict:
    """RFC 6902 add / replace / remove (the three ops recon_diagnosis.v1 allows). Raises on a bad path."""
    out = copy.deepcopy(doc)
    for op in ops:
        parts = _pointer(op["path"])
        parent = out
        for i, part in enumerate(parts[:-1]):
            if isinstance(parent, list):
                parent = parent[int(part)]
            else:
                if part not in parent and op["op"] == "add":
                    parent[part] = [] if (parts[i + 1].isdigit() or parts[i + 1] == "-") else {}
                parent = parent[part]
        last = parts[-1]
        if isinstance(parent, list):
            if op["op"] == "add":
                parent.insert(len(parent) if last == "-" else int(last), op["value"])
            elif op["op"] == "replace":
                parent[int(last)] = op["value"]
            else:
                del parent[int(last)]
        else:
            if op["op"] in ("replace", "remove") and last not in parent:
                raise KeyError(op["path"])
            if op["op"] == "remove":
                del parent[last]
            else:
                parent[last] = op["value"]
    return out


def apply(ctx, r: dict, code_layers, fails) -> tuple[str, str]:
    """Use this try's accepted diagnosis. Returns (state, note): 'waiting' (task open), 'none' (no task),
    'applied' (readings re-saved with the patched plan), or 'rejected' (nothing changed)."""
    job_id, file_id, attempt = ctx.job["id"], ctx.step["file_id"], ctx.step["attempt"]
    done = load(job_id, file_id, result_key(attempt, ctx.step.get("run")))
    if done:
        return done["state"], done["note"]
    task = next((t for t in ctx.tasks if t["kind"] == KIND), None)
    if task is None:
        return "none", ""
    if task["status"] in ("queued", "claimed"):
        return "waiting", "waiting for the AI's diagnosis of the failing checks"
    payload = accepted_payload(ctx.conn, task["id"])
    if payload is None:
        return "waiting", "waiting for the AI's diagnosis of the failing checks"
    patch = payload.get("patch") or []
    state, note = "rejected", "the diagnosis proposed no patch (cause unexplained)"
    if patch:
        state, note = _try(ctx, r, patch, code_layers, fails)
    save_readings(job_id, file_id, **{result_key(attempt, ctx.step.get("run")): {
        "state": state, "note": note, "delta_signature": payload.get("delta_signature_seen"), "patch": patch,
        "explanation": payload.get("explanation"), "task_id": task["id"]}})
    return state, note


def _try(ctx, r: dict, patch: list[dict], code_layers, fails) -> tuple[str, str]:
    job_id, file_id = ctx.job["id"], ctx.step["file_id"]
    p = plans(ctx.conn, job_id, file_id)
    src = source(ctx.conn, file_id)
    reasons = []
    for side, recipe in (("B", r.get("recipe_b")), ("A", recipe_a_for(job_id, file_id, p))):
        if not recipe:
            continue
        try:
            patched = apply_patch(recipe, patch)
        except (KeyError, IndexError, ValueError, TypeError) as e:
            reasons.append(f"plan {side}: the patch does not fit ({e})")
            continue
        problems = check_recipe(patched)
        if problems:
            reasons.append(f"plan {side}: " + "; ".join(problems[:3]))
            continue
        inv, ext = (reading_b if side == "B" else reading_a)(src, patched)
        if inv is None:
            reasons.append(f"plan {side}: the file could not be read with it")
            continue
        r2 = dict(r)
        if side == "B":
            r2.update(inventory_b=inv, extraction_b=ext, recipe_b=patched)
        else:
            r2.update(inventory_a=inv, extraction_a=ext)
        checks, _ = code_layers(ctx, r2)
        still = fails(checks)
        if still:
            reasons.append(f"plan {side}: still failing {', '.join(c['check_id'] for c in still)}")
            continue
        backup = ({"recipe_b_before_patch": r.get("recipe_b")}
                  if side == "B" and load(job_id, file_id, "recipe_b_before_patch") is None else {})
        new = ({"inventory_b": inv, "extraction_b": ext, "recipe_b": patched} if side == "B" else
               {"inventory_a": inv, "extraction_a": ext, "recipe_a_patched": patched})
        save_readings(job_id, file_id, **backup, **new)
        store_inventories(ctx.conn, file_id, inv)
        return "applied", f"patch kept on plan {side}: every code check passes on a full re-read"
    return "rejected", "patch not kept: " + ("; ".join(reasons) or "no plan to patch")
