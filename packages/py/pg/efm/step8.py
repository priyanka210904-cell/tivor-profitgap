"""Step 8: compute everything twice and lock the model (04-PIPELINE.md §3 step 8, §10; R-036, R-037, D-34).

    result = run_step8(job_dir, replay_dir=...)

1. Engine 1 (Python) and engine 2 (DuckDB SQL) each compute every metric from the frozen records + labels.
2. Their canonical outputs must be byte-equal. Any difference: stop, escalate `report_bug` (no retry, item 47).
3. Cross-metric X-tests on the agreed output.
4. The locked model (EFM): every figure with status, V/D/A tag and provenance; hashed; record tables carry
   every field. Each version lives in its own sealed `step8/efm/v<N>/` and is never changed (04 §10.4 rule 4):
   a re-run on identical inputs reuses the version it built; anything else becomes version N+1.
5. The tester (`compute_test`, fresh session) recomputes the headline metrics through `pg_verify` in blind
   mode; code re-runs each cited query and compares it with the EFM.
6. Gate G8, a pure function of that evidence.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from jsonschema import Draft202012Validator

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.core import canonical
from pg.core.decimal_ctx import D
from pg.core.registry import ROOT, industry_config, load_yaml, metric_registry_sha, registry_sha, settings
from pg.efm.build import build_efm, compare, efm_hash_ok, prov_files, write_record_tables
from pg.freeze.store import read_records, verify
from pg.labels.names import normalise
from pg.labels.registry import load_labels
from pg.verify import Verify, VerifyError
from pg.xtests import run_xtests, xtest_settled

import pyarrow.parquet as pq


def _engine_sql() -> Callable[[Any], dict]:
    from pg.compute_sql import engine as engine_sql  # written separately; imported, never read, by engine 1's author
    return engine_sql.run


def _inputs_unchanged(ev: dict[str, Any]) -> bool:
    """The fingerprints step 8 checked, re-checked from the stored evidence (audit fix 2): the frozen data on disk is
    the version step 6 locked and step 7 labelled, no frozen file changed, and the labels are the ones G7 passed."""
    i = ev.get("inputs")
    if not isinstance(i, dict):
        return False
    return (i.get("merkle_root_now") is not None and i.get("files_changed") == []
            and i.get("merkle_root_now") == i.get("step6_merkle_root") == i.get("step7_fact_store")
            and i.get("labels_sha256_now") is not None and i.get("labels_sha256_now") == i.get("step7_labels_sha256"))


def gate8(ev: dict[str, Any]) -> dict[str, Any]:
    """Gate G8. Pure function of the stored evidence."""
    blocks = [x for x in ev["xtests"] if x["type"] == "block"]
    failed_blocks = [f"{x['id']}@{x['period']}" for x in blocks if x["result"] == "fail"]
    settled = xtest_settled

    checks = {
        "inputs_unchanged": _inputs_unchanged(ev),
        "engines_byte_equal": ev["engines_equal"],
        "x01_categories_equal_money_out": all(settled(x) for x in blocks if x["id"] == "X-01"),
        "x04_sources_equal_uses": all(settled(x) for x in blocks if x["id"] == "X-04"),
        "x05_closing_equals_next_opening": all(settled(x) for x in blocks if x["id"] == "X-05"),
        "all_blocking_xtests_pass": not failed_blocks,
        "tester_submission_accepted": ev["tester"]["accepted"],
        "tester_recomputations_match": ev["tester"]["accepted"] and not ev["tester"]["mismatches"],
        "efm_hash_written": ev["efm_hash_ok"],
    }
    problems = [k for k, ok in checks.items() if not ok] + [f"blocking X-test failed: {x}" for x in failed_blocks]
    return {"passed": all(checks.values()), "checks": checks, "problems": problems}


def model_records_of(efm_dir: Path, manifest: dict,
                     pl_months: dict[str, list[str] | None] | None = None) -> list[dict[str, Any]]:
    """The locked model's records as the compute tester's `pg_verify` reads them (one row per money line that feeds the
    figures, signed and dated the way the engines use it). Shared by step 8 and the pg_verify hook (pg.efm.verify)."""
    model_records = []
    for f in manifest["files"]:
        side = Decimal(1) if (f.get("controls") or {}).get("balance_side_positive") != "Cr" else Decimal(-1)
        for r in pq.read_table(efm_dir / "records" / f"{f['file_id']}.parquet").to_pylist():
            if r.get("feeds", "yes") == "no":
                continue                            # contract v6: a file a person chose not to use
            if f["doc_type"] == "account_ledger":   # contract v6: composites skipped; a bank book moves by debit - credit
                if r["is_composite"]:
                    continue
                move = (r["debit"] or Decimal(0)) - (r["credit"] or Decimal(0))
                r = dict(r, amount=move if r["account_class"] == "bank" else side * move)
            if f["doc_type"] == "profit_and_loss":  # contract v30: one row per printed month, signed by section
                months = (pl_months or {}).get(f["file_id"])
                if not months:
                    continue                        # months not worked out: the record builds no rows
                sign = Decimal(1) if r["section"] in ("income", "other_income") else Decimal(-1)
                for month, v in zip(months, r["period"]):
                    if v is None:
                        continue                    # a blank cell builds no row
                    amt = sign * v
                    model_records.append({"record_id": r["record_id"], "file_id": r["file_id"], "date": month,
                                          "direction": "out" if amt < 0 else "in", "amount": str(abs(amt)),
                                          "category": "n/a", "party_key": "", "matched": "none",
                                          "locator": json.loads(r["locator_json"])})
                continue
            if f["doc_type"] == "balance_sheet":   # contract v31: dated by its "as at" date, assets positive
                if not r.get("as_at"):
                    continue                        # not used: no date, so not in any figure
                amt = r["amount"] if r["section"] == "assets" else -r["amount"]
                r = dict(r, amount=amt, date=date.fromisoformat(r["as_at"]))
            if f["doc_type"] == "trial_balance":   # contract v5: signed credit - debit, dated by its "as at" date
                if not r["as_at"]:
                    continue                        # not used (A2): no date, so not in any figure
                amt = (r["credit"] or Decimal(0)) - (r["debit"] or Decimal(0))
                r = dict(r, amount=amt, date=date.fromisoformat(r["as_at"]))
            if f["doc_type"] in ("government_tables", "sefa"):
                continue                            # contract v34: records only, never in a figure
            if f["doc_type"] == "financial_statements":   # contract v34: dated by period_end, signed as printed
                r = dict(r, amount=r["value"], date=r["period_end"], category="n/a", party_key="", matched="none")
            if f["doc_type"] == "payment_register":  # contract v34: money out, dated by its own date
                r = dict(r, amount=-r["amount"], matched="none")
            if f["doc_type"] == "payroll_register":  # contract v34: no pay date builds no row; money out = gross
                if r.get("pay_date") is None:
                    continue
                r = dict(r, amount=-r["gross"], date=r["pay_date"], category="n/a", party_key="", matched="none")
            if f["doc_type"] == "ageing":           # contract v34: dated by its "as at"; a class a person gave
                if not r.get("as_at") or r.get("account_class") not in ("receivables", "payables"):
                    continue                        # not dated or not marked: no row
                r = dict(r, date=date.fromisoformat(r["as_at"]), matched="none")
            amt: Decimal = r["amount"]
            extra: dict[str, Any] = {}
            if f["doc_type"] == "sales_register":   # contract v32: show the conversion the engines apply (MVP demo 2026-11-19)
                conv = (f.get("controls") or {}).get("conversion") or {}
                cur = r.get("currency") or f.get("currency") or conv.get("to")
                rate = (conv.get("rates") or {}).get(cur) if cur and cur != conv.get("to") else None
                extra = {"currency": cur}
                if rate is not None:
                    extra.update(original_amount=str(abs(amt)), rate=str(rate), converted_to=conv.get("to"))
                    amt = amt * Decimal(str(rate))
                elif conv.get("to") and cur != conv.get("to"):
                    extra["not_converted"] = "no rate printed or recorded: the engines build no row for this record"
            model_records.append({"record_id": r["record_id"], "file_id": r["file_id"], "date": r["date"].isoformat(),
                                  "direction": "out" if amt < 0 else "in", "amount": str(abs(amt)),
                                  "category": r["category"], "party_key": r["party_key"], "matched": r["matched"],
                                  "locator": json.loads(r["locator_json"]), **extra})
    return model_records


def efm_with_provenance(efm: dict, provenance: dict) -> dict:
    """The model with each metric's record ids, for `pg_verify` explain. `provenance` maps (metric, period) -> ids."""
    out = dict(efm)
    out["metrics"] = [dict(m, provenance=dict(m["provenance"], record_ids=provenance.get((m["id"], m["period"]), [])))
                      for m in efm["metrics"]]
    return out


