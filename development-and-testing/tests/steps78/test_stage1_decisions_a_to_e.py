"""Decision 17 stage 1: the four defects found in review (2026-10-17) and owner decisions A–E and K1 (2026-10-20).

Owner decisions of 2026-10-20 (`build/DECISIONS.md`; brief `build/reports/stage1-owner-decisions-2026-10-20.md`):
- K1: a step-8 block below becomes a question with decision A3's options (hold / send back / a named person's choice).
- A: a ledger year no file covers blocks X-05.
- B: X-12 blocks when the bank shows money with the related party in a year its ledger does not cover (either side).
- C: "Different accounts: use both" adds the two accounts; each bank balance is the two accounts' balances summed.
- D: the bank book and the bank statement of one account must agree exactly per fiscal year (money in, money out,
  closing balance), else block (check id BANK-TWIN).
- E: a fiscal year with no bank records blocks X-01, X-02, X-04 and cash X-05 and raises a question; a named person's
  recorded "go ahead" for this job and that year turns those rows not measurable (never passed), listed for sign-off.

Expected values come from the lines the tests write and the Indian sample's answer key (generator, integer paise),
never from an engine. Synthetic data only (S6).
"""

import json
from decimal import Decimal

import pytest

import ledger_fixture as LF
from pg.efm.step8 import run_step8
from pg.freeze.step6 import run_step6
from pg.xtests import bank_twin_rows, x12_uncovered_year
from scripts import sample_steps as S
from test_decision17_stage1_step6_ledgers import BANK

KEY = json.loads((LF.SAMPLE / "key.json").read_text(encoding="utf-8"))
STATEMENT = json.loads((LF.SAMPLE / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))
BOOK_NAME = "Current account - bank"
SISTER = "Sai Agro Industries"
PC = "Packing credit loan A/c"


def _step8(tmp_path, files, facts, answers=()):
    job_dir, job, r6 = LF.job_with_files(tmp_path, files, extra_facts=list(facts))
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, extra_answers=list(answers), timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir, run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")


def _x(job_dir, xid):
    return [x for x in LF.read(job_dir / "step8" / "evidence.json")["xtests"] if x["id"] == xid]


def _metric(job_dir, mid, period):
    payload = LF.read(job_dir / "step8" / "engine_py.json")
    return next(m for m in payload["metrics"] if (m["id"], m["period"]) == (mid, period))


def _questions(job_dir):
    return LF.read(job_dir / "step8" / "xtest_questions.json")


# ---------------------------------------------------------------- C: "use both" (defect 1)

def test_use_both_keeps_sources_equal_to_uses_and_counts_both_accounts_money(tmp_path):
    book = LF.account_ledger("F5", BOOK_NAME, BANK, opening="1250000.00", side="Dr")
    job_dir, r8 = _step8(tmp_path, [book], [LF.classification("F-0300", BOOK_NAME, "bank")],
                         [{"bank_source": "F5|F1", "choice": "both", "by": LF.PERSON}])
    assert LF.read(job_dir / "step8" / "compare.json")["engines_equal"] is True
    # the book's own lines, all in FY24-25: one receipt; rent, a composite of two parts, a contra
    book_in, book_out = Decimal("835050.00"), Decimal("110000.00") + Decimal("41200.00") + Decimal("15000.00")
    book_close = Decimal("1250000.00") + book_in - book_out
    fy = "FY24-25"
    assert Decimal(_metric(job_dir, "bank_in_total", fy)["value"]) == \
        Decimal(KEY["metrics"][fy]["bank_in_total"]) + book_in
    assert Decimal(_metric(job_dir, "bank_out_total", fy)["value"]) == \
        Decimal(KEY["metrics"][fy]["bank_out_total"]) + book_out
    assert Decimal(_metric(job_dir, "closing_cash", fy)["value"]) == Decimal(KEY["metrics"][fy]["closing_cash"]) + book_close
    assert Decimal(_metric(job_dir, "opening_cash", fy)["value"]) == Decimal(KEY["metrics"][fy]["opening_cash"]) + \
        Decimal("1250000.00")
    assert all(x["result"] == "pass" for x in _x(job_dir, "X-04")), [x for x in _x(job_dir, "X-04")
                                                                      if x["result"] != "pass"]
    assert r8["status"] == "passed", r8["problems"]


