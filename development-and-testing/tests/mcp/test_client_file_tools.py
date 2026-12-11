"""Clients, sources, files and paperwork from chat (03 §8.4, §8.5, §8.9, round-2 additions):
#15 pg_client_create_prepare -> pg_client_create, #16 pg_checklist_draft, #17 pg_sources_catalog,
#18 pg_connector_status, #19 pg_connector_link_prepare -> pg_connector_link_create, #24 pg_file_remove_prepare ->
pg_file_remove, #25 pg_intake_confirm_prepare -> pg_intake_confirm, #85 pg_fact_add_prepare -> pg_fact_add,
#88 pg_client_update_prepare -> pg_client_update, #89 pg_connector_revoke_prepare -> pg_connector_revoke,
#96 pg_client_delete_prepare (web link only), #99 pg_paperwork_record_prepare -> pg_paperwork_record,
#100 pg_org_connector_prepare (web link only). #71 pg_submit_email_draft and #91 pg_submit_intake_check were already
built (services/mcp/tools/submit.py); their presence is checked here.

The first block needs no database (pure rules of services/mcp/tools/client_files.py). The rest needs the local
database and the MCP server (development-and-testing/tests/mcp/conftest.py); without Postgres they error at setup.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid

import mcp.types as types
import pytest

from pg.core.errors import TivorError
from services.mcp.tools import client_files as CF

ADMIN, ANALYST, REVIEWER = "admin@tivor.local", "analyst@tivor.local", "reviewer@tivor.local"
SHA = hashlib.sha256(b"synthetic signed letter").hexdigest()


# ==== no database ===================================================================================================



def test_connector_catalogue_is_honest_when_the_registry_file_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(CF, "_load_connectors", lambda: None)
    cat = CF.connector_catalogue()
    assert [c["key"] for c in cat] == ["invite_readonly", "qbo", "tally_agent", "xero", "zoho_books", "netsuite",
                                       "sage_intacct", "freshbooks", "plaid", "mx", "aa_partner"]
    assert {c["status"] for c in cat} == {"not_built"}
    with pytest.raises(TivorError) as err:
        CF.require_live("qbo")
    assert err.value.reason == "REFUSED_PREFLIGHT"
    with pytest.raises(TivorError) as err:
        CF.require_live("dropbox")
    assert err.value.reason == "SCHEMA"


def test_a_live_catalogue_entry_is_allowed(monkeypatch) -> None:
    monkeypatch.setattr(CF, "_load_connectors", lambda: [{"key": "invite_readonly", "kind": "invite", "status": "live"},
                                                         {"key": "qbo", "kind": "direct", "status": "building"}])
    assert CF.require_live("invite_readonly")["status"] == "live"
    with pytest.raises(TivorError):
        CF.require_live("qbo")
    with pytest.raises(TivorError):                     # not in the catalogue file at all
        CF.require_live("xero")


def test_data_types_keep_the_canonical_order() -> None:
    types_, two = CF.data_types()
    assert [t["key"] for t in types_] == ["direct", "bankfeed", "export", "document", "scan"]   # CLAUDE.md §9.2 #103
    assert [t["readable"] for t in types_] == [True, True, True, True, False]
    assert two.startswith("Best results: send two versions of the same records")


@pytest.mark.parametrize("value", [
    {"type": "money", "v": {"amount": 11000.5, "currency": "INR", "per": "barrel"}},   # a float
    {"type": "count", "v": 3},                                                           # a JSON number
    {"type": "money", "v": {"amount": "eleven", "currency": "INR"}},
    {"type": "money", "v": {"amount": "11000.00", "currency": "EUR"}},
    {"type": "pct", "v": "12%"},
    {"type": "colour", "v": "grey"},
])
def test_fact_values_must_be_exact_text(value) -> None:
    with pytest.raises(TivorError) as err:
        CF.check_fact_value("rate" if value["type"] == "money" else "owner_fact", value)
    assert err.value.reason == "SCHEMA"


def test_fact_value_rules_by_kind() -> None:
    assert CF.check_fact_value("rate", {"type": "money", "v": {"amount": "11000.00", "currency": "INR",
                                                               "per": "barrel"}})["v"]["amount"] == "11000.00"
    assert CF.check_fact_value("goal", {"type": "text", "v": "become debt-free"})["type"] == "text"
    for kind, value in (("rate", {"type": "text", "v": "about eleven thousand"}),
                        ("goal", {"type": "money", "v": {"amount": "1.00", "currency": "USD"}})):
        with pytest.raises(TivorError):
            CF.check_fact_value(kind, value)


def test_an_intake_label_period_is_two_real_dates() -> None:
    """#25 has one definition since the 2026-11-13 merge (b54949c, owner decision): services/mcp/tools/confirm.py, on
    the web route's rules (services.orchestrator.intake_confirm). A period is the first and last date from the date
    boxes; words or a period id are never read into one."""
    from services.orchestrator import intake_confirm

    assert not hasattr(CF, "parse_period")                       # no second copy of the rules in client_files.py
    label = {"kind": "bank_statement", "period": {"from": "2024-04-01", "to": "2025-03-31"}}
    assert intake_confirm._clean(label)["period"] == {"from": "2024-04-01", "to": "2025-03-31"}
    for bad in ("FY2025", "last year", {"from": "2025-03-31", "to": "2024-04-01"}, {"from": "2024-13-01", "to": "2024-12-31"}):
        with pytest.raises(TivorError):
            intake_confirm._clean({**label, "period": bad})


def test_client_changes_keep_industry_and_country_once_only() -> None:
    for key in ("industry", "industry_group", "country"):
        with pytest.raises(TivorError) as err:
            CF.check_changes({key: "x"}, ("admin",))
        assert err.value.reason == "SCHEMA"
    with pytest.raises(TivorError) as err:
        CF.check_changes({"name": "New name"}, ("analyst",))
    assert err.value.reason == "REFUSED_ROLE"
    with pytest.raises(TivorError) as err:
        CF.check_changes({"legal_hold": {"on": True, "reason": "dispute"}}, ("analyst",))
    assert err.value.reason == "REFUSED_ROLE"
    CF.check_changes({"sources": []}, ("analyst",))
    with pytest.raises(TivorError):
        CF.check_changes({}, ("admin",))
    with pytest.raises(TivorError):
        CF.check_changes({"fy_start_month": 13}, ("admin",))


def test_paperwork_needs_a_fingerprint_and_the_right_fields() -> None:
    ok = CF.check_paperwork({"kind": "engagement_letter", "client_id": str(uuid.uuid4()), "version": "v2",
                             "subprocessors": ["Anthropic"], "signed_on": "2026-10-01", "doc_sha256": SHA})
    assert ok["kind"] == "engagement_letter"
    assert CF.check_paperwork({"kind": "vendor_dpa", "vendor": "claude", "effective_from": "2026-09-01",
                               "doc_sha256": SHA})["terms_kind"] == "dpa"
    for bad in ({"kind": "engagement_letter", "client_id": str(uuid.uuid4()), "version": "v2", "subprocessors": [],
                 "signed_on": "2026-10-01", "doc_sha256": SHA},
                {"kind": "vendor_terms", "vendor": "claude", "effective_from": "2026-09-01", "doc_sha256": "abc"},
                {"kind": "vendor_terms", "vendor": "gemini", "effective_from": "2026-09-01", "doc_sha256": SHA},
                {"kind": "contract", "doc_sha256": SHA}):
        with pytest.raises(TivorError) as err:
            CF.check_paperwork(bad)
        assert err.value.reason == "SCHEMA"


def test_the_email_tools_already_exist_with_their_contracts() -> None:
    from services.mcp.tools import submit

    assert submit.EMAIL_DRAFT.schema == "ai/correspondence.v1" and submit.INTAKE_CHECK.schema == "ai/intake_check.v1"


# ==== with the database and the MCP server ==========================================================================

def _call(url, email, name, args=None, elicit=None):
    from services.mcp.dev_tokens import mint_dev_token
    from tests.conftest import session_call

    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


def _accept():
    async def answer(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return answer


def _reason(result) -> str | None:
    return json.loads(result.content[0].text)["error"]["reason"] if result.is_error else None


def _out(result) -> dict:
    assert not result.is_error, result.content[0].text if result.content else result
    return result.structured_content


def _confirmed(url, email, name, args) -> dict:
    out = _out(_call(url, email, name, args, elicit=_accept()))
    assert out["status"] == "confirmed", out
    return out["result"]


def _tools(url, email) -> dict[str, types.Tool]:
    from services.mcp.dev_tokens import mint_dev_token
    from tests.conftest import session_call

    listed = session_call(url, lambda s: s.list_tools(), mint_dev_token(email, "claude-code-dev")).tools
    return {t.name: t for t in listed}


NEW_CLIENT = {"name": "Synthetic Spice Traders (test)", "country": "IN", "industry": "agro_exports",
              "what_they_do": "Exports dried spices", "sources": [
                  {"kind": "accounting", "system": "tally", "label": "Main books", "formats": ["xlsx", "pdf"]},
                  {"kind": "bank", "system": "bank", "label": "Current account ending 0001"}]}


@pytest.fixture()
def client(mcp_url: str) -> dict:
    return _confirmed(mcp_url, ANALYST, "pg_client_create_prepare", NEW_CLIENT)


@pytest.fixture()
def job(mcp_url: str, client: dict) -> dict:
    from services.api import mock

    return _confirmed(mcp_url, ANALYST, "pg_job_create_prepare",
                      {"client_id": client["client_id"], "reviewer_id": mock.REVIEWER_ID,
                       "problem": "Sales grow but the cash keeps running out. (synthetic)"})


def test_the_new_tools_are_listed_by_role(mcp_url: str) -> None:
    analyst, reviewer, admin = _tools(mcp_url, ANALYST), _tools(mcp_url, REVIEWER), _tools(mcp_url, ADMIN)
    for name in ("pg_client_create_prepare", "pg_checklist_draft", "pg_sources_catalog", "pg_connector_status",
                 "pg_connector_link_prepare", "pg_file_remove_prepare", "pg_intake_confirm_prepare",
                 "pg_fact_add_prepare", "pg_client_update_prepare", "pg_connector_revoke_prepare"):
        assert name in analyst, name
    for name in ("pg_client_delete_prepare", "pg_paperwork_record_prepare", "pg_org_connector_prepare"):
        assert name in admin and name not in analyst, name
    assert "pg_sources_catalog" in reviewer and "pg_client_create_prepare" not in reviewer
    assert {"pg_submit_email_draft", "pg_submit_intake_check"} <= set(analyst)
    for name in ("pg_client_create", "pg_file_remove", "pg_fact_add", "pg_paperwork_record"):
        assert (analyst.get(name) or admin[name]).meta["ui"]["visibility"] == ["app"]


def test_a_client_is_added_only_when_the_person_confirms(mcp_url: str) -> None:
    from pg.db.connect import connect

    pending = _out(_call(mcp_url, ANALYST, "pg_client_create_prepare", NEW_CLIENT))
    assert pending["status"] == "pending" and pending["confirm_url"].endswith(pending["intent_id"])
    assert _reason(_call(mcp_url, ANALYST, "pg_client_create", {"intent_id": pending["intent_id"]})) == "NONCE_MISSING"
    made = _confirmed(mcp_url, ANALYST, "pg_client_create_prepare", NEW_CLIENT)
    with connect() as conn:
        row = conn.execute("""SELECT country::text, industry_group, currency, fy_start_month, is_synthetic
                              FROM clients WHERE id = %s""", (made["client_id"],)).fetchone()
        formats = conn.execute("SELECT formats FROM client_sources WHERE client_id = %s AND system = 'tally'",
                               (made["client_id"],)).fetchone()[0]
    assert row == ("IN", "agro_exports", "INR", 4, True) and formats == ["xlsx", "pdf"]


def test_a_reviewer_cannot_add_a_client(mcp_url: str) -> None:
    assert _reason(_call(mcp_url, REVIEWER, "pg_client_create_prepare", NEW_CLIENT)) == "REFUSED_ROLE"


def test_sources_catalogue_and_connector_status(mcp_url: str, client: dict) -> None:
    cat = _out(_call(mcp_url, REVIEWER, "pg_sources_catalog"))
    assert [t["key"] for t in cat["types"]] == ["direct", "bankfeed", "export", "document", "scan"]
    status = _out(_call(mcp_url, ANALYST, "pg_connector_status", {"client_id": client["client_id"]}))
    assert {c["state"] for c in status["connectors"]} == {"not built yet"}
    assert _reason(_call(mcp_url, ANALYST, "pg_connector_link_prepare",
                         {"client_id": client["client_id"], "connector": "qbo"})) == "REFUSED_PREFLIGHT"
    assert _reason(_call(mcp_url, ANALYST, "pg_connector_link_prepare",
                         {"client_id": client["client_id"], "connector": "dropbox"})) == "SCHEMA"


def test_a_connection_is_revoked_and_the_delete_timer_starts(mcp_url: str, client: dict) -> None:
    from pg.db.connect import connect

    args = {"client_id": client["client_id"], "connector": "qbo"}
    assert _reason(_call(mcp_url, ANALYST, "pg_connector_revoke_prepare", args)) == "NOT_FOUND"
    with connect() as conn:
        conn.execute("""INSERT INTO connector_grants (client_id, connector, scopes, token_enc, status)
                        VALUES (%s, 'qbo', ARRAY['read'], %s, 'active')""", (client["client_id"], b"synthetic"))
    _confirmed(mcp_url, ANALYST, "pg_connector_revoke_prepare", args)
    with connect() as conn:
        status, days = conn.execute(
            """SELECT status, round(extract(epoch FROM delete_data_after - revoked_at) / 86400)
               FROM connector_grants WHERE client_id = %s""", (client["client_id"],)).fetchone()
    assert status == "revoked" and days == 30


def test_client_update_rules_and_legal_hold_blocks_delete(mcp_url: str, client: dict) -> None:
    from pg.db.connect import connect

    cid = client["client_id"]
    assert _reason(_call(mcp_url, ADMIN, "pg_client_update_prepare",
                         {"client_id": cid, "changes": {"industry": "textiles"}})) == "SCHEMA"
    assert _reason(_call(mcp_url, ANALYST, "pg_client_update_prepare",
                         {"client_id": cid, "changes": {"name": "Other name"}})) == "REFUSED_ROLE"
    with connect() as conn:
        keep = conn.execute("SELECT id::text FROM client_sources WHERE client_id = %s AND system = 'tally'",
                            (cid,)).fetchone()[0]
    _confirmed(mcp_url, ANALYST, "pg_client_update_prepare", {"client_id": cid, "changes": {"sources": [
        {"id": keep}, {"kind": "card", "system": "card", "label": "Company card"}]}})
    with connect() as conn:
        live = sorted(r[0] for r in conn.execute(
            "SELECT system FROM client_sources WHERE client_id = %s AND retired_at IS NULL", (cid,)))
        retired = conn.execute("SELECT count(*) FROM client_sources WHERE client_id = %s AND retired_at IS NOT NULL",
                               (cid,)).fetchone()[0]
    assert live == ["card", "tally"] and retired == 1           # the bank row is retired, never deleted

    _confirmed(mcp_url, ADMIN, "pg_client_update_prepare",
               {"client_id": cid, "changes": {"legal_hold": {"on": True, "reason": "synthetic dispute"}}})
    assert _reason(_call(mcp_url, ADMIN, "pg_client_delete_prepare", {"client_id": cid})) == "REFUSED_LEGAL_HOLD"
    _confirmed(mcp_url, ADMIN, "pg_client_update_prepare",
               {"client_id": cid, "changes": {"legal_hold": {"on": False, "reason": "settled"}}})
    link = _out(_call(mcp_url, ADMIN, "pg_client_delete_prepare", {"client_id": cid}))
    assert link["link"].endswith("#clients") and link["status"] == "pending"
    with connect() as conn:                                     # nothing is deleted from the chat
        assert conn.execute("SELECT status FROM clients WHERE id = %s", (cid,)).fetchone()[0] == "active"


def test_checklist_draft_asks_for_two_versions_and_never_sends(mcp_url: str, job: dict) -> None:
    out = _out(_call(mcp_url, ANALYST, "pg_checklist_draft", {"job_id": job["job_id"]}))
    assert len(out["checklist"]) == 2 and all(r["two_versions"] for r in out["checklist"])
    assert out["best_practice"].startswith("Best results: send two versions")
    assert "sent" not in out and "never sends" in out["note"]
    assert _reason(_call(mcp_url, REVIEWER, "pg_checklist_draft", {"job_id": job["job_id"]})) == "REFUSED_ROLE"


def test_a_file_is_marked_removed_only_before_the_clock(mcp_url: str, job: dict, tmp_path) -> None:
    from pg.db.connect import connect
    from services.orchestrator.queue.dev import add_file

    csv = "development-and-testing/tests/fixtures/files/bank_apr2024.csv"
    file_id, _ = add_file(job["job_id"], csv)
    assert _reason(_call(mcp_url, REVIEWER, "pg_file_remove_prepare", {"file_id": file_id})) in ("REFUSED_ROLE",
                                                                                                  "NOT_MEMBER")
    _confirmed(mcp_url, ANALYST, "pg_file_remove_prepare", {"file_id": file_id})
    with connect() as conn:
        status = conn.execute("SELECT status FROM files WHERE id = %s", (file_id,)).fetchone()[0]
    assert status == "excluded"                                 # marked removed; the stored file is kept
    assert _reason(_call(mcp_url, ANALYST, "pg_file_remove_prepare", {"file_id": file_id})) == "VERSION_MOVED"

    copy = tmp_path / "bank_apr2024_second.csv"                 # different bytes: one file per sha256 in a job
    copy.write_bytes(open(csv, "rb").read() + b"\n")
    other, _ = add_file(job["job_id"], str(copy))
    with connect() as conn:
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (job["job_id"],))
    try:
        assert _reason(_call(mcp_url, ANALYST, "pg_file_remove_prepare", {"file_id": other})) in (
            "REFUSED_STAGE_LOCKED", "VERSION_MOVED")
    finally:
        with connect() as conn:
            conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job["job_id"],))


def test_intake_label_and_twin_are_the_owners_words(mcp_url: str, job: dict, tmp_path) -> None:
    from pg.db.connect import connect
    from services.orchestrator import intake_confirm
    from services.orchestrator.queue.dev import add_file

    a, _ = add_file(job["job_id"], "development-and-testing/tests/fixtures/files/bank_apr2024.csv")
    b_path = tmp_path / "bank_apr2024_copy.csv"
    b_path.write_bytes(open("development-and-testing/tests/fixtures/files/bank_apr2024.csv", "rb").read() + b"\n")
    b, _ = add_file(job["job_id"], str(b_path))
    label = {"kind": "bank_statement", "system": "bank", "account": "Current account ending 0001",
             "period": {"from": "2024-04-01", "to": "2025-03-31"}, "units": "units"}
    # the owner labels a file only after step 1's check on it has failed (04 step 1, §3.18; the one definition since
    # the 2026-11-13 merge is services/mcp/tools/confirm.py on services.orchestrator.intake_confirm)
    assert _reason(_call(mcp_url, ANALYST, "pg_intake_confirm_prepare", {"file_id": a, "label": label})) \
        == "REFUSED_STAGE_LOCKED"
    with connect() as conn:
        step = conn.execute("""INSERT INTO job_steps (job_id, client_id, file_id, step_no, status, attempt, max_attempts)
                               SELECT id, client_id, %s, 1, 'waiting_ai', 1, 3 FROM jobs WHERE id = %s
                               RETURNING id::text""", (a, job["job_id"])).fetchone()[0]
        conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
                        VALUES (%s, 1, false, '[{"check_id": "kind", "pass": false, "note": "code could not tell"}]'::jsonb,
                                'test')""", (step,))
    assert _reason(_call(mcp_url, ANALYST, "pg_intake_confirm_prepare",
                         {"file_id": a, "label": {**label, "period": "FY2025"}})) == "SCHEMA"
    assert _reason(_call(mcp_url, ANALYST, "pg_intake_confirm_prepare",
                         {"file_id": a, "label": {**label, "units": "dozens"}})) == "SCHEMA"
    _confirmed(mcp_url, ANALYST, "pg_intake_confirm_prepare", {"file_id": a, "label": label, "twin_of": b})
    with connect() as conn:
        period = conn.execute("SELECT period_from, period_to, scale_note, kind_detected FROM files WHERE id = %s",
                              (a,)).fetchone()
        kind = conn.execute("""SELECT kind FROM human_decisions WHERE job_id = %s ORDER BY decided_at DESC LIMIT 1""",
                            (job["job_id"],)).fetchone()[0]
    assert period == (dt.date(2024, 4, 1), dt.date(2025, 3, 31), "units", "bank_statement") and kind == "confirm_intake"
    assert intake_confirm.confirmed(job["job_id"], a)["twin_of"] == b      # step 1's gate keeps the person's pairing


