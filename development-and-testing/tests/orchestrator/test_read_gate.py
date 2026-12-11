"""Steps 3-5 on a real synthetic file with the real readers (04 §3 steps 3-5, §4): recipe A tied out and confirmed;
reader B (a different person, the second engine's view, never recipe A) writes recipe B; the gate runs layers a-c,
then the page-image tester verifies every value; the pair is saved as a template and the next file of the format
needs no recipe or reader AI. Negative: reader B swapping columns fails layer (b) and asks for a diagnosis
(test_step5_diagnose.py); a confirmed wrong value fails
layer (d); a tester report the source cell does not support is listed, not blocking.

The AI work is submitted through the real MCP server by the scripted worker's calls (no AI in CI).
"""

from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path

import mcp.types as types
import pytest

from pg.db.connect import connect
from services.orchestrator.reading import load
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator import engine
from services.orchestrator.queue.dev import add_file
from services.orchestrator.queue.results import accepted_payload
from tests.conftest import session_call
from tests.mcp.test_queue import _call, _new_analyst, _session
from tests.orchestrator.test_engine import FakeStep, _steps

REPO = Path(__file__).resolve().parents[3]
CSV = "development-and-testing/tests/fixtures/files/bank_apr2024.csv"
RECIPE = json.loads((REPO / "development-and-testing/tests/fixtures/recipes/bank_apr2024.json").read_text(encoding="utf-8"))
# Reader B writes its own recipe (R-021: two independently written recipes); layer b refuses one that reuses
# reader A's recipe id as possibly copied (pg.checks.layer_b._independence). Same reading, its own id.
RECIPE_B = {**json.loads(json.dumps(RECIPE)), "recipe_id": "R-synthetic-bank-csv-b"}


def _recipe_b() -> dict:
    """Reader B's own recipe: the same reading written separately, under its own id (layer B refuses a reader B that
    runs reader A's recipe as `possibly_copied`, pg.checks.layer_b._independence). A fresh copy each call, so a test
    may change it (a swapped column) without touching RECIPE_B."""
    return copy.deepcopy(RECIPE_B)


OWNER = "analyst@tivor.local"
COMMON = {"basis": "The served views only.", "model_self_report": "scripted (no AI)", "canaries_seen": []}
OK = {k: {"verdict": "ok", "note": ""} for k in
      ("date_format", "sign", "scale", "totals", "informational_tables", "not_records", "coverage")}
OK5 = {k: {"verdict": "ok", "note": ""} for k in
       ("dates", "scale", "direction", "fake_records", "missing_records", "swaps", "text", "values_verified")}


def _fresh_format() -> None:
    """Each test starts with this format new (never confirmed, no template): retire, never delete."""
    import hashlib

    from pg.intake.fingerprint import layout_fingerprint
    from pg.parsers import inventory_a
    data = (REPO / CSV).read_bytes()          # the fingerprint as production takes it (format_fingerprint: engine A)
    fp = layout_fingerprint(inventory_a(data, "csv", hashlib.sha256(data).hexdigest()))
    with connect() as conn:
        conn.execute("UPDATE recipes SET status = 'retired' WHERE format_fingerprint = %s", (fp,))
        conn.execute("UPDATE recipe_templates SET status = 'retired' WHERE format_fingerprint = %s", (fp,))


@pytest.fixture(autouse=True)
def _cleanup():
    _fresh_format()
    yield
    _fresh_format()
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'V-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'V-%' AND status <> 'cancelled'")


@pytest.fixture()
def people():
    """Plan writer, plan tester, reader B, and a fourth person who did no work on the file: step 5's check is kept
    for a person who did none of the file's reading work first (claim rule 6, W3)."""
    with connect() as conn:
        return _new_analyst(conn), _new_analyst(conn), _new_analyst(conn), _new_analyst(conn)


