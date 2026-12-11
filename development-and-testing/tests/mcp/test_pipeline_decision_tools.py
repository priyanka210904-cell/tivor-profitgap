"""Pipeline decisions from chat (03 §8.6, §8.7, §8.8, §8.9b): #32 pg_compare_readers, #33 pg_compare_twins,
#34 pg_tester_findings, #35 pg_resolve_disagreement_prepare -> pg_resolve_disagreement, #36 pg_gate_decision_prepare ->
pg_gate_decision, #37 pg_retry_prepare -> pg_retry, #46 pg_issue_judge_prepare -> pg_issue_judge,
#60 pg_task_reassign_prepare -> pg_task_reassign, #83 pg_job_ai_switch_prepare -> pg_job_ai_switch,
#93 pg_submit_diagnosis, #102 pg_recommendation_get, #104 pg_verification_coverage,
#105 pg_job_check_every_number_prepare -> pg_job_check_every_number.

The first block needs no database (the pure rules in services/mcp/tools/pipeline_decisions.py, the recon_diagnosis.v1
schema and the registrations). The rest needs the local database and the MCP server
(development-and-testing/tests/mcp/conftest.py); without Postgres they error at setup.
"""

from __future__ import annotations

import uuid

import mcp.types as types
import pytest

from pg.checks import layer_d
from pg.core.errors import TivorError
from pg.schemas import validate
from services.mcp.tools import pipeline_decisions as PD

OWNER, OTHER, ADMIN = "u-owner", "u-other", "u-admin"
FILE = str(uuid.UUID(int=7))

NEW_TOOLS = {"pg_compare_readers", "pg_compare_twins", "pg_tester_findings", "pg_resolve_disagreement_prepare",
             "pg_gate_decision_prepare", "pg_retry_prepare", "pg_issue_judge_prepare", "pg_task_reassign_prepare",
             "pg_job_ai_switch_prepare", "pg_submit_diagnosis", "pg_recommendation_get", "pg_verification_coverage",
             "pg_job_check_every_number_prepare"}
COMMITS = ("pg_resolve_disagreement", "pg_gate_decision", "pg_retry", "pg_issue_judge", "pg_task_reassign",
           "pg_job_ai_switch", "pg_job_check_every_number")


def _reason(fn, *args, **kwargs) -> str:
    with pytest.raises(TivorError) as err:
        fn(*args, **kwargs)
    return err.value.reason


# ==== no database ===================================================================================================

def test_every_tool_of_the_batch_is_registered_from_the_catalogue() -> None:
    from services.mcp import intents
    from services.mcp.server import mcp

    names = {t.name for t in mcp._tool_manager.list_tools()}
    assert NEW_TOOLS | set(COMMITS) <= names
    for commit in COMMITS:                          # every H tool commits only through a recorded intent
        assert commit in intents.BY_COMMIT, commit


def test_diff_ids_round_trip_and_fit_the_resolution_schema() -> None:
    did = PD.diff_id(FILE, 12, "b", 345)
    assert len(did) <= 40 and validate("ai/resolution.v1", {
        "items": [{"diff_id": did, "locator": {"kind": "csv", "line": 3}, "printed_text_at_source": "CANNOT_DETERMINE",
                   "legible": "no", "recommendation": None}],
        "basis": "page image", "model_self_report": "m", "canaries_seen": []}) == []
    assert PD.parse_diff_id(did) == (FILE, 12, "b", 345)
    for bad in ("", "x", f"{FILE}:1:b1", uuid.UUID(FILE).hex + ":1:z1", uuid.UUID(FILE).hex + ":a:b1"):
        assert PD.parse_diff_id(bad) is None