COMPONENT = re.compile(r"metric\(\s*([a-z0-9_]+)\s*\)")


def _components(verify: Verify, metric_id: str) -> set[str]:
    """The metrics `metric_id` is built from in the metric registry (its formula's `metric(x)`, at any depth)."""
    defs = getattr(verify, "defs", None) or {}
    out: set[str] = set()
    todo = [metric_id]
    while todo:
        for name in COMPONENT.findall(str((defs.get(todo.pop()) or {}).get("formula", ""))):
            if name not in out:
                out.add(name)
                todo.append(name)
    out.discard(metric_id)
    return out


def check_recomputations(sub: dict, verify: Verify, efm: dict, needed: list[dict]) -> tuple[list, list, list]:
    """Code's checks on a compute tester's recompute.v1 submission (04 §3 step 8): every needed metric-period is
    covered; every cited query was asked by this task and gives the same result on re-run; each metric-period is
    recomputed by at least one cited `recompute` query of exactly that metric-period, and every such SQL value is
    compared with the locked model. Returns (problems, mismatches, definition_flags). A mismatch is not a refused
    submission: it is the tester's finding, and gate G8 fails on it.

    The tester recomputes "its own way" (04 §3 step 8), so it may also cite the other queries it used (`explain`,
    `records`, `controls`) as supporting evidence: they must still be its own and re-run the same, but only a
    `recompute` is compared (owner's developer, 2026-11-11; before, any cited supporting query refused the whole
    submission). A `recompute` of a different metric-period cited here is still refused, unless that metric is a
    component of this one in the metric registry (its formula names it as `metric(...)`, at any depth) for the same
    period: then it is supporting evidence too, re-run the same but not compared (J-2026-C5111D: the after-interest
    figures cited the recomputes of the figures they are built from)."""
    problems, mismatches, definition_flags = [], [], []
    covered = {(r["metric_id"], r["period_id"]) for r in sub["recomputations"]}
    for need in needed:
        if (need["metric_id"], need["period_id"]) not in covered:
            problems.append(f"no recomputation for {need['metric_id']}@{need['period_id']}")
    efm_vals = {(m["id"], m["period"]): m["value"] for m in efm["metrics"]}
    for r in sub["recomputations"]:
        this = {"metric_id": r["metric_id"], "period_id": r["period_id"]}
        recomputed = False
        for qid in r["query_ids"]:
            try:
                entry = verify.rerun(qid)
            except VerifyError as e:
                problems.append(str(e))
                continue
            if entry["fn"] != "recompute":
                continue                                   # supporting evidence: its own query, re-run the same
            if entry["args"] != this:
                args = entry["args"] or {}
                if (args.get("period_id") == r["period_id"]
                        and args.get("metric_id") in _components(verify, r["metric_id"])):
                    continue                               # a component figure's recompute: supporting evidence
                problems.append(f"{qid} does not recompute {r['metric_id']}@{r['period_id']}")
                continue
            recomputed = True
            if (r["metric_id"], r["period_id"]) not in efm_vals:
                problems.append(f"{r['metric_id']}@{r['period_id']} is not in the locked model")
                continue
            if entry["rows"][0]["sql_value"] != efm_vals[(r["metric_id"], r["period_id"])]:
                mismatches.append({"metric": r["metric_id"], "period": r["period_id"], "query_id": qid})
        if not recomputed:
            problems.append(f"{r['metric_id']}@{r['period_id']}: no cited query recomputes it")
        if r["matches_definition"] == "no":
            definition_flags.append({"metric": r["metric_id"], "note": r["note"]})
    return problems, mismatches, definition_flags


