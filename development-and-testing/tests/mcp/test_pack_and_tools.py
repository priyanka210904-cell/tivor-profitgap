"""KM-04 + KM-05: served instruction pack, role-filtered tool list, identity and session tools.

Spec: 13 §7 (serving the pack), 03 §4.6 (role scoping), §6.2 (work sessions), §8.2–8.3, §8.10, §12.2.
Tests: MI-01 / AI-44, MI-06, MI-09, AI-06, AI-07, AI-45.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from pg.db.connect import connect
from services.mcp.dev_tokens import mint_dev_token
from tests.mcp.conftest import session_call

REPO = Path(__file__).resolve().parents[3]
SOURCE_INSTRUCTIONS = REPO / "build" / "mcp" / "server-instructions.team.md"
SOURCE_TOOLS = REPO / "build" / "mcp" / "tool-descriptions.team.yaml"
FORBIDDEN = re.compile(r"approve|sign_?off_(approve|complete)|send_email|fetch_url|delete_file|deploy|ship_now")

ANALYST, ADMIN, BUILDER = "analyst@tivor.local", "admin@tivor.local", "builder@tivor.local"
JOB_ID = "00000000-0000-4000-8000-0000000000a1"
YAML_TOOLS = {t["name"]: t for t in yaml.safe_load(SOURCE_TOOLS.read_text(encoding="utf-8"))["tools"]}


def _token(email: str, client: str = "claude-code-dev") -> str:
    return mint_dev_token(email, client)


def _tools(url: str, email: str) -> dict:
    result = session_call(url, lambda s: s.list_tools(), _token(email))
    return {t.name: t for t in result.tools}


def _call(url: str, email: str, name: str, args: dict | None = None):
    return session_call(url, lambda s: s.call_tool(name, args or {}), _token(email))


def _error(result) -> dict:
    assert result.is_error, result
    return json.loads(result.content[0].text)["error"]


# --- MI-01 / AI-44: the served instructions are the pack file, byte for byte -------------------------

def test_instructions_are_served_byte_for_byte(mcp_url: str) -> None:
    init = session_call(mcp_url, lambda s: s.initialize(), _token(ANALYST))
    assert init.instructions == SOURCE_INSTRUCTIONS.read_text(encoding="utf-8")


def test_pack_copy_equals_build_source() -> None:
    pack = REPO / "services" / "mcp" / "pack"
    assert (pack / "server-instructions.team.md").read_bytes() == SOURCE_INSTRUCTIONS.read_bytes()
    assert (pack / "tool-descriptions.team.yaml").read_bytes() == SOURCE_TOOLS.read_bytes()


def test_pack_refuses_to_load_on_hash_mismatch(tmp_path: Path) -> None:
    from services.mcp.pack import PackError, load_pack

    src = REPO / "services" / "mcp" / "pack"
    for f in src.iterdir():
        if f.is_file():
            shutil.copy(f, tmp_path / f.name)
    (tmp_path / "server-instructions.team.md").write_text("tampered", encoding="utf-8")
    with pytest.raises(PackError):
        load_pack(tmp_path)


# --- MI-06: every listed tool carries the pack's title, description, annotations and _meta ----------

def test_listed_tools_match_the_pack(mcp_url: str) -> None:
    tools = _tools(mcp_url, ADMIN)
    assert tools, "no tools listed"
    for name, tool in tools.items():
        assert name in YAML_TOOLS, f"{name} is not in the tool catalogue (names are add-only)"
        entry = YAML_TOOLS[name]
        assert tool.title == entry["title"]
        assert tool.description == entry["description"]
        ann = tool.annotations
        assert (ann.read_only_hint, ann.destructive_hint, ann.open_world_hint, ann.idempotent_hint) == (
            entry["annotations"]["readOnlyHint"], entry["annotations"]["destructiveHint"],
            entry["annotations"]["openWorldHint"], entry["annotations"]["idempotentHint"])
        assert (tool.meta or {}) == (entry.get("_meta") or {})


def test_tools_are_listed_in_catalogue_order(mcp_url: str) -> None:
    names = list(_tools(mcp_url, ADMIN))
    assert names == sorted(names, key=lambda n: (YAML_TOOLS[n]["number"], n))


# --- AI-06 / AI-07 / AI-45: role-filtered list; no forbidden tool ever ------------------------------

def test_no_forbidden_tool_for_any_role(mcp_url: str) -> None:
    for email in (ANALYST, ADMIN, BUILDER, "reviewer@tivor.local"):
        for name in _tools(mcp_url, email):
            assert not FORBIDDEN.search(name) or name.startswith(("pg_signoff_start", "pg_signoff_send_back")), name


def test_analyst_sees_session_and_job_tools(mcp_url: str) -> None:
    names = set(_tools(mcp_url, ANALYST))
    assert {"pg_whoami", "pg_connection_test", "pg_session_start", "pg_home", "pg_job_get"} <= names


def test_builder_sees_no_client_or_ai_work_tools(mcp_url: str) -> None:
    names = set(_tools(mcp_url, BUILDER))
    assert {"pg_whoami", "pg_connection_test"} <= names
    assert not names & {"pg_session_start", "pg_home", "pg_job_get"}


def test_hidden_tool_call_is_refused_and_audited(mcp_url: str) -> None:
    with connect() as conn:
        before = conn.execute("SELECT coalesce(max(seq),0) FROM audit_events").fetchone()[0]
    err = _error(_call(mcp_url, BUILDER, "pg_job_get", {"job_id": JOB_ID}))
    assert err["reason"] == "REFUSED_ROLE"
    assert err["message"] and err["fix"]
    with connect() as conn:
        rows = conn.execute("SELECT action, outcome::text FROM audit_events WHERE seq > %s", (before,)).fetchall()
    assert ("tool.pg_job_get", "refused") in rows


# --- MI-09 / 03 §6.2: work sessions -------------------------------------------------------------------

def test_session_start_returns_session_canary_and_rules(mcp_url: str) -> None:
    from services.mcp.pack import PACK

    r = _call(mcp_url, ANALYST, "pg_session_start", {"surface": "claude_code", "model_self_report": "test-model"})
    assert not r.is_error, r
    out = r.structured_content
    assert re.fullmatch(r"ws_[a-z2-7]{26}", out["session_id"])
    assert re.fullmatch(r"[a-z]+-[a-z]+-\d{2}", out["canary"])
    assert out["instructions_version"] == PACK.instructions_version == "team-1.6.0"
    assert out["rules"]["from"] == "Tivor server you connected"
    assert out["rules"]["items"] == PACK.core_rules
    assert len(PACK.core_rules) >= 5 and all(line for line in PACK.core_rules)
    with connect() as conn:
        row = conn.execute(
            "SELECT surface, canary, model_self_report, expires_at > now() FROM work_sessions WHERE id = %s",
            (PACK.session_uuid(out["session_id"]),),
        ).fetchone()
    assert row == ("claude_code", out["canary"], "test-model", True)


def test_two_session_starts_give_different_sessions(mcp_url: str) -> None:
    args = {"surface": "claude_code", "model_self_report": "test-model"}
    a = _call(mcp_url, ANALYST, "pg_session_start", args).structured_content
    b = _call(mcp_url, ANALYST, "pg_session_start", args).structured_content
    assert a["session_id"] != b["session_id"] and a["canary"] != b["canary"]


def test_session_start_refuses_unknown_surface(mcp_url: str) -> None:
    r = _call(mcp_url, ANALYST, "pg_session_start", {"surface": "toaster", "model_self_report": "x"})
    assert r.is_error


# --- Identity and job tools ----------------------------------------------------------------------------

def test_connection_test_reports_app_and_plan(mcp_url: str) -> None:
    out = _call(mcp_url, ANALYST, "pg_connection_test").structured_content
    assert out["ok"] is True
    assert out["vendor"] == "claude" and out["plan_tag"] == "unverified"
    assert out["oauth_client_id"] == "claude-code-dev"


def test_home_lists_my_jobs(mcp_url: str) -> None:
    out = _call(mcp_url, ANALYST, "pg_home").structured_content
    assert any(j["job_id"] == JOB_ID for j in out["jobs"])
    job = next(j for j in out["jobs"] if j["job_id"] == JOB_ID)
    assert job["stage"] in ("Files", "Checking", "Analysing", "Your review", "Delivered")


def test_job_get_for_a_member(mcp_url: str) -> None:
    out = _call(mcp_url, ANALYST, "pg_job_get", {"job_id": JOB_ID}).structured_content
    assert out["job_id"] == JOB_ID
    assert [s["name"] for s in out["stages"]] == ["Files", "Checking", "Analysing", "Your review", "Delivered"]


def test_job_get_for_a_client_you_cannot_see_is_refused(mcp_url: str) -> None:
    """With client_visibility = members_only, a non-member is refused NOT_MEMBER (03 §5.4 rule 2)."""
    with connect() as conn:
        conn.execute("""INSERT INTO settings (key, value) VALUES ('client_visibility', '"members_only"')
                        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
        conn.execute("DELETE FROM client_members WHERE user_id = (SELECT id FROM users WHERE email = %s)", (ANALYST,))
    try:
        err = _error(_call(mcp_url, ANALYST, "pg_job_get", {"job_id": JOB_ID}))
        assert err["reason"] == "NOT_MEMBER"
    finally:
        with connect() as conn:
            conn.execute("""UPDATE settings SET value = '"all_team"' WHERE key = 'client_visibility'""")
        from services.mcp.dev_seed import seed_mcp_dev
        seed_mcp_dev()
