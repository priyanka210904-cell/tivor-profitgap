"""The console screen for step 7's person question (D-63; part 4.6; owner 2026-10-27: use the question text and
options step 7 already writes). On the US demo job one recorded person vote is changed (development-and-testing/tests/steps78/
test_person_vote.py `Votes`), so the votes on JORDAN RIVERS split and step 7 asks a person whether the payee is a
person or a business; the question never holds the step.
"""

import json
import re

import pytest

from pg.core.errors import TivorError
from services.api.demo import jobs as routes
from services.api.schemas import Step7AnswerIn
from services.orchestrator import real_steps
from test_person_vote import Votes
from test_step7_console import BANNED, DEMO, _texts, console  # noqa: F401  (console is a fixture)


@pytest.fixture(autouse=True)
def split(monkeypatch):
    monkeypatch.setattr(real_steps, "ReplayProvider", lambda path: Votes({"JORDAN RIVERS": "no"}))


def _person():
    routes.run_all_steps(DEMO)
    return [q for q in routes.labels_queue(DEMO)["questions"] if q["kind"] == "person"]


def test_the_person_question_shows_step_7s_text_and_options_and_does_not_hold_the_step(console):
    [q] = _person()
    assert q["text"] == "Is JORDAN RIVERS a person (an individual) or a business?"
    assert [o["label"] for o in q["options"]] == ["A person", "A business or other body"]
    assert q["blocks"] is False and q["money"].startswith("$") and q["answer"] is None
    text = " ".join(_texts([q])).lower()
    assert [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)] == []


def test_an_answer_is_kept_reaches_step_7_and_cannot_be_given_twice(console):
    [q] = _person()
    routes.labels_decide(DEMO, Step7AnswerIn(question_id=q["question_id"], option="B"))
    [again] = [x for x in routes.labels_queue(DEMO)["questions"] if x["kind"] == "person"]
    assert again["answer"]["option"] == "B"
    out = real_steps.DATA / "jobs" / "J-DEMO-0001" / "step7"
    stored = next(x for x in json.loads((out / "questions.json").read_text(encoding="utf-8")) if x.get("origin") == "person")
    assert stored["answer"]["is_person"] == "no" and stored["answer"]["choice"] == "B"
    with pytest.raises(TivorError) as e:
        routes.labels_decide(DEMO, Step7AnswerIn(question_id=again["question_id"], option="A"))
    assert e.value.reason == "ALREADY_ANSWERED"


def test_a_choice_that_is_not_offered_is_refused(console):
    [q] = _person()
    with pytest.raises(TivorError):
        routes.labels_decide(DEMO, Step7AnswerIn(question_id=q["question_id"], option="C"))