def replay_tester(replay: dict) -> Callable[[Verify, dict], dict]:
    """The recorded tester (06 §5.2): its queries run through pg_verify here, its submission is the recorded one."""
    def source(verify: Verify, task: dict) -> dict[str, Any]:
        served, failed = [], []
        for q in replay["queries"]:
            try:
                served.append(verify.query(q["fn"], q["args"])["query_id"])
            except VerifyError as e:   # a query the tool cannot answer is reported, never guessed
                failed.append(f"query {q['fn']} {q['args']} failed: {e}")
        return {"submission": replay["submission"], "served": served, "failed": failed}
    return source


def _tester(job_dir: Path, *, efm: dict, sql_live: Callable[[], dict], registry_raw: dict, model_records: list[dict],
            source: Callable[[Verify, dict], dict], headline: list[str], latest_fy: str,
            lookups: dict[str, Any] | None = None) -> dict[str, Any]:
    """`source(verify, task)` gives the tester's work: {"submission", "served", "failed"} once it is in (it may fill
    `verify.log` with the queries the session asked), or {"pending": True} while the work is not in yet (the queue:
    services/orchestrator/compute_step.py)."""
    task = {"task_id": "T8-TEST-A1", "kind": "compute_test", "role_class": "tester", "model_tier": "standard",
            "prompt_id": "compute_test", "prompt_version": "v1", "schema_id": "recompute.v1",
            "submit_tool": "pg_submit_recompute", "route": ["verify_api"], "mode": "blind",
            "route_forbidden": ["fact_sheet_with_efm_values"],
            "metrics_to_recompute": [{"metric_id": m, "period_id": latest_fy} for m in headline]}
    defs = {m["id"]: m for m in registry_raw["metrics"]}
    # the same lookups the tester's tool offers (pg.efm.verify.JobModel.verifier), so every query it could ask
    # can be re-run here: period filters, printed controls and the original at a locator
    verify = Verify(sql_live=sql_live, efm=efm, records=model_records, definitions=defs,
                    task_id=task["task_id"], task_kind=task["kind"], **(lookups or {}))
    got = source(verify, task)
    if got.get("pending"):
        canonical.write(job_dir / "step8" / "compute_test_task.json", task)
        return {"pending": True, "accepted": False, "problems": ["the step-8 check has not been submitted yet"],
                "mismatches": [], "definition_flags": [], "queries": 0}
    served, failed, sub = got["served"], got["failed"], got["submission"]
    schema = json.loads((ROOT / "schemas" / "ai" / "recompute.v1.json").read_text(encoding="utf-8"))
    problems = failed + [f"SCHEMA: {e.message}" for e in Draft202012Validator(schema).iter_errors(sub)]
    mismatches, definition_flags = [], []
    if not problems:
        found, mismatches, definition_flags = check_recomputations(sub, verify, efm, task["metrics_to_recompute"])
        problems += found
    canonical.write(job_dir / "step8" / "compute_test_task.json", task)
    canonical.write(job_dir / "step8" / "verify_queries.json", verify.log)
    canonical.write(job_dir / "step8" / "compute_test_submission.json",
                    {"served": served, "submission": sub, "problems": problems})
    return {"accepted": not problems, "problems": problems, "mismatches": mismatches,
            "definition_flags": definition_flags, "queries": len(verify.log)}


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


REPEATS = "Trying again works the figures out the same way from the same records, so it gives the same result."


def stop_reason(refused: list[str]) -> list[str]:
    """Why step 8 stopped, in plain words for the person's card (05 §3.2: no technical words): both calculations
    refusing the records (a data problem; another try gives the same result) or the two calculations differing (a
    fault in Tivor). The engines' own messages stay in gate.json `problems` for the developer. Before, the card said
    only "Step 8 stopped after its tries" and people pressed Try again 17 times (J-2026-844864, 2026-12-10)."""
    if not refused:
        return ["The two separate calculations gave different results. This is a fault in Tivor, not in your files.",
                REPEATS, "Report it as a fault so an admin can fix it."]
    text = " ".join(refused)
    if "period_start" in text:
        return ["The financial statement figures say when each period ends but not when it starts, so they cannot be "
                "counted. Statement figures count only for whole years.",
                REPEATS,
                "To go on, add records that cover whole years: bank statements, or yearly accounts with the start and "
                "end of each year."]
    return ["The calculations could not use the records as they were read, so no figures could be worked out.",
            REPEATS, "Report it as a fault so an admin can see what the records are missing."]


