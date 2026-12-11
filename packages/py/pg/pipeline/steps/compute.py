"""Step 8: compute every figure twice and lock the model (04 §3 step 8, §10; code in pg.efm.step8).

Two independent engines (Python and DuckDB SQL) work out every registered figure from the locked data and the labels;
their outputs must be byte-equal. The cross-checks (X-tests) run, invoices are matched to receipts (sub-step 8a's
input), a separate AI tester re-computes the headline figures through the verify API, and the model is sealed with its
own fingerprint (efm.json). Here the tester is the sample's recorded answer; its queries really run.
"""

from __future__ import annotations

from decimal import Decimal

from pg.compute.registry import load_metrics
from pg.core.format import fmt
from pg.core.registry import settings
from pg.efm.step8 import run_step8
from pg.pipeline import standins
from pg.pipeline.result import BLOCKED, FAILED, PASSED, StepResult
from pg.pipeline.runs import Run
from pg.pipeline.steps.common import count, read_json, rel

KEY, NUMBER, NAME = "compute", "8", "Compute twice"
CHECK_TEXT = {
    "inputs_unchanged": "The locked numbers and the labels are exactly the ones checked before.",
    "engines_byte_equal": "Both separate calculations give exactly the same result.",
    "x01_categories_equal_money_out": "Money out, added up by category, equals the total money out.",
    "x04_sources_equal_uses": "Where the money came from equals where it went.",
    "x05_closing_equals_next_opening": "Each year's closing cash equals the next year's opening cash.",
    "all_blocking_xtests_pass": "Every check that must pass did pass.",
    "tester_submission_accepted": "A separate check, done a different way, was complete and valid.",
    "tester_recomputations_match": "That separate check worked out the headline figures again and got the same.",
    "efm_hash_written": "The model is sealed and fingerprinted, so any later change would show.",
}
TRUST = {"verified": "✓ Fully checked", "single_source": "✓ Checked: one source", "derived": "✓ Worked out",
         "assumption": "! Assumption", "not_measurable": "Not measurable"}


def run(run: Run) -> StepResult:
    res = StepResult(KEY, NUMBER, NAME)
    replay = standins.replay_dir(run.sample_dir)
    if replay is None:
        res.status, res.summary = BLOCKED, standins.NO_AI
        res.problems.append(standins.NO_AI)
        return res
    result = run_step8(run.job_dir, replay_dir=replay)
    res.stand_ins.append(standins.STEP8_TESTER)
    for check_id, ok in (result.get("checks") or {}).items():
        res.check(check_id, bool(ok), CHECK_TEXT.get(check_id, check_id.replace("_", " ")))
    res.status = PASSED if result.get("status") == "passed" else FAILED
    res.problems += [str(p) for p in result.get("problems", [])]
    out = run.job_dir / "step8"
    if (out / "gate.json").exists():
        res.file("Gate G8", rel(run, out / "gate.json"))
    if res.status == PASSED:
        _show_model(run, res, out, read_json(out / "gate.json")["efm_version"])
    res.summary = ("Every figure was worked out twice, separately; both results agree to the cent and the model is "
                   "sealed." if res.status == PASSED else "Computing stopped: " + "; ".join(res.problems[:3]))
    return res


def _show_model(run: Run, res: StepResult, out, version) -> None:
    efm_path = out / "efm" / f"v{version}" / "efm.json"
    efm, reg = read_json(efm_path), load_metrics()
    currency = efm["currency"]
    res.fact("Model version", version)
    res.fact("Model fingerprint", efm["efm_sha256"][:16] + "…")
    res.fact("Both engines agree", "yes" if read_json(out / "compare.json").get("engines_equal") else "NO")
    res.fact("Figures in the model", count(len(efm["metrics"])))
    figs = {(m["id"], m["period"]): m for m in efm["metrics"]}
    periods = [p for p in efm["periods"] if "Q" not in p] + ["ALL"]
    rows = []
    for mid in settings()["compute_test"]["headline_metrics"]:
        md = reg.metrics[mid].raw
        row = [md.get("display_name", mid)]
        for p in periods:
            m = figs.get((mid, p))
            row.append(_cell(m, md, currency) if m else "")
        rows.append(row)
    res.table("Headline figures", ["Figure"] + periods, rows,
              note="Every figure comes from the sealed model; the trust word is shown after it.")
    by_status: dict[str, int] = {}
    for m in efm["metrics"]:
        by_status[m["status"]] = by_status.get(m["status"], 0) + 1
    res.table("Figures by trust", ["Trust", "Figures"], [[TRUST.get(k, k), count(v)] for k, v in sorted(by_status.items())])
    matching = efm.get("tables", {}).get("matching")
    if matching:
        res.table("Invoices matched to receipts (sub-step 8a's input)", ["What", "Count"], [
            ["Matched", count(matching["matches"])],
            ["Exact", count(matching["by_pass"]["exact"])],
            ["Within tolerance", count(matching["by_pass"]["tolerance"])],
            ["Part payments", count(matching["by_pass"]["partial"])],
            ["Receipts not matched", count(len(matching["unmatched_receipts"]))],
            ["Invoices still open", count(matching["open_invoices"])]])
    res.file("The sealed model (efm.json)", rel(run, efm_path))
    res.file("Engine comparison", rel(run, out / "compare.json"))
    for name, label in (("xtest_questions.json", "Questions the checks raised"),
                        ("matching_questions.json", "Matching questions"),
                        ("compute_test_submission.json", "The separate check's answer")):
        if (out / name).exists():
            res.file(label, rel(run, out / name))


def _cell(m: dict, md: dict, currency: str) -> str:
    if m["status"] == "not_measurable":
        return "Not measurable"
    kw = {}
    if md["display"] == "pct":
        kw = {"precision": int(md.get("display_precision", 1)), "sign": bool(md.get("display_sign", False))}
    return f"{fmt(Decimal(m['value']), md['display'], currency=currency, **kw)} ({TRUST.get(m['status'], m['status'])})"
