"""Step 8 in the console: after step 7 passes, the demo job runs the real step 8 (every figure computed twice, both
results byte-equal); `compute.status` (02 §19: GET /api/jobs/{job_id}/compute) shows its checks, the owner-approved
headline figures with their trust labels in words, what matching found, and the questions step 8 raised.

Expected figures come from the generator's answer key (development-and-testing/testdata/sample78/key.json), formatted here with the one
server formatter (CLAUDE.md §9.2 item 24); never from an engine.
"""

import copy
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from pg.compute.registry import load_metrics
from pg.core.format import fmt
from pg.core.registry import settings
from services.api import mock
from services.api.demo import jobs as routes
from services.api.schemas import JobIn
from services.orchestrator import real_steps
from scripts import sample_steps as S
from test_step7_console import BANNED, _texts

DEMO = mock.JOB_ID
T0 = datetime(2026, 10, 15, 9, 0, tzinfo=timezone.utc)
KEY = json.loads((S.SAMPLE / "key.json").read_text(encoding="utf-8"))


@pytest.fixture
def console(tmp_path, monkeypatch):
    monkeypatch.setattr(real_steps, "DATA", tmp_path / "data")
    clock = {"now": T0}
    monkeypatch.setattr(real_steps, "now", lambda: clock["now"])
    saved = copy.deepcopy(mock.JOBS)
    yield clock
    mock.JOBS.clear()
    mock.JOBS.update(saved)


def _steps(view):
    return {s["step"]: s for s in view["steps"]}


def _through_step8(console):
    """The person answers as the sample's recorded person did (the answers the key assumes); the rest time out."""
    from services.api.schemas import Step7AnswerIn
    routes.run_all_steps(DEMO)                        # step 7 waits for a person
    replay = json.loads((S.SAMPLE / "replay" / "label_answers.json").read_text(encoding="utf-8"))
    true = {a["party_key"]: a["category"] for a in replay["answers"]}
    for q in routes.labels_queue(DEMO)["questions"]:
        pk = q["question_id"] and json.loads((real_steps.DATA / "jobs" / "J-DEMO-0001" / "step7" / "questions.json")
                                              .read_text(encoding="utf-8"))
        subject = next(x["subject"] for x in pk if x["question_id"] == q["question_id"])
        if q["kind"] == "label" and subject.split(":", 1)[1] in true:
            cat = true[subject.split(":", 1)[1]]
            opt = next((o["id"] for o in q["options"] if o["category"] == cat), None)
            differs = q["recommendation"] and q["recommendation"]["option"] != opt
            routes.labels_decide(DEMO, Step7AnswerIn(question_id=q["question_id"], option=opt,
                                                     category=None if opt else cat,
                                                     reason="As the recorded answer." if differs or not opt else None))
    console["now"] = T0 + timedelta(minutes=31)       # what is left times out (item 92)
    return routes.run_all_steps(DEMO)


def test_step8_waits_for_step7(console):
    view = routes.run_all_steps(DEMO)
    assert _steps(view)[7]["status"] == "waiting_person" and _steps(view)[8]["status"] == "locked"
    assert routes.compute_status(DEMO)["ran"] is False


def test_step8_runs_for_real_after_step7(console):
    view = _through_step8(console)
    steps = _steps(view)
    assert steps[7]["status"] == "passed" and steps[8]["status"] == "passed" and steps[8]["real"]
    assert steps[9]["status"] == "skipped"                     # not built
    assert steps[10]["status"] == "locked"                     # waits for a gate PASS on a locked model version
    assert all(steps[n]["status"] == "locked" for n in range(11, 16))
    assert view["status"] == "running" and "9" in view["status_note"] and "not built" in view["status_note"].lower()


def test_the_view_shows_checks_agreement_and_version(console):
    _through_step8(console)
    v = routes.compute_status(DEMO)
    assert v["ran"] and v["status"] == "passed"
    assert len(v["checks"]) == 9 and all(c["ok"] for c in v["checks"]) and all(c["text"] for c in v["checks"])
    assert v["both_agree"] is True and v["version"] == "1" and len(v["fingerprint"]) == 12


