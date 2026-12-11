"""Decision 17, stage 1, at step 8: account ledgers in both engines (contract v6) and the ledger checks.

Owner decisions of 2026-10-17:
- X-12 (block): "For each fiscal year, the change in that ledger's balance over the year (in money terms) equals the
  bank's related-party net with that party (money in minus money out), exactly." The ledger is the account ledger
  whose printed name matches an active related-party fact. Money received from the party is a credit on its ledger,
  so the change in money terms is credits - debits, whatever side the ledger prints.
- X-05 per ledger: "for a ledger split across files each year's closing equals the next year's opening, exactly; a
  ledger in one file shows that it is one continuous file."
- The packing-credit ledger is classed `packing_credit_loan` (A1); X-13 compares it with the bank (owner decision
  2026-10-22, tested in test_indian_sample.py).

The job is the pack's Indian synthetic sample (06 §3.5 G-IN), whose facts name "Sai Agro Industries" as the owner's
sister company. Expected values come from the ledgers the tests write and from the sample's answer key.
"""

import json
from decimal import Decimal

import pytest

from pg.efm.step8 import run_step8
import ledger_fixture as LF

KEY = json.loads((LF.SAMPLE / "key.json").read_text(encoding="utf-8"))
FYS = ["FY23-24", "FY24-25", "FY25-26", "FY26-27"]
MID = {"FY23-24": "30-09-2023", "FY24-25": "30-09-2024", "FY25-26": "30-09-2025", "FY26-27": "15-05-2026"}
SISTER = "Sai Agro Industries"
PC = "Packing credit loan A/c"


def _sister(side="Cr", extra=()):
    """The sister company's ledger in the client's books: money received from it is a credit, money paid to it a
    debit; one line each per year, equal to the sample's own related-party money in and out (its answer key)."""
    lines = []
    for n, fy in enumerate(FYS, start=1):
        lines.append({"date": MID[fy], "vch": "Receipt", "no": f"R{n}", "party": "Current account - bank",
                      "credit": KEY["metrics"][fy]["related_party_in"]})
        lines.append({"date": MID[fy], "vch": "Payment", "no": f"P{n}", "party": "Current account - bank",
                      "debit": KEY["metrics"][fy]["related_party_out"]})
    lines += list(extra)
    return LF.account_ledger("F7", SISTER, lines, opening="0.00", side=side)


def _pc(file_id, opening, lines):
    return LF.account_ledger(file_id, PC, lines, opening=opening, side="Cr")


FACTS = [LF.classification("F-0301", SISTER, "other_liabilities"),
         LF.classification("F-0302", PC, "packing_credit_loan")]


def _step8(tmp_path, files):
    job_dir, job, r6 = LF.job_with_files(tmp_path, files, extra_facts=FACTS)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir, run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")


def _x(job_dir, xid):
    return [x for x in LF.read(job_dir / "step8" / "evidence.json")["xtests"] if x["id"] == xid]


def _payload(job_dir):
    return LF.read(job_dir / "step8" / "engine_py.json")


def _only_x13_blocks(job_dir, r8, repaid: dict[str, str]) -> None:
    """The extra packing-credit ledger these tests write shows repayments no bank line pays (the sample's bank book
    never names it), so X-13 (owner decision 2026-10-22) blocks exactly those years, with exactly those amounts, and
    nothing else blocks."""
    rows = {x["period"]: x for x in _x(job_dir, "X-13") if x["result"] == "fail"}
    assert {p: (x["detail"]["ledger_debits"], x["detail"]["bank_money_out"], x["detail"]["bank_names_the_ledger"])
            for p, x in rows.items()} == {p: (f"{v}0000", "0.000000", "no") for p, v in repaid.items()}
    assert r8["status"] == "escalated"
    assert r8["problems"] == ["all_blocking_xtests_pass"] + [f"blocking X-test failed: X-13@{p}" for p in sorted(repaid)]


# ---------------------------------------------------------------- both engines carry the ledgers

def test_both_engines_agree_on_the_ledgers_and_report_them(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_sister()])
    assert LF.read(job_dir / "step8" / "compare.json")["engines_equal"] is True
    led = {x["file_id"]: x for x in _payload(job_dir)["ledgers"]}
    assert set(led) == {"F7"} and led["F7"]["side"] == "Cr" and led["F7"]["account_class"] == "other_liabilities"
    fy = led["F7"]["periods"]["FY24-25"]
    assert (fy["credits"], fy["debits"]) == (f"{Decimal(KEY['metrics']['FY24-25']['related_party_in']):.6f}",
                                             f"{Decimal(KEY['metrics']['FY24-25']['related_party_out']):.6f}")
    assert r8["status"] == "passed", r8["problems"]


def test_a_ledger_adds_nothing_to_the_bank_figures(tmp_path):
    job_dir, _ = _step8(tmp_path, [_sister()])
    m = {(x["id"], x["period"]): x["value"] for x in _payload(job_dir)["metrics"]}
    for fy in FYS:
        assert Decimal(m[("money_in", fy)]) == Decimal(KEY["metrics"][fy]["money_in"])
        assert Decimal(m[("closing_cash", fy)]) == Decimal(KEY["metrics"][fy]["closing_cash"])


