"""Contract v31 end to end on the 8 golden files, with the balance sheet dated by a person at step 7 (owner decision
A2 (c), as a trial balance) and its lines classed by person-recorded classification facts (A1 (a)).

Independent truth: the balance sheet's own printed totals (its envelope's `controls` and printed subtotal "Total Bank
Accounts") and the bank statement's printed closing balance. The golden set's balance sheet does not agree with its
December statement, so BS-BANK must fail and block step 8 (a negative test of the new check)."""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from test_golden_synthetic_steps68 import JOB, envelopes, through_step7

BS = "balance_sheet_2023"
AS_AT = "2023-12-31"
Q = "FY2023Q4"
CLASSES = {   # each printed balance-sheet line name -> the class a person recorded for it
    "1000 Checking": "bank", "1010 Savings": "bank", "1200 Accounts Receivable (A/R)": "receivables",
    "1300 Inventory Asset": "inventory", "1500 Equipment": "fixed_assets",
    "1510 Accumulated Depreciation": "fixed_assets", "2000 Accounts Payable (A/P)": "payables",
    "2100 Meridian Card 4417": "other_liabilities", "2300 Line of Credit": "loans",
    "3000 Opening Balance Equity": "equity", "3100 Retained Earnings": "equity", "Net Income": "equity"}


def _facts() -> list[dict]:
    return [{"fact_id": f"F-BS{n:04d}", "client_id": JOB["client_id"], "job_id": JOB["job_id"],
             "kind": "classification", "subject": name, "statement": f"{name} is classed as {cls}.",
             "value": {"type": "enum", "v": cls}, "scope": {"periods": []},
             "source": {"who": "worker", "channel": "web", "date": "2026-10-29", "evidence_ref": None},
             "confidence": "worker_assumed", "status": "active", "supersedes": None,
             "recorded_by": "golden-tester", "recorded_at": "2026-10-29"}
            for n, (name, cls) in enumerate(sorted(CLASSES.items()), start=1)]


def _bs_envelope() -> dict:
    return next(e for e in envelopes() if e["file_id"] == BS)


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    from golden_labels import golden_compute_tester
    from pg.efm.step8 import run_step8
    answers = [{"file_id": BS, "as_at": AS_AT, "by": "golden-tester", "at": "2026-10-29"}]
    job_dir, _, r7 = through_step7(tmp_path_factory.mktemp("goldenbs"), tuple({e["doc_type"] for e in envelopes()}),
                                   facts=_facts(), answers=answers)
    return job_dir, r7, run_step8(job_dir, tester_source=golden_compute_tester)


def test_step7_dates_the_balance_sheet_from_the_persons_answer_and_classes_its_lines(run):
    job_dir, r7, _ = run
    labels = json.loads((job_dir / "step7" / "labels.json").read_text(encoding="utf-8"))
    ev = json.loads((job_dir / "step7" / "evidence.json").read_text(encoding="utf-8"))
    mine = {k: v for k, v in labels.items() if k.startswith(BS + ".")}
    assert len(mine) == len(_bs_envelope()["records"])
    assert {v["as_at"] for v in mine.values()} == {AS_AT}
    by_name = {r["label"]: labels[r["record_id"]]["account_class"] for r in _bs_envelope()["records"]}
    assert by_name == CLASSES
    assert {"file_id": BS, "doc": f"{BS}.pdf", "as_at": AS_AT, "source": "person"} in ev["trial_balances"]
    facts = json.loads((job_dir / "step7" / "new_facts.json").read_text(encoding="utf-8"))
    assert any(f["subject"].startswith("balance_sheet_as_at:") and f["value"] == {"type": "date", "v": AS_AT}
               for f in facts)


def test_balance_sheet_figures_equal_its_printed_totals(run):
    job_dir, _, _ = run
    efm = json.loads((job_dir / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    got = {(m["id"], m["period"]): m for m in efm["metrics"]}
    env = _bs_envelope()
    bank_total = next(t for t in env["controls"]["printed_totals"] if t["label"] == "Total Bank Accounts")
    for mid, printed in (("bs_total_assets", env["controls"]["total_assets"]),
                         ("bs_total_liabilities", env["controls"]["total_liabilities"]),
                         ("bs_total_equity", env["controls"]["total_equity"]),
                         ("bs_bank_balance", bank_total["fields"]["amount"])):
        assert Decimal(got[(mid, Q)]["value"]) == Decimal(printed), mid
    assert got[("bs_bank_lines", Q)]["value"] == "2"
    assert got[("bs_unclassified_lines", Q)]["value"] == "0"


def test_bs_bank_fails_when_the_balance_sheet_disagrees_with_the_statement_and_blocks_step8(run):
    job_dir, _, r8 = run
    efm = json.loads((job_dir / "step8" / "efm" / "v1" / "efm.json").read_text(encoding="utf-8"))
    row = next(x for x in efm["xtests"] if x["id"] == "BS-BANK")
    bank_total = next(t for t in _bs_envelope()["controls"]["printed_totals"] if t["label"] == "Total Bank Accounts")
    # the bank side is closing_cash, every bank account in the job added together (owner decision C), as TB-BANK's
    cash = next(m for m in efm["metrics"] if (m["id"], m["period"]) == ("closing_cash", Q))
    assert row["period"] == Q and row["result"] == "fail", row
    assert Decimal(row["detail"]["balance_sheet_bank"]) == Decimal(bank_total["fields"]["amount"])
    assert Decimal(row["detail"]["bank_statement_balance"]) == Decimal(cash["value"]) != Decimal(bank_total["fields"]["amount"])
    cmp = json.loads((job_dir / "step8" / "compare.json").read_text(encoding="utf-8"))
    assert cmp["engines_equal"]
    assert r8["status"] != "passed" and f"blocking X-test failed: BS-BANK@{Q}" in r8["problems"]