def test_headline_figures_equal_the_answer_key(console):
    _through_step8(console)
    v = routes.compute_status(DEMO)
    reg = load_metrics()
    headline = settings()["compute_test"]["headline_metrics"]
    assert [r["id"] for r in v["headline"]] == headline and v["periods"] == ["FY2022", "FY2023", "ALL"]
    for row in v["headline"]:
        md = reg.metrics[row["id"]].raw
        assert row["name"] == md["display_name"]
        for period in v["periods"]:
            want = KEY["metrics"][period].get(row["id"])
            if want is None:
                continue
            cell = row["cells"][period]
            assert cell["display"] == fmt(Decimal(want), md["display"], currency="USD"), (row["id"], period)
            assert cell["trust"], (row["id"], period)


def test_trust_labels_are_words(console):
    _through_step8(console)
    cells = {(r["id"], p): c for r in routes.compute_status(DEMO)["headline"] for p, c in r["cells"].items()}
    assert cells[("after_interest_cash", "FY2023")]["trust"] == "! Assumption: needs a look"    # owner decision 5
    assert cells[("revenue_invoiced", "FY2023")]["trust"] == "✓ Checked: one source"
    assert all("%" not in c["trust"] for c in cells.values())                                   # U5


def test_matching_and_questions_are_listed(console):
    _through_step8(console)
    v = routes.compute_status(DEMO)
    m = v["matching"]
    assert m["matched"] == str(len(KEY["matches"])) and m["cut_off_by_the_limit"] == "0"
    assert all(q["text"] for q in v["questions"])
    assert any("borrowing" in q["text"].lower() or "interest" in q["text"].lower() for q in v["questions"])   # X-06


def test_the_screen_has_no_banned_words(console):
    _through_step8(console)
    text = " ".join(_texts(routes.compute_status(DEMO)) + _texts(routes.get_job(DEMO))).lower()
    assert [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)] == []


def test_a_job_without_a_sample_never_reaches_step8(console):
    created = routes.create_job(JobIn(client_id=mock.CLIENT_ID, problem="A new synthetic job."))
    view = routes.run_all_steps(created["id"])
    assert _steps(view)[8]["status"] == "locked"
    assert routes.compute_status(created["id"])["ran"] is False


# ---------------------------------------------------------------- item 93: a later step goes stale when step 7 changes

def test_an_answer_after_step8_makes_step8_stale_until_run_again(console):
    """Item 93 (CLAUDE.md §9.2; 02 step_status_t `stale`): an answer re-runs step 7, so step 8's figures are out of
    date: the step says so and its old figures are not shown as current. "Run all" brings it up to date."""
    from services.api.schemas import Step7AnswerIn
    _through_step8(console)
    before = {(r["id"], p): c for r in routes.compute_status(DEMO)["headline"] for p, c in r["cells"].items()}
    assert before[("customer_collections", "FY2023")]["trust"] == "! Assumption: needs a look"   # advance timed out
    advance = next(q for q in routes.labels_queue(DEMO)["questions"]      # the receipt question, not the
                   if q["kind"] == "warning_word" and q["text"].startswith("This receipt"))   # related party's (8a, Q15)
    routes.labels_decide(DEMO, Step7AnswerIn(question_id=advance["question_id"], option="C"))    # an advance: held
    job = routes.get_job(DEMO)
    step8 = _steps(job)[8]
    assert step8["status"] == "stale" and "run the steps again" in step8["note"].lower()
    v = routes.compute_status(DEMO)
    assert v["status"] == "stale" and "headline" not in v and "out of date" in v["status_text"].lower()
    after = _steps(routes.run_all_steps(DEMO))
    assert after[8]["status"] == "passed"
    now = {(r["id"], p): c for r in routes.compute_status(DEMO)["headline"] for p, c in r["cells"].items()}
    assert now[("customer_collections", "FY2023")]["trust"] == "✓ Checked: one source"     # answered: no assumption


def test_an_answer_before_step8_ran_does_not_make_it_stale(console):
    from services.api.schemas import Step7AnswerIn
    routes.run_all_steps(DEMO)
    q = next(q for q in routes.labels_queue(DEMO)["questions"] if q["blocks"])
    routes.labels_decide(DEMO, Step7AnswerIn(question_id=q["question_id"], option=q["recommendation"]["option"]))
    assert _steps(routes.get_job(DEMO))[8]["status"] == "locked"