# ---------------------------------------------------------------- A: a missing ledger year (defect 3)

def _pc(fid, opening, date, amount):
    return LF.account_ledger(fid, PC, [{"date": date, "vch": "Payment", "no": fid, "party": BOOK_NAME,
                                        "debit": amount}], opening=opening, side="Cr")


def test_a_missing_ledger_year_never_passes_unseen(tmp_path):
    first, later = _pc("F6", "500000.00", "03-04-2023", "100000.00"), _pc("F8", "999999.00", "03-04-2025", "100000.00")
    job_dir, r8 = _step8(tmp_path, [first, later], [LF.classification("F-0302", PC, "loans")])
    rows = [x for x in _x(job_dir, "X-05") if x["detail"].get("ledger")]
    gap = [x for x in rows if x["detail"].get("missing_year")]
    # F6 closes FY23-24 at 5,00,000 - 1,00,000 = 4,00,000 (Cr side); nothing covers FY24-25; F8 opens at 9,99,999
    assert [(x["period"], x["result"]) for x in gap] == [("FY24-25", "fail")]
    assert (gap[0]["detail"]["closing_before"], gap[0]["detail"]["opening_after"]) == ("400000.000000", "999999.000000")
    assert r8["status"] == "escalated" and "blocking X-test failed: X-05@FY24-25" in r8["problems"]
    q = [x["question"] for x in _questions(job_dir) if x["id"] == "X-05"]
    assert len(q) == 1 and [o["id"] for o in q[0]["options"]] == ["A", "B", "C"] and q[0]["blocks_gate"] is True


def test_a_ledger_split_across_consecutive_files_still_passes(tmp_path):
    first = _pc("F6", "500000.00", "03-04-2023", "100000.00")              # closes FY23-24 at 4,00,000
    second = _pc("F8", "400000.00", "03-04-2024", "100000.00")             # FY24-25 opens at 4,00,000
    job_dir, r8 = _step8(tmp_path, [first, second], [LF.classification("F-0302", PC, "loans")])
    rows = [x for x in _x(job_dir, "X-05") if x["detail"].get("ledger")]
    assert [(x["period"], x["result"]) for x in rows] == [("FY23-24->FY24-25", "pass")]
    assert r8["status"] == "passed", r8["problems"]


# ---------------------------------------------------------------- B: X-12 and an uncovered year (defect 4)

def _related_ledger(name, years, lines_for):
    mid = {"FY23-24": "30-09-2023", "FY24-25": "30-09-2024", "FY25-26": "30-09-2025"}
    lines = []
    for n, fy in enumerate(years, 1):
        credit, debit = lines_for(fy)
        lines.append({"date": mid[fy], "vch": "Receipt", "no": f"R{n}", "party": BOOK_NAME, "credit": credit})
        lines.append({"date": mid[fy], "vch": "Payment", "no": f"P{n}", "party": BOOK_NAME, "debit": debit})
    return LF.account_ledger("F7", name, lines, opening="0.00", side="Cr")


def test_x12_does_not_let_unreconciled_sister_company_money_pass(tmp_path):
    led = _related_ledger(SISTER, ["FY23-24", "FY24-25"],
                          lambda fy: (KEY["metrics"][fy]["related_party_in"], KEY["metrics"][fy]["related_party_out"]))
    job_dir, r8 = _step8(tmp_path, [led], [LF.classification("F-0301", SISTER, "other_liabilities")])
    rows = {x["period"]: x for x in _x(job_dir, "X-12")}
    for fy in ("FY23-24", "FY24-25"):                                     # covered years still tie exactly
        assert (rows[fy]["result"], rows[fy]["detail"]["difference"]) == ("pass", "0.000000")
    for fy in ("FY25-26", "FY26-27"):                                     # not covered; the bank shows money
        want_in, want_out = Decimal(KEY["metrics"][fy]["related_party_in"]), Decimal(KEY["metrics"][fy]["related_party_out"])
        d = rows[fy]["detail"]
        assert rows[fy]["result"] == "fail"
        assert (Decimal(d["bank_money_in"]), Decimal(d["bank_money_out"]), Decimal(d["bank_net"])) == \
            (want_in, want_out, want_in - want_out)
    assert (KEY["metrics"]["FY25-26"]["related_party_in"], KEY["metrics"]["FY25-26"]["related_party_out"]) == \
        ("877910.43", "622823.02")                                         # the amounts the defect report named
    assert r8["status"] == "escalated" and "blocking X-test failed: X-12@FY25-26" in r8["problems"]
    assert {x["question"]["check"] for x in _questions(job_dir) if x["id"] == "X-12"} == {"X-12"}