def _job(*files: str) -> tuple[str, list[str]]:
    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot,
                                 files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}', now(), now()) RETURNING id""",
            (mock.CLIENT_ID, f"V-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
        engine.start_job(conn, job)
    return job, [add_file(job, f)[0] for f in files]


DEFS = {"0": FakeStep("0"), "1": FakeStep("1"), "2": FakeStep("2")}


def _tick(job: str) -> None:
    from services.orchestrator.steps_registry import STEP_DEFS
    defs = {**STEP_DEFS, **DEFS}
    for _ in range(40):
        with connect() as conn:
            if not engine.tick(conn, job, defs):
                return


def _open(job: str, kind: str) -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute("SELECT id::text FROM tasks WHERE job_id = %s AND kind = %s AND status = 'queued'"
                                           " ORDER BY created_at", (job, kind))]


def _do(url, email, task, tool, payload):
    ws = _session(url, email)
    claim = _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task})
    assert not claim.is_error, claim.content
    brief = _call(url, email, "pg_task_brief", {"task_id": task, "session_id": ws}).structured_content
    seen = {}
    for ref in brief["inputs"]:
        out = _call(url, email, "pg_task_inputs", {"task_id": task, "session_id": ws, "slice": ref["slice_id"]})
        seen[ref["kind"] + ":" + ref["route"]] = out.structured_content["content"]
    r = _call(url, email, tool, {"task_id": task, "session_id": ws, **payload})
    assert not r.is_error, r
    return seen