def _stop(out: Path, status: str, problems: list[str]) -> dict[str, Any]:
    """Stop before any computing. `locked`: an earlier step has not passed. `escalated`: inputs are wrong (a bug)."""
    result = {"gate": "G8", "status": status, "passed": False,
              "checks": {} if status == "locked" else {"inputs_unchanged": False}, "problems": problems}
    if status == "escalated":
        result["escalation"] = {"step": 8, "choices": ["report_bug"], "recommendation": None,
                                "no_recommendation_text": "We don't have a recommendation for this one.",
                                "text": "The locked data or the labels changed, or their fingerprints are missing, "
                                        "after they were checked. Nothing was computed."}
    canonical.write(out / "gate.json", result)
    return result


def _checked_inputs(job_dir: Path, g7: dict, registry_dir: Path | None,
                    trusted: dict | None = None) -> tuple[Any, list[str], dict[str, Any]]:
    """Step 8 computes only on exactly what step 6 locked and step 7 labelled (04 P6-1, N12; audit fix 2).

    Expected fingerprints come from the earlier steps' gate records and are never recomputed from the data being
    checked: the frozen-data root must equal step 6's AND step 7's record, every frozen file must still hash to the
    manifest, and the labels must hash to step 7's record. A missing or malformed record is a stop, never a pass.
    Returns the inputs, the problems, and the fingerprints checked (stored as evidence for gate G8).
    """
    problems: list[str] = []
    expected_store, expected_labels = g7.get("fact_store"), g7.get("labels_sha256")
    for name, value in (("frozen-data fingerprint (fact_store)", expected_store),
                        ("labels fingerprint (labels_sha256)", expected_labels)):
        if not isinstance(value, str) or not _SHA256.match(value):
            problems.append(f"step 7's gate record has a missing or malformed {name}")
    if trusted is not None:            # decision 19 (a): the database row step 6's runner wrote (pg.efm.trust)
        expected_g6 = trusted.get("step6_merkle_root")
    else:
        g6_path = job_dir / "step6" / "gate.json"
        try:
            g6 = canonical.read(g6_path)
            expected_g6 = g6.get("merkle_root") if isinstance(g6, dict) else None
        except (OSError, ValueError):
            expected_g6 = None
    if not isinstance(expected_g6, str) or not _SHA256.match(expected_g6):
        problems.append("step 6's gate record is missing or has a malformed frozen-data fingerprint (merkle_root)")
    fingerprints: dict[str, Any] = {"step6_merkle_root": expected_g6, "step7_fact_store": expected_store,
                                    "step7_labels_sha256": expected_labels, "merkle_root_now": None,
                                    "labels_sha256_now": None, "files_changed": None}
    if problems:
        return None, problems, fingerprints
    try:
        inputs = load_inputs(job_dir, registry_dir)
        changed = verify(inputs.fact_store_dir)
    except Exception as e:  # missing or corrupt manifest, Parquet or labels: never guess, stop
        return None, [f"the locked data or labels cannot be read: {type(e).__name__}: {e}"], fingerprints
    root = inputs.manifest.get("merkle_root")
    fingerprints.update(merkle_root_now=root, labels_sha256_now=inputs.labels_sha256, files_changed=list(changed))
    if root != expected_g6:
        changed.append("the frozen data is not the version step 6 locked")
    if root != expected_store:
        changed.append("the frozen data is not the version step 7 labelled")
    if inputs.labels_sha256 != expected_labels:
        changed.append("the labels are not the ones step 7's gate passed")
    return inputs, changed, fingerprints


VERSION_SEAL = "version.json"


def _version_files(version_dir: Path) -> dict[str, str]:
    return {f.relative_to(version_dir).as_posix(): canonical.sha256_hex(f.read_bytes())
            for f in sorted(version_dir.rglob("*")) if f.is_file() and f.name != VERSION_SEAL}


def verify_version(version_dir: Path) -> list[str]:
    """Problems if a sealed model version was changed (a file edited, added or removed); empty if untouched."""
    seal = version_dir / VERSION_SEAL
    if not seal.exists():
        return ["the version has no seal"]
    sealed, now = canonical.read(seal)["files"], _version_files(version_dir)
    problems = [f"{n}: changed after the version was sealed" for n in sorted(set(sealed) & set(now)) if sealed[n] != now[n]]
    problems += [f"{n}: removed after the version was sealed" for n in sorted(set(sealed) - set(now))]
    problems += [f"{n}: added after the version was sealed" for n in sorted(set(now) - set(sealed))]
    return problems


def _model_content(efm: dict) -> str:
    """The model without its version number and hash: equal content means the same model (C-T06). The version also
    sits in every figure's source-reference path (`prov/v<n>/…`, step 4c), so those paths are compared without it."""
    body = {k: v for k, v in efm.items() if k not in ("efm_version", "efm_sha256")}
    own = f"prov/v{efm['efm_version']}/"
    body["metrics"] = [dict(m, provenance=dict(m["provenance"], locators_ref=m["provenance"]["locators_ref"]
                                               .replace(own, "prov/v*/", 1)))
                       if (m.get("provenance") or {}).get("locators_ref") else m for m in efm["metrics"]]
    return canonical.digest(body)


def _clear_current_run(out: Path) -> None:
    """Remove the previous run's working files; model versions (`efm/`) and their index are never touched."""
    out.mkdir(parents=True, exist_ok=True)
    for entry in out.iterdir():
        if entry.name in ("efm", "efm_versions.json"):
            continue
        shutil.rmtree(entry) if entry.is_dir() else entry.unlink()


