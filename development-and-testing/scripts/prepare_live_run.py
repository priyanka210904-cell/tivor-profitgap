"""Live run of the Prepare phase (Tasks 1-3) on the supplied locked-model fixture, through the real entry point
pg.analysis.prepare.run_prepare, against the database in DATABASE_URL. Synthetic data only.

    python development-and-testing/scripts/prepare_live_run.py                         # both runs, transcript + JSON in build/reports/
    python development-and-testing/scripts/prepare_live_run.py --keep                  # keep the synthetic jobs for inspection

One synthetic job, three steps: (1) run the phase with the repository as it is: no registry/metrics.yaml, so the
gate says REVIEW and nothing downstream runs; (2) review: a Reviewer who is not the job owner confirms the model's
figure ids (pg.analysis.input_gate.confirm_metric_ids); (3) run the phase again: the gate passes and Tasks 2-3 run.
Nothing here calculates a metric or a comparison: it loads the fixture
(development-and-testing/tests/analysis/locked_model_loader.py: manifest check, Tivor's records as steps 6-9 would leave them), calls
run_prepare, and prints what came back next to an independent hand calculation.
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages" / "py")]
os.environ.setdefault("FILES_DIR", str(Path(tempfile.mkdtemp(prefix="prepare-live-")) / "files"))
os.environ.setdefault("DATABASE_URL", "postgresql://tivor:tivor@localhost:5432/tivor")
import logging  # noqa: E402

logging.disable(logging.INFO)

from pg.analysis.input_gate import confirm_metric_ids  # noqa: E402
from pg.analysis.prepare import run_prepare  # noqa: E402
from pg.db.connect import connect  # noqa: E402
from tests.analysis import locked_model_loader as lml  # noqa: E402
from tests.analysis.conftest import remove_world  # noqa: E402

OUT_DIR = ROOT / "build" / "reports" / "prepare-live-run"
LOG = io.StringIO()
SHOWN = ["revenue_growth_pct", "gross_profit", "gross_margin_pct", "cogs_pct_of_revenue", "ebitda", "ebitda_margin_pct",
         "ebit", "ebit_margin_pct", "profit_before_tax", "interest_coverage_ebit", "pat", "pat_margin_pct",
         "interest_cover", "operating_margin"]


def say(text: str = "") -> None:
    print(text)
    LOG.write(text + "\n")


def table(headers, rows, widths) -> None:
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    say(fmt.format(*headers))
    say(fmt.format(*["-" * w for w in widths]))
    for r in rows:
        say(fmt.format(*[("" if v is None else str(v))[:w] for v, w in zip(r, widths)]))


def hand(fx: lml.Fixture) -> dict[str, dict[str, str]]:
    """Independent check: every shown metric from the fixture's base figures, exact fractions."""
    out = {}
    for row in fx.data["financial_data"]:
        p = lml.tivor_period(row["fiscal_year"])[0]
        v = {k: Fraction(row[k]) for k in ("revenue", "cogs", "employee_cost", "other_operating_expenses",
                                           "depreciation_amortization", "interest_expense", "tax_expense")}
        gp = v["revenue"] - v["cogs"]
        ebitda = gp - v["employee_cost"] - v["other_operating_expenses"]
        ebit = ebitda - v["depreciation_amortization"]
        pbt = ebit - v["interest_expense"]
        pat = pbt - v["tax_expense"]
        r = v["revenue"]
        out[p] = {"gross_profit": lml.money(gp), "ebitda": lml.money(ebitda), "ebit": lml.money(ebit),
                  "profit_before_tax": lml.money(pbt), "pat": lml.money(pat),
                  "gross_margin_pct": lml.frac10(gp / r), "cogs_pct_of_revenue": lml.frac10(v["cogs"] / r),
                  "ebitda_margin_pct": lml.frac10(ebitda / r), "ebit_margin_pct": lml.frac10(ebit / r),
                  "pat_margin_pct": lml.frac10(pat / r),
                  "interest_coverage_ebit": lml.frac10(ebit / v["interest_expense"])}
    periods = list(out)
    revs = {lml.tivor_period(r["fiscal_year"])[0]: Fraction(r["revenue"]) for r in fx.data["financial_data"]}
    for prev, cur in zip(periods, periods[1:]):
        out[cur]["revenue_growth_pct"] = lml.frac10((revs[cur] - revs[prev]) / revs[prev])
    return out


def banner(label: str) -> None:
    say()
    say("=" * 110)
    say(label)
    say("=" * 110)


