"""KM-12: step 3 Reading recipe (04 §3 step 3, gate G3; 03 #29, #30, #62, #64).

The parts other owners build (intake fingerprint, the reader's sample, page images, recipe.interpret + tie-out)
are replaced here by TEST DOUBLES through services/orchestrator/hooks.py. The doubles are deliberately simple:
the fake tie-out fails when the recipe's scale differs from the file's printed scale, which is enough to test the
gate's wiring (a bad recipe must fail, P3-2 at the gate), not the interpreter itself (Praveen's tests).
Without the real parts the step waits and says which part is missing (tested first).
"""

from __future__ import annotations

import copy
import uuid

import mcp.types as types
import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator import engine, hooks
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.recipe_step import RecipeStep
from tests.conftest import session_call
from tests.mcp.test_queue import _new_analyst, _reason, _session
from tests.mcp.test_schemas import CSV
from tests.orchestrator.test_engine import FakeStep, _steps, add_file

OWNER = "analyst@tivor.local"
CHECKLIST_OK = {k: {"verdict": "ok", "note": ""} for k in
                ("date_format", "sign", "scale", "totals", "informational_tables", "not_records", "coverage")}


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    hooks.OVERRIDES.clear()
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'R-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'R-%' AND status <> 'cancelled'")


def _job() -> str:
    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}'::jsonb, now(), now()) RETURNING id""",
            (mock.CLIENT_ID, f"R-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
        engine.start_job(conn, job)
    return job


DEFS = {"0": FakeStep("0"), "1": FakeStep("1"), "2": FakeStep("2"), "3": RecipeStep()}


def _tick(job: str) -> None:
    for _ in range(30):
        with connect() as conn:
            if not engine.tick(conn, job, DEFS):
                return


def _doubles(fingerprint: str, printed_scale: str = "units", pages: bool = True) -> None:
    """Stand-ins for intake, the reader, the page renderer and recipe.interpret (see module docstring)."""
    hooks.OVERRIDES["fingerprint"] = lambda conn, file_id: fingerprint

    def sample(conn, job_id, file_id):
        return [add_slice(conn, job_id=job_id, kind="file", route="text_layer", file_id=file_id,
                          content="Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
                                  "01/04/24,OPENING,,,,,(synthetic)")]
    hooks.OVERRIDES["sample_slices"] = sample

    def tie_out(conn, file_id, recipe):
        ok = recipe["scale"]["default"] == printed_scale
        return {"passed": ok, "checks": [{"check_id": "line_footing", "pass": ok,
                                          "note": "printed totals equal the sum of lines" if ok else
                                          "printed total differs from the sum of lines (scale)"}]}
    hooks.OVERRIDES["tie_out"] = tie_out
    if pages:
        hooks.OVERRIDES["page_image_slices"] = lambda conn, job_id, file_id: [
            add_slice(conn, job_id=job_id, kind="file", route="page_image", file_id=file_id,
                      content="[page image 1 of the sample: synthetic]")]


def _call(url, email, name, args=None, elicit=None):
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


def _accept():
    async def answer(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return answer


def _open(job: str, kind: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT id::text FROM tasks WHERE job_id = %s AND kind = %s AND status = 'queued' "
                           "ORDER BY created_at DESC LIMIT 1", (job, kind)).fetchone()
    return row[0] if row else None


def _do(url, email, task, tool, payload) -> object:
    ws = _session(url, email)
    assert not _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task}).is_error
    for ref in _call(url, email, "pg_task_brief", {"task_id": task, "session_id": ws}).structured_content["inputs"]:
        assert not _call(url, email, "pg_task_inputs", {"task_id": task, "session_id": ws, "slice": ref["slice_id"]}).is_error
    return _call(url, email, tool, {"task_id": task, "session_id": ws, **payload})


def _recipe(scale: str = "units") -> dict:
    r = copy.deepcopy(CSV)
    r["scale"]["default"] = scale
    return {"recipe": r, "basis": "Header row and the first lines of the sample.",
            "model_self_report": "Claude Opus 5.5", "canaries_seen": []}


def _findings(**changes) -> dict:
    checklist = copy.deepcopy(CHECKLIST_OK)
    for key, verdict in changes.items():
        checklist[key] = {"verdict": verdict, "note": f"{key} looks wrong on page 1"}
    return {"checklist": checklist, "findings": [], "verifications": [], "verdict": "pass",
            "basis": "Checked against the page images.", "model_self_report": "Claude Opus 5.5", "canaries_seen": []}


def _file_row(job: str, file_id: str) -> tuple:
    with connect() as conn:
        return conn.execute("""SELECT status::text, attempt, escalation_note, skip_reason FROM job_steps
                               WHERE job_id = %s AND step_no = 3 AND file_id = %s""", (job, file_id)).fetchone()


@pytest.fixture()
def people() -> tuple[str, str]:
    with connect() as conn:
        return _new_analyst(conn), _new_analyst(conn)