def test_facts_are_appended_and_a_contradiction_raises_a_question(mcp_url: str, job: dict) -> None:
    from pg.db.connect import connect

    cid = job["client_id"] if "client_id" in job else None
    with connect() as conn:
        cid = cid or conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job["job_id"],)).fetchone()[0]
    fact = {"client_id": cid, "kind": "rate", "subject": "barrel_cost", "statement": "One barrel costs this much.",
            "value": {"type": "money", "v": {"amount": "11000.00", "currency": "INR", "per": "barrel"}},
            "scope": {"periods": ["FY24-25"]}, "source": "owner", "channel": "call", "confidence": "owner_stated"}
    first = _confirmed(mcp_url, ANALYST, "pg_fact_add_prepare", fact)
    assert first["status"] == "active"
    assert _reason(_call(mcp_url, ANALYST, "pg_fact_add_prepare", {**fact, "confidence": "document_verified"})) == \
        "SCHEMA"
    clash = _confirmed(mcp_url, ANALYST, "pg_fact_add_prepare",
                       {**fact, "value": {"type": "money", "v": {"amount": "12500.00", "currency": "INR",
                                                                 "per": "barrel"}}})
    assert clash["status"] == "disputed" and clash["question_id"]
    with connect() as conn:
        n, disputes = conn.execute("""SELECT count(*), max(disputes_id) FROM client_facts
                                      WHERE client_id = %s AND subject = 'barrel_cost'""", (cid,)).fetchone()
        q = conn.execute("SELECT status, job_id::text FROM questions WHERE id = %s", (clash["question_id"],)).fetchone()
    assert n == 2 and disputes is not None and q == ("open", job["job_id"])
    fixed = _confirmed(mcp_url, ANALYST, "pg_fact_add_prepare",
                       {**fact, "supersedes": first["fact_code"], "statement": "Corrects the barrel cost."})
    assert fixed["status"] == "active" and fixed["supersedes"] == first["fact_code"]


def test_paperwork_and_org_connector_are_admin_only(mcp_url: str, client: dict) -> None:
    from pg.db.connect import connect

    letter = {"kind": "engagement_letter", "client_id": client["client_id"], "version": "v1",
              "subprocessors": ["Anthropic"], "signed_on": "2026-10-01", "doc_sha256": SHA}
    assert _reason(_call(mcp_url, ANALYST, "pg_paperwork_record_prepare", letter)) == "REFUSED_ROLE"
    _confirmed(mcp_url, ADMIN, "pg_paperwork_record_prepare", letter)
    with connect() as conn:
        version = conn.execute("SELECT paperwork->>'engagement_letter_version' FROM clients WHERE id = %s",
                               (client["client_id"],)).fetchone()[0]
    assert version == "v1"
    link = _out(_call(mcp_url, ADMIN, "pg_org_connector_prepare"))
    assert link["link"].endswith("/settings#paperwork") and "secret" not in json.dumps(link).replace(
        "the secret is shown only there", "")