def run(label: str, fx: lml.Fixture, w) -> dict:
    banner(label)
    started = datetime.now(timezone.utc)
    result = run_prepare(w.job_id, 1)
    d = result.to_dict()
    g = d["task1_gate"]
    say()
    say(f"TASK 1  gate decision: {g.get('status')}   checks passed {g.get('checks_passed')} of {g.get('checks_total')}"
        f"   gate_result_id {g.get('gate_result_id')}")
    for c in g.get("not_passed", []):
        if c["status"] != "not_run":
            say(f"  {c['check_id']} {c['status']} {c['reason_code']}: {c['explanation']}")
    if result.error:
        say(f"  STOPPED at {result.error['stage']}: {result.error['reason']} - {result.error['message']}")
        say(f"  what to do: {result.error['fix']}")
        say(f"  metric runs stored for this job: 0; comparison: none (downstream did not run)")
    if result.metrics:
        h = hand(fx)
        periods = [p for p in h]
        say()
        say(f"TASK 2  run {result.metrics.run_id}   counts {d['task2_metrics']['counts']}")
        rows, checks = [], 0
        for mid in SHOWN:
            cells = [mid]
            for p in periods:
                r = next(x for x in result.metrics.results if x.metric_id == mid and x.period == p)
                if r.calculation_status == "calculated":
                    ok = h[p].get(mid) == r.value
                    checks += ok
                    cells.append(f"{r.display_text} {'✓' if ok else '✕ ' + str(h[p].get(mid))}")
                else:
                    cells.append(f"– {r.reason_code}")
            rows.append(cells)
        table(["metric", *periods], rows, [24, 26, 26, 26])
        say(f"  independent hand calculation agrees on {checks} calculated values (✓); ✕ would mark a difference")
    if result.comparison:
        say()
        c = result.comparison
        say(f"TASK 3  periods {[p.period for p in c.periods]}   three full years: {c.three_year_complete}")
        rows = []
        for r in c.rows:
            if r.status != "calculated":
                continue
            change = r.display.get("pct_change") or r.display.get("points_change") or r.display.get("absolute_change")
            rows.append([r.metric_id, f"{r.previous_period} -> {r.current_period}", r.display.get("previous"),
                         r.display.get("current"), change])
        table(["metric", "years", "before", "after", "change"], rows, [24, 20, 16, 16, 28])
        missing = sorted({r.metric_id for r in c.rows if r.status == "missing"})
        say(f"  not compared (missing in Task 2 or the model): {', '.join(missing) or 'none'}")
    say()
    say(f"OUTCOME: {result.outcome}")
    return {"label": label, "started_at": started.isoformat(), "job_code": w.job_code, "prepare": d}


def main() -> int:
    keep = "--keep" in sys.argv
    say("TIVOR PREPARE PHASE - LIVE RUN (synthetic fixture; not company data)")
    fx = lml.read_fixture()
    with connect() as conn:
        pg = conn.execute("SHOW server_version").fetchone()[0]
    say(f"Fixture {lml.FIXTURE.name}: SHA-256 {fx.sha256} matches {lml.MANIFEST.name}")
    say(f"Model {fx.meta['model_id']} version {fx.meta['model_version']}; years {fx.meta['fiscal_years']}; "
        f"currency {fx.meta['currency']} ({fx.meta['scale']}); Postgres {pg}")
    say(f"Not mapped to a Prepare metric: {', '.join(lml.NOT_MAPPED)}")
    with connect() as conn:
        loaded = lml.load(conn, fx)
    w = loaded.world
    say(f"Synthetic job {w.job_code} ({w.job_id}); locked model version 1, fingerprint {w.sha[:16]}...")
    for n in loaded.notes:
        say(f"  loader: {n}")
    try:
        runs = [run("STEP 1 - first run, the repository as it is (no registry/metrics.yaml)", fx, w)]

        banner("STEP 2 - review: a Reviewer (not the job owner) confirms the model's figure ids")
        with connect() as conn:
            review = confirm_metric_ids(conn, w.job_id, 1, w.reviewer_id, via="web")
        say(f"Confirmed {len(review['metric_ids'])} figure ids of version {review['efm_version']}: "
            f"{', '.join(review['metric_ids'])}")
        say(f"Recorded as human decision {review['decision_id']} and audit row {review['audit_seq']} "
            "(by the synthetic Reviewer; the web and panel controls for this are not built yet)")

        runs.append(run("STEP 3 - run again after the review", fx, w))
    finally:
        if not keep:
            with connect() as conn:
                remove_world(conn, w)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "transcript.txt").write_text(LOG.getvalue(), encoding="utf-8")
    (OUT_DIR / "result.json").write_text(json.dumps({"fixture_sha256": fx.sha256, "job_code": w.job_code,
                                                     "loader_notes": loaded.notes, "review": review, "runs": runs},
                                                    indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT_DIR / 'transcript.txt'} and {OUT_DIR / 'result.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
