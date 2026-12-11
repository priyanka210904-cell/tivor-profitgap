"""Step 5 "Diagnosis on failure" (04 §3 step 5, §4.8): when the code layers (a)-(c) fail, a fresh AI session
(`diagnose`, judgment) proposes a RULE patch to reader A's plan (`patch`) and/or reader B's plan (`patch_b`). Code
applies it, re-reads the WHOLE file with both engines, re-runs the code layers and keeps the change only if every
code check passes and no check that passed before fails (pg.checks.diagnosis.accept). Never an amount: the readings
are always re-made from the original file.

A changed reader-A plan is a new version of a plan the job owner confirmed at step 3: it is stored as `tested` and
step 5 waits for the owner to confirm it again (the same confirm as step 3, recipe.confirm), then carries on. A
changed reader-B plan needs no confirmation (step 3 never confirms recipe B); it is kept with the readings.

Built 2026-11-18 for J-2026-A7D807 (two export registers failed layer (b) only because the plans kept different
fields). Before this, a code-layer failure failed the try at once and a send-back re-read with the same plans.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict

from pg.checks.diagnosis import accept, patched_pair
from pg.recipes.reader_interpret import MONEY_FIELDS
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.reading import (load, plans, preview_of, reading_a, reading_b, save_readings, source,
                                          store_inventories)

MASK = "‹amount›"
_AMOUNT = re.compile(r"[-−(]?\d[\d,]*\.\d+\)?|[-−(]?\d{4,}\)?")


def outcome_key(attempt: int, run: int | None = 0) -> str:
    """One diagnosis result per run and try: a re-run's tries count from 1 again, so a try number alone would return an
    earlier run's result (and never apply the new diagnosis)."""
    return f"diagnosis_run{run or 0}_try{attempt}"


def diagnose_task(ctx) -> dict | None:
    return next((t for t in ctx.tasks if t["kind"] == "diagnose"), None)


def _mask(value) -> str:
    return MASK if value is not None else "(nothing)"


def _mask_text(text: str) -> str:
    return _AMOUNT.sub(MASK, text or "")


def evidence(checks: list[dict], recipe_a: dict, recipe_b: dict | None) -> str:
    """The diagnose task's input: the failing checks, the differences grouped by field (amounts masked, 04 §4.8),
    and both plans (plans hold no amounts)."""
    lines = ["# Step 5 failed on the code checks. Propose a rule change to a reading plan (never an amount).", ""]
    for c in checks:
        if c.get("pass"):
            continue
        lines.append(f"## Failing check {c['check_id']}: {_mask_text(c.get('note') or '')}")
        ev = c.get("evidence")
        if c["check_id"] == "b:readers_agree" and isinstance(ev, list):
            groups = defaultdict(list)
            for d in ev:
                who = ("only reader B has it" if d.get("a") is None else
                       "only reader A has it" if d.get("b") is None else "both have it, different")
                groups[(d.get("kind"), d.get("field") or d.get("control"), who)].append(d)
            for (kind, field, who), ds in groups.items():
                lines.append(f"- {kind} `{field}`: {who} ({len(ds)} shown)")
                for d in ds[:5]:
                    src = (d.get("source") or {})
                    loc = (src.get("a") or src.get("b") or {}).get("locator") or {}
                    where = loc.get("cell") or (f"line {loc.get('line')}" if loc.get("line") else "-")
                    money = field in MONEY_FIELDS or kind == "control"
                    va = _mask(d.get("a")) if money else json.dumps(d.get("a"), ensure_ascii=False)
                    vb = _mask(d.get("b")) if money else json.dumps(d.get("b"), ensure_ascii=False)
                    third = (d.get("third_method") or {}).get("agrees_with")
                    lines.append(f"  - {d.get('record_a') or '-'} / {d.get('record_b') or '-'} at {where}: "
                                 f"A {va} · B {vb}" + (f" · the file agrees with {third}" if third else ""))
        elif isinstance(ev, dict):
            for f in (ev.get("failed") or [])[:10]:
                lines.append(f"- {f.get('check_id')} {f.get('name')}: {_mask_text(json.dumps(f.get('evidence'), ensure_ascii=False))[:600]}")
            for d in (ev.get("diagnosis") or [])[:10]:
                lines.append(f"- at {d.get('where')}: {_mask_text('; '.join(d.get('causes') or []))[:400]}")
        lines.append("")
    lines += ["## Reader A's plan (change it with `patch`)", "```json", json.dumps(recipe_a, indent=1, sort_keys=True),
              "```", ""]
    if recipe_b is not None:
        lines += ["## Reader B's plan (change it with `patch_b`)", "```json",
                  json.dumps(recipe_b, indent=1, sort_keys=True), "```"]
    else:
        lines.append("Reader B submitted records, not a plan: only reader A's plan can be changed.")
    return "\n".join(lines)


