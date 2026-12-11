"""KM-11: step 2 Scope end to end (04 §3 step 2, gate G2; 03 #27, #28, #61).

The engine posts `scope` and `scope_blind`; two different people's AI sessions claim, read and submit them through
the MCP server; the gate refuses a leading problem sentence, compares the two lists, and waits for the job owner's
one-click confirm; then step 2 passes and step 3 opens. P2-2: the blind check is served only blind inputs and is
refused if done in the same chat as the first reading.
"""

from __future__ import annotations

import copy
import json
import uuid

import mcp.types as types
import pytest

from pg.db.connect import connect
from pg.scope import compare, confirmed_areas, leading_phrases
from pg.storage import get_bytes
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator import engine
from services.orchestrator.queue.slices import served_routes
from services.orchestrator.scope_step import ScopeStep
from tests.mcp.conftest import session_call
from tests.mcp.test_queue import _new_analyst, _reason, _session
from tests.mcp.test_schemas import SCOPE
from tests.orchestrator.test_engine import FakeStep, _steps

OWNER = "analyst@tivor.local"


@pytest.fixture(autouse=True)
def _cancel_test_jobs():
    yield
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'S-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'S-%' AND status <> 'cancelled'")


def _job(problem: str = "We work hard but there is no profit and no cash. (synthetic)") -> str:
    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, %s, 'claude', 'running', '{}'::jsonb, now(), now()) RETURNING id""",
            (mock.CLIENT_ID, f"S-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID,
             problem.encode())).fetchone()[0])
        engine.start_job(conn, job)
    return job


DEFS = {"0": FakeStep("0"), "1": FakeStep("1"), "2": ScopeStep()}


def _tick(job: str) -> None:
    for _ in range(20):
        with connect() as conn:
            if not engine.tick(conn, job, DEFS):
                return


def _call(url, email, name, args=None, elicit=None):
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


def _tasks(job: str) -> dict[str, str]:
    with connect() as conn:
        return {k: t for t, k in conn.execute(
            "SELECT id::text, kind FROM tasks WHERE job_id = %s AND step_no = 2 AND status IN ('queued', 'claimed')",
            (job,)).fetchall()}


def _work(url: str, email: str, task: str, ws: str | None = None, **payload) -> tuple[str, object]:
    """One AI session's whole task: claim, fetch every input, submit."""
    ws = ws or _session(url, email)
    r = _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task})
    assert not r.is_error, r
    for ref in _call(url, email, "pg_task_brief", {"task_id": task, "session_id": ws}).structured_content["inputs"]:
        assert not _call(url, email, "pg_task_inputs", {"task_id": task, "session_id": ws, "slice": ref["slice_id"]}).is_error
    body = {**copy.deepcopy(SCOPE), **payload}
    return ws, _call(url, email, "pg_submit_scope", {"task_id": task, "session_id": ws, **body})


def _areas(*specs: str) -> list[dict]:
    return [{"area_id": s.split(":")[0], "fit": s.split(":")[1], "can_answer": "What the files show.",
             "cannot_answer": "What they do not show."} for s in specs]


def _accept():
    async def answer(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return answer


@pytest.fixture()
def two_people() -> tuple[str, str]:
    with connect() as conn:
        return _new_analyst(conn), _new_analyst(conn)


def _both_submitted(url, people, worker_areas, blind_areas, sentence=None) -> str:
    job = _job()
    _tick(job)
    tasks = _tasks(job)
    a, b = people
    extra = {"problem_sentence": sentence} if sentence else {}
    assert not _work(url, a, tasks["scope"], areas=worker_areas, **extra)[1].is_error
    assert not _work(url, b, tasks["scope_blind"], areas=blind_areas)[1].is_error
    _tick(job)
    return job


# --- pure rules -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sentence, hit", [
    ("Prove that the business is profitable.", ["prove"]),
    ("Show that costs rose faster than sales.", ["show that"]),
    ("How can we make the company debt-free by next year?", ["make … debt-free"]),
    ("Why is there little profit and little cash?", []),
])
def test_leading_phrases(sentence: str, hit: list[str]) -> None:
    assert leading_phrases(sentence) == hit