def test_x12_an_uncovered_year_with_no_bank_money_with_the_party(tmp_path):
    other = "Sai Agro Exports"            # a second related party with no line in the bank
    led = _related_ledger(other, ["FY23-24"], lambda fy: ("100.00", "100.00"))   # moves, but net zero: ties to 0
    fact = LF.fact("F-0310", "related_party", "related_party", {"type": "text", "v": other})
    job_dir, r8 = _step8(tmp_path, [led], [fact, LF.classification("F-0311", other, "other_liabilities")])
    rows = {x["period"]: x for x in _x(job_dir, "X-12")}
    assert (rows["FY23-24"]["result"], rows["FY23-24"]["detail"]["difference"]) == ("pass", "0.000000")
    for fy in ("FY24-25", "FY25-26", "FY26-27"):
        assert rows[fy]["result"] == "not_measurable" and "no money" in rows[fy]["detail"]["reason"]
    assert r8["status"] == "passed", r8["problems"]


@pytest.mark.parametrize("flow,result", [
    ({"money_in": "500.00", "money_out": "500.00"}, "fail"),       # gross money both ways, net zero: still blocks
    ({"money_in": "0.01", "money_out": None}, "fail"),
    ({"money_in": None, "money_out": "0.01"}, "fail"),
    ({"money_in": "0", "money_out": "0"}, "not_measurable"),
    (None, "not_measurable"),
])
def test_x12_uncovered_year_reads_both_sides_not_the_net(flow, result):
    got, detail = x12_uncovered_year(flow)
    assert got == result
    if result == "fail":
        assert detail["bank_net"] == Decimal(flow["money_in"] or "0") - Decimal(flow["money_out"] or "0")


# ---------------------------------------------------------------- D: BANK-TWIN

def _files(feed, other, years=("FY24-25",)):
    return [{"file_id": "F1", "feeds": "yes", "bank_account": "main", "periods": {y: feed for y in years}},
            {"file_id": "F5", "feeds": "no", "bank_account": "main", "periods": {y: other for y in years}}]


SAME = {"money_in": "100.00", "money_out": "40.00", "closing": "1060.00"}
PAIR = [{"bank_book": "F5", "bank_statement": "F1", "choice": "statement", "source": "person"}]


@pytest.mark.parametrize("field", ["money_in", "money_out", "closing"])
def test_bank_twin_blocks_on_a_one_paisa_difference_in_each_figure(field):
    other = dict(SAME, **{field: str(Decimal(SAME[field]) + Decimal("0.01"))})
    [row] = bank_twin_rows(_files(SAME, other), PAIR, ["FY24-25"])
    assert row["result"] == "fail" and row["detail"][f"difference_{field}"] == Decimal("-0.01")
    assert all(row["detail"][f"difference_{k}"] == 0 for k in ("money_in", "money_out", "closing") if k != field)
    assert row["question"]["check"] == "BANK-TWIN" and row["question"]["blocks_gate"] is True


def test_bank_twin_passes_when_all_three_agree():
    [row] = bank_twin_rows(_files(SAME, dict(SAME)), PAIR, ["FY24-25"])
    assert row["result"] == "pass" and "question" not in row


def test_bank_twin_blocks_when_a_balance_is_missing():
    [row] = bank_twin_rows(_files(SAME, dict(SAME, closing=None)), PAIR, ["FY24-25"])
    assert row["result"] == "fail" and row["detail"]["difference_closing"] is None
    assert "missing" in row["detail"]["reason"]


def test_bank_twin_a_year_only_one_file_covers_is_shown_not_passed():
    files = _files(SAME, SAME)
    files[0]["periods"]["FY25-26"] = SAME
    rows = {r["period"]: r for r in bank_twin_rows(files, PAIR, ["FY24-25", "FY25-26"])}
    assert rows["FY24-25"]["result"] == "pass" and rows["FY25-26"]["result"] == "not_measurable"


