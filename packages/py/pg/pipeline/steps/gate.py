"""Step 5: prove the reading (04 §3 step 5, §4; code in pg.checks.extraction_gate).

Per file, four layers: (a) code checks on each reading (footing, balances, dates, provenance ...), (b) reading A
equals reading B, (c) A equals the twin file's reading when two versions were sent, (d) an independent tester checks
the values against the original. The file's trust label is worked out by code from what passed (04 §7.2).
Here the tester is a stand-in (pg.pipeline.standins.STEP5_TESTER).
"""

from __future__ import annotations

from pg.checks import extraction_gate
from pg.pipeline import standins
from pg.pipeline.result import FAILED, PASSED, StepResult
from pg.pipeline.runs import Run
from pg.pipeline.steps.common import count, rel, spc_job

KEY, NUMBER, NAME = "gate", "5", "Prove the reading"
LABELS = {  # U5: trust in words
    "FULLY_CHECKED": "✓ Fully checked: two sources agree",
    "CHECKED_ONE_SOURCE": "✓ Checked: one source",
    "NEEDS_A_LOOK": "! Needs a look",
    "COULDNT_VERIFY": "✕ Couldn't verify",
    "EXCLUDED": "Left out by a person",
    "NOT_SUPPORTED": "Can't read scans yet",
}
LAYER_WORDS = {"pass": "pass", "fail": "FAIL", "not_run": "not run", "waiting": "waiting", "needs_a_look": "needs a look",
               "n/a_single_format": "one version only"}


def run(run: Run) -> StepResult:
    res = StepResult(KEY, NUMBER, NAME)
    job = spc_job(run)
    rows, failing_rows, used_standin = [], [], False
    for f in job["files"]:
        report = extraction_gate.check_file(job, f)
        if report["layers"]["d"]["result"] == "waiting":
            report = standins.run_step5_tester(job, f) or report
            used_standin = True
        layers = report["layers"]
        rows.append([f["name"], *(LAYER_WORDS.get(_result(layers[k]), _result(layers[k])) for k in "abcd"),
                     count(layers["d"].get("values_checked", 0)), LABELS.get(report["confidence"]["level"]),
                     report["confidence"].get("why", "")])
        for side in ("reader_a", "reader_b"):
            for c in layers["a"][side].get("checks", []):
                if c["passed"] is False:
                    failing_rows.append([f["name"], side.replace("_", " "), c["check_id"], c["name"],
                                         str(c["evidence"])[:300]])
        for layer in ("b", "c"):
            for d in layers[layer].get("differences", []):
                failing_rows.append([f["name"], f"layer {layer}", d.get("diff_id", ""), d.get("kind", "difference"),
                                     str({k: d.get(k) for k in ("field", "record_a", "record_b", "a", "b")})[:300]])
        for finding in layers["d"].get("findings", []):
            failing_rows.append([f["name"], "layer d", finding.get("value_id", ""), finding.get("status", ""),
                                 finding.get("why", "")])
        folder = run.readings_root / run.id / f["id"]
        res.file(f"{f['name']}: gate report", rel(run, folder / "gate.json"))
        if (folder / "tester.json").exists():
            res.file(f"{f['name']}: tester's answer", rel(run, folder / "tester.json"))
    status = extraction_gate.run(job)
    res.table("Each file, layer by layer", ["File", "(a) code checks", "(b) A = B", "(c) twin file", "(d) tester",
                                            "Values the tester checked", "Trust", "Why"], rows)
    if failing_rows:
        res.table("What did not pass", ["File", "Where", "Id", "Check", "Detail"], failing_rows)
    links = job.get("reports", {}).get(5, {}).get("job_checks", {})
    if links:
        res.fact("Checks across files", f"{links.get('differences', 0)} difference(s)")
    res.check("every_file_proved", status == "passed",
              "Every file passed all four layers, or a person left it out or marked it unproven.")
    if used_standin:
        res.stand_ins.append(standins.STEP5_TESTER)
    res.status = PASSED if status == "passed" else FAILED
    res.summary = ("Every file's reading is proved." if res.status == PASSED
                   else "At least one file's reading is not proved yet: see what did not pass.")
    if res.status != PASSED:
        names = sorted({row[0] for row in failing_rows})
        res.problems.append(f"not proved yet: {', '.join(names)}" if names else "a file did not pass step 5")
    return res


REVIEWER = "Pipeline reviewer (synthetic)"


def decide(run: Run, file_name: str, choice: str) -> str:
    """A person's decision on an escalated file (send_back, exclude_file, mark_unproven), through the gate's own
    action. The gate refuses it while the file still has tries left. Returns what was done, in plain words."""
    job = spc_job(run)
    f = next((f for f in job["files"] if f["name"] == file_name), None)
    if f is None:
        raise ValueError(f"no file {file_name!r} in run {run.id}: {', '.join(f['name'] for f in job['files'])}")
    report = extraction_gate.decide(job, f, {"file_choice": choice, "by": REVIEWER, "note": "pipeline decide"})
    return f"{file_name}: {choice} recorded by {REVIEWER}; trust now: {LABELS.get(report['confidence']['level'])}"


def _result(layer) -> str:
    return layer["result"] if isinstance(layer, dict) else layer
