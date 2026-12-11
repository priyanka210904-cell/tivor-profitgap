"""KM-14: the step 9/11 reading tools and the answer commit (03 #42-#45), and the route table of 03 §6.5.

Questions, options, recommendations and issues are written here directly, the way step 9 and step 11 code will
write them (Priyanka's steps). The tools are tested on what they show and refuse.
"""

from __future__ import annotations

import uuid

import mcp.types as types
import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator import hooks
from services.orchestrator.routes import ROUTES
from tests.conftest import session_call
from tests.mcp.test_queue import _new_analyst, _reason

OWNER = "analyst@tivor.local"


def _call(url, email, name, args=None, elicit=None):
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


def _accept():
    async def answer(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return answer


@pytest.fixture()
def job():
    with connect() as conn:
        job_id = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot) VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}')
               RETURNING id""", (mock.CLIENT_ID, f"Q-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
    yield job_id
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status = 'queued'", (job_id,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job_id,))


def _question(job_id: str, status: str = "open", recommended: str | None = "B", ordinal: int = 1) -> str:
    with connect() as conn:
        qid = str(conn.execute(
            """INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                      conservative_option, status)
               VALUES (%s, %s, %s, 'fork', 9, %s, %s, 'A', %s) RETURNING id""",
            (job_id, mock.CLIENT_ID, f"fork-{uuid.uuid4().hex[:6]}", ordinal,
             b"Is the owner's salary a business cost or a drawing? (synthetic)", status)).fetchone()[0])
        for key, label, ref in (("A", b"Drawing", None), ("B", b"Business cost", "scn:salary_as_cost")):
            conn.execute(
                """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                                 effect_none_reason, recommended) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (qid, mock.CLIENT_ID, key, label, ref, None if ref else "no_figure_yet", key == recommended))
        if recommended:
            rec = conn.execute(
                """INSERT INTO recommendations (job_id, client_id, subject_type, subject_id, option_id, strength,
                                                reasoning_enc, counter_evidence_enc, flip_condition_enc,
                                                created_by_rule, status)
                   VALUES (%s, %s, 'question', %s, %s, 'moderate', %s, %s, %s, 'test@v1', 'shown') RETURNING id""",
                (job_id, mock.CLIENT_ID, qid, recommended, b"The payments recur monthly like wages.",
                 b"Some months are skipped.", b"A signed salary agreement would settle it.")).fetchone()[0]
            conn.execute("""INSERT INTO recommendation_evidence (rec_id, client_id, ordinal, kind, ref,
                                                                 printed_value_enc, confirmed)
                            VALUES (%s, %s, 1, 'metric', '{"metric_id": "owner_pay", "period_id": "FY2025"}', %s, true)""",
                         (rec, mock.CLIENT_ID, b"$84,000"))
    return qid


# --- #42 pg_questions ---------------------------------------------------------------------------------------

def test_questions_show_options_then_the_whole_recommendation(mcp_url: str, job: str) -> None:
    qid = _question(job)
    _question(job, status="draft", ordinal=2)                      # not tested yet: never shown
    out = _call(mcp_url, OWNER, "pg_questions", {"job_id": job}).structured_content
    assert [q["q_id"] for q in out["questions"]] == [qid]
    q = out["questions"][0]
    assert [o["option_key"] for o in q["options"]] == ["A", "B"]         # fixed order, not moved to the top
    assert q["options"][0]["effect"] == "no figure yet"
    rec = q["recommendation"]
    assert rec["option_key"] == "B" and rec["strength"] == "moderate"
    assert rec["proof"][0]["printed_value"] == "$84,000" and rec["counter_evidence"] and rec["would_change_if"]


def test_questions_of_a_hidden_client_are_refused(mcp_url: str, job: str) -> None:
    with connect() as conn:
        outsider = _new_analyst(conn, member_of=None)
        conn.execute("UPDATE settings SET value = '\"members_only\"' WHERE key = 'client_visibility'")
    try:
        assert _reason(_call(mcp_url, outsider, "pg_questions", {"job_id": job})) == "NOT_MEMBER"
    finally:
        with connect() as conn:
            conn.execute("UPDATE settings SET value = '\"all_team\"' WHERE key = 'client_visibility'")


# --- #43 pg_answer_prepare -> pg_answer --------------------------------------------------------------------------

def test_answer_following_the_recommendation(mcp_url: str, job: str) -> None:
    qid = _question(job)
    r = _call(mcp_url, OWNER, "pg_answer_prepare", {"job_id": job, "answers": [{"q_id": qid, "choice": "B"}]},
              elicit=_accept())
    assert r.structured_content["status"] == "confirmed", r
    with connect() as conn:
        status, answer, via = conn.execute("SELECT status, answer, answered_via FROM questions WHERE id = %s",
                                           (qid,)).fetchone()
        followed = conn.execute("SELECT followed FROM recommendations WHERE subject_id = %s", (qid,)).fetchone()[0]
        history = conn.execute("SELECT answer, via FROM question_answers WHERE question_id = %s", (qid,)).fetchall()
    assert (status, answer, via) == ("answered", "B", "elicitation")
    assert followed is True and history == [("B", "elicitation")]


