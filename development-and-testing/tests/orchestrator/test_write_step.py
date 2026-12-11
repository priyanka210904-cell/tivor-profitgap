"""Step 12 (Write: one writer chain, placeholders only) in the job engine on the Postgres world (04 step 12, §2.4,
§14, §17; CLAUDE.md N2, W1-W5, W13, §9.2 items 47, 66, 95, 107, 118).

The world is the step-11 world (tests/orchestrator/test_attack_step.py) carried through a clean attack round, so
G11 has passed on locked version 1; sub-steps 10a, 10b and 10c are marked passed (G10b open). Then step 12: the
parent of the one writer chain is posted, claiming it makes the claimer the chain owner, the sections come to that
person only, one at a time and in order, each in a fresh session; a typed number and a section-12 part for an
untested solution are refused (each a failed try of the whole document); the tester reads the rendered text, never
the drafts; a failed gate re-queues only the failing section; reassign_writer keeps the finished sections; on a
pass the playbook files are written (DOCX and PDF honestly marked not rendered where pandoc / WeasyPrint are missing).

Writer submissions go through pg.render.submit.handle_draft (the owner handler of pg_submit_draft) and are then
recorded the way the submit pipeline records them. Needs DATABASE_URL. Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from types import SimpleNamespace

import psycopg
import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from tests.analysis import step10_world as sw
from tests.analysis.conftest import _user, remove_world, storage_dir  # noqa: F401  (fixture)
from tests.orchestrator.test_attack_step import _accept, _attack, _open, _package, _submit, step10_registry  # noqa: F401

WRITER_CANARY = "OTTER-CANARY-4417"
FIXED = [f"s{n}" for n in range(1, 12)]


def _defs() -> dict:
    from services.orchestrator.attack_step import AttackStep
    from services.orchestrator.write_step import WriteStep      # registered by the lead in steps_registry.py
    from services.orchestrator.final_step import FinalCheckStep    # Task G: step 13
    return {"10": AnalyseStep(), "11": AttackStep(), "12": WriteStep(), "13": FinalCheckStep()}


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _settle(w) -> None:
    defs = _defs()
    for _ in range(16):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, defs):
                return
    raise AssertionError("the engine kept changing the job")


def _tasks(w) -> list[dict]:
    from pg.render.submit import section_of

    rows = _sql("""SELECT id::text, kind, status::text, role_class, parent_task_id::text, chain_owner::text,
                          independence_group, differ_session_from::text[], prefer_other_person_from::text[],
                          input_slice_ids::text[], route_required::text[], route_forbidden::text[], efm_version
                   FROM tasks WHERE job_id = %s AND step_no = 12 ORDER BY created_at, id""", (w.job_id,))
    keys = ("id", "kind", "status", "role", "parent", "owner", "group", "differ", "prefer", "slices", "required",
            "forbidden", "v")
    out = [dict(zip(keys, r)) for r in rows]
    for t in out:
        t["section"] = section_of(t["group"]) if t["parent"] else None
    return out


def _step(w, no: int = 12) -> dict:
    row = _sql("""SELECT status::text, attempt, max_attempts FROM job_steps WHERE job_id = %s AND step_no = %s
                    AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (w.job_id, no))[0]
    return dict(zip(("status", "attempt", "max"), row))


def _served(slice_ids: list[str]) -> tuple[list[str], str]:
    from services.orchestrator.queue.slices import read_slice

    routes, texts = [], []
    with connect() as conn:
        for sid in slice_ids:
            meta, content = read_slice(conn, sid)
            routes.append(meta["route"])
            texts.append(content if isinstance(content, str) else "")
    return routes, "\n".join(texts)


