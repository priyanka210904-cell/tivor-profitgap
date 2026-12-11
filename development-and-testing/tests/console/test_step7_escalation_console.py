"""Item 1 of the steps 7-8 audit (2026-10-27): step 7's escalation card in the console and the person's decision
(04 §3.18, §3.18a; 05 UI-C11, UI-E23; owner's answers of 2026-10-27).

The demo job runs the real steps 6 and 7 on the US sample; the recorded separate check is changed so that it keeps
finding one name's label wrong, which stops step 7 (the same failing set twice). The sample's split votes on names
with a large share of the money make the rule table recommend sorting them by hand (registry/escalation_rules.yaml
esc7_split_votes_above_threshold). Everything is written to a temporary folder; the route functions are called
directly.
"""

import json
import re

import pytest

from pg.core.errors import TivorError
from services.api.demo import jobs as routes
from services.api.schemas import Step7EscalationIn
from services.orchestrator import real_steps
from test_step7_console import BANNED, DEMO, _audit_rows, _texts, console  # noqa: F401  (console is a fixture)
from test_step7_retries import Scripted, _category_of, _fill_missing_votes, _finding, _records_of
from test_step7_retries import plain  # noqa: F401  (fixture)


@pytest.fixture
def stops(console, plain, monkeypatch):
    """The separate check finds PK-0001 wrong while `state["wrong"]` is set (as long as no person has sorted it)."""
    state = {"wrong": True}

    def test(task, sub):
        rids = _records_of(task, "PK-0001")[:1]
        if state["wrong"] and rids:
            sub["findings"] = [_finding("F1", rids)]
            sub["verdict"] = "fail"
        return sub
    cats = {"PK-0001": _category_of(plain, "PK-0001")}
    monkeypatch.setattr(real_steps, "ReplayProvider",
                        lambda path: Scripted(vote=_fill_missing_votes(cats), test=test))
    routes.run_all_steps(DEMO)
    return state


def _decide(choice, reason=None):
    return routes.step7_escalation_decide(DEMO, Step7EscalationIn(choice=choice, reason=reason))


def _card():
    return routes.labels_queue(DEMO)["escalation"]


def _gate():
    return json.loads((real_steps.job_dir(routes._job(DEMO)) / "step7" / "gate.json").read_text("utf-8"))


def test_the_stopped_step_shows_choices_then_our_recommendation_with_proof(stops):
    v = routes.labels_queue(DEMO)
    assert v["status"] == "escalated"
    card = v["escalation"]
    # UI-C11: the choices come first, in the 04 §3.18 order, each with its effect worked out by code
    assert list(card) .index("options") < list(card).index("recommendation") < list(card).index("proof")
    assert [o["choice"] for o in card["options"]] == ["label_by_hand", "send_back"]
    assert [o["label"] for o in card["options"]] == ["Sort these names yourself", "Try once more"]
    by_hand, again = card["options"]
    subjects = _gate()["escalation"]["subjects"]
    names = set(subjects["split_votes_above_threshold"]) | set(subjects["wrong_label_names"])
    assert re.match(rf"{len(names)} names? go(es)? to your questions", by_hand["effect"]) and "$" in by_hand["effect"]
    assert "One more try" in again["effect"] and "minutes" in again["effect"] and ".." not in again["effect"]
    rec = card["recommendation"]
    assert (rec["choice"], rec["strength"]) == ("label_by_hand", "strong") and rec["why"] and rec["would_change"]
    assert by_hand["recommended"] and not again["recommended"]
    # every proof line is a figure read again in the original file, with where it is
    assert card["proof"] and all(p["lines"] for p in card["proof"])
    assert all(line["shows"] and re.search(r"line \d+", line["where"]) for p in card["proof"] for line in p["lines"])
    assert card["decision"] is None


def test_the_card_has_no_banned_words(stops):
    text = " ".join(_texts(_card())).lower()
    assert [w for w in BANNED if re.search(rf"\b{re.escape(w)}\b", text)] == []


def test_sorting_by_hand_sends_the_cards_names_to_the_persons_questions(stops):
    names = sorted(set(_gate()["escalation"]["subjects"]["split_votes_above_threshold"])
                   | set(_gate()["escalation"]["subjects"]["wrong_label_names"]))
    stops["wrong"] = False          # the separate check agrees once a person sorts the names
    v = _decide("label_by_hand")
    assert v["status"] == "waiting_person" and v["escalation"] is None
    store = json.loads((real_steps.DATA / "console" / routes._job(DEMO)["code"] / "answers.json").read_text("utf-8"))
    assert store["escalation"][0]["choice"] == "label_by_hand" and store["escalation"][0]["names"] == names
    questions = json.loads((real_steps.job_dir(routes._job(DEMO)) / "step7" / "questions.json").read_text("utf-8"))
    by_hand = sorted(q["subject"].split(":", 1)[1] for q in questions if q.get("why_queued") == ["by_hand"])
    assert by_hand == names                                     # every card name, and no AI sorting was asked
    assert any("sort these names yourself" in s for s in v["sign_off"])        # item 78: the extra try is listed


def test_a_choice_against_our_recommendation_needs_a_reason_listed_at_sign_off(stops):
    with pytest.raises(TivorError) as e:                        # UI-E23: first refused without a reason
        _decide("send_back")
    assert e.value.message == "Tell us why you chose differently."
    v = _decide("send_back", reason="I expect the fresh sorting to agree")
    assert v["status"] == "escalated"                          # the check still finds the same name wrong
    assert v["escalation"]["decision"] is None                 # the new stop is a new card to decide
    assert any("try once more" in s for s in v["sign_off"])
    assert any("Chose differently from our recommendation" in s and "fresh sorting" in s for s in v["sign_off"])


def test_decisions_that_do_not_fit_are_refused_and_every_one_is_logged(stops):
    with pytest.raises(TivorError):
        _decide("approve_anyway")                             # not one of the card's choices
    stops["wrong"] = False
    _decide("label_by_hand")
    rows = [r for r in _audit_rows() if r["action"] == "escalation.decide"]
    assert [r["outcome"] for r in rows] == ["refused", "ok"]
    with pytest.raises(TivorError) as e:                       # step 7 no longer stopped: nothing to decide
        _decide("label_by_hand")
    assert e.value.reason == "NOT_READY"


def test_nothing_to_decide_when_step_7_has_not_stopped(console):
    routes.run_all_steps(DEMO)                               # the plain demo job waits for a person, it does not stop
    with pytest.raises(TivorError) as e:
        _decide("send_back")
    assert e.value.reason == "NOT_READY"
