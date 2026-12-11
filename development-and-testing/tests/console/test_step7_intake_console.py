"""S7-2 (2026-10-27): the console screens for step 7's account-class, trial-balance-date and bank-source questions
(04 §9; decision 17 stage 1, owner decisions A1 and A2 of 2026-10-16 and of 2026-10-17). They were asked and kept by
step 7, but the console showed only label, warning-word and re-sort questions.

The Indian demo job runs on a temporary copy of `development-and-testing/testdata/sample_in` that adds the bank-statement version of its bank
lines (`statement/`, as file F5; it overlaps the bank book F1, so step 7 asks which feeds the account) and a trial
balance that prints no date (F6, two accounts no fact classifies). The real sample is unchanged.
"""

import json
import re
import shutil

import pytest

import ledger_fixture as LF
from pg.core.errors import TivorError
from services.api.demo import jobs as routes
from services.api.schemas import Step7AnswerIn
from services.orchestrator import real_steps
from test_indian_console import JOB, console  # noqa: F401  (console is a fixture)
from test_step7_console import BANNED, _texts

SAMPLE_IN = real_steps.SAMPLES[JOB]


@pytest.fixture
def asks(console, tmp_path, monkeypatch):
    sample = tmp_path / "sample"
    shutil.copytree(SAMPLE_IN, sample, ignore=shutil.ignore_patterns("vote_variant", "statement"))
    stmt = json.loads((SAMPLE_IN / "statement" / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))
    stmt = json.loads(json.dumps(stmt).replace('"F1-R', '"F5-R'))
    stmt["file_id"] = "F5"
    (sample / "proved" / "F5.extraction.json").write_text(json.dumps(stmt), encoding="utf-8")
    shutil.copyfile(SAMPLE_IN / "statement" / "source" / stmt["doc"], sample / "source" / stmt["doc"])
    tb = LF.trial_balance("F6", [("Cash in hand", "1001", "1000.00", "0.00"), ("Sundry income", "4100", "0.00", "1000.00")])
    (sample / "proved" / "F6.extraction.json").write_text(json.dumps(tb["envelope"]), encoding="utf-8")
    (sample / "source" / tb["envelope"]["doc"]).write_bytes(tb["bytes"])
    monkeypatch.setitem(real_steps.SAMPLES, JOB, sample)
    routes.run_all_steps(JOB)
    return sample


def _by_kind(kind):
    return [q for q in routes.labels_queue(JOB)["questions"] if q["kind"] == kind]


def _answer(q, option, **kw):
    return routes.labels_decide(JOB, Step7AnswerIn(question_id=q["question_id"], option=option, **kw))


def test_the_three_kinds_are_shown_with_their_choices(asks):
    [bank] = _by_kind("bank_source")
    assert "bank_book_" in bank["text"] and "bank_statement_" in bank["text"]
    assert [o["label"] for o in bank["options"]] == ["Same account: use the bank statement",
                                                     "Same account: use the bank book", "Different accounts: use both"]
    [tb] = _by_kind("trial_balance_date")
    assert "trial_balance_F6" in tb["text"] and tb["options"][-1]["needs"] == "date"
    assert tb["date_range"]["from"] < tb["date_range"]["to"]
    accounts = _by_kind("account_class")
    assert sorted(re.search(r'"(.+?)"', q["text"]).group(1) for q in accounts) == ["Cash in hand", "Sundry income"]
    assert all(q["options"][1]["needs"] == "class" and len(q["classes"]) == 19 for q in accounts)  # 2 P&L classes, owner 2026-11-24; work_in_progress, owner 2026-12-01
    assert all({"depreciation_amortisation", "bad_debts"} <= {c["class"] for c in q["classes"]} for q in accounts)
    assert all(q["blocks"] and q["recommendation"] is None and q["no_recommendation"] for q in [bank, tb, *accounts])


def test_no_banned_words_on_these_screens(asks):
    text = " ".join(_texts(_by_kind("bank_source") + _by_kind("trial_balance_date") + _by_kind("account_class"))).lower()
    assert [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)] == []


def test_answers_are_checked_kept_and_reach_step_7(asks):
    [bank] = _by_kind("bank_source")
    _answer(bank, "B")                                                   # the bank book feeds the account
    [tb] = _by_kind("trial_balance_date")
    with pytest.raises(TivorError):
        _answer(tb, tb["options"][-1]["id"], as_at="2001-03-31")         # outside the job's years
    with pytest.raises(TivorError):
        _answer(tb, tb["options"][-1]["id"], as_at="31-03-2024")         # not year-month-day
    _answer(tb, tb["options"][-1]["id"], as_at=tb["date_range"]["to"])
    cash = next(q for q in _by_kind("account_class") if "Cash in hand" in q["text"])
    with pytest.raises(TivorError):
        _answer(cash, "B")                                               # the class from the list is missing
    with pytest.raises(TivorError):
        _answer(cash, "B", account_class="not_a_class")
    _answer(cash, "B", account_class="bank")
    income = next(q for q in _by_kind("account_class") if "Sundry income" in q["text"])
    _answer(income, "A")                                                 # left unclassified, an assumption
    with pytest.raises(TivorError) as e:
        _answer(income, "B", account_class="revenue")                    # answered already
    assert e.value.reason == "ALREADY_ANSWERED"

    out = real_steps.DATA / "jobs" / "J-DEMO-IN-0001" / "step7"
    stored = {q["subject"]: q for q in json.loads((out / "questions.json").read_text(encoding="utf-8"))}
    assert stored["files:F1|F5"]["answer"]["choice"] == "B"
    assert stored["file:F6"]["answer"]["as_at"] == tb["date_range"]["to"]
    classes = {q["account"]: q["answer"]["account_class"] for q in stored.values() if q.get("origin") == "account_class"}
    assert classes == {"Cash in hand": "bank", "Sundry income": "unclassified"}
    view = {q["kind"]: q for q in routes.labels_queue(JOB)["questions"] if q["answer"]}
    assert {"bank_source", "trial_balance_date", "account_class"} <= set(view)
    assert view["bank_source"]["answer"]["category"] == "Same account: use the bank book"
    rejected = [s for s in json.loads((out / "signoff_items.json").read_text(encoding="utf-8"))
                if s["kind"] == "rejected_answer"]
    assert rejected == []                                                # step 7 accepted every kept answer