# --- honest waiting while other owners' parts are missing -----------------------------------------------------

def test_without_the_other_parts_the_file_waits_and_says_why() -> None:
    job = _job()
    f = add_file(job)
    _tick(job)
    status, attempt, note, _ = _file_row(job, f)
    assert (status, note) == ("working", "blocked: intake's format fingerprint (step 1) is not built yet")
    assert _steps(job)["3"][0] == "working" and _steps(job)["4"][0] == "locked"
    hooks.OVERRIDES["fingerprint"] = lambda conn, file_id: f"fp-{uuid.uuid4().hex}"
    _tick(job)                                               # the next tick notices the part exists now
    assert _file_row(job, f)[2] == "blocked: the reader that makes the file sample is not built yet"
    _doubles(f"fp-{uuid.uuid4().hex}")
    _tick(job)
    assert _file_row(job, f)[:3] == ("waiting_ai", 1, None)   # same try, its work posted without a nudge
    assert _open(job, "recipe") is not None


def test_a_saved_template_skips_step_3() -> None:
    fp = f"fp-{uuid.uuid4().hex}"
    _doubles(fp)
    job = _job()
    f = add_file(job)
    with connect() as conn:
        a, b = (conn.execute("""INSERT INTO recipes (format_fingerprint, version, body, status)
                                VALUES (%s, %s, '{"schema": "pg.recipe.v1"}', 'template') RETURNING id""",
                             (fp, v)).fetchone()[0] for v in (1, 2))
        conn.execute("""INSERT INTO recipe_templates (format_fingerprint, recipe_a_id, recipe_b_id, proof, proven_on_file_id,
                                                      status)
                        VALUES (%s, %s, %s, 'single_source', %s, 'active')""", (fp, a, b, f))
    _tick(job)
    status, _, _, reason = _file_row(job, f)
    assert status == "skipped" and reason.startswith("saved template")
    assert _steps(job)["3"][0] == "passed"


# --- the whole step ------------------------------------------------------------------------------------------

def test_recipe_ties_out_then_page_check_then_owner_confirms_once(mcp_url: str, people) -> None:
    fp = f"fp-{uuid.uuid4().hex}"
    _doubles(fp)
    job = _job()
    f1, f2 = add_file(job, "bank_apr.csv"), add_file(job, "bank_may.csv")
    _tick(job)
    worker_task = _open(job, "recipe")
    assert _open(job, "recipe_test") is None                  # the tester waits for a recipe that ties out
    assert not _do(mcp_url, people[0], worker_task, "pg_submit_recipe", _recipe()).is_error
    _tick(job)
    tester_task = _open(job, "recipe_test")
    assert tester_task is not None
    with connect() as conn:
        req, forb, differ = conn.execute("""SELECT route_required::text[], route_forbidden::text[],
                                                   differ_session_from::text[] FROM tasks WHERE id = %s""",
                                         (tester_task,)).fetchone()
    assert req == ["page_image"] and "text_layer" in forb and differ == [worker_task]
    assert not _do(mcp_url, people[1], tester_task, "pg_submit_test_findings", _findings()).is_error
    _tick(job)
    rows = {f1: _file_row(job, f1)[0], f2: _file_row(job, f2)[0]}
    assert "waiting_person" in rows.values()
    view = _call(mcp_url, OWNER, "pg_recipe_get", {"job_id": job, "file_id": next(k for k, v in rows.items()
                                                                                  if v == "waiting_person")})
    recipe_id = view.structured_content["recipe_id"]
    assert view.structured_content["tie_out"]["passed"] is True
    r = _call(mcp_url, OWNER, "pg_recipe_confirm_prepare", {"recipe_id": recipe_id}, elicit=_accept())
    assert r.structured_content["status"] == "confirmed", r
    _tick(job)
    # the other file of the same format still does its own recipe + check, but needs no second confirm
    other = next(k for k in (f1, f2) if _file_row(job, k)[0] != "passed")
    t2 = _open(job, "recipe")
    if t2:
        assert not _do(mcp_url, people[0], t2, "pg_submit_recipe", _recipe()).is_error
        _tick(job)
        assert not _do(mcp_url, people[1], _open(job, "recipe_test"), "pg_submit_test_findings", _findings()).is_error
        _tick(job)
    assert _file_row(job, other)[0] == "passed"
    assert _steps(job)["3"][0] == "passed" and _steps(job)["4"][0] == "ready"
    with connect() as conn:
        assert conn.execute("SELECT status FROM recipes WHERE id = %s", (recipe_id,)).fetchone()[0] == "confirmed"