def test_confirm_rules() -> None:
    worker, blind = _areas("M1:strong", "M2:weak", "M3:strong"), _areas("M1:strong", "M2:strong", "M11:strong")
    assert compare(worker, blind) == {"agreed": ["M1", "M2"], "worker_only": ["M3"], "blind_only": ["M11"]}
    with pytest.raises(ValueError):
        confirmed_areas(worker, blind, {"M3": "include"}, [])                    # M11 needs a choice too
    assert confirmed_areas(worker, blind, {"M3": "include", "M11": "leave_out"}, []) == ["M1", "M3"]   # M2 weak: unticked
    assert confirmed_areas(worker, blind, {"M3": "leave_out", "M11": "include", "M2": "include"}, ["M9"]) == \
        ["M1", "M2", "M11", "M9"]
    with pytest.raises(ValueError):
        confirmed_areas(worker, blind, {"M3": "include", "M11": "include"}, ["M4", "M5", "M6", "M7"])  # > 3 added


# --- the step through the engine -------------------------------------------------------------------------------

def test_step_2_posts_a_worker_and_a_blind_tester() -> None:
    job = _job()
    _tick(job)
    assert _steps(job)["2"][0] == "waiting_ai"
    with connect() as conn:
        rows = conn.execute(
            """SELECT kind, role_class, cardinality(input_slice_ids), differ_session_from::text[],
                      prefer_other_person_from::text[], route_required::text[]
               FROM tasks WHERE job_id = %s AND step_no = 2 ORDER BY kind""", (job,)).fetchall()
        problem = conn.execute(
            """SELECT s.id FROM slices s JOIN tasks t ON s.id = ANY(t.input_slice_ids)
               WHERE t.job_id = %s AND t.kind = 'scope' AND s.kind = 'problem'""", (job,)).fetchone()
    worker, tester = rows[0], rows[1]
    assert worker[:3] == ("scope", "worker", 4)                                  # problem, industry, files, areas
    assert tester[:3] == ("scope_blind", "tester", 4)
    with connect() as conn:
        worker_id = conn.execute("SELECT id::text FROM tasks WHERE job_id = %s AND kind = 'scope'", (job,)).fetchone()[0]
    assert tester[3] == [worker_id] and tester[4] == [worker_id] and tester[5] == ["blind"]
    assert problem is not None


def test_blind_check_in_the_same_chat_is_refused(mcp_url: str, two_people) -> None:
    job = _job()
    _tick(job)
    tasks = _tasks(job)
    a, _ = two_people
    ws, r = _work(mcp_url, a, tasks["scope"])
    assert not r.is_error
    assert _reason(_call(mcp_url, a, "pg_task_claim", {"session_id": ws, "task_id": tasks["scope_blind"]})) in (
        "REFUSED_SAME_SESSION", "REFUSED_PREFER_OTHER_PERSON")


def test_blind_route_only(mcp_url: str, two_people) -> None:
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong"), _areas("M1:strong"))
    with connect() as conn:
        tester = conn.execute("SELECT id::text FROM tasks WHERE job_id = %s AND kind = 'scope_blind'", (job,)).fetchone()[0]
        assert served_routes(conn, tester) == {"blind"}                          # P2-2


def test_lists_compared_then_waiting_for_the_owner(mcp_url: str, two_people) -> None:
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong", "M2:strong"), _areas("M1:strong", "M11:strong"))
    assert _steps(job)["2"][0] == "waiting_person"
    assert _steps(job)["3"][0] == "locked"                                      # P2-3: step 3 waits for the scope
    with connect() as conn:
        rows = conn.execute("SELECT area_key, proposed, tester_agreed FROM job_areas WHERE job_id = %s ORDER BY area_key",
                            (job,)).fetchall()
    assert rows == [("M1", True, True), ("M11", False, True), ("M2", True, False)]
    view = _call(mcp_url, OWNER, "pg_scope_get", {"job_id": job}).structured_content
    assert view["agreed"] == ["M1"]
    assert {d["area_id"] for d in view["differences"]} == {"M2", "M11"}


