"""S7-1 (2026-10-27): step 7's questions on the web (02 §19 `questions.list`, `questions.answer`), the web twins of
tools #42 and #43, running the same code (`pg.db.questions`) under row-level security as the API role (U7).

A real database job: steps 6 and 7 run through the engine on the Indian sample with the scripted AI (as
development-and-testing/tests/mcp/test_steps78_engine.py does), so step 7 stops for the person's label questions. The route functions are
called directly with a signed-in person (there is no web sign-in in tests; the HTTP layer is not exercised).
"""

from __future__ import annotations

import json

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api.deps import WebUser
from services.api.routes import questions as routes
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture)
from tests.mcp.test_questions_tools import _call
from tests.mcp.test_steps78_engine import _label_questions, _run_job, _step, job  # noqa: F401  (job is a fixture)


def _me(email: str) -> WebUser:
    with connect() as conn:
        user = conn.execute("SELECT id::text, roles::text[] FROM users WHERE email = %s", (email,)).fetchone()
    return WebUser(user_id=user[0], email=email, display_name="t", roles=tuple(user[1]))


def _body(response) -> dict:
    return json.loads(response.body)




@pytest.fixture()
def waiting(mcp_url, job):
    email, job_id = job
    _run_job(mcp_url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "waiting_person"
    return mcp_url, email, job_id


def test_the_web_list_shows_the_same_questions_as_chat_options_first_then_the_proved_recommendation(waiting):
    url, email, job_id = waiting
    web = _body(routes.questions_list(job_id, user=_me(email)))["questions"]
    chat = _call(url, email, "pg_questions", {"job_id": job_id, "filter": "all"}).structured_content["questions"]
    assert [q["id"] for q in web] == [q["q_id"] for q in chat]                      # U7: the same questions
    assert all(q["step"] == 7 for q in web)
    for w, c in zip(web, chat):
        assert w["text"] == c["text"] and [o["key"] for o in w["options"]] == [o["option_key"] for o in c["options"]]
        assert list(w).index("options") < list(w).index("recommendation")            # U-REC-03: options first
        for o in w["options"]:                                                       # code's effect, or why none
            assert o["effect"] is not None or o["effect_note"]
    with_rec = [q for q in web if q["recommendation"]]
    assert with_rec, "the sample's big names voted unanimously carry a recommendation"
    for q in with_rec:
        r = q["recommendation"]
        assert r["option"] in {o["key"] for o in q["options"]} and r["strength"] in ("strong", "moderate", "weak")
        assert r["confirmed_by_code"] is True and r["proof"]
        for p in r["proof"]:
            assert p["display"] and p["source"] and "line" in p["source"]
            assert p["open"] == f"/api/recommendations/{r['id']}/evidence/{r['proof'].index(p) + 1}/open" or \
                p["open"].startswith(f"/api/recommendations/{r['id']}/evidence/")
            assert "{" not in p["source"]                                            # a file name, not raw ids


def test_a_web_answer_saves_like_chat_and_a_different_choice_needs_a_reason(waiting):
    url, email, job_id = waiting
    me = _me(email)
    q = next(q for q in _body(routes.questions_list(job_id, user=me))["questions"] if q["recommendation"])
    other = next(o["key"] for o in q["options"] if o["key"] != q["recommendation"]["option"])
    with pytest.raises(TivorError) as e:                                             # U-REC-05: refused without one
        routes.questions_answer(job_id, routes.AnswersIn(answers=[routes.AnswerIn(question_id=q["id"], choice=other)]),
                                user=me, key=None)
    assert "reason" in e.value.message
    out = _body(routes.questions_answer(
        job_id, routes.AnswersIn(answers=[routes.AnswerIn(question_id=q["id"], choice=other,
                                                          reason="the client says otherwise")]), user=me, key=None))
    assert out == {"saved": 1, "recompute": "queued"}
    with connect() as conn:
        status, answer, via = conn.execute("SELECT status, answer, answered_via FROM questions WHERE id = %s",
                                           (q["id"],)).fetchone()
        followed = conn.execute("""SELECT followed FROM recommendations WHERE subject_type = 'question'
                                   AND subject_id = %s AND status = 'shown'""", (q["id"],)).fetchone()[0]
    assert (status, answer, via, followed) == ("answered", other, "web", False)


def test_send_answers_finishes_the_sitting(waiting):
    """05 §6.7 "Send answers" -> questions.finish (it answered 404, "This part isn't available yet"). Since c67f41e
    (2026-11-11) it marks the answered questions finished and says how many (pg.db.questions.finish); open ones stay
    open for the timeout in Rules."""
    url, email, job_id = waiting
    me = _me(email)
    q = next(q for q in _body(routes.questions_list(job_id, user=me))["questions"] if q["kind"] == "label")
    routes.questions_answer(job_id, routes.AnswersIn(answers=[routes.AnswerIn(
        question_id=q["id"], choice=q["options"][0]["key"], reason="first look")]), user=me, key=None)
    out = _body(routes.questions_finish(job_id, user=me, key=None))
    with connect() as conn:
        finished, unfinished_answered = conn.execute(
            """SELECT count(*) FILTER (WHERE finished_at IS NOT NULL),
                      count(*) FILTER (WHERE finished_at IS NULL AND status IN ('answered', 'assumed'))
               FROM questions WHERE job_id = %s""", (job_id,)).fetchone()
    assert out == {"finished": finished} and finished >= 1 and unfinished_answered == 0


def test_another_category_replaces_the_option_answer_and_step_7_reads_it(waiting):
    """J-2026-AFE04F: a name the voters could not sort was offered only "unsorted" or "Other", and a question holds at
    most 4 choices, so no answer could pass step 7. Each label question now lists every category that fits its money's
    direction; the one picked (labels.decide, also on an answered question) is the answer step 7 reads. Since the
    2026-11-13 merges the list gives each category as {key, label} (as apps/web reads it) and labels.decide is
    services/api/routes/labels.py."""
    from pg.labels.db import read_answers
    from pg.labels.registry import load_labels
    from services.api.routes import labels as label_routes
    url, email, job_id = waiting
    me = _me(email)
    reg = load_labels()
    labels = [q for q in _body(routes.questions_list(job_id, user=me))["questions"] if q["kind"] == "label"]
    q = labels[0]
    ids = [c["key"] for c in q["categories"]]
    assert ids and "unknown" not in ids and "unsorted_assumed" not in ids
    wrong = next(k for k, c in reg.categories.items()
                 if k not in ids and c.direction != "both" and k not in ("unknown", "unsorted_assumed"))
    with pytest.raises(TivorError) as e:                                   # a category for money going the other way
        label_routes.labels_decide(job_id, label_routes.LabelsIn(items=[label_routes.LabelIn(q_id=q["id"],
                                                                                             category=wrong)]),
                                   user=me, key=None)
    assert e.value.reason == "SCHEMA" and "direction" in e.value.message
    routes.questions_answer(job_id, routes.AnswersIn(answers=[routes.AnswerIn(       # answered first with an option
        question_id=q["id"], choice=q["options"][0]["key"], reason="first look")]), user=me, key=None)
    pick = ids[-1]
    assert _body(label_routes.labels_decide(job_id, label_routes.LabelsIn(items=[label_routes.LabelIn(
        q_id=q["id"], category=pick)]), user=me, key=None)) == {"saved": 1}
    with connect() as conn:
        answers, _ = read_answers(conn, job_id)
    assert any(a.get("category") == pick for a in answers), answers


def test_an_answer_that_is_not_an_option_is_refused(waiting):
    url, email, job_id = waiting
    me = _me(email)
    q = _body(routes.questions_list(job_id, user=me))["questions"][0]
    with pytest.raises(TivorError) as e:
        routes.questions_answer(job_id, routes.AnswersIn(answers=[routes.AnswerIn(question_id=q["id"], choice="Z")]),
                                user=me, key=None)
    assert e.value.reason == "SCHEMA"


def test_web_answers_reach_step_7_like_chat_answers(waiting):
    """The person answers every open label question on the web with the option the records support; step 7 runs
    again on the engine's next look and passes."""
    from tests.mcp.test_steps78_engine import TRUTH, _folder
    from pg.labels.registry import load_labels
    url, email, job_id = waiting
    me = _me(email)
    names = {n["party_key"]: n["name_as_printed"]
             for n in json.loads((_folder() / "step7" / "names.json").read_text(encoding="utf-8"))}
    reg = load_labels()
    web = {q["id"]: q for q in _body(routes.questions_list(job_id, user=me))["questions"]}
    answers = []
    for q in _label_questions(url, email, job_id):
        want = reg.categories[TRUTH[names[q["party_key"]]]].label
        key = next((o["key"] for o in web[q["q_id"]]["options"] if o["label"] == want), None)
        assert key is not None, q
        rec = web[q["q_id"]]["recommendation"]
        answers.append(routes.AnswerIn(question_id=q["q_id"], choice=key,
                                       reason=None if rec and rec["option"] == key else "agrees with the records"))
    routes.questions_answer(job_id, routes.AnswersIn(answers=answers), user=me, key=None)
    _run_job(url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "passed"
