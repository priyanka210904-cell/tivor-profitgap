"""A person sorts a step-7 name by hand with any category (labels.decide), on the web or in chat. A name with money both
ways has one question per direction; the category's direction picks the question (J-2026-C5111D, 2026-11-11)."""

from types import SimpleNamespace

import pytest

from pg.core.errors import TivorError
from pg.labels import decide

USER = SimpleNamespace(user_id="owner", roles=["analyst"])


class Conn:
    def execute(self, *a):
        return SimpleNamespace(fetchone=lambda: None)


@pytest.fixture()
def two_way(monkeypatch):
    rows = [{"q_id": "q-in", "party_key": "PK-0004", "q": {"direction": "in"}},
            {"q_id": "q-out", "party_key": "PK-0004", "q": {"direction": "out"}},
            {"q_id": "q-one", "party_key": "PK-0012", "q": {}}]
    monkeypatch.setattr(decide, "_job", lambda conn, job_id: ("c", "owner", "USD"))
    monkeypatch.setattr(decide, "_open_questions", lambda conn, job_id, client_id, **kw: [] if kw.get("fork") ==
                        decide.CLASS_FORK else
                        rows + ([{"q_id": "q-done", "party_key": "PK-0021", "q": {}}] if kw.get("include_answered") else []))
    monkeypatch.setattr(decide, "_names", lambda conn, job_id: {"PK-0004": "DEMO HOLDINGS LLC", "PK-0012": "JORDAN RIVERS",
                                                                "PK-0021": "RIVERBEND TRADERS"})


def test_the_categorys_direction_picks_the_question_of_a_two_way_name(two_way):
    out = decide.decide_check(Conn(), USER, "job", [{"name": "DEMO HOLDINGS LLC", "category": "related_party_out"},
                                                     {"name": "JORDAN RIVERS", "category": "salaries"}])
    assert [c["q_id"] for c in out["items"]] == ["q-out", "q-one"]


def test_both_directions_of_one_name_can_be_sorted_together(two_way):
    out = decide.decide_check(Conn(), USER, "job", [{"name": "DEMO HOLDINGS LLC", "category": "related_party_in"},
                                                     {"name": "DEMO HOLDINGS LLC", "category": "related_party_out"}])
    assert [c["q_id"] for c in out["items"]] == ["q-in", "q-out"]


def test_a_question_can_be_named_by_its_id_and_a_category_must_fit_its_direction(two_way):
    out = decide.decide_check(Conn(), USER, "job", [{"q_id": "q-in", "category": "financing_in"}])
    assert out["items"][0]["q_id"] == "q-in" and out["items"][0]["name"] == "DEMO HOLDINGS LLC"
    with pytest.raises(TivorError):
        decide.decide_check(Conn(), USER, "job", [{"q_id": "q-in", "category": "salaries"}])


def test_the_web_gets_the_categories_each_open_question_may_take(two_way):
    got = decide.choices(Conn(), "job")
    assert {c["key"] for c in got["q-in"]} >= {"financing_in", "related_party_in"}
    assert all(c["key"] not in ("unknown", "unsorted_assumed", "salaries") for c in got["q-in"])
    assert "salaries" in {c["key"] for c in got["q-one"]}


def test_the_web_route_exists():
    from services.api.routes import labels as routes
    assert any(r.path == "/api/jobs/{job_id}/labels" and "POST" in r.methods for r in routes.router.routes)


def test_an_answered_question_can_be_changed_to_any_category_until_sign_off(two_way):
    assert "q-done" in decide.choices(Conn(), "job")
    out = decide.decide_check(Conn(), USER, "job", [{"name": "RIVERBEND TRADERS", "category": "customer_receipts"}])
    assert out["items"][0]["q_id"] == "q-done"


@pytest.fixture()
def account_class(monkeypatch, two_way):
    """Step 7 asks "Which class does this account belong to?" for an account ledger; option B is "choose its class
    from the list" (2026-11-19: the web could not send the class, so a B answer left step 7 waiting for ever)."""
    labels = decide._open_questions
    acc = [{"q_id": "q-acc", "party_key": "ACC-0001", "q": {"account": "Canara Bank Book"}}]
    monkeypatch.setattr(decide, "_open_questions", lambda conn, job_id, client_id, **kw:
                        acc if kw.get("fork") == decide.CLASS_FORK else labels(conn, job_id, client_id, **kw))


def test_the_web_gets_the_account_classes_for_an_account_class_question(account_class):
    got = decide.choices(Conn(), "job")
    assert {"bank", "loans", "payables"} <= {c["key"] for c in got["q-acc"]}
    assert "salaries" in {c["key"] for c in got["q-one"]}          # the payment questions keep their categories


def test_a_class_from_the_list_is_recorded_as_the_accounts_class(account_class):
    out = decide.decide_check(Conn(), USER, "job", [{"q_id": "q-acc", "category": "bank"}])
    assert out["items"] == [{"q_id": "q-acc", "name": "Canara Bank Book", "account_class": "bank"}]
    with pytest.raises(TivorError):                                    # a payment category is not an account class
        decide.decide_check(Conn(), USER, "job", [{"q_id": "q-acc", "category": "salaries"}])


def test_the_class_decision_is_what_step_7_reads_as_the_answer():
    from pg.labels.db import _one
    q = {"subject": "account:ACC-0001", "origin": "account_class", "conservative_option": "A",
         "options": [{"id": "A", "account_class": "unclassified"}, {"id": "B", "account_class": None}]}
    assert _one(q, "B", None, "owner", "t", None) is None              # B alone names no class: still open
    got = _one(q, "B", {"account_class": "bank"}, "owner", "t", None)
    assert got["account_key"] == "ACC-0001" and got["account_class"] == "bank"