def test_leading_problem_sentence_is_sent_back(mcp_url: str, two_people) -> None:
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong"), _areas("M1:strong"),
                          sentence="Prove that the business can be made profitable.")
    steps = _steps(job)
    assert steps["2"][:2] == ("waiting_ai", 2)                                  # attempt 2 posted fresh work
    with connect() as conn:
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.job_id = %s AND s.step_no = 2 AND g.attempt = 1""", (job,)).fetchone()[0]
    assert checks[0]["check_id"] == "leading_problem_sentence"


def test_owner_confirms_then_step_3_opens(mcp_url: str, two_people) -> None:
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong", "M2:strong"), _areas("M1:strong", "M11:strong"))
    missing = _call(mcp_url, OWNER, "pg_scope_confirm_prepare", {"job_id": job, "choices": {"M2": "include"}},
                    elicit=_accept())
    assert _reason(missing) == "SCHEMA"                                        # M11 needs a choice too
    r = _call(mcp_url, OWNER, "pg_scope_confirm_prepare",
              {"job_id": job, "choices": {"M2": "include", "M11": "include"}}, elicit=_accept())
    assert not r.is_error, r
    assert r.structured_content["status"] == "confirmed"
    _tick(job)
    steps = _steps(job)
    assert steps["2"][0] == "passed" and steps["3"][0] == "ready"
    with connect() as conn:
        confirmed = [x[0] for x in conn.execute(
            "SELECT area_key FROM job_areas WHERE job_id = %s AND confirmed_at IS NOT NULL ORDER BY area_key", (job,))]
    assert confirmed == ["M1", "M11", "M2"]
    scope = json.loads(get_bytes(f"jobs/{job}/scope.json"))
    assert [a["area_id"] for a in scope["areas"]] == ["M1", "M2", "M11"]
    assert scope["problem_sentence"] == SCOPE["problem_sentence"]


def test_only_the_job_owner_confirms(mcp_url: str, two_people) -> None:
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong"), _areas("M1:strong"))
    r = _call(mcp_url, two_people[0], "pg_scope_confirm_prepare", {"job_id": job}, elicit=_accept())
    assert _reason(r) == "REFUSED_ROLE"


def test_confirm_before_both_readings_is_refused(mcp_url: str) -> None:
    job = _job()
    _tick(job)
    assert _reason(_call(mcp_url, OWNER, "pg_scope_confirm_prepare", {"job_id": job}, elicit=_accept())) == \
        "REFUSED_STAGE_LOCKED"


# --- the client's industry is an input to both readings (prompts/scope@v1.md [3]) ---------------------------------

def _slice_texts(task_id: str) -> list[str]:
    from services.orchestrator.queue.slices import read_slice
    with connect() as conn:
        ids = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (task_id,)).fetchone()[0]
        return [read_slice(conn, i)[1] for i in ids]


def test_industry_is_served_to_both_and_the_check_stays_blind(mcp_url: str, two_people) -> None:
    with connect() as conn:
        industry = conn.execute("SELECT industry_group FROM clients WHERE id = %s", (mock.CLIENT_ID,)).fetchone()[0]
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong"), _areas("M1:strong"))
    with connect() as conn:
        ids = dict(conn.execute("SELECT kind, id::text FROM tasks WHERE job_id = %s AND step_no = 2", (job,)).fetchall())
        tester_routes = served_routes(conn, ids["scope_blind"])
    for kind in ("scope", "scope_blind"):
        assert any(t.startswith("The client's industry:") and industry in t for t in _slice_texts(ids[kind])), kind
    assert _slice_texts(ids["scope"]) == _slice_texts(ids["scope_blind"])     # the same blind inputs, nothing more
    assert tester_routes == {"blind"}                                            # P2-2 unchanged


# --- G2: every difference has a one-line reason (04 §3 step 2) ---------------------------------------------------

def test_a_difference_without_a_one_line_reason_fails_the_gate(mcp_url: str, two_people) -> None:
    worker = _areas("M1:strong", "M2:strong")
    worker[1]["can_answer"] = "When cash ran short." + chr(10) + "And more on a second line."
    job = _both_submitted(mcp_url, two_people, worker, _areas("M1:strong"))
    assert _steps(job)["2"][:2] == ("waiting_ai", 2)                              # a fresh try, not the person
    with connect() as conn:
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.job_id = %s AND s.step_no = 2 AND g.attempt = 1""", (job,)).fetchone()[0]
    assert checks[0]["check_id"] == "difference_reason" and "M2" in checks[0]["note"]


