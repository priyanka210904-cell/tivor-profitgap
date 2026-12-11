"""§7 `account_balances` (change request 2026-11-22 H-4): per quarter, each bank account's opening and closing balance
and each loan facility's balance owed just before the quarter and at its end, on both engines, so a re-check can
chain every account across two jobs.

The Indian sample (its bank statement) plus a made-up term-loan statement (development-and-testing/tests/steps78/ledger_fixture.py).
Expected loan balances are added up here, in paise, from the amounts the test writes; the bank accounts are checked
against the job's own opening_cash / closing_cash, which each engine works out by a different route (§3 aggregates).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical

LENDER, REF = "STATE BANK OF INDIA", "TL-001"
TL = [("10-04-2023", "Loan drawn", "2000000.00"), ("30-09-2023", "Interest", "90000.00"),
      ("31-03-2024", "Repayment", "-500000.00"), ("30-09-2024", "Interest", "70000.00"),
      ("31-03-2025", "Repayment", "-500000.00")]


def _job(tmp_path, with_loan=True):
    files = [LF.lender_statement("F7", "State Bank (synthetic)", REF, TL, opening="0.00",
                                 statement_date="31-03-2025")] if with_loan else []
    job_dir, job, r6 = LF.job_with_files(tmp_path, files)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir


def _both(job_dir):
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1["account_balances"]) == canonical.dumps(p2["account_balances"])
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1, inputs


def _metric(p, mid, period):
    return next(m["value"] for m in p["metrics"] if m["id"] == mid and m["period"] == period)


def _paise_to(upto: date) -> str:
    total = sum(int(Decimal(a) * 100) for d, _, a in TL if date.fromisoformat(LF.iso(d)) <= upto)
    return f"{Decimal(total) / 100:.6f}"


def test_every_quarter_is_listed_and_bank_accounts_add_up_to_the_job_totals(tmp_path):
    p, _ = _both(_job(tmp_path, with_loan=False))
    quarters = [q for q in p["periods"] if "Q" in q]
    assert quarters and set(p["account_balances"]) == set(quarters)
    checked = 0
    for q in quarters:
        bank = p["account_balances"][q]["bank"]
        assert p["account_balances"][q]["loan"] == []            # no lender statement in this job
        for side, mid in (("opening", "opening_cash"), ("closing", "closing_cash")):
            total = _metric(p, mid, q)
            if total is None or any(a[side] is None for a in bank):
                continue
            assert sum(Decimal(a[side]) for a in bank) == Decimal(total), (q, side)
            checked += 1
        for a in bank:
            assert a["account"] and a["files"] == sorted(a["files"])
    assert checked >= 2


def test_a_loan_facility_gives_its_balance_before_and_at_the_end_of_each_quarter(tmp_path):
    p, inputs = _both(_job(tmp_path))
    seen = 0
    for q, block in p["account_balances"].items():
        loans = [x for x in block["loan"] if x["facility"] == REF]
        assert len(loans) == 1
        loan = loans[0]
        if loan["source"] != "statement":
            assert loan["opening"] is None and loan["closing"] is None
            continue
        start, end = inputs.period_range(q)
        assert loan["closing"] == _paise_to(end), q
        assert loan["opening"] == _paise_to(start - timedelta(days=1)), q
        seen += 1
    assert seen >= 4                                              # the statement covers several quarters


def test_one_quarter_closing_is_the_next_quarter_opening_for_every_account(tmp_path):
    p, inputs = _both(_job(tmp_path))
    quarters = sorted((q for q in p["account_balances"]), key=lambda q: inputs.period_range(q)[0])
    for a, b in zip(quarters, quarters[1:]):
        closing = {x["account"]: x["closing"] for x in p["account_balances"][a]["bank"]}
        for x in p["account_balances"][b]["bank"]:
            if x["account"] in closing and closing[x["account"]] is not None and x["opening"] is not None:
                assert x["opening"] == closing[x["account"]], (a, b, x["account"])
        loans = {x["facility"]: x for x in p["account_balances"][a]["loan"]}
        for x in p["account_balances"][b]["loan"]:
            before = loans.get(x["facility"])
            if before and before["closing"] is not None and x["opening"] is not None:
                assert x["opening"] == before["closing"], (a, b, x["facility"])


def test_step8_puts_the_table_in_the_locked_model(tmp_path):
    from pg.efm.step8 import run_step8
    jd = _job(tmp_path)
    run_step8(jd, replay_dir=LF.SAMPLE / "replay")
    efm = LF.read(jd / "step8" / "efm" / "v1" / "efm.json")
    table = efm["tables"]["account_balances"]
    payload = engine_py.run(load_inputs(jd))["account_balances"]
    assert canonical.dumps(table) == canonical.dumps(payload)
    assert any(x["facility"] == REF for block in table.values() for x in block["loan"])
