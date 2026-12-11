"""Item 7.2: `three_year_result` (04 §12: "Σ of each year's pl_after_interest; partial year excluded and said so") and
the owner's decision on partial years (2026-10-23, `build/DECISIONS.md`): a year is partial when the recorded covered
period of the relevant files does not reach from its first day to its last; every affected figure carries a coverage
note; missing periods are never zero; coverage comes only from step 1's recorded evidence (option B), never from the
records' own dates. Contract v12 (`sum_full_years`), both engines.

The Indian sample's bank-statement version (development-and-testing/tests/steps78/ledger_fixture.py): a bank statement F1 and a sales
register F2, dated 1 Apr 2023 to 30 Jun 2026 (FY23-24 to FY25-26 and Q1 of FY26-27). Expected values come from the
sample's answer key (its generator's revenue, operating spend and interest per year; 04 §12: pl_after_interest =
revenue_invoiced − operating_spend − interest_cost), never from an engine.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import ledger_fixture as LF
from pg.compute import coverage
from pg.efm.step8 import run_step8
from test_purchase_rows import _both, _job

KEY = LF.read(LF.SAMPLE / "key.json")["metrics"]
SPAN = (date(2023, 4, 1), date(2026, 6, 30))


def _pl(fy: str) -> Decimal:
    k = KEY[fy]
    return Decimal(k["revenue_invoiced"]) - Decimal(k["operating_spend"]) - Decimal(k["interest_cost"])


def _record(job_dir, spans: dict[str, tuple[date | None, date | None]]) -> None:
    """Step 1's recorded covered period per file, as the job engine writes it from `files` (by original fingerprint)."""
    manifest = LF.read(sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1] / "manifest.json")
    sha = {f["file_id"]: f["source_sha256"] for f in manifest["files"]}
    coverage.write_evidence(job_dir, [(sha[fid], a, b) for fid, (a, b) in spans.items()])


def _m(payload, mid, period):
    return next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)


def _efm(job_dir, tmp_path):
    r8 = run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")
    assert r8["status"] == "passed", r8.get("problems")
    return LF.read(sorted((job_dir / "step8" / "efm").glob("v*"), key=lambda p: int(p.name[1:]))[-1] / "efm.json")


def _fig(efm, mid, period):
    return next(m for m in efm["metrics"] if m["id"] == mid and m["period"] == period)


def test_with_no_recorded_coverage_no_year_counts_as_complete(tmp_path) -> None:
    """Option B: step 1 is not built, so nothing is recorded; the records' own dates (which span three full years)
    never make a year complete (decision point 4)."""
    jd = _job(tmp_path, [])
    p = _both(jd)
    assert (_m(p, "three_year_result", "ALL")["value"], _m(p, "three_year_result", "ALL")["reason"]) == \
        (None, "no_full_year")
    efm = _efm(jd, tmp_path)
    fig = _fig(efm, "revenue_invoiced", "FY24-25")
    assert fig["value"] is not None                                         # the figure stays (owner, 2026-10-23)
    assert fig["coverage_note"] == ("FY 2024-25: the period these files cover is not recorded yet; this is not proven "
                                    "to be a full-year total.")
    assert "coverage_note" not in _fig(efm, "revenue_invoiced", "FY24-25Q2")   # a quarter claims no full year
    assert {"kind": "coverage", "text": fig["coverage_note"]} in efm["caveats"]


def test_the_combined_result_sums_the_full_years_and_names_the_partial_one(tmp_path) -> None:
    jd = _job(tmp_path, [])
    _record(jd, {"F1": SPAN, "F2": SPAN})
    p = _both(jd)
    total = _m(p, "three_year_result", "ALL")
    assert Decimal(total["value"]) == _pl("FY23-24") + _pl("FY24-25") + _pl("FY25-26")   # FY26-27 left out
    efm = _efm(jd, tmp_path)
    assert _fig(efm, "three_year_result", "ALL")["coverage_note"] == \
        "Full years only: FY 2026-27 left out, because the files are not proven to cover the whole year."
    partial = _fig(efm, "revenue_invoiced", "FY26-27")
    assert partial["value"] is not None and partial["coverage_note"] == \
        "FY 2026-27: the files cover 1 Apr 2026 to 30 Jun 2026 only; this is not a full-year total."
    assert "coverage_note" not in _fig(efm, "revenue_invoiced", "FY24-25")        # a full year: no note
    assert "FY 2026-27" in _fig(efm, "revenue_invoiced", "ALL")["coverage_note"]


def test_a_gap_in_one_needed_file_makes_the_year_partial(tmp_path) -> None:
    """The sales register is recorded as covering only up to 28 Feb 2025: FY24-25 is partial for every figure that
    needs it (revenue, P/L after interest), but not for bank-only figures."""
    jd = _job(tmp_path, [])
    _record(jd, {"F1": SPAN, "F2": (date(2023, 4, 1), date(2025, 2, 28))})
    p = _both(jd)
    assert Decimal(_m(p, "three_year_result", "ALL")["value"]) == _pl("FY23-24")
    efm = _efm(jd, tmp_path)
    assert _fig(efm, "revenue_invoiced", "FY24-25")["coverage_note"] == \
        "FY 2024-25: the files cover 1 Apr 2024 to 28 Feb 2025 only; this is not a full-year total."
    assert "coverage_note" not in _fig(efm, "money_in", "FY24-25")              # bank figures: the bank is complete
    assert _fig(efm, "three_year_result", "ALL")["coverage_note"] == ("Full years only: FY 2024-25, FY 2025-26, "
                                                                      "FY 2026-27 left out, because the files are not "
                                                                      "proven to cover the whole year.")


def test_a_file_whose_period_is_not_recorded_proves_nothing(tmp_path) -> None:
    jd = _job(tmp_path, [])
    _record(jd, {"F1": SPAN, "F2": (None, None)})
    assert _m(_both(jd), "three_year_result", "ALL")["reason"] == "no_full_year"


def test_the_combined_result_exists_only_for_all_years_combined(tmp_path) -> None:
    jd = _job(tmp_path, [])
    _record(jd, {"F1": SPAN, "F2": SPAN})
    m = _m(_both(jd), "three_year_result", "FY24-25")
    assert (m["value"], m["reason"]) == (None, "combined_period_only")