def test_bank_twin_compares_the_ledger_choice_the_other_way_and_skips_both():
    rows = bank_twin_rows(_files(SAME, SAME), [dict(PAIR[0], choice="ledger")], ["FY24-25"])
    assert rows[0]["detail"]["feeding_file"] == "F5" and rows[0]["detail"]["other_file"] == "F1"
    assert bank_twin_rows(_files(SAME, SAME), [dict(PAIR[0], choice="both")], ["FY24-25"]) == []


def _twin_book(fy="FY24-25", tweak=None):
    """A bank book printing the sample statement's own FY lines (the same account, as a Tally book)."""
    a, b = {"FY24-25": ("2024-04-01", "2025-03-31")}[fy]
    recs = [r for r in STATEMENT["records"] if a <= r["date"] <= b]
    before = [r for r in STATEMENT["records"] if r["date"] < a]
    opening = Decimal(before[-1]["balance"])
    lines = []
    for i, r in enumerate(recs, 1):
        amt = Decimal(r["amount"])
        if tweak and i == 1:
            amt += tweak
        side = "debit" if amt > 0 else "credit"
        lines.append({"date": r["printed"]["date"], "vch": "Receipt" if amt > 0 else "Payment", "no": str(i),
                      "party": r["description"], side: f"{abs(amt):.2f}"})
    return LF.account_ledger("F5", BOOK_NAME, lines, opening=f"{opening:.2f}", side="Dr")


def test_bank_twin_end_to_end_a_true_twin_passes_and_a_paisa_off_blocks(tmp_path):
    cls = [LF.classification("F-0300", BOOK_NAME, "bank")]
    ans = [{"bank_source": "F5|F1", "choice": "statement", "by": LF.PERSON}]
    job_dir, r8 = _step8(tmp_path / "same", [_twin_book()], cls, ans)
    rows = {x["period"]: x for x in _x(job_dir, "BANK-TWIN")}
    assert rows["FY24-25"]["result"] == "pass", rows["FY24-25"]
    assert r8["status"] == "passed", r8["problems"]
    job_dir, r8 = _step8(tmp_path / "off", [_twin_book(tweak=Decimal("0.01"))], cls, ans)
    row = next(x for x in _x(job_dir, "BANK-TWIN") if x["period"] == "FY24-25")
    assert row["result"] == "fail"
    assert "blocking X-test failed: BANK-TWIN@FY24-25" in r8["problems"]


# ---------------------------------------------------------------- E: a year with no bank records

def _split_statement():
    """The sample statement's lines without FY24-25, as two statements (FY23-24; FY25-26 onwards), each printed and
    totalled on its own, so step 6 can re-read every value."""
    def one(fid, recs):
        rows = [["Date", "Narration", "Amount", "Balance"],
                ["", "OPENING BALANCE", "", LF.printed(str(Decimal(recs[0]["balance"]) - Decimal(recs[0]["amount"])))]]
        out = []
        for i, r in enumerate(recs, 1):
            rows.append([r["printed"]["date"], r["description"], r["printed"]["amount"], r["printed"]["balance"]])
            out.append(dict(r, record_id=f"{fid}-R{i:04d}", seq=i, locator={"kind": "csv", "line": len(rows), "field": 3}))
        rows.append(["", "CLOSING BALANCE", "", r["printed"]["balance"]])
        data = LF._csv(rows)
        controls = {"opening_balance": f"{Decimal(recs[0]['balance']) - Decimal(recs[0]['amount']):.2f}",
                    "closing_balance": recs[-1]["balance"]}
        env = LF._envelope(fid, f"statement_{fid}.csv", "bank_statement", data, out, controls)
        return {"envelope": env, "bytes": data}
    recs = STATEMENT["records"]
    return [one("F1", [r for r in recs if r["date"] < "2024-04-01"]),
            one("F9", [r for r in recs if r["date"] > "2025-03-31"])]


def _no_bank_job(tmp_path, facts=(), with_sales=True):
    """The statement version of the sample with FY24-25's bank lines missing (sales kept unless with_sales=False)."""
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path, sample=LF.SAMPLE)
    all_facts = json.loads((job_dir / "facts.json").read_text(encoding="utf-8")) + [
        dict(f, job_id=job["job_id"]) if f.get("job_id") == "THIS_JOB" else f for f in facts]
    (job_dir / "facts.json").write_text(json.dumps(all_facts), encoding="utf-8")
    sales = json.loads((LF.SAMPLE / "proved" / "F2.extraction.json").read_text(encoding="utf-8"))
    envs = [sales] if with_sales else []
    for f in _split_statement():
        (job_dir / "files" / f["envelope"]["doc"]).write_bytes(f["bytes"])
        envs.append(f["envelope"])
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in envs}
    r6 = run_step6(job_dir, job=job, extractions=envs, trust={e["file_id"]: "single" for e in envs}, originals=originals)
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    return job_dir, job, run_step8(job_dir, replay_dir=LF.SAMPLE / "replay")


