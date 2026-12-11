"""Step 7's account-class question answered through the shared answer path (web and chat), 2026-11-19.

Found on job J-2026-A7D807: step 7 asked "Which class does this account belong to?" about a bank book, but for a
database job nothing could save the class behind option B ("Choose its class from the list"): only the option letter
was saved, so step 7 kept waiting. Now:

- the question lists the account and the classes of registry/labels.yaml, and marks the option that needs one;
- option B is refused without a class from that list, and a class is refused on any other answer;
- the class is saved as a `decide_label` decision `{"q_id", "account_class"}`, which step 7 reads; step 7 then treats
  the bank book's lines as bank lines and posts its votes;
- the job page lists "Answer 1 question" with a link to the Questions page.

The job is the Indian synthetic sample (06 §3.5 G-IN) on a fresh client of its own, recorded without the bank book's
class fact (the other sample facts stay). Made-up data only (S6).
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest

from pg.core.errors import TivorError
from pg.db import questions as Q
from pg.db.connect import connect
from pg.labels import db as labels_db
from services.api import mock
from tests.mcp import test_steps78_engine as E
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_steps78_engine import _folder, _open_tasks, _run_job, _step
from tests.mcp.test_steps78_engine import job  # noqa: F401  (fixture: the engine job, steps 0-6 done)

BOOK = "Current account - bank"          # the sample's bank book (sample_in/key.json ledgers F1)


@pytest.fixture()
def asked(person, tmp_path, monkeypatch, request, mcp_url):  # noqa: F811
    """The engine job on a fresh client whose bank book has no class yet: step 7 asks and waits."""
    client_id = str(uuid.uuid4())
    c = dict(mock.CLIENTS[mock.CLIENT_IN_ID], id=client_id, code=f"IN-{client_id[:6].upper()}")
    monkeypatch.setattr(mock, "CLIENT_IN_ID", client_id)
    monkeypatch.setitem(mock.CLIENTS, client_id, c)
    record = E._record_sample_facts

    def without_book_class(conn, cid, user_id):
        record(conn, cid, user_id, skip=(BOOK,))
    monkeypatch.setattr(E, "_record_sample_facts", without_book_class)
    email, job_id = request.getfixturevalue("job")
    _run_job(mcp_url, email, job_id, until=7)
    return email, job_id, client_id


def _owner():
    return SimpleNamespace(user_id=mock.ANALYST_ID, roles=("analyst",))


def _class_question(conn, client_id, job_id):
    [q] = [q for q in Q.rows(conn, client_id, job_id) if "classes" in q]
    return q


def test_the_question_names_the_account_lists_the_classes_and_nothing_else_is_asked(asked):
    _, job_id, client_id = asked
    assert _step(job_id, 7)[0] == "waiting_person"
    assert _open_tasks(job_id) == []                       # no vote and no label check before the answer
    with connect() as conn:
        q = _class_question(conn, client_id, job_id)
    assert q["account"] == BOOK
    assert [(o["option_key"], o["needs"]) for o in q["options"]] == [("A", None), ("B", "class")]
    assert {"key": "bank", "label": "Cash and bank accounts"} in q["classes"]


@pytest.mark.parametrize("answer, why", [
    ({"choice": "B"}, "needs the account's class"),
    ({"choice": "B", "account_class": "not_a_class"}, "needs the account's class"),
    ({"choice": "A", "account_class": "bank"}, "Only the choice that asks"),
])
def test_a_class_is_required_for_b_from_the_list_and_refused_elsewhere(asked, answer, why):
    _, job_id, client_id = asked
    with connect() as conn:
        q = _class_question(conn, client_id, job_id)
        with pytest.raises(TivorError) as err:
            Q.answer_check(conn, _owner(), job_id, [dict(answer, q_id=q["q_id"])])
    assert why in err.value.message


def test_the_job_page_links_the_open_question(asked):
    from services.api.routes.jobs import question_need
    _, job_id, _ = asked
    with connect() as conn:
        assert question_need(conn, {"id": job_id}) == [{
            "type": "questions", "text": "Answer 1 question so the job can carry on.",
            "href": f"/jobs/{job_id}/questions", "fileName": None, "askFor": None}]


def test_b_with_bank_is_saved_as_a_decision_and_step_7_labels_the_book_as_bank(asked, mcp_url):
    email, job_id, client_id = asked
    with connect() as conn:
        q = _class_question(conn, client_id, job_id)
        Q.answer_apply(conn, _owner(), job_id, [{"q_id": q["q_id"], "choice": "B", "account_class": "bank"}],
                       False, "web")
        answers, _ = labels_db.read_answers(conn, job_id)
        key = [a for a in answers if "account_key" in a]
    assert [(a["account_class"], a["by"]) for a in key] == [("bank", mock.ANALYST_ID)]
    done = _run_job(mcp_url, email, job_id, until=7)
    assert "label_vote" in done and "label_test" in done   # the votes and the label check now run
    labels = json.loads((_folder() / "step7" / "labels.json").read_text(encoding="utf-8"))
    book = {rid: lab for rid, lab in labels.items() if rid.startswith("F1-")}
    sample = json.loads((E.SAMPLE_IN / "proved" / "F1.extraction.json").read_text(encoding="utf-8"))
    parents = {r["record_id"] for r in sample["records"] if r.get("is_composite")}
    assert book and all(lab["account_class"] == "bank" for lab in book.values())
    # every line is labelled; a composite "(as per details)" parent is not (its split lines are, so nothing counts twice)
    assert {rid for rid, lab in book.items() if lab["category"] in ("n/a", "unknown")} == parents & set(book)


def test_a_question_only_the_timeout_settled_opens_again_when_step_7_holds_it(asked):
    """J-2026-A7D807's Q7-0001 was settled by the timeout before this rule. When step 7 holds it again, its row is open
    again (the job page links it) and the timeout's answer stays in the history."""
    _, job_id, client_id = asked
    with connect() as conn:
        q = _class_question(conn, client_id, job_id)
        side = labels_db._sidecar(labels_db.client_dek(conn, client_id)[0], client_id, job_id, q["q_id"])["question"]
        fork = {labels_db.fork_key(side): q["q_id"]}
        labels_db.record_timeouts(conn, job_id, [dict(side, answer={"via": "timeout"})], fork)
        assert conn.execute("SELECT status FROM questions WHERE id = %s", (q["q_id"],)).fetchone()[0] == "assumed"
        labels_db.record_questions(conn, job_id, [dict(side, answer=None)], {}, asked_at="2026-11-19T00:00:00+00:00")
        status, answer = conn.execute("SELECT status, answer FROM questions WHERE id = %s", (q["q_id"],)).fetchone()
        history = conn.execute("SELECT answer, via FROM question_answers WHERE question_id = %s",
                               (q["q_id"],)).fetchall()
    assert (status, answer) == ("open", None) and history == [("assumption", "timeout")]