def test_reading_differences_never_name_reader_a_or_b_and_never_pick_a_side() -> None:
    diff = {"kind": "value", "record_a": "R-0003", "record_b": "R-0003", "field": "amount", "a": "1250.00",
            "b": "125.00", "source": {"a": {"cell": "c1", "column": "amount", "locator": {"page": 1, "line": 4},
                                            "printed": "1,250.00"}, "b": None},
            "third_method": {"method": "pdf", "read": {"reading_1": "1,250.00"}, "agrees_with": "reading_1",
                             "recommendation": {"choice": "reading_1", "strength": "strong", "why": "x"}}}
    out = PD.reading_difference(diff, "d1")
    text = repr(out).lower()
    assert "reader a" not in text and "reader b" not in text and "record_a" not in text
    assert out["reading_1"] == "1250.00" and out["reading_2"] == "125.00"
    assert out["where"]["reading_1"]["printed"] == "1,250.00" and out["where"]["reading_2"] is None
    assert out["third_reading"]["source_shows"] == {"reading_1": "1,250.00"}
    assert "settled" in out and out["settled"] is False          # code never settles by choosing a reading
    copied = PD.reading_difference({"kind": "possibly_copied", "detail": "reader B uses reader A's engine: x"}, "d2")
    assert "reader" not in copied["what"].lower()


def test_twin_differences_say_which_version() -> None:
    out = PD.twin_difference({"kind": "missing_in_twin", "record_a": "R-1", "a": {"amount": "10.00"}}, "d3")
    assert out["this_file"] == {"amount": "10.00"} and out["other_version"] is None
    assert "other version" in out["what"]