def test_a_recipe_with_the_wrong_scale_fails_the_tie_out(mcp_url: str, people) -> None:
    """P3-2 at the gate: a recipe marking a thousands statement as units fails; no tester is asked."""
    _doubles(f"fp-{uuid.uuid4().hex}", printed_scale="thousands")
    job = _job()
    f = add_file(job)
    _tick(job)
    assert not _do(mcp_url, people[0], _open(job, "recipe"), "pg_submit_recipe", _recipe("units")).is_error
    _tick(job)
    status, attempt, _, _ = _file_row(job, f)
    assert (status, attempt) == ("waiting_ai", 2)             # a fresh recipe task for try 2
    with connect() as conn:
        kinds = [r[0] for r in conn.execute("SELECT kind FROM tasks WHERE job_id = %s ORDER BY created_at", (job,))]
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.file_id = %s AND g.attempt = 1""", (f,)).fetchone()[0]
    assert kinds == ["recipe", "recipe"]                      # never a recipe_test for a recipe that did not tie out
    assert checks[0]["check_id"] == "tie_out:line_footing"
    # 04 §2.3: try 2 is sent back with the failure evidence and the plan of try 1, so a fresh session can fix it
    from services.orchestrator.queue.slices import read_slice
    with connect() as conn:
        task2 = _open(job, "recipe")
        ids = conn.execute("SELECT input_slice_ids FROM tasks WHERE id = %s", (task2,)).fetchone()[0]
        texts = [read_slice(conn, str(i))[1] for i in ids]
    note = next(t for t in texts if "earlier try (try 1)" in t)
    assert "tie_out:line_footing" in note and "printed total differs" in note and '"scale"' in note


def test_a_problem_on_the_page_check_sends_the_recipe_back(mcp_url: str, people) -> None:
    _doubles(f"fp-{uuid.uuid4().hex}")
    job = _job()
    f = add_file(job)
    _tick(job)
    assert not _do(mcp_url, people[0], _open(job, "recipe"), "pg_submit_recipe", _recipe()).is_error
    _tick(job)
    assert not _do(mcp_url, people[1], _open(job, "recipe_test"), "pg_submit_test_findings",
                   _findings(scale="problem")).is_error
    _tick(job)
    assert _file_row(job, f)[:2] == ("waiting_ai", 2)
    with connect() as conn:
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.file_id = %s AND g.attempt = 1""", (f,)).fetchone()[0]
    assert checks[0]["check_id"] == "tester:scale"


def test_the_page_checker_cannot_read_the_workers_view(mcp_url: str, people) -> None:
    _doubles(f"fp-{uuid.uuid4().hex}")
    job = _job()
    add_file(job)
    _tick(job)
    worker_task = _open(job, "recipe")
    assert not _do(mcp_url, people[0], worker_task, "pg_submit_recipe", _recipe()).is_error
    _tick(job)
    with connect() as conn:
        text_layer = conn.execute("SELECT input_slice_ids[1]::text FROM tasks WHERE id = %s", (worker_task,)).fetchone()[0]
    tester_task = _open(job, "recipe_test")
    ws = _session(mcp_url, people[1])
    assert not _call(mcp_url, people[1], "pg_task_claim", {"session_id": ws, "task_id": tester_task}).is_error
    r = _call(mcp_url, people[1], "pg_task_inputs", {"task_id": tester_task, "session_id": ws, "slice": text_layer})
    assert _reason(r) == "REFUSED_SCOPE"


# --- the test-findings contract (#64) ----------------------------------------------------------------------------

def test_every_checklist_item_must_be_answered(mcp_url: str, people) -> None:
    _doubles(f"fp-{uuid.uuid4().hex}")
    job = _job()
    add_file(job)
    _tick(job)
    assert not _do(mcp_url, people[0], _open(job, "recipe"), "pg_submit_recipe", _recipe()).is_error
    _tick(job)
    bad = _findings()
    del bad["checklist"]["coverage"]
    assert _reason(_do(mcp_url, people[1], _open(job, "recipe_test"), "pg_submit_test_findings", bad)) == "SCHEMA"


def test_only_the_owner_confirms_and_only_when_ready(mcp_url: str, people) -> None:
    _doubles(f"fp-{uuid.uuid4().hex}")
    job = _job()
    f = add_file(job)
    _tick(job)
    assert not _do(mcp_url, people[0], _open(job, "recipe"), "pg_submit_recipe", _recipe()).is_error
    _tick(job)
    recipe_id = _call(mcp_url, OWNER, "pg_recipe_get", {"job_id": job, "file_id": f}).structured_content["recipe_id"]
    assert _reason(_call(mcp_url, OWNER, "pg_recipe_confirm_prepare", {"recipe_id": recipe_id}, elicit=_accept())) == \
        "REFUSED_STAGE_LOCKED"                                   # the page check has not happened yet
    assert not _do(mcp_url, people[1], _open(job, "recipe_test"), "pg_submit_test_findings", _findings()).is_error
    _tick(job)
    assert _reason(_call(mcp_url, people[0], "pg_recipe_confirm_prepare", {"recipe_id": recipe_id},
                         elicit=_accept())) == "REFUSED_ROLE"