def _confirm_recipe(url, job):
    async def yes(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    with connect() as conn:
        rid = conn.execute(
            """SELECT r.id::text FROM recipes r WHERE r.status = 'tested'
                 AND (r.proposed_task_id IN (SELECT id FROM tasks WHERE job_id = %s)
                      OR r.id::text IN (SELECT convert_from(payload_enc, 'UTF8')::jsonb ->> 'recipe_id'
                                        FROM human_decisions WHERE job_id = %s AND kind = 'map_columns'))
               LIMIT 1""", (job, job)).fetchone()[0]
    r = session_call(url, lambda s: s.call_tool("pg_recipe_confirm_prepare", {"recipe_id": rid}),
                     mint_dev_token(OWNER, "claude-code-dev"), elicitation_callback=yes)
    assert r.structured_content["status"] == "confirmed", r


def _verifications(job: str, file_id: str, wrong: dict | None = None) -> dict:
    """What a careful tester reports: what is printed at each value the step-5 plan asks about (the real gate's plan
    `verify_task_try<n>`, services/orchestrator/gate_step.py), read at the value's cell of engine A's stored inventory.
    `wrong` = {cell id: what the tester misreports}."""
    from pg.checks import layer_d
    from services.orchestrator.reading import load
    with connect() as conn:
        attempt = conn.execute("SELECT attempt FROM job_steps WHERE job_id = %s AND step_no = 5 AND file_id = %s",
                               (job, file_id)).fetchone()[0]
    plan = load(job, file_id, f"verify_task_try{attempt}")
    ext, inv = load(job, file_id, "extraction_a"), load(job, file_id, "inventory_a")
    out = []
    for vid in (v for batch in plan["verify"] for v in batch):
        _, cid, _, _ = layer_d._value(ext, inv, vid)
        record_id, _, field = vid.rpartition(".")
        if cid is None:                       # no single printed cell holds it: the tester says so
            out.append({"inventory_id": "", "record_id": record_id, "field": field, "locator": {"kind": "csv"},
                        "printed_value_seen": "", "agrees": "cannot_see"})
            continue
        cell = inv["cells"][cid]
        seen, agrees = cell["printed_text"], "yes"
        if wrong and cid in wrong:
            seen, agrees = wrong[cid], "no"
        loc = cell["locator"]
        out.append({"inventory_id": cid, "record_id": record_id, "field": field,
                    "locator": {"kind": "csv", "line": loc["line"], "field": loc["field"]},
                    "printed_value_seen": seen, "agrees": agrees})
    return {"checklist": OK5, "findings": [], "verifications": out, "verdict": "pass", **COMMON}


def _through_step_3(url, people, job):
    a, b, *_ = people
    _tick(job)
    _do(url, a, _open(job, "recipe")[0], "pg_submit_recipe", {"recipe": RECIPE, **COMMON})
    _tick(job)
    _do(url, b, _open(job, "recipe_test")[0], "pg_submit_test_findings",
        {"checklist": OK, "findings": [], "verifications": [], "verdict": "pass", **COMMON})
    _tick(job)
    _confirm_recipe(url, job)
    _tick(job)
    assert _steps(job)["3"][0] == "passed"


def test_two_readers_the_gate_and_a_saved_template(mcp_url: str, people) -> None:
    a, b, c, d = people
    job, (f,) = _job(CSV)
    _through_step_3(mcp_url, people, job)
    reader = _open(job, "read_b")
    assert len(reader) == 1
    seen = _do(mcp_url, c, reader[0], "pg_submit_recipe", {"recipe": copy.deepcopy(RECIPE_B), **COMMON})
    assert set(seen) == {"file:cells_engine_b", "fact_sheet:fact_sheet"}                   # never recipe A (P4-1)
    assert "second reading engine" in seen["file:cells_engine_b"].lower()   # engine B's view (views.engine_b_slices)
    _tick(job)
    assert _steps(job)["4"][0] == "passed"
    testers = _open(job, "extraction_test")
    assert len(testers) == 1
    with connect() as conn:
        req, forb = conn.execute("SELECT route_required::text[], route_forbidden::text[] FROM tasks WHERE id = %s",
                                 (testers[0],)).fetchone()
    assert "page_image" in req and {"cells", "text_layer", "code_engine_a", "cells_engine_b"} <= set(forb)
    with connect() as conn:                     # a, b and c wrote, tested or read the file: a colleague checks it
        d = _new_analyst(conn)                  # (claim rule 6: a different person is preferred, W3)
    seen = _do(mcp_url, d, testers[0], "pg_submit_test_findings", _verifications(job, f))
    assert any(k.startswith("file:page_image") for k in seen)
    _tick(job)
    steps = _steps(job)
    # step 6 opens at once and queues its own AI tester (freeze_test on page images, freeze_step.py): waiting_ai
    assert steps["5"][0] == "passed" and steps["6"][0] in ("ready", "waiting_ai")
    report = load(job, f, "gate_report")
    assert report["layers"] == {"a": "pass", "b": "pass", "c": "n/a_single_format", "d": "pass"}
    assert report["ai_verification"]["values_checked"] == report["ai_verification"]["values_total"]
    with connect() as conn:
        assert conn.execute("SELECT trust::text FROM files WHERE id = %s", (f,)).fetchone()[0] == "single"
        assert conn.execute("""SELECT count(*) FROM recipe_templates t JOIN files f ON f.id = t.proven_on_file_id
                                WHERE t.status = 'active' AND f.id = %s""", (f,)).fetchone()[0] == 1

    # the next file of the same format: no recipe AI, no reader AI; the step-5 tester still checks
    job2, (f2,) = _job(CSV)
    _tick(job2)
    assert _steps(job2)["3"][0] == "passed" and not _open(job2, "recipe") and not _open(job2, "read_b")
    assert _steps(job2)["4"][0] == "passed"
    testers = _open(job2, "extraction_test")
    _do(mcp_url, c, testers[0], "pg_submit_test_findings", _verifications(job2, f2))
    _tick(job2)
    assert _steps(job2)["5"][0] == "passed"


def test_step6_locks_what_step5_proved(mcp_url: str, people) -> None:
    """The real step 6 (services/orchestrator/freeze_step.py, gate G6) on a file the real steps 3-5 proved: code
    freezes reader A's reading, re-reads the 20 sampled records in the original, a colleague checks the same records
    on the page images in a separate session, and only then does G6 pass and the locked data get recorded
    (pg.freeze.db). Before this, step 6 had no test of its own (found 2026-11-03)."""
    from pg.freeze import db as fact_db
    a, b, c, _ = people                         # the fixture's fourth person is not used: d and e are made below
    job, (f,) = _job(CSV)
    _through_step_3(mcp_url, people, job)
    _do(mcp_url, c, _open(job, "read_b")[0], "pg_submit_recipe", {"recipe": copy.deepcopy(RECIPE_B), **COMMON})
    _tick(job)
    with connect() as conn:                     # colleagues who did none of the earlier work on this file (W3)
        d, e = _new_analyst(conn), _new_analyst(conn)
    _do(mcp_url, d, _open(job, "extraction_test")[0], "pg_submit_test_findings", _verifications(job, f))
    _tick(job)
    assert _steps(job)["5"][0] == "passed"
    assert _steps(job)["6"][0] == "waiting_ai"              # G6 waits for the separate check of the 20 records
    with connect() as conn:
        assert fact_db.latest(conn, job) is None            # nothing is recorded before G6 passes
    testers = _open(job, "freeze_test")
    assert len(testers) == 1
    ok = {k: {"verdict": "ok", "note": ""} for k in ("all_20_found", "values_match")}
    _do(mcp_url, e, testers[0], "pg_submit_test_findings",
        {"checklist": ok, "findings": [], "verifications": [], "verdict": "pass", **COMMON})
    _tick(job)
    assert _steps(job)["6"][0] == "passed"
    with connect() as conn:
        row = fact_db.latest(conn, job)
    assert row is not None and row["version"] == 1


def test_reader_b_swapping_columns_fails_layer_b(mcp_url: str, people) -> None:
    a, b, c, d = people
    job, (f,) = _job(CSV)
    _through_step_3(mcp_url, people, job)
    swapped = copy.deepcopy(RECIPE_B)
    swapped["columns"]["amount_out"], swapped["columns"]["amount_in"] = {"col": 5}, {"col": 4}
    _do(mcp_url, c, _open(job, "read_b")[0], "pg_submit_recipe", {"recipe": swapped, **COMMON})
    _tick(job)
    assert _steps(job)["4"][0] == "passed"                       # both readers produced output
    # 04 §3 step 5 "Diagnosis on failure" (2026-11-18): layer (b) fails, so a diagnosis is asked for before the try
    # is judged; what it does is tested in test_step5_diagnose.py
    with connect() as conn:                                      # the file's own step-5 row
        status = conn.execute("SELECT status::text FROM job_steps WHERE step_no = 5 AND file_id = %s", (f,)).fetchone()[0]
    assert status == "waiting_ai" and len(_open(job, "diagnose")) == 1
    assert not _open(job, "extraction_test")                     # no tester for a reading that disagrees


def test_a_tester_report_the_source_does_not_support_is_listed_not_blocking(mcp_url: str, people) -> None:
    a, b, c, d = people
    job, (f,) = _job(CSV)
    _through_step_3(mcp_url, people, job)
    _do(mcp_url, c, _open(job, "read_b")[0], "pg_submit_recipe", {"recipe": copy.deepcopy(RECIPE_B), **COMMON})
    _tick(job)
    from services.orchestrator.reading import load
    inv = load(job, f, "inventory_a")                   # engine A's stored inventory (the real reader)
    cell_id = next(cid for cid, x in inv["cells"].items() if x["printed_text"] == "500.00")
    with connect() as conn:                     # a colleague who did none of the reading work (W3)
        d = _new_analyst(conn)
    _do(mcp_url, d, _open(job, "extraction_test")[0], "pg_submit_test_findings",
        _verifications(job, f, wrong={cell_id: "580.00"}))      # misread: the source cell says 500.00
    _tick(job)
    assert _steps(job)["5"][0] == "passed"
    report = load(job, f, "gate_report")
    # code re-read the source cell (500.00): the tester's 580.00 is rejected, kept in the report, never blocking
    found = [x for x in report["details"]["d"]["findings"] if x.get("page_shows") == "580.00"]
    assert len(found) == 1 and found[0]["status"] == "rejected"


def test_a_blocking_report_code_cannot_check_passes_needs_a_look_and_is_listed(mcp_url: str, people) -> None:
    """J-2026-AFE04F: every value matched, but a tester's free-text note marked blocking (kind code cannot check)
    left step 5 waiting for a person no screen could reach. It passes, the file shows "! Needs a look" and the note
    is listed for the reviewer at sign-off (04 §4.6, §7.2)."""
    a, b, c, d = people
    job, (f,) = _job(CSV)
    _through_step_3(mcp_url, people, job)
    _do(mcp_url, c, _open(job, "read_b")[0], "pg_submit_recipe", {"recipe": _recipe_b(), **COMMON})
    _tick(job)
    sub = _verifications(job, f)       # every value agrees; the checklist's "text" item is marked a problem
    sub["checklist"] = {**OK5, "text": {"verdict": "problem",
                                        "note": "Some descriptions say CR while the amount is in the Debit column."}}
    _do(mcp_url, d, _open(job, "extraction_test")[0], "pg_submit_test_findings", sub)
    _tick(job)
    assert _steps(job)["5"][0] == "passed"
    report = load(job, f, "gate_report")
    assert report["findings"]["unconfirmed"] == 1 and report["confidence"] == "CHECKED_ONE_SOURCE"   # step 6 locks it
    assert "Debit column" in report["findings"]["listed_for_sign_off"][0]["text"]
    with connect() as conn:
        assert conn.execute("SELECT trust::text FROM files WHERE id = %s", (f,)).fetchone()[0] == "look"


def test_confirmation_rule() -> None:
    from services.orchestrator.standins.gate_step import _confirmed
    assert _confirmed("1,400.00", "1,400.00", "1400.00") is False        # agrees after all
    assert _confirmed("1,400.00", "1,400.00", "1450.00") is True         # the extraction is wrong: confirmed
    assert _confirmed("1,400.00", "1,450.00", "1400.00") is False        # the tester misread the source


# --- step 3 hand mapping after failed tries (#31 pg_recipe_map) ------------------------------------------------

def test_after_failed_tries_the_person_maps_the_columns_and_it_is_checked_the_same_way(mcp_url: str, people) -> None:
    a, b, *_ = people
    job, (f,) = _job(CSV)
    _tick(job)
    swapped = _recipe_b()
    swapped["columns"]["amount_out"], swapped["columns"]["amount_in"] = {"col": 5}, {"col": 4}
    early = _call(mcp_url, OWNER, "pg_recipe_map_prepare", {"file_id": f, "column_map": {"date": "1"}})
    assert json.loads(early.content[0].text)["error"]["reason"] == "REFUSED_STAGE_LOCKED"   # only after failed tries
    for _ in range(3):
        tasks = _open(job, "recipe")
        if not tasks:
            break
        _do(mcp_url, a, tasks[0], "pg_submit_recipe", {"recipe": swapped, **COMMON})     # fails the balance chain
        _tick(job)
    with connect() as conn:
        status, choices = conn.execute(
            """SELECT s.status::text, e.choices FROM job_steps s JOIN escalations e ON e.job_step_id = s.id
               WHERE s.file_id = %s AND s.step_no = 3 AND e.closed_at IS NULL""", (f,)).fetchone()
    assert status == "escalated" and "map_columns" in choices

    async def yes(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    stranger = session_call(mcp_url, lambda s: s.call_tool("pg_recipe_map_prepare", {"file_id": f, "column_map": {}}),
                            mint_dev_token(a, "claude-code-dev"), elicitation_callback=yes)
    assert json.loads(stranger.content[0].text)["error"]["reason"] == "REFUSED_ROLE"
    column_map = {"date": "1", "description": "2", "check_number": "3", "amount_out": "4", "amount_in": "5",
                  "balance": "6"}
    r = session_call(mcp_url, lambda s: s.call_tool("pg_recipe_map_prepare", {"file_id": f, "column_map": column_map}),
                     mint_dev_token(OWNER, "claude-code-dev"), elicitation_callback=yes)
    assert r.structured_content["status"] == "confirmed", r
    _tick(job)
    assert not _open(job, "recipe")                                   # no recipe AI on the hand-mapped try
    tester = _open(job, "recipe_test")
    assert tester, "the hand map tied out, so the page check is asked for"
    _do(mcp_url, b, tester[0], "pg_submit_test_findings",
        {"checklist": OK, "findings": [], "verifications": [], "verdict": "pass", **COMMON})
    _tick(job)
    _confirm_recipe(mcp_url, job)
    _tick(job)
    assert _steps(job)["3"][0] == "passed"
    with connect() as conn:
        assert conn.execute("SELECT kind FROM human_decisions WHERE job_step_id = (SELECT id FROM job_steps WHERE file_id = %s"
                            " AND step_no = 3) ORDER BY decided_at", (f,)).fetchall()[-2:] == [("map_columns",),
                                                                                              ("confirm_recipe",)]


# --- the web door for step 3: recipe.get / recipe.confirm / recipe.map (02 §19.5; registry/actions.yaml) -----------

from tests.orchestrator.test_scope import _user_id, _web, _web_cleanup  # noqa: E402,F401  (shared web helpers)


def test_web_reading_plan_get_and_confirm(mcp_url: str, people, _web_cleanup) -> None:
    a, b, *_ = people
    job, (f,) = _job(CSV)
    _tick(job)
    _do(mcp_url, a, _open(job, "recipe")[0], "pg_submit_recipe", {"recipe": RECIPE, **COMMON})
    _tick(job)
    _do(mcp_url, b, _open(job, "recipe_test")[0], "pg_submit_test_findings",
        {"checklist": OK, "findings": [], "verifications": [], "verdict": "pass", **COMMON})
    _tick(job)
    other = _web(_user_id(a), a)
    view = other.get(f"/api/files/{f}/recipe").json()
    assert view["canConfirm"] is False and view["addsUp"] is True and view["readingPlanId"]
    rid = view["readingPlanId"]
    r = other.post(f"/api/recipes/{rid}/confirm", json={}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    early = other.post(f"/api/files/{f}/column-map", json={"column_map": {"date": "1"}},
                       headers={"Idempotency-Key": uuid.uuid4().hex})
    assert early.json()["error"]["reason"] == "REFUSED_ROLE"
    owner = _web(mock.ANALYST_ID, OWNER)
    view = owner.get(f"/api/files/{f}/recipe").json()
    assert view["status"] == "waiting_person" and view["canConfirm"] is True and view["canMapColumns"] is False
    assert view["pageCheck"] and all(x["ok"] for x in view["pageCheck"])
    early = owner.post(f"/api/files/{f}/column-map", json={"column_map": {"date": "1"}},
                       headers={"Idempotency-Key": uuid.uuid4().hex})
    assert early.json()["error"]["reason"] == "REFUSED_STAGE_LOCKED"            # only after three failed tries
    assert owner.post(f"/api/recipes/{rid}/confirm", json={}).json()["error"]["reason"] == "SCHEMA"   # no key
    r = owner.post(f"/api/recipes/{rid}/confirm", json={}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 200, r.text
    _tick(job)
    assert _steps(job)["3"][0] == "passed"
    with connect() as conn:
        via = conn.execute("SELECT via FROM human_decisions WHERE job_id = %s AND kind = 'confirm_recipe'",
                           (job,)).fetchone()[0]
        audited = conn.execute("""SELECT outcome::text FROM audit_events WHERE action = 'recipe.confirm' AND job_id = %s
                                  ORDER BY seq""", (job,)).fetchall()
    assert via == "web" and ("ok",) in audited and ("refused",) in audited


# --- CLAUDE.md §9.2 item 59: no template when reader B submitted records ------------------------------------------

def test_no_template_is_saved_when_reader_b_submitted_records() -> None:
    from services.orchestrator.recipe_step import save_template_after_full_pass
    fp = f"test-records-mode-{uuid.uuid4().hex}"
    with connect() as conn:
        note = save_template_after_full_pass(conn, file_id=str(uuid.uuid4()), client_id=mock.CLIENT_ID,
                                             fingerprint=fp, recipe_a_id=str(uuid.uuid4()), recipe_b=None,
                                             reader_b_task_id=None, trust="single")
        assert note.startswith("no template: reader B submitted records")
        assert conn.execute("SELECT count(*) FROM recipe_templates WHERE format_fingerprint = %s",
                            (fp,)).fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM recipes WHERE format_fingerprint = %s", (fp,)).fetchone()[0] == 0
        assert save_template_after_full_pass(conn, file_id="x", client_id=mock.CLIENT_ID, fingerprint=fp,
                                             recipe_a_id="x", recipe_b={"any": "recipe"}, reader_b_task_id="x",
                                             trust="single", template_id="t-1") == "read with saved template t-1"


def test_a_file_id_that_is_not_a_stored_file_is_not_found_and_leaves_the_transaction_usable() -> None:
    """A record's file id from a fact store that names no stored file (a test fact store's "F1") is "not found", as
    for a missing file, never a failed uuid cast that aborts the caller's transaction (step 8a's tester pictures)."""
    from services.orchestrator.reading import source
    with connect() as conn:
        with pytest.raises(FileNotFoundError):
            source(conn, "F1")
        assert conn.execute("SELECT 1").fetchone()[0] == 1