def _ext(n: int) -> dict:
    recs = [{"record_id": f"R-{i:05d}", "date": "2025-01-02", "amount": f"{(i % 97) + 1}.00",
             "flags": ["X"] if i == 5 else [], "locator": {"page": i // 40 + 1, "line": i % 40}} for i in range(n)]
    return {"records": recs, "controls": {"_cells": {"closing_balance": "c9"}, "opening_balance": "5.00",
                                          "printed_totals": [{"fields": {"amount": "99.00"}}]}}


@pytest.mark.parametrize("n", [12, 1500])
def test_coverage_strata_are_exactly_the_gates_coverage_set(n: int) -> None:
    ext, seed = _ext(n), "job/file/1"
    groups = PD.strata(ext, seed)
    flat = [v for g in groups.values() for v in g]
    assert len(flat) == len(set(flat))                         # each value counted in one group only
    assert flat == layer_d.coverage_set(ext, seed) or set(flat) == set(layer_d.coverage_set(ext, seed))
    assert len(flat) == len(layer_d.coverage_set(ext, seed))
    if n <= 1000:
        assert groups["money_top"] == groups["boundary"] == groups["sample"] == []
    else:
        assert len({v.split(".")[0] for v in groups["sample"]}) <= layer_d.SAMPLE and groups["money_top"]
    every = PD.strata(ext, seed, every=True)
    assert sum(len(g) for g in every.values()) >= len(flat)


def test_coverage_sentence_is_plain_and_counts_as_formatted() -> None:
    assert PD.coverage_sentence(checked=1987, total=1987, reason="all_values_small_file", mismatches=0,
                                currency="USD", sample=0, done=True) == \
        "AI checked 1,987 of 1,987 numbers against the original pages. No differences."
    risky = PD.coverage_sentence(checked=2410, total=48000, reason="risk_based", mismatches=0, currency="USD",
                                 sample=919, done=True)
    assert risky == ("AI checked 2,410 of 48,000 numbers (all totals, 95% of the money, boundaries and a 919-row "
                     "random sample). No differences.")
    assert PD.coverage_sentence(checked=0, total=40, reason="risk_based", mismatches=0, currency="INR", sample=0,
                                done=False).startswith("Not checked against the original pages yet")
    assert "2 differences" in PD.coverage_sentence(checked=5, total=5, reason="check_every_number", mismatches=2,
                                                   currency="USD", sample=0, done=True)


def test_gate_decision_rules() -> None:
    rule = PD.gate_decision_rule
    choices = ["send_back", "exclude_file", "mark_unproven"]
    rule(caller=OWNER, roles=("analyst",), owner=OWNER, decision="exclude_file", choices=choices, recommended=None,
         reason="")
    rule(caller=ADMIN, roles=("admin",), owner=OWNER, decision="send_back", choices=choices,
         recommended="send_back", reason="")
    assert _reason(rule, caller=ADMIN, roles=("admin",), owner=OWNER, decision="mark_unproven", choices=choices,
                   recommended=None, reason="x") == "REFUSED_ROLE"            # admin: send_back only
    assert _reason(rule, caller=OTHER, roles=("analyst",), owner=OWNER, decision="send_back", choices=choices,
                   recommended=None, reason="") == "REFUSED_ROLE"
    assert _reason(rule, caller=OWNER, roles=("analyst",), owner=OWNER, decision="accept_anyway", choices=choices,
                   recommended=None, reason="") == "SCHEMA"                   # no accept-anyway for money
    assert _reason(rule, caller=OWNER, roles=("analyst",), owner=OWNER, decision="exclude_file", choices=choices,
                   recommended="mark_unproven", reason="  ") == "SCHEMA"      # differs: the reason is required
    rule(caller=OWNER, roles=("analyst",), owner=OWNER, decision="exclude_file", choices=choices,
         recommended="mark_unproven", reason="A better copy of these records passed.")
    assert _reason(rule, caller=OWNER, roles=("analyst",), owner=OWNER, decision="mark_unproven",
                   choices=["send_back"], recommended=None, reason="") == "SCHEMA"


def test_issue_judgement_rules() -> None:
    PD.issue_judge_rule(kind="judgment", status="open", decision="uphold", recommended="uphold", reason="")
    assert _reason(PD.issue_judge_rule, kind="evidence", status="open", decision="uphold", recommended=None,
                   reason="") == "REFUSED_STAGE_LOCKED"                       # code closes evidence issues
    assert _reason(PD.issue_judge_rule, kind="judgment", status="judged", decision="uphold", recommended=None,
                   reason="") == "VERSION_MOVED"
    assert _reason(PD.issue_judge_rule, kind="judgment", status="open", decision="close", recommended=None,
                   reason="") == "SCHEMA"
    assert _reason(PD.issue_judge_rule, kind="judgment", status="replied", decision="withdraw",
                   recommended="uphold", reason="") == "SCHEMA"


def test_ai_switch_plan_follows_the_one_rule() -> None:
    plan = PD.ai_switch_plan
    tasks = [{"id": "t1", "status": "queued", "vendor": "claude"}, {"id": "t2", "status": "claimed", "vendor": "claude"},
             {"id": "t3", "status": "queued", "vendor": "chatgpt"}, {"id": "t4", "status": "submitted",
                                                                       "vendor": "claude"}]
    out = plan(scope="unclaimed_tasks", to_vendor="chatgpt", job_ai="claude", ai_mode="single", tasks=tasks,
               ever_claimed=True)
    assert out == {"tasks": {"t1": "chatgpt"}, "job_ai": None}               # a claimed task never switches
    assert _reason(plan, scope="whole_job", to_vendor="chatgpt", job_ai="claude", ai_mode="single", tasks=tasks,
                   ever_claimed=True) == "REFUSED_STAGE_LOCKED"
    whole = plan(scope="whole_job", to_vendor="chatgpt", job_ai="claude", ai_mode="cross_vendor",
                 tasks=[t for t in tasks if t["status"] == "queued"], ever_claimed=False)
    assert whole == {"tasks": {"t1": "chatgpt", "t3": "claude"}, "job_ai": "chatgpt"}
    assert _reason(plan, scope="cross_check_tasks", to_vendor="claude", job_ai="claude", ai_mode="single",
                   tasks=tasks, ever_claimed=True) == "REFUSED_STAGE_LOCKED"   # no cross-check on this job
    back = plan(scope="cross_check_tasks", to_vendor="claude", job_ai="claude", ai_mode="cross_vendor", tasks=tasks,
                ever_claimed=True)
    assert back == {"tasks": {"t3": "claude"}, "job_ai": None}
    for scope, vendor in (("everything", "chatgpt"), ("unclaimed_tasks", "gemini")):
        assert _reason(plan, scope=scope, to_vendor=vendor, job_ai="claude", ai_mode="single", tasks=tasks,
                       ever_claimed=True) == "SCHEMA"
    assert _reason(plan, scope="unclaimed_tasks", to_vendor="claude", job_ai="claude", ai_mode="single",
                   tasks=[tasks[1]], ever_claimed=True) == "VERSION_MOVED"     # nothing waiting to move


GOOD_DIAGNOSIS = {"delta_signature_seen": "subtotal_as_record",
                  "patch": [{"op": "add", "path": "/row_classes/-", "value": {"match": "Sub total", "class": "subtotal"}}],
                  "explanation": "A subtotal row was read as a record.", "basis": "gate evidence",
                  "model_self_report": "m", "canaries_seen": []}


def test_recon_diagnosis_schema_takes_only_recipe_rule_patches() -> None:
    assert validate("ai/recon_diagnosis.v1", GOOD_DIAGNOSIS) == []
    for change in ({"patch": [{"op": "replace", "path": "/records/3/amount", "value": "10.00"}]},   # a value change
                   {"patch": [{"op": "move", "from": "/columns/0", "path": "/columns/1"}]},          # op not allowed
                   {"explanation": ""}, {"canaries_seen": None}):
        assert validate("ai/recon_diagnosis.v1", GOOD_DIAGNOSIS | change), change
    with_rec = GOOD_DIAGNOSIS | {"patch": [], "recommendation": {
        "recommended_option_key": "mark_unproven", "strength": "moderate", "reasoning_tpl": "x",
        "evidence": [{"kind": "file_locator", "ref": {"kind": "csv", "line": 4}}], "counter_evidence_tpl": "y",
        "would_change_if_tpl": "z"}}
    assert validate("ai/recon_diagnosis.v1", with_rec) == []
    bad_rec = with_rec | {"recommendation": with_rec["recommendation"] | {"recommended_option_key": "accept_anyway"}}
    assert validate("ai/recon_diagnosis.v1", bad_rec)


def test_diagnosis_is_a_partner_submit_tool_whose_reproof_is_flagged_until_built() -> None:
    from services.mcp.tools.partner_submit import SPECS

    spec = SPECS["pg_submit_diagnosis"]
    assert spec.schemas == frozenset({"recon_diagnosis.v1"}) and spec.handler_hook is not None


def test_recommendation_options_per_subject() -> None:
    opts = PD.subject_options
    assert [o["key"] for o in opts("issue", None, "uphold")] == ["uphold", "uphold_with_caveat", "withdraw"]
    assert [o["key"] for o in opts("escalation", ["send_back", "mark_unproven"], "send_back")] == \
        ["send_back", "mark_unproven"]
    assert [o["key"] for o in opts("disagreement", None, "source_value")] == ["source_value", "cannot_settle"]
    assert opts("playbook_action", None, None) == []
    assert all(o["effect_none_reason"] == "no_figure_yet" for o in opts("signoff_item", None, "ok"))


# ==== with the database and the MCP server =========================================================================

def _call(url, email, name, args=None, elicit=None):
    from services.mcp.dev_tokens import mint_dev_token
    from tests.conftest import session_call
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


def _out(result) -> dict:
    assert not result.is_error, result.content[0].text if result.content else result
    return result.structured_content


def _error_reason(result) -> str:
    import json
    assert result.is_error
    return json.loads(result.content[0].text)["error"]["reason"]


def _accept():
    async def answer(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return answer


ANALYST, REVIEWER, ADMIN_EMAIL = "analyst@tivor.local", "reviewer@tivor.local", "admin@tivor.local"


@pytest.fixture()
def job():
    """A synthetic running job owned by the demo analyst, with one file and an escalated step-5 row for it."""
    from pg.db.connect import connect
    from services.api import mock
    with connect() as conn:
        job_id = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, clock_started_at) VALUES (%s, %s, %s, %s, 'synthetic', 'claude',
                                 'escalated', '{}', now()) RETURNING id""",
            (mock.CLIENT_ID, f"P-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
        file_id = str(conn.execute(
            """INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                 original_ext, status, via)
               VALUES (%s, %s, 'export', 'csv', %s, %s, 1, '.csv', 'checked', 'web') RETURNING id""",
            (job_id, mock.CLIENT_ID, b"synthetic name", uuid.uuid4().bytes * 2)).fetchone()[0])
        step_id = str(conn.execute(
            """INSERT INTO job_steps (job_id, client_id, step_no, file_id, status, attempt, max_attempts, started_at)
               VALUES (%s, %s, 5, %s, 'escalated', 3, 3, now()) RETURNING id""",
            (job_id, mock.CLIENT_ID, file_id)).fetchone()[0])
        esc_id = str(conn.execute(
            """INSERT INTO escalations (job_id, client_id, job_step_id, reason, evidence_key, choices)
               VALUES (%s, %s, %s, 'retry_limit', 'gate_results/x/3', '{send_back,exclude_file,mark_unproven}')
               RETURNING id""", (job_id, mock.CLIENT_ID, step_id)).fetchone()[0])
    yield {"job_id": job_id, "file_id": file_id, "step_id": step_id, "escalation_id": esc_id}
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job_id,))


def test_members_see_the_read_tools_and_owners_the_prepare_tools(mcp_url: str) -> None:
    from services.mcp.dev_tokens import mint_dev_token
    from tests.conftest import session_call
    tools = {t.name: t for t in session_call(mcp_url, lambda s: s.list_tools(),
                                             mint_dev_token(ANALYST, "claude-code-dev")).tools}
    assert NEW_TOOLS - {"pg_task_reassign_prepare"} <= set(tools)
    assert "pg_task_reassign_prepare" not in tools                         # admin only
    for name in set(COMMITS) & set(tools):                                 # H tools: the app hides them from the model
        assert tools[name].meta["ui"]["visibility"] == ["app"], name


def test_every_commit_tool_refuses_the_model(mcp_url: str) -> None:
    for name in COMMITS:
        assert _error_reason(_call(mcp_url, ADMIN_EMAIL, name, {"intent_id": str(uuid.uuid4())})) == "NONCE_MISSING"


def test_comparisons_say_plainly_when_nothing_was_compared_yet(mcp_url: str, job: dict) -> None:
    args = {"job_id": job["job_id"], "file_id": job["file_id"]}
    readers = _out(_call(mcp_url, ANALYST, "pg_compare_readers", args))
    assert readers["status"] == "not_compared_yet" and readers["differences"] == []
    twins = _out(_call(mcp_url, ANALYST, "pg_compare_twins", args))
    assert twins["status"] in ("not_compared_yet", "one_version_only")
    found = _out(_call(mcp_url, ANALYST, "pg_tester_findings", args))
    assert found["findings"] == []
    cov = _out(_call(mcp_url, ANALYST, "pg_verification_coverage", {"job_id": job["job_id"]}))
    assert [f["file_id"] for f in cov["files"]] == [job["file_id"]]
    assert cov["files"][0]["sentence"].startswith("Not checked against the original pages yet")


def test_gate_decision_is_offered_only_after_escalation_and_admin_only_sends_back(mcp_url: str, job: dict) -> None:
    args = {"job_id": job["job_id"], "file_id": job["file_id"], "decision": "mark_unproven", "reason": "x"}
    assert _error_reason(_call(mcp_url, ADMIN_EMAIL, "pg_gate_decision_prepare", args)) == "REFUSED_ROLE"
    assert _error_reason(_call(mcp_url, REVIEWER, "pg_gate_decision_prepare", args)) in ("REFUSED_ROLE", "NOT_MEMBER")
    done = _out(_call(mcp_url, ANALYST, "pg_gate_decision_prepare", args, elicit=_accept()))
    assert done["status"] == "confirmed" and done["result"]["decision"] == "mark_unproven"
    from pg.db.connect import connect
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM job_steps WHERE id = %s",
                            (job["step_id"],)).fetchone()[0] == "excluded_unproven"
    again = _call(mcp_url, ANALYST, "pg_gate_decision_prepare", args)
    assert _error_reason(again) == "REFUSED_STAGE_LOCKED"                  # no open escalation any more


def test_retry_is_send_back_on_the_escalated_step(mcp_url: str, job: dict) -> None:
    out = _out(_call(mcp_url, ADMIN_EMAIL, "pg_retry_prepare", {"job_id": job["job_id"], "step": "5"},
                     elicit=_accept()))
    assert out["status"] == "confirmed" and out["result"]["choice"] == "send_back"
    assert _error_reason(_call(mcp_url, ANALYST, "pg_retry_prepare", {"job_id": job["job_id"], "step": "7"})) == \
        "REFUSED_STAGE_LOCKED"


def test_resolve_disagreement_refuses_unknown_differences(mcp_url: str, job: dict) -> None:
    bad = PD.diff_id(job["file_id"], 3, "b", 0)
    assert _error_reason(_call(mcp_url, ANALYST, "pg_resolve_disagreement_prepare",
                               {"job_id": job["job_id"], "diff_ids": [bad]})) in ("NOT_FOUND", "VERSION_MOVED")
    assert _error_reason(_call(mcp_url, ANALYST, "pg_resolve_disagreement_prepare",
                               {"job_id": job["job_id"], "diff_ids": ["nonsense"]})) == "SCHEMA"


def test_check_every_number_switch_is_owner_or_admin_and_logged(mcp_url: str, job: dict) -> None:
    args = {"job_id": job["job_id"], "on": True}
    assert _error_reason(_call(mcp_url, REVIEWER, "pg_job_check_every_number_prepare", args)) in (
        "REFUSED_ROLE", "NOT_MEMBER")
    out = _out(_call(mcp_url, ANALYST, "pg_job_check_every_number_prepare", args, elicit=_accept()))
    assert out["status"] == "confirmed"
    from pg.db.connect import connect
    with connect() as conn:
        assert conn.execute("SELECT check_every_number FROM jobs WHERE id = %s", (job["job_id"],)).fetchone()[0]
        assert conn.execute("""SELECT 1 FROM audit_events WHERE job_id = %s AND action = 'pg_job_check_every_number'
                               AND reason = 'on'""", (job["job_id"],)).fetchone()


def test_ai_switch_moves_only_unclaimed_work(mcp_url: str, job: dict) -> None:
    out = _call(mcp_url, ANALYST, "pg_job_ai_switch_prepare",
                {"job_id": job["job_id"], "scope": "unclaimed_tasks", "to_vendor": "chatgpt"})
    assert _error_reason(out) in ("VERSION_MOVED", "REFUSED_WRONG_AI")    # no waiting work in this job


def test_task_reassign_is_admin_only(mcp_url: str) -> None:
    assert _error_reason(_call(mcp_url, ANALYST, "pg_task_reassign_prepare", {"task_id": str(uuid.uuid4())})) == \
        "REFUSED_ROLE"
    assert _error_reason(_call(mcp_url, ADMIN_EMAIL, "pg_task_reassign_prepare", {"task_id": str(uuid.uuid4())})) == \
        "NOT_FOUND"


def test_recommendation_get_needs_a_known_subject(mcp_url: str, job: dict) -> None:
    assert _error_reason(_call(mcp_url, ANALYST, "pg_recommendation_get", {})) == "SCHEMA"
    assert _error_reason(_call(mcp_url, ANALYST, "pg_recommendation_get", {"rec_id": str(uuid.uuid4())})) == \
        "NOT_FOUND"
    none = _out(_call(mcp_url, ANALYST, "pg_recommendation_get",
                      {"subject_type": "escalation", "subject_id": job["escalation_id"]}))
    assert none["recommendation"] is None and none["message"]


def test_issue_judge_refuses_an_unknown_issue(mcp_url: str, job: dict) -> None:
    assert _error_reason(_call(mcp_url, ANALYST, "pg_issue_judge_prepare",
                               {"job_id": job["job_id"], "issue_id": str(uuid.uuid4()), "decision": "uphold"})) == \
        "NOT_FOUND"