def _go_ahead(fy, **kw):
    f = LF.fact("F-0400", "question_answer", f"xtest:no_bank_records@{fy}", {"type": "enum", "v": "go_ahead"})
    f["job_id"] = "THIS_JOB"
    f.update(kw)
    return f


def test_e_a_year_with_no_bank_records_blocks_and_asks(tmp_path):
    job_dir, _, r8 = _no_bank_job(tmp_path)
    assert _metric(job_dir, "money_out", "FY24-25")["reason"] == "source_missing"
    rows = {(x["id"], x["period"]): x for x in LF.read(job_dir / "step8" / "evidence.json")["xtests"]}
    for xid in ("X-01", "X-02", "X-04"):
        assert rows[(xid, "FY24-25")]["result"] == "fail", xid
    assert r8["status"] == "escalated" and "blocking X-test failed: X-01@FY24-25" in r8["problems"]
    q = [x["question"] for x in _questions(job_dir) if x.get("question", {}).get("subject") == "xtest:no_bank_records@FY24-25"]
    assert len(q) == 1 and "Go ahead without" in q[0]["options"][2]["label"]


def test_e_a_named_persons_go_ahead_makes_the_year_not_measurable_never_passed(tmp_path):
    job_dir, _, r8 = _no_bank_job(tmp_path, facts=[_go_ahead("FY24-25")])
    xt = LF.read(job_dir / "step8" / "evidence.json")["xtests"]
    touched = [x for x in xt if x["id"] in ("X-01", "X-02", "X-04", "X-05") and not x["detail"].get("ledger")
               and ("FY24-25" in x["period"] or x["period"] == "ALL")]
    assert touched and all(x["result"] == "not_measurable" and x["detail"]["go_ahead_facts"] == ["F-0400"]
                           for x in touched), [(x["id"], x["period"], x["result"]) for x in touched]
    assert _metric(job_dir, "money_in", "FY24-25")["status"] == "not_measurable"
    assert [s["period"] for s in LF.read(job_dir / "step8" / "signoff_items.json")
            if s["kind"] == "no_bank_records_go_ahead"] == ["FY24-25"]
    assert r8["status"] == "passed", r8["problems"]


def test_e_go_ahead_with_no_sales_register_leaves_x03_not_measurable(tmp_path):
    """J-2026-F221E9: no sales register and a person's go-ahead for a year without bank records. X-03 for that year
    (and ALL) has nothing to compare, so it is not_measurable as in every other year, never a blocking fail."""
    job_dir, _, r8 = _no_bank_job(tmp_path, facts=[_go_ahead("FY24-25")], with_sales=False)
    x03 = {x["period"]: x for x in _x(job_dir, "X-03")}
    assert x03 and all(x["result"] == "not_measurable" for x in x03.values()), \
        {p: x["result"] for p, x in x03.items()}
    assert not [p for p in r8["problems"] if p.startswith("blocking X-test failed: X-03")], r8["problems"]


@pytest.mark.parametrize("bad", [
    {"job_id": "00000000-0000-4000-8000-00000000dead"},      # another job's answer
    {"recorded_by": None},                                     # no named person
    {"subject": "xtest:no_bank_records@FY23-24"},             # another year
    {"status": "superseded"},                                  # not active
    {"value": {"type": "enum", "v": "hold"}},                 # not the go-ahead answer
])
def test_e_an_answer_that_does_not_apply_still_blocks(tmp_path, bad):
    job_dir, _, r8 = _no_bank_job(tmp_path, facts=[_go_ahead("FY24-25", **bad)])
    rows = {(x["id"], x["period"]): x for x in LF.read(job_dir / "step8" / "evidence.json")["xtests"]}
    assert rows[("X-01", "FY24-25")]["result"] == "fail"
    assert r8["status"] == "escalated"