# ---------------------------------------------------------------- X-12

@pytest.mark.parametrize("side", ["Cr", "Dr"])
def test_x12_ties_the_related_partys_ledger_to_the_bank_every_year(tmp_path, side):
    job_dir, r8 = _step8(tmp_path, [_sister(side=side)])
    rows = {x["period"]: x for x in _x(job_dir, "X-12")}
    assert sorted(rows) == FYS
    for fy in FYS:
        assert rows[fy]["result"] == "pass" and rows[fy]["detail"]["difference"] == "0.000000", rows[fy]
        assert rows[fy]["detail"]["party"] == SISTER
    assert r8["status"] == "passed", r8["problems"]


def test_x12_blocks_on_a_difference_and_shows_its_amount(tmp_path):
    journal = {"date": "31-03-2025", "vch": "Journal", "no": "J1", "party": "Sales", "credit": "1.00"}
    job_dir, r8 = _step8(tmp_path, [_sister(extra=[journal])])
    rows = {x["period"]: x for x in _x(job_dir, "X-12")}
    assert (rows["FY24-25"]["result"], rows["FY24-25"]["detail"]["difference"]) == ("fail", "1.000000")
    assert all(rows[fy]["result"] == "pass" for fy in FYS if fy != "FY24-25")
    assert r8["status"] == "escalated" and "blocking X-test failed: X-12@FY24-25" in r8["problems"]


def test_a_ledger_that_is_not_the_related_partys_does_not_count_for_x12(tmp_path):
    loan = _pc("F6", "2500000.00", [{"date": "03-04-2024", "vch": "Payment", "no": "7",
                                     "party": "Current account - bank", "debit": "200000.00"}])
    job_dir, r8 = _step8(tmp_path, [loan])
    assert {x["result"] for x in _x(job_dir, "X-12")} == {"not_measurable"}
    _only_x13_blocks(job_dir, r8, {"FY24-25": "200000.00"})


# ---------------------------------------------------------------- X-05 per ledger

def _split(second_opening):
    first = _pc("F6", "2500000.00", [
        {"date": "03-04-2024", "vch": "Payment", "no": "7", "party": "Current account - bank", "debit": "200000.00"},
        {"date": "15-04-2024", "vch": "Journal", "no": "8", "party": "PC interest", "credit": "12500.00"}])
    second = _pc("F8", second_opening, [
        {"date": "10-04-2025", "vch": "Payment", "no": "9", "party": "Current account - bank", "debit": "100000.00"}])
    return [first, second]


def test_x05_a_ledger_split_across_files_carries_its_closing_into_the_next_year(tmp_path):
    job_dir, r8 = _step8(tmp_path, _split("2312500.00"))        # F6 closes at 25,00,000 - 2,00,000 + 12,500
    rows = [x for x in _x(job_dir, "X-05") if x["detail"].get("ledger")]
    assert [(x["period"], x["result"], x["detail"]["one_file"]) for x in rows] == [("FY24-25->FY25-26", "pass", "no")]
    assert (rows[0]["detail"]["closing"], rows[0]["detail"]["next_opening"]) == ("2312500.000000", "2312500.000000")
    _only_x13_blocks(job_dir, r8, {"FY24-25": "200000.00", "FY25-26": "100000.00"})


def test_x05_blocks_when_the_next_file_opens_at_a_different_balance(tmp_path):
    job_dir, r8 = _step8(tmp_path, _split("2312501.00"))
    row = next(x for x in _x(job_dir, "X-05") if x["detail"].get("ledger"))
    assert (row["result"], row["detail"]["next_opening"]) == ("fail", "2312501.000000")
    assert r8["status"] == "escalated" and "blocking X-test failed: X-05@FY24-25->FY25-26" in r8["problems"]


def test_x05_a_ledger_in_one_file_is_one_continuous_file(tmp_path):
    job_dir, r8 = _step8(tmp_path, [_sister()])
    rows = [x for x in _x(job_dir, "X-05") if x["detail"].get("ledger")]
    assert [x["period"] for x in rows] == ["FY23-24->FY24-25", "FY24-25->FY25-26", "FY25-26->FY26-27"]
    assert all(x["result"] == "pass" and x["detail"]["one_file"] == "yes" for x in rows)


# ---------------------------------------------------------------- the packing-credit class

def test_the_packing_credit_ledger_has_its_own_class(tmp_path):
    loan = _pc("F6", "2500000.00", [{"date": "03-04-2024", "vch": "Payment", "no": "7",
                                     "party": "Current account - bank", "debit": "200000.00"}])
    job_dir, _ = _step8(tmp_path, [loan])
    assert {x["account_class"] for x in _payload(job_dir)["ledgers"]} == {"packing_credit_loan"}