def _claim(w, user_id: str, task_id: str) -> dict:
    """A person's fresh AI session claims a task through the queue's real claim rules (03 §5.4)."""
    from services.orchestrator.queue.claim import Claimer, claim

    with connect() as conn:
        conn.execute("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
                        VALUES (%s, now(), 'checkin')
                        ON CONFLICT (user_id) DO UPDATE SET last_human_signal_at = now()""", (user_id,))
        conn.execute("""INSERT INTO oauth_clients (client_id, display_name, vendor, registration, org_connector,
                                                   redirect_uris, status)
                        VALUES ('step10-test-claude', 'Step 10 test connection', 'claude', 'pre_registered', true,
                                ARRAY[]::text[], 'approved') ON CONFLICT (client_id) DO NOTHING""")
        ws = conn.execute("""INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
                             VALUES (%s, 'step10-test-claude', 'claude', 'claude_code', %s, now() + interval '2 hours')
                             RETURNING id""", (user_id, f"canary-{uuid.uuid4().hex[:8]}")).fetchone()[0]
        who = Claimer(user_id=user_id, roles=("analyst",), vendor="claude", oauth_client_id="step10-test-claude",
                      plan_tag="business_verified", client_ids=(w.client_id,))
        return claim(conn, who, ws, task_id=task_id)


# --- the world -----------------------------------------------------------------------------------------------------

def _clean_attack_round(w) -> None:
    pkg = _package(w, 1)
    story, claims = _open(w, "attack_story"), _open(w, "attack_claims")
    _submit(w, story, _attack(w, story, pkg))
    _submit(w, claims, _attack(w, claims, pkg))
    _settle(w)


def _add_solution(w, status: str = "tested", pattern: str | None = "synthetic_pattern") -> str:
    """A served solution whose solution_test passed (no projection rows: block 7's figures are not needed here).
    pattern=None is a tested manual_only choice (10 §4.5)."""
    with connect() as conn:
        tester = conn.execute("SELECT id FROM tasks WHERE job_id = %s AND kind = 'analyse_blind'",
                              (w.job_id,)).fetchone()[0]
        return str(conn.execute(
            """INSERT INTO solutions (job_id, client_id, efm_version, problem_id, ordinal, options, pattern_id,
                                      kinds, name_enc, story_enc, tester_task, status)
               VALUES (%s, %s, 1, 'F1', 1, '[]'::jsonb, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (w.job_id, w.client_id, pattern, ["software"] if pattern else [],
             b"Payment reminders" if pattern else None, b"{}" if pattern else None, tester, status)).fetchone()[0])


@pytest.fixture()
def pre(database, storage_dir, step10_registry) -> Iterator:  # noqa: F811
    """Step 10 passed on version 1; step 11's attackers are waiting."""
    with connect() as conn:
        w = sw.make_world(conn)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        engine.start_job(conn, w.job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                          AND ((step_no < 10 AND step_no <> 9) OR (step_no = 10 AND sub_step IS NOT NULL))""",
                     (w.job_id,))                             # steps 0-8a, and sub-steps 10a, 10b (G10b), 10c
        w.extra_users = []
    _settle(w)
    blind = [t for t in _sql("SELECT id::text, kind FROM tasks WHERE job_id = %s AND step_no = 10", (w.job_id,))][0]
    _accept(w, blind[0], sw.good_breadth())
    _settle(w)
    analyse = _sql("SELECT id::text FROM tasks WHERE job_id = %s AND kind = 'analyse'", (w.job_id,))[0][0]
    _accept(w, analyse, sw.good_analysis())
    _settle(w)
    yield w
    with connect() as conn:
        j = (w.job_id,)
        conn.execute("DELETE FROM solutions WHERE job_id = %s", j)
        conn.execute("""DELETE FROM recommendation_evidence WHERE rec_id IN
                        (SELECT id FROM recommendations WHERE job_id = %s)""", j)
        conn.execute("DELETE FROM recommendations WHERE job_id = %s", j)
        conn.execute("DELETE FROM issues WHERE job_id = %s", j)
        conn.execute("DELETE FROM verify_queries WHERE job_id = %s", j)
        conn.execute("DELETE FROM presence WHERE user_id = ANY(%s::uuid[])", ([w.owner_id] + w.extra_users,))
        conn.execute("UPDATE escalations SET decision_id = NULL WHERE job_id = %s", j)   # a decided card (Task H)
        remove_world(conn, w)
        conn.execute("DELETE FROM work_sessions WHERE user_id = ANY(%s::uuid[])", (w.extra_users,))
        conn.execute("DELETE FROM users WHERE id = ANY(%s::uuid[])", (w.extra_users,))


@pytest.fixture()
def job(pre) -> Iterator:
    """G11 passed on version 1 (a clean attack round)."""
    _clean_attack_round(pre)
    yield pre


@pytest.fixture()
def job_with_solution(pre) -> Iterator:
    pre.solution_id = _add_solution(pre)
    _clean_attack_round(pre)
    yield pre


def _person(w, role: str = "analyst") -> str:
    with connect() as conn:
        uid = _user(conn, role)
    w.extra_users.append(uid)
    return uid


# --- the writer's and the tester's submissions ------------------------------------------------------------------

def _section(sid: str, *, md: str | None = None, cites: list[str] | None = None) -> dict:
    if md is None and sid == "s1":
        md = ("## The bottom line\n\nSales invoiced rose from {{m:revenue_invoiced@FY2022}} to "
              "{{m:revenue_invoiced@FY2023}}.\n")
        cites = ["F1", "m:revenue_invoiced@FY2022", "m:revenue_invoiced@FY2023"]
    elif md is None and sid == "s12_intro":
        md = ("## Making it stick\n\nThe plan above works on its own. This part shows how software and an AI "
              "assistant could help it stick.\n")
        cites = []
    elif md is None:
        md = "## Rent\n\nRent was {{m:category_out[rent]@FY2023}} in the last full year.\n"
        cites = ["m:category_out[rent]@FY2023"]
    claims = [{"claim_id": "c1", "sentence_ref": "markdown_with_placeholders:2", "cites": cites or [],
               "tag": "VERIFIED" if cites else "NONE"}]
    return {"section_id": sid, "markdown_with_placeholders": md, "claims": claims, "actions": [],
            "basis": f"My drafting notes {WRITER_CANARY}.", "model_self_report": "test-model", "canaries_seen": []}


def _write(w, task: dict, payload: dict) -> None:
    """The owner handler, then the pipeline's record: accepted when it returns, rejected when it raises."""
    from pg.render.submit import handle_draft

    try:
        with connect() as conn:
            handle_draft(conn, {"id": task["id"]}, payload)
    except TivorError:
        _accept(w, task["id"], payload, "rejected")
        raise
    _accept(w, task["id"], payload)


def _open_section(w) -> dict:
    hits = [t for t in _tasks(w) if t["parent"] and t["status"] == "queued"]
    assert len(hits) == 1, f"expected one open section, got {[(t['section'], t['status']) for t in _tasks(w)]}"
    return hits[0]


def _take_chain(w, user_id: str | None = None) -> dict:
    parent = [t for t in _tasks(w) if t["kind"] == "write_playbook" and t["parent"] is None
              and t["status"] == "queued"][0]
    out = _claim(w, user_id or w.owner_id, parent["id"])
    _settle(w)
    return out


def _write_through(w, until: str | None = None) -> dict | None:
    """Write every section the chain serves, in order, until `until` is served (returned, not written) or the
    tester is posted (None)."""
    for _ in range(20):
        _settle(w)
        if any(t["kind"] == "write_test" and t["status"] == "queued" for t in _tasks(w)):
            return None
        t = _open_section(w)
        if t["section"] == until:
            return t
        _write(w, t, _section(t["section"]))
    raise AssertionError("the chain never finished")


def _tester_payload(findings=()) -> dict:
    from services.orchestrator.write_step import TESTER_KEYS

    return {"checklist": {k: {"verdict": "ok", "note": "checked"} for k in TESTER_KEYS}, "findings": list(findings),
            "verifications": [], "verdict": "fail" if findings else "pass", "basis": "The rendered text.",
            "model_self_report": "test-model", "canaries_seen": []}


def _blocking(section: str) -> dict:
    return {"finding_id": "W1", "severity": "blocking", "kind": "unsupported_claim", "locator": None,
            "printed_value": None, "extracted_value": None, "record_ids": [section], "rule": None,
            "text": "This sentence is not backed by a finding."}


def _tester(w) -> dict:
    hits = [t for t in _tasks(w) if t["kind"] == "write_test" and t["status"] == "queued"]
    assert len(hits) == 1
    return hits[0]


# --- the tests ----------------------------------------------------------------------------------------------------

def test_the_parent_of_the_one_chain_is_posted_only_after_g11(pre):
    assert _tasks(pre) == [] and _step(pre)["status"] == "locked"            # step 11 has not passed
    _clean_attack_round(pre)
    assert _step(pre, 11)["status"] == "passed"
    tasks = _tasks(pre)
    assert [(t["kind"], t["role"], t["status"], t["parent"], t["owner"], t["slices"], t["v"]) for t in tasks] == [
        ("write_playbook", "worker", "queued", None, None, [], 1)]
    assert _step(pre)["status"] == "waiting_ai"


def test_a_second_chain_for_the_same_version_is_refused_and_the_claimer_owns_the_chain(job):
    from services.orchestrator.queue import post_task
    from services.orchestrator.queue.claim import CHAIN_TAKEN
    from services.orchestrator.write_step import SECTION

    with pytest.raises(psycopg.errors.UniqueViolation), connect() as conn:
        post_task(conn, job_id=job.job_id, step_no=12, input_slice_ids=[], efm_version=1, **SECTION)
    out = _take_chain(job)
    assert out["next"] == CHAIN_TAKEN
    parent = [t for t in _tasks(job) if t["parent"] is None][0]
    assert (parent["status"], parent["owner"]) == ("accepted", job.owner_id)       # closed at claim, still live
    first = _open_section(job)
    assert (first["section"], first["kind"], first["owner"], first["parent"]) == (
        "s1", "write_playbook", job.owner_id, parent["id"])
    assert parent["id"] in first["differ"]
    assert _step(job)["status"] == "waiting_ai"                                     # never passes on its own


def test_sections_come_in_order_to_the_chain_owner_only_each_in_a_fresh_session(job):
    _take_chain(job)
    _write(job, _open_section(job), _section("s1"))
    _settle(job)
    s2 = _open_section(job)
    assert s2["section"] == "s2" and s2["owner"] == job.owner_id
    earlier = [t["id"] for t in _tasks(job) if t["kind"] == "write_playbook"]
    assert set(earlier) - {s2["id"]} <= set(s2["differ"])                          # a fresh session of the chain
    routes, served = _served(s2["slices"])
    assert set(routes) == {"claims_package", "fact_sheet"}
    assert "Your section: s2" in served and "- s1: ## The bottom line" in served   # the outline of earlier sections
    assert "F1 | VERIFIED |" in served and WRITER_CANARY not in served              # findings; never the drafts' notes
    assert "Not received (cite as nr:<item_id>" in served and "Record schema" in served   # Task E1c, D154 default

    other = _person(job)
    with pytest.raises(TivorError) as err:
        _claim(job, other, s2["id"])
    assert err.value.reason == "REFUSED_SECOND_WRITER"

    assert _write_through(job) is None                                              # tester posted at the end
    sections = [t["section"] for t in _tasks(job) if t["parent"]]
    assert sections == FIXED + ["panel"]                     # no tested solution: no section-12 sub-task at all
    kinds = {t["section"]: t["kind"] for t in _tasks(job) if t["parent"]}
    assert kinds["panel"] == "write_panel" and {kinds[s] for s in FIXED} == {"write_playbook"}
    assert {t["owner"] for t in _tasks(job) if t["parent"]} == {job.owner_id}


def test_a_typed_number_is_refused_and_counts_one_try_for_the_whole_document(job):
    _take_chain(job)
    _write(job, _open_section(job), _section("s1"))
    _settle(job)
    s2 = _open_section(job)
    with pytest.raises(TivorError) as err:
        _write(job, s2, _section("s2", md="## Rent\n\nRent rose by 12 percent last year.\n", cites=[]))
    assert err.value.reason == "NUMERAL_SCAN"
    _settle(job)
    step = _step(job)
    assert (step["attempt"], step["max"]) == (2, 2)                       # one of the two shared tries is used
    assert _open_section(job)["section"] == "s2"                          # only the refused section comes back
    assert [t["section"] for t in _tasks(job) if t["parent"]] == ["s1", "s2", "s2"]


def test_a_section_12_part_for_a_solution_that_did_not_pass_its_test_is_refused(job_with_solution):
    w = job_with_solution
    _take_chain(w)
    sid = w.solution_id.replace("-", "")             # step 12's key for the solution (pg.render.load.solution_key)
    part = _write_through(w, until=f"s12_{sid}")
    sections = [t["section"] for t in _tasks(w) if t["parent"]]
    assert sections == FIXED + ["s12_intro", f"s12_{sid}"]                # section 12 after 1-11, then the part
    _sql("UPDATE solutions SET status = 'draft' WHERE id = %s", (w.solution_id,))  # its test no longer stands
    with pytest.raises(TivorError) as err:
        _write(w, part, _section(f"s12_{sid}", md="## Payment reminders\n\nLate invoices are noticed late.\n",
                                 cites=[]))
    assert err.value.reason == "SOLUTION_NOT_TESTED"
    with pytest.raises(TivorError) as err:                                # and the AI never chooses its section
        from pg.render.submit import handle_draft
        with connect() as conn:
            handle_draft(conn, {"id": part["id"]}, _section("s12_intro"))
    assert err.value.reason == "SCHEMA"
    _settle(w)
    assert _step(w)["attempt"] == 2


def test_a_tested_manual_only_choice_is_named_as_such_to_writer_and_tester_and_gets_no_section_12_part(pre):
    """10 §4.5: when design_solution recommends manual_only and solution_test passes it, no software is suggested and
    nothing is written for it. The writer and the tester are told that, never that the solution failed its test."""
    sid = _add_solution(pre, pattern=None).replace("-", "")
    _clean_attack_round(pre)
    _take_chain(pre)
    _, served = _served(_open_section(pre)["slices"])
    assert f"{sid} | manual_only (no software suggested for this problem): write nothing for it | - | -" in served
    assert "did not pass" not in served
    assert _write_through(pre) is None
    assert [t["section"] for t in _tasks(pre) if t["parent"]] == FIXED + ["panel"]    # no section-12 part for it
    _, tested = _served(_tester(pre)["slices"])
    assert f"{sid}: manual_only (no software suggested for this problem)" in tested and "did not pass" not in tested


def test_the_tester_reads_the_rendered_text_never_the_drafts(job):
    _take_chain(job)
    assert _write_through(job) is None
    t = _tester(job)
    writers = [x["id"] for x in _tasks(job) if x["kind"] in ("write_playbook", "write_panel")]
    assert t["role"] == "tester" and set(writers) <= set(t["differ"]) and set(writers) <= set(t["prefer"])
    assert t["required"] == ["rendered_text"] and t["forbidden"] == ["records_of"]
    routes, served = _served(t["slices"])
    assert set(routes) == {"rendered_text"}
    assert "Rent was $650 in the last full year." in served                # numbers filled by code
    assert "Sales invoiced rose from $1.1K to $1.2K." in served
    assert "{{" not in served.split("The findings list")[0]                # no placeholder in the rendered text
    assert WRITER_CANARY not in served and "markdown_with_placeholders" not in served and "basis" not in served
    assert "We have no software to suggest" in served                     # code's fixed section-12 line
    assert "F1 (VERIFIED): Sales rose from" in served                      # the findings list, filled


def test_a_failed_gate_requeues_only_the_failing_section_and_counts_one_try(job):
    _take_chain(job)
    _write_through(job)
    _accept(job, _tester(job)["id"], _tester_payload([_blocking("s4")]))
    _settle(job)
    step = _step(job)
    assert (step["status"], step["attempt"], step["max"]) == ("waiting_ai", 2, 2)
    again = _open_section(job)
    assert again["section"] == "s4"                                       # only the failing section
    _, served = _served(again["slices"])
    assert "Problems to fix from the last try of this section:" in served and "not backed" in served
    _write(job, again, _section("s4"))
    _settle(job)
    sections = [t["section"] for t in _tasks(job) if t["parent"]]
    assert sections == FIXED + ["panel", "s4"]                            # every other section kept
    _accept(job, _tester(job)["id"], _tester_payload([_blocking("s6")]))  # second failure: the shared limit (2)
    _settle(job)
    assert _step(job)["status"] == "escalated"
    assert _sql("SELECT reason FROM escalations WHERE job_id = %s", (job.job_id,)) == [("retry_limit",)]


def test_reassign_writer_hands_the_chain_over_and_keeps_finished_sections(job):
    from services.mcp.tools.pipeline_decisions import _reassign_apply

    _take_chain(job)
    for sid in ("s1", "s2"):
        _write(job, _open_section(job), _section(sid))
        _settle(job)
    s3 = _open_section(job)
    old_parent = s3["parent"]
    new_writer, admin = _person(job), _person(job, "admin")
    _away(job, job.owner_id)                                              # code finds the writer gone (Task H)
    with connect() as conn:                                               # what pg_task_reassign commits (#60)
        _reassign_apply(conn, SimpleNamespace(user_id=admin, roles=["admin"]),
                        {"task_id": s3["id"], "to_user": new_writer}, "web")
    with pytest.raises(TivorError) as err:                                # the old writer may not take it back
        _claim(job, job.owner_id, s3["id"])
    assert err.value.reason == "REFUSED_SECOND_WRITER"
    _write(job, _open_section(job), _section("s3"))
    _settle(job)
    tasks = _tasks(job)
    parents = [(t["status"], t["owner"]) for t in tasks if t["kind"] == "write_playbook" and t["parent"] is None]
    assert parents == [("cancelled", new_writer), ("accepted", new_writer)]   # old cancelled, new one for the person
    new_parent = [t["id"] for t in tasks if t["parent"] is None and t["status"] == "accepted"][0]
    s4 = _open_section(job)
    assert (s4["section"], s4["owner"], s4["parent"]) == ("s4", new_writer, new_parent)
    assert [t["section"] for t in tasks if t["parent"]] == ["s1", "s2", "s3", "s4"]     # s1-s3 kept, not redone
    assert old_parent != new_parent
    assert _sql("""SELECT count(*) FROM human_decisions WHERE job_id = %s AND kind = 'reassign_writer'""",
                (job.job_id,)) == [(1,)]                                  # listed on the sign-off list (look_list)
    assert len(_sql("""SELECT 1 FROM audit_events WHERE job_id = %s AND action = 'write.chain_reassigned'""",
                    (job.job_id,))) == 1


# --- Task H: the chain owner gone, found by code (04 step 12; item 95) -------------------------------------------

def _away(w, user_id: str, hours: int = 3) -> None:
    """The person's last human signal (table presence) was `hours` ago."""
    _sql("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
            VALUES (%s, now() - make_interval(hours => %s), 'checkin')
            ON CONFLICT (user_id) DO UPDATE SET last_human_signal_at = EXCLUDED.last_human_signal_at""",
         (user_id, hours))


def test_a_chain_is_handed_over_only_after_code_finds_its_writer_gone_and_it_is_listed_for_sign_off(job):
    from services.mcp.tools.pipeline_decisions import _reassign_apply, _reassign_check
    from services.mcp.tools.signoff import look_list
    from services.orchestrator.write_step import AWAY_HOURS, chain_owner_gone

    writer, new_writer = _person(job), _person(job)
    _take_chain(job, writer)
    _write(job, _open_section(job), _section("s1"))
    _settle(job)
    s2 = _open_section(job)                                               # a section waits for the writer
    owner = SimpleNamespace(user_id=job.owner_id, roles=["analyst"])      # the job owner, not an admin
    with connect() as conn:
        assert chain_owner_gone(conn, job.job_id) is None                 # seen just now: still here
        with pytest.raises(TivorError) as err:
            _reassign_check(conn, owner, {"task_id": s2["id"], "to_user": new_writer})
    assert err.value.reason == "REFUSED_SECOND_WRITER"
    _away(job, writer, AWAY_HOURS - 1)                                     # away, but not long enough
    with connect() as conn:
        assert chain_owner_gone(conn, job.job_id) is None
    _away(job, writer, AWAY_HOURS + 1)
    _settle(job)
    _settle(job)
    noted = _sql("""SELECT reason FROM audit_events WHERE job_id = %s AND action = 'write.chain_owner_away'""",
                 (job.job_id,))
    assert len(noted) == 1 and "not been seen for over 2 hours" in noted[0][0]   # recorded once, not every pass
    with connect() as conn:
        assert chain_owner_gone(conn, job.job_id)["why"] == "away"
        _reassign_apply(conn, owner, {"task_id": s2["id"], "to_user": new_writer}, "web")
    _settle(job)
    assert _open_section(job)["owner"] == new_writer and _open_section(job)["section"] == "s2"
    approver = _person(job, "reviewer")
    with connect() as conn:
        items = [i["text"] for i in look_list(conn, job.job_id, approver)]
    assert any("reassign writer" in t and "not been seen for over 2 hours" in t for t in items), items


def test_a_writer_who_released_the_waiting_section_counts_as_gone(job):
    from services.orchestrator.write_step import chain_owner_gone

    _take_chain(job)
    s1 = _open_section(job)
    _claim(job, job.owner_id, s1["id"])                                   # seen just now
    _sql("""UPDATE leases SET ended_at = now(), end_reason = 'released_other' WHERE task_id = %s
              AND ended_at IS NULL""", (s1["id"],))
    _sql("UPDATE tasks SET status = 'queued' WHERE id = %s", (s1["id"],))
    with connect() as conn:
        gone = chain_owner_gone(conn, job.job_id)
    assert (gone["why"], gone["owner"]) == ("released", job.owner_id)


# --- Task H: a new locked version keeps the sections whose cited values did not change (04 §10.4 rule 4) ---------

def test_a_new_locked_version_requeues_only_sections_whose_cited_values_changed(job):
    from services.orchestrator import rerun

    _take_chain(job)
    _write_through(job)                                                   # every section done on version 1
    doc = sw.step10_doc(version=2)
    row = next(m for m in doc["metrics"] if m["id"] == "revenue_invoiced" and m["period"] == "FY2023")
    row["value"] = "1250.000000"                                          # s1 cites it; nothing else does
    with connect() as conn:
        sw.add_version(conn, job, doc)
        rerun.efm_changed(conn, job.job_id, 1, 2)
        conn.execute("""UPDATE job_steps SET status = 'passed', efm_version = 2 WHERE job_id = %s
                          AND step_no = 10 AND sub_step IS NOT NULL""", (job.job_id,))   # 10a-10c, as the fixture
    _settle(job)
    for kind, payload in (("analyse_blind", sw.good_breadth()), ("analyse", sw.good_analysis())):
        tid = _sql("""SELECT id::text FROM tasks WHERE job_id = %s AND kind = %s AND efm_version = 2
                        AND status = 'queued'""", (job.job_id, kind))[0][0]
        _accept(job, tid, payload)
        _settle(job)
    _clean_attack_round(job)
    v2 = [t for t in _tasks(job) if t["v"] == 2]
    assert [t["kind"] for t in v2] == ["write_playbook"] and v2[0]["parent"] is None   # the version-2 chain
    _take_chain(job)
    v2 = [t for t in _tasks(job) if t["v"] == 2 and t["parent"]]
    carried = sorted(t["section"] for t in v2 if t["status"] == "accepted")
    assert carried == sorted(FIXED[1:] + ["panel"])                       # unchanged: carried, not written again
    assert _open_section(job)["section"] == "s1"                          # its cited value changed: written again
    assert len(_sql("""SELECT 1 FROM audit_events WHERE job_id = %s AND action = 'write.section_carried'""",
                    (job.job_id,))) == len(carried)
    _write(job, _open_section(job), _section("s1"))
    _settle(job)
    assert _tester(job)["v"] == 2                                         # only s1 was written; the check follows
    _accept(job, _tester(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] == "passed"                               # carried sections pass the gate again


def test_on_a_pass_the_playbook_files_are_written_and_missing_tools_are_reported_honestly(job):
    from pg.storage import get_bytes
    from services.orchestrator.write_step import out_prefix

    _take_chain(job)
    _write_through(job)
    _accept(job, _tester(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] == "passed"
    prefix = out_prefix(job.job_id, 1)
    md = get_bytes(f"{prefix}/playbook.md").decode()
    assert "{{m:category_out[rent]@FY2023}}" in md                               # playbook.md keeps the placeholders
    assert "We have no software to suggest for these problems right now." in md      # no tested solution
    html = get_bytes(f"{prefix}/playbook.html").decode()
    assert "$650" in html and "{{" not in html
    render = json.loads(get_bytes(f"{prefix}/render.json"))
    for kind, name in (("docx", "playbook.docx"), ("pdf", "playbook.pdf")):
        assert (name in render["files"]) != (kind in render["not_rendered"])   # rendered, or honestly not
        if kind in render["not_rendered"]:
            assert render["not_rendered"][kind].startswith("not rendered here")
    panel = json.loads(get_bytes(f"{prefix}/solution_panel.json"))
    assert panel["filled"].startswith("## Rent") and "$650" in panel["filled"]
    assert panel["quiet_link"] is None                                    # no confirmed solution
    claims = json.loads(get_bytes(f"{prefix}/claims.json"))
    assert {c["section_id"] for c in claims} == set(FIXED) | {"panel"}
    gate = _sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                   WHERE s.job_id = %s AND s.step_no = 12 AND s.sub_step IS NULL AND g.passed""", (job.job_id,))
    assert {c["check_id"] for c in gate[0][0]} == {"code_checks", "tester", "render"}


# --- Task F: playbook actions from confirmed recommendation rows (02 §12.3; 06 W-21 at step 12) ---------------------

def _action_rows(w) -> list[tuple]:
    return _sql("""SELECT subject_id::text, status, strength, rank FROM recommendations WHERE job_id = %s
                     AND subject_type = 'playbook_action' AND status <> 'superseded' ORDER BY rank""", (w.job_id,))


def test_w21_step12_actions_are_stored_confirmed_and_ranked_and_the_code_parts_are_printed(job):
    from pg.render.content_db import action_subject_id
    from pg.storage import get_bytes
    from services.orchestrator.write_step import out_prefix

    _take_chain(job)
    _write_through(job)
    _accept(job, _tester(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] == "passed"
    rows = _action_rows(job)
    assert [(r[0], r[1], r[2], r[3]) for r in rows] == [
        (action_subject_id(job.job_id, "A1"), "shown", "strong", 1),
        (action_subject_id(job.job_id, "A2"), "shown", "weak", 2)]                 # strongest first
    filled = get_bytes(f"{out_prefix(job.job_id, 1)}/playbook.filled.md").decode()
    s11 = filled[filled.index("## 11."):]
    assert "### How we checked this" in s11
    assert "### Decisions that differed from our recommendation" in s11
    assert "Every decision followed our recommendation." in s11                    # none in this world
    assert "This playbook is not an audit." in s11                                 # the disclaimer is still printed


def test_w21_step12_an_action_whose_proof_cannot_be_confirmed_blocks_delivery_and_is_listed(job, monkeypatch):
    """Planted defect D-F1 on the database: A1's proof names a figure the locked model does not have."""
    from pg.prescribe.recommend import signoff_group10
    from pg.render import content_db

    real = content_db._carried_recs

    def planted(world):
        recs = real(world)
        recs["A1"] = dict(recs["A1"], evidence=[{"kind": "metric", "ref": "m:no_such_metric@FY2023"}])
        return recs

    monkeypatch.setattr(content_db, "_carried_recs", planted)
    _take_chain(job)
    _write_through(job)
    _accept(job, _tester(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] != "passed"
    statuses = {r[2]: r[1] for r in _sql(
        """SELECT subject_id::text, status, strength FROM recommendations WHERE job_id = %s
             AND subject_type = 'playbook_action' AND status <> 'superseded'""", (job.job_id,))}
    assert sorted(statuses.values()) == ["blocked", "shown"]
    gate = _sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                   WHERE s.job_id = %s AND s.step_no = 12 AND s.sub_step IS NULL AND NOT g.passed
                   ORDER BY g.decided_at DESC LIMIT 1""", (job.job_id,))
    assert [c["check_id"] for c in gate[0][0]] == ["action_unconfirmed:A1"]
    with connect() as conn:
        listed = [g for g in signoff_group10(conn, job.job_id) if g["subject_type"] == "playbook_action"]
    assert len(listed) == 1 and listed[0]["kind"] == "blocked"                    # on the sign-off list (group 10)


# --- Gap 3 (option A, owner 2026-11-23): a proof that cites a place in a file, end to end ------------------------

GAP3_PLACE = {"kind": "xlsx", "sheet": "Sales", "cell": "B12"}       # an AI's locator: the locked schema names no file
GAP3_PRINTED = "1,250.00"


def _gap3_plant(w, monkeypatch, printed_in: list[str]) -> list[str]:
    """A1's step-10 recommendation cites a place; the schema check runs on the analyst's payload as submitted.
    TEST-ONLY stand-in for the re-read service (`locator_reread`: pg.checks.locator is not built yet): it answers
    GAP3_PRINTED at GAP3_PLACE in the files of `printed_in` (indexes into this job's files) and nothing elsewhere."""
    from pg.render import content_db
    from pg.schemas import validate
    from services.orchestrator import hooks

    with connect() as conn:
        files = [str(r[0]) for r in conn.execute("SELECT id FROM files WHERE job_id = %s ORDER BY id", (w.job_id,))]
    assert len(files) >= 2
    proof = [{"kind": "metric", "ref": "revenue_invoiced@FY2023"}, {"kind": "file_locator", "ref": dict(GAP3_PLACE)}]
    analysis = sw.good_analysis()
    analysis["recommendations"][0]["recommendation"]["evidence"] = proof
    assert validate("ai/analyst_tree.v2", analysis) == []                       # the locked schema accepts it as is
    answers = {files[i] for i in printed_in}

    def stand_in(conn, job_id, locator):
        same = all(locator.get(k) == v for k, v in GAP3_PLACE.items())
        return GAP3_PRINTED if same and locator.get("file_id") in answers else None

    monkeypatch.setitem(hooks.OVERRIDES, "locator_reread", stand_in)
    real = content_db._carried_recs

    def carried(world):
        recs = real(world)
        recs["A1"] = dict(recs["A1"], evidence=proof)
        return recs

    monkeypatch.setattr(content_db, "_carried_recs", carried)
    return files


def _gap3_write(w) -> None:
    """The chain, with section 1 printing action A1's block (sections 1-11 may, D152)."""
    s1 = ("## The bottom line\n\nSales invoiced rose from {{m:revenue_invoiced@FY2022}} to "
          "{{m:revenue_invoiced@FY2023}}.\n\n- {{block:target_and_date:A1}}\n")
    for _ in range(20):
        _settle(w)
        if any(t["kind"] == "write_test" and t["status"] == "queued" for t in _tasks(w)):
            return
        t = _open_section(w)
        _write(w, t, _section(t["section"], md=s1, cites=["F1", "m:revenue_invoiced@FY2022",
                                                          "m:revenue_invoiced@FY2023"])
               if t["section"] == "s1" else _section(t["section"]))
    raise AssertionError("the chain never finished")


def test_gap3_a_proof_citing_a_place_passes_the_schema_is_confirmed_and_its_action_prints(job, monkeypatch):
    from pg.render.content_db import action_subject_id
    from pg.storage import get_bytes
    from services.orchestrator.write_step import out_prefix

    files = _gap3_plant(job, monkeypatch, printed_in=[1])
    _take_chain(job)
    _gap3_write(job)
    _accept(job, _tester(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] == "passed"
    a1 = action_subject_id(job.job_id, "A1")
    (rec_id, status), = _sql("""SELECT id::text, status FROM recommendations WHERE job_id = %s AND subject_id = %s
                                  AND subject_type = 'playbook_action' AND status <> 'superseded'""", (job.job_id, a1))
    assert status == "shown"
    place = _sql("""SELECT ref, printed_value_enc, confirmed FROM recommendation_evidence
                    WHERE rec_id = %s AND kind = 'file_locator'""", (rec_id,))
    assert len(place) == 1
    ref, printed, confirmed = place[0]
    assert confirmed is True and bytes(printed).decode() == GAP3_PRINTED
    assert ref == dict(GAP3_PLACE, file_id=files[1])                           # code found the one file
    filled = get_bytes(f"{out_prefix(job.job_id, 1)}/playbook.filled.md").decode()
    s1 = filled[filled.index("## 1."):filled.index("## 2.")]
    assert "Target and date set by owner at review" in s1                       # A1's block prints in the playbook


def test_gap3_a_place_printed_in_two_files_blocks_the_action_and_delivery(job, monkeypatch):
    from pg.render.content_db import action_subject_id

    _gap3_plant(job, monkeypatch, printed_in=[0, 1])
    _take_chain(job)
    _gap3_write(job)
    _accept(job, _tester(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] != "passed"
    [(status,)] = _sql("""SELECT status FROM recommendations WHERE job_id = %s AND subject_id = %s
                            AND subject_type = 'playbook_action' AND status <> 'superseded'""",
                       (job.job_id, action_subject_id(job.job_id, "A1")))
    assert status == "blocked"
    gate = _sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                   WHERE s.job_id = %s AND s.step_no = 12 AND s.sub_step IS NULL AND NOT g.passed
                   ORDER BY g.decided_at DESC LIMIT 1""", (job.job_id,))
    assert [c["check_id"] for c in gate[0][0]] == ["action_unconfirmed:A1"]


# --- Task G: step 13 (final checks for the playbook) on the delivered render (04 §15; 06 W-13, W-03) ---------------

WORD_PDF = {"G6-1 (DOCX)", "G6-1 (PDF)", "G6-2 (DOCX/PDF copies)", "G6-4", "O6", "AT-7.6"}


def _deliver_and_open_13(w) -> None:
    _take_chain(w)
    _write_through(w)
    _accept(w, _tester(w)["id"], _tester_payload())
    _settle(w)
    assert _step(w)["status"] == "passed"
    # STUB, TEST ONLY (PROGRESS.md "Stubs"): step 12b (the dashboard) is not built; the test marks it passed, as
    # this world marks 10a-10c passed, so step 13 opens. Runtime code never does this (tests/stubs/test_stub_isolation).
    _sql("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 12 AND sub_step = 'b'""",
         (w.job_id,))


def _final_report(w) -> dict:
    from pg.storage import get_bytes
    from services.orchestrator.final_step import report_key

    return json.loads(get_bytes(report_key(w.job_id, 1)))


def test_w13_step13_runs_every_local_check_and_waits_for_what_cannot_run_here(job):
    _deliver_and_open_13(job)
    _settle(job)
    s13 = _sql("""SELECT status::text, escalation_note FROM job_steps WHERE job_id = %s AND step_no = 13
                    AND sub_step IS NULL""", (job.job_id,))[0]
    assert s13[0] == "working" and s13[1].startswith("blocked: Every code check passed")   # never passed
    report = _final_report(job)
    assert [c for c in report["checks"] if not c["pass"]] == []
    ran = {c["check_id"] for c in report["checks"]}
    assert {"O1", "O2", "O3", "O4", "O8", "O9", "N-1", "S-1", "S-4", "S-5", "S-6", "S-7", "S-8", "R-096", "G6-1",
            "G6-2"} <= ran
    pending = {p["check_id"] for p in report["pending"]}
    assert WORD_PDF <= pending and {"S-2", "S-3", "O5", "O7", "O10"} <= pending
    assert not {"O1 (Solution panel)", "O2 (fingerprint and registry)"} & pending       # both really ran (D146)
    # Task VT: no PDF here, so no visual tester; its PDF part and its dashboard part are both pending
    assert {"final_visual_test (PDF pages)", "final_visual_test (dashboard screenshots)"} <= pending
    # no stand-in dashboard at runtime: every dashboard part is pending, never passed (Task G2)
    assert {"G6-1 (dashboard)", "G6-2 (dashboard)", "G6-3", "O3 (dashboard)", "R-096 (stale deploy)"} <= pending
    assert "G6-3" not in ran and "STUB" not in json.dumps(report)


def test_w03_a_failed_final_check_sends_the_job_back_to_step_12_on_the_shared_counter(job):
    from pg.storage import get_bytes, put_bytes
    from services.orchestrator.write_step import out_prefix

    _deliver_and_open_13(job)
    key = f"{out_prefix(job.job_id, 1)}/playbook.filled.md"
    filled = get_bytes(key).decode()
    assert "`$650`" in filled
    put_bytes(key, filled.replace("`$650`", "`$651`", 1).encode())      # a planted difference after delivery
    _settle(job)
    report = _final_report(job)
    failed = {c["check_id"] for c in report["checks"] if not c["pass"]}
    assert "G6-2" in failed
    assert _step(job, 13)["status"] == "locked"                          # sent back to step 12
    s12 = _step(job)
    assert s12["attempt"] == 2 and s12["max"] == 2 and s12["status"] != "passed"   # one of the two shared tries
    # no section is named: none is written again; the tester reads once more, code renders again and step 13 is clean
    assert [t["kind"] for t in _tasks(job) if t["status"] == "queued"] == ["write_test"]
    _accept(job, _tester(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] == "passed" and "`$650`" in get_bytes(key).decode()
    _sql("UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 12 AND sub_step = 'b'", (job.job_id,))
    _settle(job)
    assert [c for c in _final_report(job)["checks"] if not c["pass"]] == []


# --- Task H: the person edits the text after the tries (04 step 12 "Retries", §3.18; owner 2026-11-22) ------------

def test_step13_catches_a_stored_panel_changed_after_delivery_and_another_registry(job):
    from pg.storage import get_bytes, put_bytes
    from services.orchestrator.write_step import out_prefix

    _deliver_and_open_13(job)
    key = f"{out_prefix(job.job_id, 1)}/solution_panel.json"
    put_bytes(key, get_bytes(key).replace(b"$650", b"$651"))
    _sql("UPDATE jobs SET registry_sha = 'another-registry' WHERE id = %s", (job.job_id,))
    _settle(job)
    notes = {c["note"] for c in _final_report(job)["checks"] if not c["pass"]}
    assert any("stored Solution panel is not what the locked model gives" in n for n in notes)
    assert any("another metric registry" in n for n in notes)


def _exhaust(w) -> str:
    """Two failed tester rounds on the shared counter: step 12 escalates; returns the card's id."""
    _take_chain(w)
    _write_through(w)
    _accept(w, _tester(w)["id"], _tester_payload([_blocking("s4")]))
    _settle(w)
    _write(w, _open_section(w), _section("s4"))
    _settle(w)
    _accept(w, _tester(w)["id"], _tester_payload([_blocking("s6")]))
    _settle(w)
    assert _step(w)["status"] == "escalated"
    [(esc_id, choices)] = _sql("SELECT id::text, choices FROM escalations WHERE job_id = %s AND closed_at IS NULL",
                               (w.job_id,))
    assert "edit_text" in choices
    return esc_id


def test_after_the_tries_a_person_edits_the_text_a_typed_number_is_refused_and_the_tester_runs_again(job):
    from services.mcp.tools.signoff import check_eligible, look_list
    from services.orchestrator import edit_text as E

    esc_id = _exhaust(job)
    admin = SimpleNamespace(user_id=_person(job, "admin"), roles=["admin"])
    analyst = SimpleNamespace(user_id=_person(job), roles=["analyst"])    # not the job owner
    good = {"job_id": job.job_id, "section_id": "s6",
            "markdown_with_placeholders": "## Rent\n\nRent came to {{m:category_out[rent]@FY2023}} last year.\n"}
    with connect() as conn, pytest.raises(TivorError) as err:            # not before the person chose to edit
        E.edit_check(conn, admin, good)
    assert err.value.reason == "REFUSED_STAGE_LOCKED"
    writers_before = len([t for t in _tasks(job) if t["parent"]])
    with connect() as conn:
        engine.decide_escalation(conn, esc_id, decided_by=job.owner_id, kind="edit_text", via="web")
    _settle(job)
    step = _step(job)
    assert step["status"] != "escalated" and step["max"] == 3            # one more try granted: the edit uses none
    assert len([t for t in _tasks(job) if t["parent"]]) == writers_before   # no AI writer posted for s6
    assert not [t for t in _tasks(job) if t["status"] == "queued"]
    with connect() as conn:
        view = E.view(conn, admin, job.job_id)
    assert view["editing"] and [s["section_id"] for s in view["sections"] if s["needs_edit"]] == ["s6"]
    assert "not backed" in " ".join(next(s for s in view["sections"] if s["section_id"] == "s6")["problems"])

    typed = dict(good, markdown_with_placeholders="## Rent\n\nRent rose by 12 percent last year.\n")
    with connect() as conn, pytest.raises(TivorError) as err:            # the writer's numeral scan, on the person
        E.edit_apply(conn, admin, typed, "web")
    assert err.value.reason == "NUMERAL_SCAN" and err.value.message.startswith("Your edit")
    with connect() as conn, pytest.raises(TivorError) as err:            # only the job owner or an admin
        E.edit_check(conn, analyst, good)
    assert err.value.reason == "REFUSED_ROLE"
    assert len([t for t in _tasks(job) if t["parent"]]) == writers_before   # nothing stored for a refused edit

    with connect() as conn:
        out = E.edit_apply(conn, admin, good, "web")
    assert (out["section_id"], out["accepted"], out["still_to_edit"]) == ("s6", True, [])
    _settle(job)
    t = _tester(job)                                                      # the fresh-session tester, on the edit too
    edited = [x for x in _tasks(job) if x["parent"] and x["section"] == "s6"][-1]
    assert edited["status"] == "accepted" and edited["id"] in t["differ"]
    _, served = _served(t["slices"])
    assert "Rent came to $650 last year." in served                      # code filled the person's placeholder
    _accept(job, t["id"], _tester_payload())
    _settle(job)
    step = _step(job)
    assert (step["status"], step["attempt"]) == ("passed", 3)
    reviewer = SimpleNamespace(user_id=_person(job, "reviewer"), roles=["reviewer"])
    with connect() as conn:
        assert E.editing(conn, job.job_id) is None                       # closed by the passed gate
        items = [i["text"] for i in look_list(conn, job.job_id, reviewer.user_id)]
        jobrow = {"id": job.job_id, "owner_id": job.owner_id, "reviewer_id": None}
        with pytest.raises(TivorError) as err:                            # the person who edited cannot approve
            check_eligible(conn, admin, jobrow)
        check_eligible(conn, reviewer, jobrow)                            # a person who did not edit still can
    assert err.value.reason == "REFUSED_MAKER_CHECKER"
    assert any("edit text" in i and "a person edited section s6" in i for i in items), items
    assert len(_sql("""SELECT 1 FROM audit_events WHERE job_id = %s AND action = 'playbook.edit_text'""",
                    (job.job_id,))) == 1


# --- the client's copy prints real party names; AI tasks never see them (02 §14.2; §9.2 item 77) -------------------

MADE_UP_NAME = "Larkspur Cotton Traders"


def _with_a_party(monkeypatch) -> None:
    """One made-up party, loaded exactly as pg.render.load.parties gives it: the real name in client mode only."""
    from pg.render import load

    real = load._task_c

    def task_c(conn, job_id, client_id, model, mode):
        return dict(real(conn, job_id, client_id, model, mode), parties={
            "pk1": {"pseudonym": "Supplier AF", "real_name": MADE_UP_NAME if mode == "client" else ""}})
    monkeypatch.setattr(load, "_task_c", task_c)


def _write_with_party(w) -> str:
    md = "## Rent\n\nRent to {{p:pk1}} was {{m:category_out[rent]@FY2023}} in the last full year.\n"
    _take_chain(w)
    for _ in range(20):
        _settle(w)
        if any(t["kind"] == "write_test" and t["status"] == "queued" for t in _tasks(w)):
            break
        t = _open_section(w)
        cites = ["m:category_out[rent]@FY2023"]
        _write(w, t, _section(t["section"], md=md, cites=cites) if t["section"] in ("s3", "panel")
               else _section(t["section"]))
    served = _served(_tester(w)["slices"])[1]
    _accept(w, _tester(w)["id"], _tester_payload())
    _settle(w)
    return served


def test_the_delivered_playbook_and_panel_print_the_real_name_and_the_tester_reads_the_alias(job, monkeypatch):
    from pg.storage import get_bytes
    from services.orchestrator.write_step import out_prefix

    _with_a_party(monkeypatch)
    served = _write_with_party(job)
    assert _step(job)["status"] == "passed"
    prefix = out_prefix(job.job_id, 1)
    for name in ("playbook.filled.md", "playbook.html", "solution_panel.json"):
        text = get_bytes(f"{prefix}/{name}").decode()
        assert MADE_UP_NAME in text and "Supplier AF" not in text, name
    assert "Supplier AF" in served and MADE_UP_NAME not in served
    _sql("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 12 AND sub_step = 'b'""",
         (job.job_id,))
    _settle(job)
    assert [c for c in _final_report(job)["checks"] if not c["pass"]] == []