def matching_questions(capped: list[str], *, max_candidates: int) -> list[dict[str, Any]]:
    """Owner decision 7 (2026-10-15): every payment the `max_candidates` limit cut off becomes a question (an
    exact match may be among the invoices left out; CONTRACT.md §4 v4). Nothing changes until a person answers."""
    return [{"question_id": f"Q8-{n:04d}", "kind": "gap", "origin": "matching", "origin_step": 8,
             "subject": f"record:{rid}", "blocks_gate": False, "money": None, "max_candidates": str(max_candidates),
             "text_tpl": ("This payment could not be compared with every open invoice of its customer, so the invoices "
                          "it pays may have been missed. Which invoices does it pay?"),
             "options": [{"id": "A", "label": "Leave it as it is for now", "effect_ref": None,
                          "effect_none_reason": "no_figure_yet"},
                         {"id": "B", "label": "A person checks which invoices it pays", "effect_ref": None,
                          "effect_none_reason": "no_figure_yet"}],
             "conservative_option": "A", "recommendation": None,
             "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}
            for n, rid in enumerate(sorted(capped), start=1)]


def _coverage_notes(job_dir: Path, inputs, periods: list[str]) -> dict:
    """The owner's decision on partial years (2026-10-23): notes from step 1's recorded coverage evidence only."""
    from pg.compute import coverage
    return coverage.model_notes(inputs, coverage.read_evidence(job_dir), periods)


def _label_questions(job_dir: Path) -> dict[str, str]:
    """Party key -> step 7's label question id (part 4.6c), from the locked step 7 output."""
    path = job_dir / "step7" / "questions.json"
    if not path.exists():
        return {}
    return {q["subject"].split(":", 1)[1]: q["question_id"] for q in canonical.read(path)
            if q.get("origin") == "label" and q["subject"].startswith("party:")}


def people_paid(inputs, labels: dict[str, dict], periods: list[str]) -> dict[str, dict[str, list[str]]]:
    """D-63 `show_names` (owner, 2026-10-27): per period and category, the people paid, chosen exactly as the
    registry table `individuals_by_category` chooses its rows (bank money out, `payee_kind = person`, not an own-account
    transfer, dated in the period). A bank line's direction follows contract §2.1: a statement line's signed amount,
    a bank book line's debit minus credit (a credit is money out)."""
    from pg.freeze.store import read_records
    people = {rid: lab for rid, lab in labels.items()
              if lab.get("payee_kind") == "person" and lab.get("category") != "own_transfer_out" and lab.get("party_key")}
    if not people:
        return {}
    lines = []
    for f in inputs.manifest["files"]:
        if f["doc_type"] not in ("bank_statement", "account_ledger"):
            continue
        for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"):
            if r["record_id"] not in people:
                continue
            signed = r["amount"] if f["doc_type"] == "bank_statement" else \
                (r.get("debit") or Decimal(0)) - (r.get("credit") or Decimal(0))
            if signed < 0:
                lines.append((r["date"], people[r["record_id"]]))
    out: dict[str, dict[str, list[str]]] = {}
    for p in periods:
        start, end = inputs.period_range(p)
        for d, lab in lines:
            if start <= d <= end:
                out.setdefault(p, {}).setdefault(lab["category"], set()).add(lab["party_key"])
    return {p: {c: sorted(ks) for c, ks in cats.items()} for p, cats in out.items()}


def customer_ledgers_for_x08(job_dir: Path, inputs, payload: dict, ledger_names: dict[str, str],
                             pk_by_name: dict[str, str]) -> list[dict[str, Any]]:
    """X-08 (owner, 2026-10-24): each locked customer ledger (class receivables) with its party key from step 7's names
    and the fiscal years whose first day its covered period, as step 1 recorded it (decision 7.2), includes."""
    from pg.compute import coverage
    evidence = coverage.read_evidence(job_dir)
    source = {f["file_id"]: f["source_sha256"] for f in inputs.manifest["files"]}
    fys = [p for p in inputs.table_periods if p != "ALL"]
    out = []
    for led in payload.get("ledgers", []):
        if led.get("account_class") != "receivables":
            continue
        span = evidence.get(source[led["file_id"]])
        out.append({"file_id": led["file_id"], "party_key": pk_by_name.get(ledger_names.get(led["file_id"], "")),
                    "side": led["side"], "covers_first_day": sorted(
                        fy for fy in fys if span is not None and span[0] <= inputs.period_range(fy)[0] <= span[1])})
    return out


def capped_questions(payload: dict, *, max_candidates: int) -> list[dict[str, Any]]:
    """The decision-7 questions of a payload: every capped payment except those sub-step 8a matched (pass 4,
    `accepted`; owner decision D7 (a)). A capped payment a later code pass matched keeps its question."""
    settled = {m["receipt_id"] for m in payload["matching"]["matches"] if m["pass"] == "accepted"}
    return matching_questions([r for r in payload["matching"].get("capped_receipts", []) if r not in settled],
                              max_candidates=max_candidates)


def run_step8(job_dir: Path, *, replay_dir: Path | None = None, registry_dir: Path | None = None,
              engine_sql_run: Callable[[Any], dict] | None = None,
              tester_source: Callable[[Verify, dict], dict] | None = None,
              trusted: dict | None = None) -> dict[str, Any]:
    """Step 8. The tester's work comes from `tester_source` (the queue) or, by default, the recorded answers in
    `replay_dir`. While the tester's work is not in, the model version, X-tests and evidence are written as usual
    and the result is `waiting_ai` (never passed). `trusted`: the fingerprints from the database (pg.efm.trust,
    decision 19 (a)), given when the job engine runs step 8; without it the console's gate files are read."""
    out = job_dir / "step8"
    _clear_current_run(out)
    if trusted is not None:
        if not (trusted.get("step7_fact_store") or trusted.get("step7_labels_sha256")):
            return _stop(out, "locked", ["step 7 has no passed gate in the database (stages lock in order, W6)"])
        g7 = {"status": "passed", "fact_store": trusted.get("step7_fact_store"),
              "labels_sha256": trusted.get("step7_labels_sha256")}
    else:
        g7_path = job_dir / "step7" / "gate.json"
        if not g7_path.exists():
            return _stop(out, "locked", ["step 7 has not run (stages lock in order, W6)"])
        try:
            g7 = canonical.read(g7_path)
        except ValueError as e:
            return _stop(out, "escalated", [f"step 7's gate record cannot be read: {e}"])
        if not isinstance(g7, dict) or g7.get("status") != "passed":
            return _stop(out, "locked", ["step 7 has not passed (stages lock in order, W6)"])

    inputs, problems, fingerprints = _checked_inputs(job_dir, g7, registry_dir, trusted)
    if problems:
        return _stop(out, "escalated", problems)
    # sub-step 8a's lists and a person's recorded choices (owner Q3b Decision 1: recorded and locked; audit fix 2):
    # the lists step 8 reads must be the ones code recorded when it wrote them
    from pg.compute.match_answers import EMPTY_LISTS, lists_fingerprint
    now = lists_fingerprint(job_dir)
    changed = ["the accepted or pinned match list changed after code recorded it "
               "(a person's choice changes only through a new answer)"]
    if trusted is not None:            # decision 19 (a): the fingerprint code recorded in the audit log
        from pg.efm.trust import lists_digest
        expected = trusted.get("lists_sha256")
        if (expected is None and now != EMPTY_LISTS) or (expected is not None and lists_digest(now).hex() != expected):
            return _stop(out, "escalated", changed)
    elif (job_dir / "step8a" / "lists_record.json").exists():
        rec = canonical.read(job_dir / "step8a" / "lists_record.json")
        if any(rec.get(k) != v for k, v in now.items()):
            return _stop(out, "escalated", changed)
    try:
        p1, provenance = engine_py.run_with_provenance(inputs)
    except Exception as e:  # engine 1 refused (e.g. a doc type it has no rule for) or crashed: a bug, never a retry
        p1, provenance = {"error": f"{type(e).__name__}: {e}"}, {}
    try:
        p2 = (engine_sql_run or _engine_sql())(inputs)
    except Exception as e:  # engine 2 missing or crashed: a bug, never a retry
        p2 = {"error": f"{type(e).__name__}: {e}"}
    canonical.write(out / "engine_py.json", p1)
    canonical.write(out / "engine_sql.json", p2)
    cmp = compare(p1, p2)
    canonical.write(out / "compare.json", cmp)
    refused = [f"engine {n} could not compute: {p['error']}" for n, p in (("1", p1), ("2", p2)) if "error" in p]
    if refused or not cmp["engines_equal"]:
        why = stop_reason(refused)
        result = {"gate": "G8", "status": "escalated", "passed": False,
                  "checks": {"engines_byte_equal": False},
                  "problems": refused or ["the two engines do not agree byte for byte"],
                  "why": why,
                  "difference_count": cmp.get("difference_count"),
                  "escalation": {"step": 8, "choices": ["report_bug"], "recommendation": None,
                                 "no_recommendation_text": "We don't have a recommendation for this one.",
                                 "text": " ".join(why)}}
        canonical.write(out / "gate.json", result)
        return result

    job = canonical.read(job_dir / "job.json")
    facts = json.loads((job_dir / "facts.json").read_text(encoding="utf-8"))
    st = settings(registry_dir)
    labels_reg = load_labels(registry_dir)
    fys = [p for p in inputs.table_periods if p != "ALL"]
    band = st["xtests"]["interest_band_us" if job["country"] == "US" else "interest_band_in"]
    # 04 §10.7 (owner 2026-10-26): the client's industry config, by its industry pack id (none: X-10 not measurable)
    industry, industry_ref = industry_config(job.get("industry_pack_id"), registry_dir)
    step7_ev = canonical.read(job_dir / "step7" / "evidence.json")
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    # owner decisions A2/A3: each trial balance's confirmed "as at" date, from the labels G7 vouched for ("" = not used)
    tb_files = {f["file_id"]: next((lab["as_at"] for lab in labels.values() if lab["file_id"] == f["file_id"]), "")
                for f in inputs.manifest["files"] if f["doc_type"] == "trial_balance"}
    # contract v31: each balance sheet's confirmed "as at" date, the same way (BS-BANK; "" = not used)
    bs_files = {f["file_id"]: next((lab["as_at"] for lab in labels.values() if lab["file_id"] == f["file_id"]), "")
                for f in inputs.manifest["files"] if f["doc_type"] == "balance_sheet"}
    banks = sorted((f["period_start"], f["period_end"]) for f in inputs.manifest["files"]
                   if f["doc_type"] == "bank_statement" and f["period_start"])
    overlap = any(b[0] <= a[1] for a, b in zip(banks, banks[1:]))
    # X-05 per ledger and X-12 (owner decisions 2026-10-17): ledgers by their printed name; a related party's ledger
    # is the one whose printed name matches an active related-party fact; its party key comes from step 7's names
    ledger_names = {f["file_id"]: normalise(f["controls"]["ledger_name"]["printed"], labels_reg)
                    for f in inputs.manifest["files"] if f["doc_type"] == "account_ledger"}
    related = {normalise(x["value"]["v"], labels_reg): x["value"]["v"] for x in facts
               if x["kind"] == "related_party" and x["status"] == "active"}
    names7 = canonical.read(job_dir / "step7" / "names.json") if (job_dir / "step7" / "names.json").exists() else []
    pk_by_name = {normalise(x["name_as_printed"], labels_reg): x["party_key"] for x in names7}
    related_ledgers = [{"file_id": fid, "party": related[n], "party_key": pk_by_name.get(n)}
                       for fid, n in sorted(ledger_names.items()) if n in related]
    # X-13 (owner decision 2026-10-22): the ledgers a person classed as a packing-credit loan, with the key their
    # printed name has on the bank lines
    pc_ledgers = [{"file_id": led["file_id"], "party_key": pk_by_name.get(ledger_names.get(led["file_id"], ""))}
                  for led in p1.get("ledgers", []) if led.get("account_class") == "packing_credit_loan"]
    customer_ledgers = customer_ledgers_for_x08(job_dir, inputs, p1, ledger_names, pk_by_name)
    xtests = run_xtests(p1, fiscal_years=fys, facts=facts, tolerance=D(st["cross_metric_tolerance"]),
                        interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
                        matched_share_floor=D(st["matching"]["question_below_matched_share"]),
                        operating={k for k, c in labels_reg.categories.items() if c.operating},
                        step7_x17=step7_ev["x17_hits"],
                        doc_types={f["doc_type"] for f in inputs.manifest["files"]},
                        tb_files=tb_files, bs_files=bs_files, x11_tolerance=D(st["xtests"]["x11_tolerance"]),
                        pl_files={fid: ms for fid, ms in inputs.pl_months.items()   # contract v30: used P&L files
                                  if any(lab["file_id"] == fid and lab.get("feeds", "yes") != "no"
                                         for lab in labels.values())},
                        ratio_bases={m.id: m.base for m in inputs.registry.metrics.values() if m.base},
                        period_range=inputs.period_range, bank_files_overlap=overlap,
                        ledger_names=ledger_names, related_ledgers=related_ledgers,
                        bank_sources=step7_ev.get("bank_sources", []), job_id=job["job_id"],
                        pc_ledgers=pc_ledgers, customer_ledgers=customer_ledgers,
                        physical_ranges=(industry or {}).get("physical_ranges"))
    payload_sha = cmp["engine_py_sha256"]
    # receipts whose warning-word question timed out (owner decision X4 (b)): their dates, from the locked records
    deferred_ids = {h["record_id"] for h in step7_ev["x17_hits"]
                    if h["kind"] == "receipt" and h.get("review_status") == "deferred_assumption"}
    deferred = {r["record_id"]: r["date"] for f in inputs.manifest["files"] if f["doc_type"] == "bank_statement"
                for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")
                if r["record_id"] in deferred_ids}
    # skipped matching questions (02 §9.2, Q-T02): the conservative option leaves the payment unmatched and the
    # figures it could change are assumptions, as for a timed-out receipt question (X4 (b))
    answers_rec = job_dir / "step9" / "answers_applied.json"
    if answers_rec.exists():
        deferred.update({rid: date.fromisoformat(d) for rid, d in canonical.read(answers_rec)["skipped_receipts"].items()})
    # receipts matched from an AI proposal no person confirmed (sub-step 8a; owner decision D10 (b)): their dates
    proposed_ids = {m["receipt_id"] for m in p1["matching"]["matches"] if m.get("source") == "proposal"}
    proposed = {r["record_id"]: r["date"] for f in inputs.manifest["files"]
                for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet")
                if r["record_id"] in proposed_ids} if proposed_ids else {}
    # ---- the model version (04 §10.4 rule 4): reuse an identical one, otherwise a new sealed N+1 ----
    index_path = out / "efm_versions.json"
    index = canonical.read(index_path) if index_path.exists() else []
    taken = [int(d.name[1:]) for d in (out / "efm").glob("v*") if d.is_dir() and d.name[1:].isdigit()]
    latest = index[-1] if index else None
    version = max(taken + [r["version"] for r in index], default=0) + 1
    efm = build_efm(version=version, job=job, payload=p1, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha=canonical.sha256_hex((job_dir / "facts.json").read_bytes()),
                    registry_sha=metric_registry_sha(registry_dir),
                    xtests=xtests, engine_payload_sha=payload_sha, period_range=inputs.period_range,
                    deferred_receipts=deferred, proposed_links=proposed,
                    coverage_notes=_coverage_notes(job_dir, inputs, p1["periods"]),
                    owner_formula=inputs.owner_formula, label_questions=_label_questions(job_dir),
                    facility_two_matches=inputs.facility_lines["two_matches"], industry_config=industry_ref,
                    loan_link_problems=inputs.loan_links["problems"],
                    # D-63 (05 Settings `named_individuals`; owner 2026-10-27): names only when the client approved
                    show_names=st["named_individuals"] == "show_names",
                    people_paid=people_paid(inputs, labels, p1["periods"])
                    if st["named_individuals"] == "show_names" else None)
    previous = out / "efm" / f"v{latest['version']}" if latest else None
    if previous is not None and (previous / "efm.json").exists() \
            and _model_content(canonical.read(previous / "efm.json")) == _model_content(efm):
        efm_dir, efm, version, new_version = previous, canonical.read(previous / "efm.json"), latest["version"], False
    else:
        efm_dir, new_version = out / "efm" / f"v{version}", True
        if efm_dir.exists():
            raise RuntimeError(f"{efm_dir} already exists; a model version is never written twice")
        canonical.write(efm_dir / "efm.json", efm)
        canonical.write(efm_dir / "engine_payload.json", p1)
        canonical.write(efm_dir / "provenance.json", {f"{k[0]}@{k[1]}": v for k, v in sorted(provenance.items()) if v})
        for rel, entries in prov_files(efm, provenance, labels, inputs.manifest).items():
            canonical.write(efm_dir / rel, entries)
        matched = {m["receipt_id"] for m in p1["matching"]["matches"]}
        write_record_tables(efm_dir, inputs.fact_store_dir, inputs.manifest, labels, matched)
        if inputs.accepted_matches:      # spec C7 #29 §7.1: the version keeps the accepted list it was built with
            canonical.write(efm_dir / "accepted_matches.json", canonical.read(job_dir / "step8a" / "accepted_matches.json"))
        canonical.write(efm_dir / VERSION_SEAL, {"version": version, "efm_sha256": efm["efm_sha256"],
                                                 "files": _version_files(efm_dir)})

    model_records = model_records_of(efm_dir, inputs.manifest, inputs.pl_months)
    efm_lookup = efm_with_provenance(efm, provenance)
    source = tester_source or replay_tester(json.loads((replay_dir / "compute_test.json").read_text(encoding="utf-8")))
    def sql_live() -> dict:
        """The tester's recompute runs the SQL path again, live, over the locked records on disk (audit fix A6)."""
        return (engine_sql_run or _engine_sql())(load_inputs(job_dir, registry_dir))

    from pg.efm.verify import model_controls, model_open_locator, model_period_range
    tester = _tester(job_dir, efm=efm_lookup, sql_live=sql_live, registry_raw=load_yaml("metrics.yaml", registry_dir),
                     model_records=model_records, source=source,
                     headline=st["compute_test"]["headline_metrics"], latest_fy=fys[-1],
                     lookups={"currency": efm.get("currency"), "controls": lambda: model_controls(inputs),
                              "open_locator": lambda fid, loc: model_open_locator(inputs, job_dir, fid, loc),
                              "period_range": lambda pid: model_period_range(inputs, pid)})

    evidence = {"inputs": fingerprints, "engines_equal": True, "engine_py_sha256": cmp["engine_py_sha256"],
                "engine_sql_sha256": cmp["engine_sql_sha256"], "xtests": xtests, "tester": tester,
                "efm_version": version, "new_version": new_version, "efm_sha256": efm["efm_sha256"],
                "efm_version_problems": verify_version(efm_dir),
                "efm_hash_ok": efm_hash_ok(canonical.read(efm_dir / "efm.json")) and not verify_version(efm_dir)}
    gate = gate8(evidence)
    status = "waiting_ai" if tester.get("pending") else ("passed" if gate["passed"] else "escalated")
    result = {"gate": "G8", "status": status, **gate,
              "efm_version": version, "new_version": new_version, "efm_sha256": efm["efm_sha256"]}
    if status == "escalated":
        result["escalation"] = {"step": 8, "choices": ["report_bug"], "recommendation": None,
                                "no_recommendation_text": "We don't have a recommendation for this one."}
    if new_version:   # append-only index (02 §5.4 `efm_versions`); earlier rows are never rewritten
        index.append({"version": version, "supersedes": latest["version"] if latest else None,
                      "sha256": efm["efm_sha256"], "engine_py_sha": cmp["engine_py_sha256"],
                      "engine_sql_sha": cmp["engine_sql_sha256"], "engines_equal": True,
                      "xtests_passed": gate["checks"]["all_blocking_xtests_pass"],
                      "registry_sha": efm["built_from"]["registry"], "fact_store_id": efm["built_from"]["fact_store"],
                      "built_on": date.today().isoformat()})
        canonical.write(index_path, index)
    # question checks, plus a blocking X-11 above the allowed difference (owner decision A3: it also becomes a question)
    canonical.write(out / "xtest_questions.json", [x for x in xtests if x["result"] == "question" or "question" in x])
    canonical.write(out / "matching_questions.json",
                    capped_questions(p1, max_candidates=int(st["matching"]["max_candidates"])))
    # owner decision A3: a revenue difference inside the allowed share is shown with its amount, never hidden
    within = [{"kind": "x11_difference_within_tolerance", "period": x["period"], "difference": x["detail"]["difference"],
               "difference_share": x["detail"]["difference_share"], "allowed_share": x["detail"]["allowed_share"],
               "text": ("The sales register and the " + ("profit and loss" if "pl_income" in x["detail"] else
                                                          "trial balance") +
                        " differ on revenue by this amount, inside the allowed difference.")}
              for x in xtests if x["id"] == "X-11" and x["result"] == "pass" and x["detail"].get("difference")
              and D(x["detail"]["difference"]) != 0]
    # owner decision E: every year a named person chose to go ahead without bank records is on the sign-off list
    no_bank = sorted({y for x in xtests if x["detail"].get("go_ahead_facts")
                      for y in x["detail"]["years_without_bank_records"]})
    gaps = [{"kind": "no_bank_records_go_ahead", "period": y,
             "text": "No bank records cover this fiscal year. A named person chose to go ahead without them; the "
                     "year's bank figures are not measurable."} for y in no_bank]
    canonical.write(out / "signoff_items.json",
                    [{"kind": "metric_name_flagged_by_tester", **f} for f in tester["definition_flags"]] + within + gaps)
    canonical.write(out / "evidence.json", evidence)
    canonical.write(out / "gate.json", result)
    return result
