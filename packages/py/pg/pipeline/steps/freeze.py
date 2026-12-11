"""Step 6: lock the data (04 §3 step 6; code in pg.freeze.step6, hand-off in pg.freeze.handoff).

Reader A's reading of every file that step 5 proved is written to a fact store (Parquet, exact decimals), each file
fingerprinted and all of them together under one Merkle root. A tester then traces 20 locked records back to the
original files (here the code tracer pg.freeze.trace.standin_tester; gate G6 checks what it found by code).
Files step 5 did not prove are never locked; they are listed here with the reason.
"""

from __future__ import annotations

import json
import shutil

from pg.freeze.handoff import TRUST, for_freeze
from pg.freeze.step6 import run_step6
from pg.pipeline.result import FAILED, PASSED, StepResult
from pg.pipeline.runs import Run
from pg.pipeline.steps.common import count, read_json, rel

KEY, NUMBER, NAME = "freeze", "6", "Lock the data"
TRACE_STANDIN = ("Step 6 tester: stand-in. Code searched the original files for each sampled record's date, amount and "
                 "reference; gate G6 then checked every one at its locked place.")


def prepare_job_dir(run: Run) -> None:
    """The job folder steps 6 to 8 work in: job.json, facts.json and the original files by name."""
    jd = run.job_dir
    (jd / "files").mkdir(parents=True, exist_ok=True)
    (jd / "job.json").write_text(json.dumps(run.job, indent=1), encoding="utf-8")
    facts = run.sample_dir / "facts.json" if run.sample_dir else None
    (jd / "facts.json").write_text(facts.read_text(encoding="utf-8") if facts and facts.is_file() else "[]",
                                   encoding="utf-8")
    for f in run.files:
        shutil.copyfile(run.file_path(f), jd / "files" / f["name"])


def run(run: Run) -> StepResult:
    res = StepResult(KEY, NUMBER, NAME)
    prepare_job_dir(run)
    extractions, trust, originals, left_out = [], {}, {}, []
    for f in run.files:
        folder = run.readings_root / run.id / f["id"]
        gate = read_json(folder / "gate.json") if (folder / "gate.json").exists() else None
        level = (gate or {}).get("confidence", {}).get("level")
        if level not in TRUST:
            left_out.append([f["name"], level or "not checked", (gate or {}).get("confidence", {}).get("why", "")])
            continue
        ext = read_json(folder / "extraction_a.json")
        inv = read_json(folder / "inventory_a.json") if (folder / "inventory_a.json").exists() else None
        extractions.append(for_freeze(ext, inv))
        trust[f["id"]] = TRUST[level]
        originals[f["id"]] = run.job_dir / "files" / f["name"]
    if left_out:
        res.table("Files not locked", ["File", "Step 5 label", "Why"], left_out)
    if not extractions:
        res.status, res.summary = FAILED, "No file passed step 5, so there is nothing to lock."
        res.problems.append("no proved file")
        return res
    result = run_step6(run.job_dir, job=run.job, extractions=extractions, trust=trust, originals=originals)
    out = run.job_dir / "step6"
    version = result.get("version")
    res.stand_ins.append(TRACE_STANDIN)
    res.check("G6", bool(result.get("passed")), "Every sampled record was found in its original file at its locked "
              "place, and each file's printed totals equal the locked totals.")
    res.fact("Version", version)
    if result.get("merkle_root"):
        res.fact("Fingerprint of all locked files (Merkle root)", str(result["merkle_root"])[:16] + "…")
    records = {e["file_id"]: len(e["records"]) for e in extractions}
    manifest_path = out / "fact_store" / f"v{version}" / "manifest.json"
    if manifest_path.exists():
        manifest = read_json(manifest_path)
        res.table("Locked files", ["File", "Document", "Records", "From", "To", "Trust", "Fingerprint"],
                  [[f["doc"], f["doc_type"], count(records.get(f["file_id"], 0)), f.get("period_start"),
                    f.get("period_end"), f.get("trust"), f["sha256"][:12]] for f in manifest["files"]])
        res.file("Fact store manifest", rel(run, manifest_path))
    submission_path = out / f"trace_submission_v{version}.json"
    if submission_path.exists():
        traced = read_json(submission_path).get("traced", [])
        res.table("Records traced back to the original files", ["Record", "Result", "Where"],
                  [[t["record_id"], "found" if t.get("locator") else "NOT found",
                    f"line {t['locator']['line']}" if t.get("locator") else ""] for t in traced])
        res.file("Trace: what the tester found", rel(run, submission_path))
    res.file("Gate G6", rel(run, out / "gate.json"))
    res.status = PASSED if result.get("status") == "passed" else FAILED
    res.problems += [str(p) for p in result.get("problems", [])]
    res.summary = (f"{len(extractions)} file(s) locked and fingerprinted; every sampled record was found in its "
                   "original." if res.status == PASSED else "Locking stopped: " + "; ".join(res.problems[:3]))
    return res
