"""KM-08: the submit pipeline every pg_submit_* goes through (03 §5.5, §6.2–6.4, §8.7). Tests AI-11 (same
route refused), AI-12 (a related session's canary refused), AI-18 (late submit), AI-19 (idempotent submit),
AI-21 (numeral scan hook), AI-25 (deny-listed model), and the one free re-ask on a bad shape.
"""

from __future__ import annotations

import copy

import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.pack import Pack
from services.orchestrator.queue import post_task
from services.orchestrator.queue.slices import add_slice
from tests.mcp.test_queue import _call, _clean_queue, _new_analyst, _reason, _session
from tests.mcp.test_schemas import SCOPE, TALLY

JOB_ID = mock.JOB_ID


@pytest.fixture()
def person() -> str:
    _clean_queue()
    with connect() as conn:
        email = _new_analyst(conn)
    yield email
    _clean_queue()


def _scope_task(**overrides) -> str:
    with connect() as conn:
        problem = add_slice(conn, job_id=JOB_ID, kind="problem", route="blind",
                            content="We work hard but there is no profit and no cash. (synthetic)")
        args = dict(job_id=JOB_ID, step_no=2, kind="scope", role_class="worker", vendor_required="claude",
                    input_slice_ids=[problem], prompt_id="scope", prompt_version="v1", schema_id="scoping",
                    schema_version="v1", model_tier="judgment", priority=100)
        args.update(overrides)
        return post_task(conn, **args)


def _claim_and_fetch(url: str, email: str, task: str, ws: str | None = None) -> str:
    ws = ws or _session(url, email)
    assert not _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task}).is_error
    with connect() as conn:
        slices = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (task,)).fetchone()[0]
    for s in slices:
        assert not _call(url, email, "pg_task_inputs", {"task_id": task, "session_id": ws, "slice": s}).is_error
    return ws


def _submit_scope(url, email, task, ws, **changes):
    payload = {**copy.deepcopy(SCOPE), **changes}
    return _call(url, email, "pg_submit_scope", {"task_id": task, "session_id": ws, **payload})


def _rows(task: str) -> list[tuple]:
    with connect() as conn:
        return conn.execute(
            "SELECT attempt, verdict, reasons, self_reported_model FROM submissions WHERE task_id = %s", (task,)
        ).fetchall()


def _status(task: str) -> tuple[str, str | None]:
    with connect() as conn:
        return conn.execute(
            """SELECT t.status::text, (SELECT end_reason FROM leases WHERE task_id = t.id
                                        ORDER BY claimed_at DESC LIMIT 1)
               FROM tasks t WHERE t.id = %s""", (task,)).fetchone()


# --- happy path and the stored submission --------------------------------------------------------------

def test_scope_submit_is_accepted_and_stored(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    r = _submit_scope(mcp_url, person, task, ws)
    assert not r.is_error, r
    out = r.structured_content
    assert out["verdict"] == "accepted" and out["task_id"] == task and out["attempt"] == 1
    assert "Stop" in out["next"]
    assert _status(task) == ("submitted", "submitted")
    rows = _rows(task)
    assert len(rows) == 1 and rows[0][1] == "accepted" and rows[0][3] == "Claude Opus 5.5"
    with connect() as conn:
        key, sha = conn.execute("SELECT payload_r2_key, encode(payload_sha256, 'hex') FROM submissions WHERE task_id = %s",
                                (task,)).fetchone()
        client = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (JOB_ID,)).fetchone()[0]
        from pg.crypto import sealed
        stored = sealed.get(conn, key)
    # stored encrypted with the client's key (launch gate stored_payloads_encrypted; PROGRESS D4)
    from pg import storage
    from pg.crypto.envelope import MAGIC
    assert key == f"c/{client}/submissions/{sha}"
    assert storage.get_bytes(key).startswith(MAGIC) and b"run short of cash" not in storage.get_bytes(key)
    import hashlib
    assert hashlib.sha256(stored).hexdigest() == sha