def test_each_difference_shows_its_one_line_reason(mcp_url: str, two_people) -> None:
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong", "M2:strong"), _areas("M1:strong", "M11:strong"))
    view = _call(mcp_url, OWNER, "pg_scope_get", {"job_id": job}).structured_content
    assert {d["area_id"]: d["reason"] for d in view["differences"]} == {"M2": "What the files show.",
                                                                        "M11": "What the files show."}
    with connect() as conn:
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.job_id = %s AND s.step_no = 2 ORDER BY g.attempt DESC LIMIT 1""",
                              (job,)).fetchone()
    assert checks is None or all(c["pass"] for c in checks[0])


# --- the web door: scope.get / scope.confirm (02 §19.5; registry/actions.yaml) -------------------------------------

def _web(user_id: str, email: str, roles=("analyst",)):
    from fastapi.testclient import TestClient

    from services.api.auth import require_csrf
    from services.api.deps import WebUser, current_user
    from services.api.main import app

    app.dependency_overrides[current_user] = lambda: WebUser(user_id=user_id, email=email, display_name="Test",
                                                             roles=tuple(roles))
    app.dependency_overrides[require_csrf] = lambda: None
    return TestClient(app, raise_server_exceptions=False)


def _user_id(email: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT id::text FROM users WHERE email = %s", (email,)).fetchone()[0]


@pytest.fixture()
def _web_cleanup():
    yield
    from services.api.auth import require_csrf
    from services.api.deps import current_user
    from services.api.main import app
    app.dependency_overrides.pop(current_user, None)
    app.dependency_overrides.pop(require_csrf, None)


def test_web_scope_get_and_confirm(mcp_url: str, two_people, _web_cleanup) -> None:
    job = _both_submitted(mcp_url, two_people, _areas("M1:strong", "M2:strong"), _areas("M1:strong", "M11:strong"))
    path = f"/api/jobs/{job}/scope"
    other = _web(_user_id(two_people[0]), two_people[0])
    assert other.get(path).status_code == 200
    r = other.post(path, json={"choices": {"M2": "include", "M11": "include"}}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    owner = _web(mock.ANALYST_ID, OWNER)
    view = owner.get(path).json()
    assert view["status"] == "waiting_person" and view["canConfirm"] is True
    assert [a["id"] for a in view["agreed"]] == ["M1"]
    assert {d["id"]: d["reason"] for d in view["differences"]} == {"M2": "What the files show.",
                                                                    "M11": "What the files show."}
    assert owner.post(path, json={"choices": {"M2": "include"}}, headers={"Idempotency-Key": uuid.uuid4().hex}).json()[
        "error"]["reason"] == "SCHEMA"                                          # M11 needs a choice too
    key = f"k3-{uuid.uuid4().hex}"
    r = owner.post(path, json={"choices": {"M2": "leave_out", "M11": "include"}}, headers={"Idempotency-Key": key})
    assert r.status_code == 200, r.text
    assert r.json()["scope"]["areas"] == ["M1", "M11"]
    again = owner.post(path, json={"choices": {"M2": "leave_out", "M11": "include"}}, headers={"Idempotency-Key": key})
    assert again.headers.get("Idempotent-Replay") == "true"
    assert owner.post(path, json={"choices": {}}).json()["error"]["reason"] == "SCHEMA"  # Idempotency-Key required
    _tick(job)
    assert _steps(job)["2"][0] == "passed"
    with connect() as conn:
        via = conn.execute("""SELECT via FROM human_decisions WHERE job_id = %s AND kind = 'confirm_scope'""",
                           (job,)).fetchone()[0]
        audited = conn.execute("""SELECT outcome::text FROM audit_events WHERE user_id = %s AND action = 'scope.confirm'
                                    AND job_id = %s ORDER BY seq""", (mock.ANALYST_ID, job)).fetchall()
        refused = conn.execute("""SELECT count(*) FROM audit_events WHERE action = 'scope.confirm' AND job_id = %s
                                    AND outcome = 'refused'""", (job,)).fetchone()[0]
    assert via == "web" and ("ok",) in audited and refused >= 2
    job_view = owner.get(f"/api/jobs/{job}").json()
    assert job_view["scope"]["confirmed"] is True