def spec(ctx, checks: list[dict], recipe_b: dict | None, independent: list[str], pages: list[str] | None) -> dict | None:
    p = plans(ctx.conn, ctx.job["id"], ctx.step["file_id"])
    if p is None or p.get("recipe_a") is None:
        return None                                     # a structured file or a template: nothing to change here
    content = evidence(checks, p["recipe_a"], recipe_b)
    ev = add_slice(ctx.conn, job_id=ctx.job["id"], kind="gate_evidence", route="records_of",
                   file_id=ctx.step["file_id"], content=content)
    return dict(kind="diagnose", role_class="worker", input_slice_ids=[*(pages or []), ev], prompt_id="diagnose",
                prompt_version="v1", schema_id="recon_diagnosis", schema_version="v1", priority=170,
                independence_group=f"{ctx.job['id']}/{ctx.step['file_id']}/diagnose",
                differ_session_from=independent, prefer_other_person_from=independent)


def apply_once(ctx, task: dict, before_checks: list[dict], before_layers: dict, code_layers) -> dict | None:
    """The diagnosis of this try, applied once and remembered: {"accepted": bool, "reason": .., "recipe_a_id"?}.
    None while the submission is not in. `code_layers(ctx, readings)` is the gate's own layer (a)-(c) run."""
    job_id, file_id = ctx.job["id"], ctx.step["file_id"]
    key = outcome_key(ctx.step["attempt"], ctx.step.get("run"))
    done = load(job_id, file_id, key)
    if done is not None:
        return done
    payload = accepted_payload(ctx.conn, task["id"])
    if payload is None:
        return None
    p = plans(ctx.conn, job_id, file_id)
    recipe_a, recipe_b = p["recipe_a"], load(job_id, file_id, "recipe_b")
    out = {"task_id": task["id"], "delta_signature": payload.get("delta_signature_seen"),
           "explanation": payload.get("explanation"), "accepted": False}
    if not payload.get("patch") and not payload.get("patch_b"):
        out["reason"] = "the diagnosis found no rule change that explains the failure"
    else:
        new_a, new_b, problems = patched_pair(recipe_a, recipe_b, payload)
        if problems:
            out["reason"] = "the change does not apply: " + "; ".join(problems[:3])
        else:
            try:
                src = source(ctx.conn, file_id)
                inv_a, ext_a = reading_a(src, new_a)
                inv_b, ext_b = reading_b(src, new_b)
            except (KeyError, TypeError, ValueError, AttributeError) as err:
                ext_a = ext_b = None
                out["reason"] = f"the changed plan could not be run: {err!r}"
            if ext_a is not None:
                after = {"inventory_a": inv_a, "inventory_b": inv_b, "extraction_a": ext_a, "extraction_b": ext_b,
                         "recipe_b": new_b}
                after_checks, after_layers = code_layers(ctx, after)
                ok, why = accept(before_checks, after_checks, before_layers["a"], after_layers["a"])
                out["reason"], out["after_checks"] = why, after_checks
                out["preview"] = preview_of(ext_a, after_layers["a"]["reader_a"])   # what the owner confirms
                if ok:
                    out["accepted"] = True
                    old = {n: load(job_id, file_id, n) for n in ("extraction_a", "extraction_b", "recipe_b")}
                    save_readings(job_id, file_id, **{f"{n}_before_{key}": v for n, v in old.items()},
                                  **after)
                    store_inventories(ctx.conn, file_id, inv_a, inv_b)
                    if new_a != recipe_a:
                        out["recipe_a_id"] = _propose_a(ctx, p, new_a, task["id"])
    save_readings(job_id, file_id, **{key: out})
    return out


def _propose_a(ctx, p: dict, new_a: dict, task_id: str) -> str:
    """The changed reader-A plan, as a new version waiting for the owner's confirmation (status tested)."""
    version = ctx.conn.execute("SELECT coalesce(max(version), 0) + 1 FROM recipes WHERE format_fingerprint = %s",
                               (p["fingerprint"],)).fetchone()[0]
    body = {**new_a, "version": version}
    body.pop("confirmed_by", None)
    return ctx.conn.execute(
        """INSERT INTO recipes (client_id, format_fingerprint, version, body, status, proposed_task_id)
           VALUES (%s, %s, %s, %s::jsonb, 'tested', %s) RETURNING id::text""",
        (ctx.job["client_id"], p["fingerprint"], version, json.dumps(body), task_id)).fetchone()[0]


def waiting_confirmation(ctx) -> str | None:
    """The changed reader-A plan of this try that the owner has not confirmed yet (its id), or None."""
    done = load(ctx.job["id"], ctx.step["file_id"], outcome_key(ctx.step["attempt"], ctx.step.get("run")))
    rid = (done or {}).get("recipe_a_id")
    if not rid:
        return None
    status = ctx.conn.execute("SELECT status FROM recipes WHERE id = %s", (rid,)).fetchone()
    return rid if status and status[0] == "tested" else None