def test_recipe_submit_is_accepted(mcp_url: str, person: str) -> None:
    task = _scope_task(step_no=3, kind="recipe", prompt_id="recipe", schema_id="recipe", model_tier="judgment")
    ws = _claim_and_fetch(mcp_url, person, task)
    r = _call(mcp_url, person, "pg_submit_recipe",
              {"task_id": task, "session_id": ws, "recipe": TALLY, "basis": "Header and totals on page one.",
               "model_self_report": "Claude Opus 5.5", "canaries_seen": []})
    assert not r.is_error, r
    assert r.structured_content["verdict"] == "accepted"


def test_submit_tools_advertise_the_contract(mcp_url: str, person: str) -> None:
    from mcp.client.session import ClientSession  # noqa: F401  (session_call builds the session)
    from services.mcp.dev_tokens import mint_dev_token
    from tests.mcp.conftest import session_call

    tools = session_call(mcp_url, lambda s: s.list_tools(), mint_dev_token(person, "claude-code-dev")).tools
    scope = next(t for t in tools if t.name == "pg_submit_scope").input_schema
    assert {"task_id", "session_id", "problem_sentence", "areas", "canaries_seen"} <= set(scope["required"])
    assert scope["properties"]["areas"]["maxItems"] == 3
    recipe = next(t for t in tools if t.name == "pg_submit_recipe").input_schema
    assert "format_fingerprint" in recipe["properties"]["recipe"]["properties"]
    # every submit tool shows its contract: a loose field let Claude Code send the account ending 4417 as a number
    loose = sorted(t.name for t in tools if t.name.startswith("pg_submit_")
                   and not t.input_schema.get("additionalProperties") is False)
    assert loose == [], f"submit tools without their contract: {loose}"
    intake = next(t for t in tools if t.name == "pg_submit_intake_check").input_schema
    assert intake["properties"]["account_seen"]["type"] == "string"


# --- the stricter published input of two tools changes nothing the server accepts (owner, 2026-11-25) ------------
# pg_submit_intake_check and pg_submit_email_draft show their contract since af765ce; before, the tool showed loose
# fields. Each payload below was accepted by the loose tool and must still be.

COMMON = {"basis": "Read from the first page.", "model_self_report": "Claude Opus 5.5", "canaries_seen": []}
INTAKE = {"file_id": "F1", "kind_seen": "bank statement", "entity_seen": "CANNOT_DETERMINE",
          "account_seen": "4417", "currency_seen": "INR", "units_seen": "units", "locator": {"page": 1},
          "period_seen": {"start_printed": "01/04/2024", "end_printed": "31/03/2025"}, **COMMON}
EMAIL = {"subject": "Your playbook is ready", "body": "The playbook is ready to read.", "per_system_lines": [], **COMMON}


@pytest.mark.parametrize("change, stored", [
    ({}, "4417"), ({"account_seen": 4417}, "4417"), ({"account_seen": 417}, "0417"),
    ({"account_seen": '"4417"'}, "4417"), ({"notes": None}, "4417"), ({"notes": {"injection_suspect": "no"}}, "4417")])
def test_an_intake_check_the_server_accepted_before_is_still_accepted(mcp_url: str, person: str, change, stored) -> None:
    from services.orchestrator.queue.results import accepted_payload

    task = _scope_task(step_no=1, kind="intake_test", role_class="tester", prompt_id="intake_test",
                       schema_id="intake_check")
    ws = _claim_and_fetch(mcp_url, person, task)
    out = _call(mcp_url, person, "pg_submit_intake_check", {"task_id": task, "session_id": ws, **INTAKE, **change})
    assert not out.is_error, out
    with connect() as conn:
        assert accepted_payload(conn, task)["account_seen"] == stored