def test_a_different_choice_needs_the_persons_reason(mcp_url: str, job: str) -> None:
    qid = _question(job)
    no_reason = _call(mcp_url, OWNER, "pg_answer_prepare", {"job_id": job, "answers": [{"q_id": qid, "choice": "A"}]},
                      elicit=_accept())
    assert _reason(no_reason) == "SCHEMA"
    r = _call(mcp_url, OWNER, "pg_answer_prepare",
              {"job_id": job, "answers": [{"q_id": qid, "choice": "A", "reason": "The owner takes it as profit."}]},
              elicit=_accept())
    assert r.structured_content["status"] == "confirmed"
    with connect() as conn:
        followed, reason = conn.execute("SELECT followed, override_reason_enc FROM recommendations WHERE subject_id = %s",
                                        (qid,)).fetchone()
    assert followed is False and bytes(reason) == b"The owner takes it as profit."


def test_skip_is_an_assumption(mcp_url: str, job: str) -> None:
    qid = _question(job)
    r = _call(mcp_url, OWNER, "pg_answer_prepare", {"job_id": job, "answers": [{"q_id": qid, "choice": "assumption"}]},
              elicit=_accept())
    assert r.structured_content["status"] == "confirmed"
    with connect() as conn:
        assert conn.execute("SELECT status FROM questions WHERE id = %s", (qid,)).fetchone()[0] == "assumed"


def test_unknown_choice_and_answered_question_are_refused(mcp_url: str, job: str) -> None:
    qid = _question(job)
    assert _reason(_call(mcp_url, OWNER, "pg_answer_prepare", {"job_id": job, "answers": [{"q_id": qid, "choice": "D"}]},
                         elicit=_accept())) == "SCHEMA"
    _call(mcp_url, OWNER, "pg_answer_prepare", {"job_id": job, "answers": [{"q_id": qid, "choice": "B"}]}, elicit=_accept())
    assert _reason(_call(mcp_url, OWNER, "pg_answer_prepare", {"job_id": job, "answers": [{"q_id": qid, "choice": "B"}]},
                         elicit=_accept())) == "VERSION_MOVED"


def test_the_model_cannot_commit_answers(mcp_url: str, job: str) -> None:
    assert _reason(_call(mcp_url, OWNER, "pg_answer", {"intent_id": str(uuid.uuid4())})) == "NONCE_MISSING"


# --- #44 pg_verify -------------------------------------------------------------------------------------------

def test_verify_waits_for_the_query_engine(mcp_url: str, job: str) -> None:
    r = _call(mcp_url, OWNER, "pg_verify", {"job_id": job, "query": {"fn": "metric", "args": {"id": "revenue"}}})
    assert _reason(r) == "INPUTS_NOT_READY"


def test_verify_returns_at_most_20_rows_and_blind_mode_for_the_compute_check(mcp_url: str, job: str) -> None:
    seen = {}

    def engine(conn, job_id, query, blind, task_id):          # test double for the owner's query engine
        seen["blind"] = blind
        return {"query_id": "Q-1", "rows": [{"n": str(i)} for i in range(25)], "truncated": False}
    hooks.OVERRIDES["verify_query"] = engine
    try:
        out = _call(mcp_url, OWNER, "pg_verify", {"job_id": job, "query": {"fn": "rows", "args": {}}}).structured_content
    finally:
        hooks.OVERRIDES.clear()
    assert out["query_id"] == "Q-1" and len(out["rows"]) == 20 and out["truncated"] is True
    assert seen["blind"] is False


# --- #45 pg_issues -------------------------------------------------------------------------------------------

def test_issues_list_which_need_a_person(mcp_url: str, job: str) -> None:
    with connect() as conn:
        task = conn.execute(
            """INSERT INTO job_steps (job_id, client_id, step_no, status, max_attempts) VALUES (%s, %s, 11, 'working', 3)
               RETURNING id""", (job, mock.CLIENT_ID)).fetchone()[0]
        attacker = conn.execute(
            """INSERT INTO tasks (job_id, client_id, job_step_id, step_no, kind, role_class, vendor_required,
                                  input_slice_ids, prompt_id, prompt_version, schema_id, schema_version, model_tier,
                                  priority) VALUES (%s, %s, %s, 11, 'attack_story', 'tester', 'claude', '{}', 'attack_story',
                                  'v2', 'redteam', 'v2', 'judgment', 100) RETURNING id""",
            (job, mock.CLIENT_ID, task)).fetchone()[0]
        for severity, kind in (("major", "judgment"), ("minor", "evidence")):
            conn.execute("""INSERT INTO issues (job_id, client_id, raised_by_task, severity, kind, text_enc)
                            VALUES (%s, %s, %s, %s, %s, 'synthetic issue text')""",
                         (job, mock.CLIENT_ID, attacker, severity, kind))
    out = _call(mcp_url, OWNER, "pg_issues", {"job_id": job}).structured_content
    needs = {(i["kind"], i["needs_person"]) for i in out["issues"]}
    assert needs == {("judgment", True), ("evidence", False)}


# --- the route table (03 §6.5) -----------------------------------------------------------------------------------

def test_every_route_is_a_route_value() -> None:
    with connect() as conn:
        values = set(conn.execute("SELECT unnest(enum_range(NULL::route_t))::text").fetchall()[i][0]
                     for i in range(conn.execute("SELECT cardinality(enum_range(NULL::route_t))").fetchone()[0]))
    for step, pair in ROUTES.items():
        assert set(pair.required) <= values, step
        assert set(pair.forbidden) <= values, step
        assert not set(pair.required) & set(pair.forbidden) or step == "2", step


def test_scope_and_recipe_steps_use_the_table() -> None:
    import inspect

    from services.orchestrator import recipe_step, scope_step

    assert 'tester_routes("2")' in inspect.getsource(scope_step)
    assert 'ROUTES["3"]' in inspect.getsource(recipe_step)
