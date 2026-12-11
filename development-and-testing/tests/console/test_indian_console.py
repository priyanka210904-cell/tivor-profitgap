"""The console runs steps 6 to 8 on the pack's Indian synthetic data (06 §3.5 G-IN, `development-and-testing/testdata/sample_in`; owner choice
2026-10-16: steps 7 and 8 run on the pack's Indian data, and the console lists that job first).

Expected figures come from the Indian generator's answer key (development-and-testing/testdata/sample_in/key.json), formatted here with the one
server formatter (CLAUDE.md §9.2 item 24) in rupees with lakh grouping; never from an engine.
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
from services.api.schemas import Step7AnswerIn
from services.orchestrator import real_steps
from test_step7_console import BANNED, _texts

JOB = mock.JOB_IN_ID
SAMPLE = real_steps.SAMPLES[JOB]
KEY = json.loads((SAMPLE / "key.json").read_text(encoding="utf-8"))
T0 = datetime(2026, 10, 16, 9, 0, tzinfo=timezone.utc)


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
    routes.run_all_steps(JOB)                         # step 7 waits for a person
    replay = json.loads((SAMPLE / "replay" / "label_answers.json").read_text(encoding="utf-8"))
    true = {a["party_key"]: a["category"] for a in replay["answers"]}
    stored = json.loads((real_steps.DATA / "jobs" / "J-DEMO-IN-0001" / "step7" / "questions.json").read_text(encoding="utf-8"))
    for q in routes.labels_queue(JOB)["questions"]:
        subject = next(x["subject"] for x in stored if x["question_id"] == q["question_id"])
        if q["kind"] == "label" and subject.split(":", 1)[1] in true:
            cat = true[subject.split(":", 1)[1]]
            opt = next((o["id"] for o in q["options"] if o["category"] == cat), None)
            differs = q["recommendation"] and q["recommendation"]["option"] != opt
            routes.labels_decide(JOB, Step7AnswerIn(question_id=q["question_id"], option=opt,
                                                    category=None if opt else cat,
                                                    reason="As the recorded answer." if differs or not opt else None))
    console["now"] = T0 + timedelta(minutes=31)       # what is left times out (item 92)
    return routes.run_all_steps(JOB)


def test_the_indian_job_is_listed_first(console):
    items = routes.list_jobs()["items"]
    assert items[0]["id"] == JOB and items[0]["code"] == "J-DEMO-IN-0001"
    assert mock.CLIENTS[mock.CLIENT_IN_ID]["currency"] == "INR" and mock.CLIENTS[mock.CLIENT_IN_ID]["country"] == "IN"


def test_the_checked_files_are_the_indian_samples(console):
    names = sorted(f["name"] for f in real_steps.checked_files(mock.JOBS[JOB]))
    assert names == sorted(p.name for p in (SAMPLE / "source").iterdir())


def test_steps_6_to_8_run_for_real_on_the_indian_data(console):
    view = _through_step8(console)
    steps = _steps(view)
    assert steps[6]["status"] == "passed" and steps[7]["status"] == "passed"
    assert steps[8]["status"] == "passed" and steps[8]["real"]


def test_headline_figures_equal_the_indian_answer_key_in_rupees(console):
    _through_step8(console)
    v = routes.compute_status(JOB)
    reg = load_metrics()
    assert [r["id"] for r in v["headline"]] == settings()["compute_test"]["headline_metrics"]
    assert v["periods"] == ["FY23-24", "FY24-25", "FY25-26", "FY26-27", "ALL"]
    checked = 0
    for row in v["headline"]:
        md = reg.metrics[row["id"]].raw
        for period in v["periods"]:
            want = KEY["metrics"][period].get(row["id"])
            if want is None:
                continue
            assert row["cells"][period]["display"] == fmt(Decimal(want), md["display"], currency="INR"), (row["id"], period)
            checked += 1
    assert checked > 0
    revenue = next(r for r in v["headline"] if r["id"] == "revenue_invoiced")["cells"]["FY24-25"]["display"]
    assert revenue.startswith("₹")


def test_the_screens_have_no_banned_words(console):
    _through_step8(console)
    text = " ".join(_texts(routes.compute_status(JOB)) + _texts(routes.get_job(JOB))
                    + _texts(routes.labels_queue(JOB))).lower()
    assert [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)] == []