@pytest.mark.parametrize("change", [{}, {"notes": None}, {"notes": {"injection_suspect": "no", "text": "None seen."}}])
def test_an_email_draft_the_server_accepted_before_is_still_accepted(mcp_url: str, person: str, change) -> None:
    task = _scope_task(step_no=15, kind="ship_email", prompt_id="ship_email", schema_id="correspondence")
    ws = _claim_and_fetch(mcp_url, person, task)
    out = _call(mcp_url, person, "pg_submit_email_draft", {"task_id": task, "session_id": ws, **EMAIL, **change})
    assert not out.is_error, out


# --- one free re-ask on a bad shape, then a rejection ----------------------------------------------------

def test_first_bad_shape_is_a_free_reask_then_good_shape_is_accepted(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    bad = _submit_scope(mcp_url, person, task, ws, areas=[{"area_id": "M99", "fit": "strong"}])
    assert _reason(bad) == "SCHEMA"
    assert _rows(task) == [] and _status(task)[0] == "claimed"          # nothing recorded, hold kept
    assert not _submit_scope(mcp_url, person, task, ws).is_error


def test_second_bad_shape_is_rejected(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    assert _reason(_submit_scope(mcp_url, person, task, ws, areas=[])) == "SCHEMA"
    assert _reason(_submit_scope(mcp_url, person, task, ws, areas=[])) == "SCHEMA"
    rows = _rows(task)
    assert len(rows) == 1 and rows[0][1] == "rejected" and rows[0][2][0]["reason"] == "SCHEMA"
    assert _status(task) == ("rejected", "submitted")


def test_duplicate_area_is_a_shape_problem(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    twice = [SCOPE["areas"][0], SCOPE["areas"][0]]
    assert _reason(_submit_scope(mcp_url, person, task, ws, areas=twice)) == "SCHEMA"


# --- AI-19: idempotent on (task_id, attempt) -------------------------------------------------------------

def test_duplicate_submit_returns_the_first_result(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    first = _submit_scope(mcp_url, person, task, ws)
    again = _submit_scope(mcp_url, person, task, ws, basis="A different basis line.")
    assert not again.is_error
    assert again.structured_content == first.structured_content
    assert len(_rows(task)) == 1


def test_duplicate_of_a_rejected_submit_returns_the_same_refusal(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    assert _reason(_submit_scope(mcp_url, person, task, ws, model_self_report="Claude Haiku 4.5")) == "REFUSED_MODEL"
    assert _reason(_submit_scope(mcp_url, person, task, ws)) == "REFUSED_MODEL"
    assert len(_rows(task)) == 1


def test_another_session_cannot_submit(mcp_url: str, person: str) -> None:
    task = _scope_task()
    _claim_and_fetch(mcp_url, person, task)
    other = _session(mcp_url, person)
    assert _reason(_submit_scope(mcp_url, person, task, other)) == "LEASE_EXPIRED"


# --- AI-18: late submit ----------------------------------------------------------------------------------

def test_late_submit_is_refused_and_the_task_goes_back(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    with connect() as conn:
        conn.execute("UPDATE leases SET expires_at = now() - interval '1 minute' WHERE task_id = %s", (task,))
    assert _reason(_submit_scope(mcp_url, person, task, ws)) == "LEASE_EXPIRED"
    assert _status(task) == ("queued", "expired")
    assert _rows(task) == []


# --- AI-25: deny-listed model ------------------------------------------------------------------------------

@pytest.mark.parametrize("model", ["Haiku 4.5", "claude-haiku-4-5", "Claude Fable 5.1", "fable-5.1"])
def test_deny_listed_model_is_refused(mcp_url: str, person: str, model: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    assert _reason(_submit_scope(mcp_url, person, task, ws, model_self_report=model)) == "REFUSED_MODEL"
    assert _rows(task)[0][1] == "rejected"
    assert _status(task)[0] == "rejected"


# --- AI-12: a related session's canary ----------------------------------------------------------------------

def test_reporting_a_related_sessions_canary_is_refused(mcp_url: str, person: str) -> None:
    first = _scope_task()
    ws1 = _claim_and_fetch(mcp_url, person, first)
    assert not _submit_scope(mcp_url, person, first, ws1).is_error
    with connect() as conn:
        canary = conn.execute("SELECT canary FROM work_sessions WHERE id = %s", (Pack.session_uuid(ws1),)).fetchone()[0]
    checker = _scope_task(kind="scope_blind", prompt_id="scope_blind", differ_session_from=[first])
    ws2 = _claim_and_fetch(mcp_url, person, checker)
    r = _submit_scope(mcp_url, person, checker, ws2, canaries_seen=[canary])
    assert _reason(r) == "REFUSED_CANARY"
    assert _rows(checker)[0][1] == "rejected"


def test_own_canary_is_fine(mcp_url: str, person: str) -> None:
    task = _scope_task()
    ws = _claim_and_fetch(mcp_url, person, task)
    with connect() as conn:
        own = conn.execute("SELECT canary FROM work_sessions WHERE id = %s", (Pack.session_uuid(ws),)).fetchone()[0]
    assert not _submit_scope(mcp_url, person, task, ws, canaries_seen=[own]).is_error


# --- AI-11: the one route rule (03 §6.4) --------------------------------------------------------------------

def test_wrong_route_is_refused(mcp_url: str, person: str) -> None:
    task = _scope_task(route_required=["page_image"], route_forbidden=["text_layer"])
    ws = _claim_and_fetch(mcp_url, person, task)                 # served only `blind`: no required route
    assert _reason(_submit_scope(mcp_url, person, task, ws)) == "REFUSED_SAME_ROUTE"


def test_forbidden_route_is_refused_even_with_a_required_one(mcp_url: str, person: str) -> None:
    task = _scope_task(route_required=["blind"], route_forbidden=["blind"])
    ws = _claim_and_fetch(mcp_url, person, task)
    assert _reason(_submit_scope(mcp_url, person, task, ws)) == "REFUSED_SAME_ROUTE"


def test_required_route_served_passes(mcp_url: str, person: str) -> None:
    task = _scope_task(route_required=["blind"], route_forbidden=["text_layer"])
    ws = _claim_and_fetch(mcp_url, person, task)
    assert not _submit_scope(mcp_url, person, task, ws).is_error


# --- AI-21: numeral scan hook (steps 0, 9-15 prose; 04 §14.3) -----------------------------------------------

def test_numeral_scan_hook() -> None:
    from services.mcp.submit import numeral_scan, scan_prose

    assert numeral_scan("Revenue fell to {{m:revenue_invoiced@FY24-25}} this year.") == []
    assert numeral_scan("Revenue fell to 45,049 this year.")
    assert scan_prose(12, {"text": "We sold 300 drums."}, ["text"])
    assert scan_prose(2, {"text": "We sold 300 drums."}, ["text"]) == []        # step 2 is not scanned


def test_numeral_scan_allows_registry_names_for_writers() -> None:
    """J-2026-41D95A: the label lint requires 'Money possibly paid twice'; the submit scan must not refuse the
    registry name itself, while a 'twice' the writer typed elsewhere is still caught."""
    from services.mcp.submit import scan_prose, writer_fixed_texts

    writer = {"step_no": 12, "kind": "write_playbook"}
    names = writer_fixed_texts(writer)
    assert "Money possibly paid twice" in names
    assert writer_fixed_texts({"step_no": 12, "kind": "write_test"}) == ()
    payload = {"markdown_with_placeholders": "Money possibly paid twice was {{m:duplicate_payment_amount@FY25-26}}."}
    assert scan_prose(12, payload, ["markdown_with_placeholders"], "write_playbook", (), names) == []
    typed = {"markdown_with_placeholders": "Money possibly paid twice was {{m:duplicate_payment_amount@FY25-26}}, "
                                           "paid twice."}
    assert scan_prose(12, typed, ["markdown_with_placeholders"], "write_playbook", (), names) == ["twice"]
