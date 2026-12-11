"""Part B2 (2026-10-27): a loan ledger that stands in for a lender statement (04 §10.2 `debt_outstanding`: "only from a
lender statement or a loan ledger that ties to one") with the owner's answers of 2026-10-26/27: a person links the
ledger on the facility fact (`loan_ledger`); only loan-class ledgers; it fills only period ends no statement covers;
it must equal the statement's balance at the end of every date the statement prints inside the ledger's dates, to
the cent; a figure resting on it is tagged D. Contract v26, both engines.

The Indian sample (its bank-statement version) plus a made-up term-loan statement through 31 Mar 2025 and a made-up
loan ledger of the same loan through 31 Mar 2026 (development-and-testing/tests/steps78/ledger_fixture.py). Expected balances are added up
here, in paise, from the amounts the tests write; never read from an engine.
"""

from __future__ import annotations

from decimal import Decimal

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.efm.step8 import run_step8

PERSON = "00000000-0000-4000-8000-000000000002"
LENDER, REF, LEDGER = "STATE BANK OF INDIA", "TL-001", "SBI Term Loan A/c"
TL = [("10-04-2023", "Loan drawn", "2000000.00"), ("30-09-2023", "Interest", "90000.00"),
      ("31-03-2024", "Repayment", "-500000.00"), ("30-09-2024", "Interest", "70000.00"),
      ("31-03-2025", "Repayment", "-500000.00")]
LATER = [("30-09-2025", "Interest", "50000.00"), ("31-03-2026", "Repayment", "-500000.00")]


def _paise(lines, upto: str) -> int:
    return sum(int(Decimal(a) * 100) for d, _, a in lines if LF.iso(d) <= upto)


def _ledger(lines, file_id="F8", name=LEDGER):
    """The client's own books of the same loan (printed Cr side: drawn and interest are credits, repayments debits)."""
    rows = [{"date": d, "vch": "Journal", "no": f"J{n}", "party": LENDER, "description": desc,
             **({"credit": a} if Decimal(a) > 0 else {"debit": str(-Decimal(a))})}
            for n, (d, desc, a) in enumerate(lines, start=1)]
    return LF.account_ledger(file_id, name, rows, opening="0.00", side="Cr")


def _facility(loan_ledger=LEDGER, fact_id="F-1", ref=REF):
    return LF.fact(fact_id, "facility", LENDER,
                   {"type": "facility", "v": {"facility_id": ref, "facility_type": "term_loan",
                                              "sanctioned_limit": {"amount": "2500000.00", "currency": "INR"},
                                              "as_at": "2023-04-10", "narration_ref": "", "loan_ledger": loan_ledger}})


def _job(tmp_path, ledger_lines=TL + LATER, facts=None, ledger_class="loans"):
    tl = LF.lender_statement("F7", "State Bank (synthetic)", REF, TL, opening="0.00", statement_date="31-03-2025")
    facts = [_facility()] if facts is None else facts
    job_dir, job, r6 = LF.job_with_files(tmp_path, [tl, _ledger(ledger_lines)],
                                         extra_facts=[LF.classification("F-0310", LEDGER, ledger_class)] + facts)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir


def _both(job_dir) -> dict:
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def _debt(p, period):
    m = next(m for m in p["metrics"] if m["id"] == "debt_outstanding" and m["period"] == period)
    return m["value"], m["reason"]


def test_a_linked_ledger_that_ties_fills_the_year_the_statement_does_not_cover(tmp_path) -> None:
    p = _both(_job(tmp_path))
    assert p["contract_version"] == "40"
    for fy, end in (("FY23-24", "2024-03-31"), ("FY24-25", "2025-03-31")):          # the statement covers these
        assert int(Decimal(_debt(p, fy)[0]) * 100) == _paise(TL, end)
        assert p["debt_sources"][fy] == [{"facility_ref": REF, "source": "statement", "file_ids": ["F7"]}]
    assert int(Decimal(_debt(p, "FY25-26")[0]) * 100) == _paise(TL + LATER, "2026-03-31")
    assert p["debt_sources"]["FY25-26"] == [{"facility_ref": REF, "source": "ledger", "file_ids": ["F8"]}]
    assert p["loan_ledger_ties"] == [{"facility_ref": REF, "file_ids": ["F8"], "tied": True, "dates_checked": len(TL),
                                      "first_difference": None}]


def test_one_paisa_off_and_the_ledger_is_not_used(tmp_path) -> None:
    off = TL[:3] + [("30-09-2024", "Interest", "70000.01")] + TL[4:] + LATER
    p = _both(_job(tmp_path, ledger_lines=off))
    assert _debt(p, "FY25-26") == (None, "source_missing")
    tie = p["loan_ledger_ties"][0]
    assert (tie["tied"], tie["first_difference"]) == (False, {"date": "2024-09-30",
                                                              "statement": "1660000.000000",
                                                              "ledger": "1660000.010000"})
    assert int(Decimal(_debt(p, "FY24-25")[0]) * 100) == _paise(TL, "2025-03-31")   # the statement still counts


def test_no_link_means_no_stand_in(tmp_path) -> None:
    p = _both(_job(tmp_path, facts=[_facility(loan_ledger="")]))
    assert _debt(p, "FY25-26") == (None, "source_missing")
    assert p["loan_ledger_ties"] == []


def test_a_ledger_not_classed_as_a_loan_is_refused_with_the_reason(tmp_path) -> None:
    jd = _job(tmp_path, ledger_class="other_liabilities")
    inputs = load_inputs(jd)
    assert inputs.loan_links == {"by_facility": {}, "problems": [
        {"fact_id": "F-1", "kind": "facility", "problem": f"the ledger {LEDGER!r} is not classed as a loan"}]}
    assert _debt(_both(jd), "FY25-26") == (None, "source_missing")


def test_a_name_with_no_ledger_is_refused(tmp_path) -> None:
    inputs = load_inputs(_job(tmp_path, facts=[_facility(loan_ledger="Some Other Loan")]))
    assert inputs.loan_links["problems"] == [{"fact_id": "F-1", "kind": "facility",
                                              "problem": "no account ledger named 'Some Other Loan' in this job"}]


def test_step8_tags_the_ledger_figure_d_and_keeps_statement_years_v(tmp_path) -> None:
    jd = _job(tmp_path)
    r8 = run_step8(jd, replay_dir=LF.SAMPLE / "replay")
    efm = LF.read(jd / "step8" / "efm" / "v1" / "efm.json")
    fig = {m["period"]: m for m in efm["metrics"] if m["id"] == "debt_outstanding"}
    assert (fig["FY25-26"]["tag"], fig["FY25-26"]["status"], fig["FY25-26"]["loan_ledger_files"]) == \
        ("D", "derived", ["F8"])
    assert fig["FY24-25"]["tag"] == "V" and "loan_ledger_files" not in fig["FY24-25"]
    assert r8["status"] in ("passed", "failed")   # other checks on this made-up ledger are not under test here
