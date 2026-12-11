"""Item 1 of the steps 7-8 audit (2026-10-27): the job engine's step-7 escalation (04 §3.18, §3.18a; owner's answers
of 2026-10-27). Step 7 opens with the two choices of the 04 table; `label_by_hand` records the card's names and grants
one more try; a choice against our recommendation needs the person's reason; the web route decides through the same
code as tool #90.

The engine runs with scripted steps (development-and-testing/tests/orchestrator/test_engine.py); step 7's card is the gate record the real
step writes in the job's files (written here by hand).
"""

from __future__ import annotations

import json

import pytest

from pg.core import canonical
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine
from tests.orchestrator.test_engine import FakeStep, _cancel_test_jobs, _defs, _escalations, _new_job, _run, _steps  # noqa: F401

CARD = {"step": 7, "choices": ["label_by_hand", "send_back"],
        "subjects": {"split_votes_above_threshold": ["PK-0002", "PK-0001"], "wrong_label_names": ["PK-0001"],
                     "vote_tasks_rejected": []},
        "recommendation": {"option": "label_by_hand", "strength": "strong", "rule_id": "esc7_split_votes_above_threshold"}}


@pytest.fixture
def stopped(tmp_path, monkeypatch):
    """A job whose step 7 stopped after its tries, with the real step's card in the job's files."""
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path))
    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job,)).fetchone()[0]
    canonical.write(tmp_path / "jobs" / code / "step7" / "gate.json", {"status": "escalated", "escalation": CARD})
    _run(job, _defs(s7=FakeStep("7", ["fail:a", "fail:b", "fail:c", "pass"])))
    return job


def _esc_id(job):
    with connect() as conn:
        return str(conn.execute("SELECT id FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job,)).fetchone()[0])


def _decide(job, kind, note=""):
    with connect() as conn:
        return engine.decide_escalation(conn, _esc_id(job), decided_by=mock.ANALYST_ID, kind=kind, via="web", note=note)


def test_step_7_opens_with_the_two_choices_of_the_04_table(stopped):
    assert _steps(stopped)["7"][:2] == ("escalated", 3)
    assert _escalations(stopped) == [("7", "retry_limit", ["label_by_hand", "send_back"])]


def test_label_by_hand_records_the_cards_names_and_grants_one_more_try(stopped):
    _decide(stopped, "label_by_hand")
    status, attempt, max_attempts = _steps(stopped)["7"]
    assert (status, max_attempts) == ("retrying", 4)
    with connect() as conn:
        payload = json.loads(bytes(conn.execute(
            "SELECT payload_enc FROM human_decisions WHERE job_id = %s AND kind = 'label_by_hand'",
            (stopped,)).fetchone()[0]))
    assert payload["names"] == ["PK-0001", "PK-0002"]          # split votes and wrong labels, once each
    assert (payload["recommended"], payload["followed"]) == ("label_by_hand", True)


def test_a_choice_against_our_recommendation_needs_a_reason(stopped):
    with pytest.raises(TivorError) as e:
        _decide(stopped, "send_back")
    assert e.value.message == "Tell us why you chose differently."
    _decide(stopped, "send_back", note="a fresh sorting should agree")
    with connect() as conn:
        payload = json.loads(bytes(conn.execute(
            "SELECT payload_enc FROM human_decisions WHERE job_id = %s AND kind = 'send_back'", (stopped,)).fetchone()[0]))
    assert payload["followed"] is False and payload["note"] == "a fresh sorting should agree"
    assert _steps(stopped)["7"][2] == 4


def test_a_choice_the_card_does_not_offer_is_refused(stopped):
    with pytest.raises(TivorError) as e:
        _decide(stopped, "exclude_file")
    assert e.value.reason == "SCHEMA"


def test_label_by_hand_with_no_names_on_the_card_is_refused(stopped, tmp_path):
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (stopped,)).fetchone()[0]
    empty = dict(CARD, subjects={"split_votes_above_threshold": [], "wrong_label_names": [], "vote_tasks_rejected": []})
    canonical.write(tmp_path / "jobs" / code / "step7" / "gate.json", {"status": "escalated", "escalation": empty})
    with pytest.raises(TivorError) as e:
        _decide(stopped, "label_by_hand")
    assert e.value.message == "There are no names on this card to label by hand."


def test_the_web_route_is_registered_at_the_architecture_path():
    from services.api.main import app
    assert set(app.openapi()["paths"]["/api/escalations/{escalation_id}/decide"]) == {"post"}
