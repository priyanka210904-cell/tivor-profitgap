"""Starting jobs: AT-2.6 (reviewer is never the owner; analysts never approve), AT-2.7 (pre-flight refusals with a
plain message), drafts (CLAUDE.md §9.2 item 85), the settings snapshot (item 70) and the AI choice (item 73)."""

from __future__ import annotations

import pytest

from tests.api.conftest import audit_rows, check_schema, new_job, set_setting, sql


def _refusal(r, status: int, reason: str) -> dict:
    assert r.status_code == status, r.text
    err = r.json()["error"]
    assert err["reason"] == reason, err
    assert err["message"] and err["fix"] and "retryable" in err
    return err


# ---- AT-2.6 ------------------------------------------------------------------------------------------------------

def test_reviewer_picker_never_lists_the_owner_or_analysts(api, world):
    r = api.as_(world.owner).get(f"/api/clients/{world.synthetic_client}/reviewers")
    assert r.status_code == 200, r.text
    check_schema("reviewers.candidates", "response", r.json())
    ids = {p["id"] for p in r.json()["items"]}
    assert world.owner.id not in ids
    assert {world.reviewer.id, world.reviewer2.id, world.admin.id} <= ids
    assert world.analyst2.id not in ids and world.builder.id not in ids, "analysts and builders never approve"
    assert "can't review your own job" in r.json()["note"]
    # An admin starting a job does not see themself either
    r = api.as_(world.admin).get(f"/api/clients/{world.synthetic_client}/reviewers")
    assert world.admin.id not in {p["id"] for p in r.json()["items"]}


def test_api_refuses_a_job_whose_reviewer_is_its_owner(api, world):
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.owner.id})
    err = _refusal(r, 403, "REFUSED_MAKER_CHECKER")
    assert err["audit_id"], "every refusal has an audit row"
    rows = audit_rows(world.owner.id, "jobs.create")
    assert rows and rows[-1][0] == "refused" and rows[-1][1] == "REFUSED_MAKER_CHECKER"


def test_an_analyst_cannot_be_picked_as_reviewer(api, world):
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.analyst2.id})
    _refusal(r, 403, "REFUSED_MAKER_CHECKER")


def test_admins_only_rule_narrows_the_picker(api, world, keep_settings):
    set_setting("approver_rule", "admins_only")
    ids = {p["id"] for p in api.as_(world.owner).get(f"/api/clients/{world.synthetic_client}/reviewers").json()["items"]}
    assert world.admin.id in ids and world.reviewer.id not in ids
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id})
    _refusal(r, 403, "REFUSED_MAKER_CHECKER")


# ---- create, draft, snapshot -------------------------------------------------------------------------------------

def test_create_job_freezes_settings_and_audits(api, world):
    job = new_job(api, world)
    check_schema("jobs.create", "response", {"job": job})
    assert job["stage"] == 0 and job["clock_started"] is False and job["code"].startswith("J-")
    row = sql("SELECT owner_id::text, reviewer_id::text, ai_vendor::text, status::text, settings_snapshot, "
              "check_every_number, problem_enc FROM jobs WHERE id = %s", (job["id"],))[0]
    assert row[0] == world.owner.id and row[1] == world.reviewer.id and row[2] == "claude"
    assert row[3] == "waiting_files"
    assert row[4]["retry_limit"] == {"default": 3, "write": 2}
    assert row[4]["single_source_policy"] == "continue_marked"
    assert "approver_rule" not in row[4], "live rows are never frozen"
    assert row[5] is False
    assert bytes(row[6]).decode() == "Sales went up but there is less money in the bank."
    rows = audit_rows(world.owner.id, "jobs.create")
    assert any(o == "ok" and j == job["id"] for o, _, j, _, _ in rows)


def test_snapshot_is_taken_at_job_start(api, world, keep_settings):
    set_setting("retry_limit", {"default": 5, "write": 2})
    set_setting("check_every_number_default", True)
    job = new_job(api, world)
    snap, cen = sql("SELECT settings_snapshot, check_every_number FROM jobs WHERE id = %s", (job["id"],))[0]
    assert snap["retry_limit"]["default"] == 5 and cen is True


def test_draft_then_start_keeps_the_same_job(api, world):
    r = api.as_(world.owner).post("/api/jobs/drafts", {"client_id": world.synthetic_client})
    assert r.status_code == 201, r.text
    check_schema("jobs.createDraft", "response", r.json())
    draft_id = r.json()["job"]["id"]
    status, expires, reviewer = sql("SELECT status::text, draft_expires_at, reviewer_id FROM jobs WHERE id = %s",
                                    (draft_id,))[0]
    assert status == "draft" and expires is not None and reviewer is None
    job = new_job(api, world, draft_job_id=draft_id, files_complete=False)
    assert job["id"] == draft_id
    status, expires = sql("SELECT status::text, draft_expires_at FROM jobs WHERE id = %s", (draft_id,))[0]
    assert status == "waiting_files" and expires is None


def test_someone_elses_draft_cannot_be_started(api, world):
    draft_id = api.as_(world.analyst2).post("/api/jobs/drafts", {"client_id": world.synthetic_client}).json()["job"]["id"]
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id, "draft_job_id": draft_id})
    _refusal(r, 404, "NOT_FOUND")


def test_start_job_with_files_says_all_files_are_in(api, world):
    draft_id = api.as_(world.owner).post("/api/jobs/drafts", {"client_id": world.synthetic_client}).json()["job"]["id"]
    from tests.api.conftest import add_file
    add_file(draft_id, world.synthetic_client, "bank_dec.pdf", "pdf", source="document")
    job = new_job(api, world, draft_job_id=draft_id, files_complete=True)
    assert sql("SELECT files_complete_at IS NOT NULL FROM jobs WHERE id = %s", (job["id"],))[0][0] is True
    assert any(o == "ok" for o, *_ in audit_rows(world.owner.id, "jobs.filesComplete"))


def test_two_ais_need_a_choice(api, world):
    body = {"client_id": world.synthetic_client, "problem": "Margins fell last year.", "reviewer_id": world.reviewer.id}
    r = api.as_(world.analyst2).post("/api/jobs", body)
    _refusal(r, 422, "SCHEMA")
    job = new_job(api, world, as_=world.analyst2, ai_vendor="chatgpt")
    assert sql("SELECT ai_vendor::text FROM jobs WHERE id = %s", (job["id"],))[0][0] == "chatgpt"


def test_an_ai_the_owner_has_not_connected_is_refused(api, world):
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id, "ai_vendor": "chatgpt"})
    _refusal(r, 403, "REFUSED_WRONG_AI")


# ---- AT-2.7 pre-flight -------------------------------------------------------------------------------------------

def test_no_ai_connected_is_refused_connect_your_ai_first(api, world):
    r = api.as_(world.no_ai).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id})
    err = _refusal(r, 403, "REFUSED_PREFLIGHT")
    assert err["message"].startswith("Connect your AI first")
    assert "My AI helper" in err["fix"]
    assert audit_rows(world.no_ai.id, "jobs.create")[-1][:2] == ("refused", "REFUSED_PREFLIGHT")


def test_real_client_is_refused_outside_production(api, world, monkeypatch):
    monkeypatch.setenv("PG_ENV", "local")
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.real_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id})
    err = _refusal(r, 403, "REFUSED_PREFLIGHT")
    assert "test" in err["message"].lower()


def test_reviewers_cannot_start_jobs_unless_the_rule_allows(api, world, keep_settings):
    body = {"client_id": world.synthetic_client, "problem": "Margins fell last year.", "reviewer_id": world.reviewer2.id}
    _refusal(api.as_(world.reviewer).post("/api/jobs", body), 403, "REFUSED_ROLE")
    _refusal(api.as_(world.reviewer).post("/api/jobs/drafts", {"client_id": world.synthetic_client}), 403, "REFUSED_ROLE")
    set_setting("reviewers_can_start_jobs", True)
    r = api.as_(world.reviewer).post("/api/jobs", body)
    assert r.status_code == 201, r.text


def test_builders_never_start_jobs(api, world):
    r = api.as_(world.builder).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell.",
                                                  "reviewer_id": world.reviewer.id})
    _refusal(r, 403, "REFUSED_ROLE")


def test_no_eligible_reviewer_is_refused(api, world, keep_settings):
    set_setting("approver_rule", "admins_only")
    r = api.as_(world.admin).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id})
    # The only other admins may exist from other suites; when none can review, it is a pre-flight refusal.
    others = sql("""SELECT count(*) FROM users WHERE status = 'active' AND 'admin' = ANY(roles) AND id <> %s""",
                 (world.admin.id,))[0][0]
    if others == 0:
        _refusal(r, 403, "REFUSED_PREFLIGHT")
    else:
        _refusal(r, 403, "REFUSED_MAKER_CHECKER")


class TestProduction:
    """AT-2.7: a production job on a real client needs the paperwork and a verified business seat (07 §2.4)."""

    BODY = {"problem": "Margins fell last year.", "files_complete": False}

    def _body(self, world):
        return self.BODY | {"client_id": world.real_client, "reviewer_id": world.reviewer.id}

    def test_missing_dpa_is_refused_with_the_plain_message(self, api, world, prod_env):
        sql("DELETE FROM engagement_letters WHERE client_id = %s", (world.real_client,), fetch=False)
        sql("""INSERT INTO engagement_letters (client_id, version, subprocessors, doc_sha256, signed_on, recorded_by)
               VALUES (%s, 'v1', ARRAY['Anthropic'], '\\x00', current_date, %s)""",
            (world.real_client, world.admin.id), fetch=False)
        sql("DELETE FROM vendor_terms WHERE vendor = 'claude' AND kind = 'dpa'", fetch=False)
        err = _refusal(api.as_(world.owner).post("/api/jobs", self._body(world)), 403, "REFUSED_PREFLIGHT")
        assert err["message"] == "Paperwork missing: AI vendor agreement not recorded for this client's AI."

    def test_missing_engagement_letter_is_refused(self, api, world, prod_env):
        sql("DELETE FROM engagement_letters WHERE client_id = %s", (world.real_client,), fetch=False)
        sql("""INSERT INTO vendor_terms (vendor, kind, doc_sha256, effective_from, checked_by)
               VALUES ('claude', 'dpa', '\\x00', current_date, %s)""", (world.admin.id,), fetch=False)
        err = _refusal(api.as_(world.owner).post("/api/jobs", self._body(world)), 403, "REFUSED_PREFLIGHT")
        assert err["message"].startswith("Paperwork missing: no signed engagement letter")

    def test_personal_plan_is_refused_on_a_real_client(self, api, world, prod_env):
        err = _refusal(api.as_(world.personal).post("/api/jobs", self._body(world)), 403, "REFUSED_PLAN")
        assert "business" in err["message"]

    def test_a_draft_rule_file_still_refuses_a_real_client_job(self, api, world, prod_env, monkeypatch):
        """Items 101/129: production refuses real client jobs while any registry file is a draft (the Prescribe
        rule files are drafts until the owner approves them)."""
        self.test_with_paperwork_and_a_verified_seat_the_job_starts(api, world, prod_env, monkeypatch, expect="draft")

    def test_an_open_launch_gate_still_refuses_a_real_client_job(self, api, world, prod_env, monkeypatch):
        """Launch gate (owner, 2026-11-23): with every rule file approved, a real client job still waits until
        stored sections are encrypted per client (D4) and CI's playbook-docs job has passed."""
        self.test_with_paperwork_and_a_verified_seat_the_job_starts(api, world, prod_env, monkeypatch,
                                                                     expect="launch_gate")

    def test_with_paperwork_and_a_verified_seat_the_job_starts(self, api, world, prod_env, monkeypatch,
                                                                expect=None):
        from pg.core import launch_gate
        from services.api.routes import jobs as jobs_routes

        if expect == "draft":                     # every file is approved since 2026-11-27: plant one draft
            monkeypatch.setattr(jobs_routes, "draft_registries", lambda: ["registry/radar_rules.yaml"])
        else:
            monkeypatch.setattr(jobs_routes, "draft_registries", lambda: [])   # every rule file approved by the owner
        if expect is None:
            monkeypatch.setattr(launch_gate, "open_gates", lambda: [])         # every launch gate closed by the owner
        sql("DELETE FROM engagement_letters WHERE client_id = %s", (world.real_client,), fetch=False)
        sql("""INSERT INTO engagement_letters (client_id, version, subprocessors, doc_sha256, signed_on, recorded_by)
               VALUES (%s, 'v2', ARRAY['Anthropic', 'Cloudflare'], '\\x00', current_date, %s)""",
            (world.real_client, world.admin.id), fetch=False)
        sql("""INSERT INTO vendor_terms (vendor, kind, doc_sha256, effective_from, checked_by)
               VALUES ('claude', 'dpa', '\\x00', current_date, %s)""", (world.admin.id,), fetch=False)
        r = api.as_(world.owner).post("/api/jobs", self._body(world))
        if expect == "draft":
            err = _refusal(r, 403, "REFUSED_PREFLIGHT")
            assert err["message"].startswith("Some rule files are still drafts")
            assert "registry/radar_rules.yaml" in err["fix"]
            return
        if expect == "launch_gate":
            err = _refusal(r, 403, "REFUSED_PREFLIGHT")
            assert err["message"].startswith("Tivor is not ready for real client jobs yet")
            assert "stored_payloads_encrypted" in err["fix"] and "playbook_docs_ci" in err["fix"]
            return
        assert r.status_code == 201, r.text

    def test_a_test_client_needs_no_paperwork_in_production(self, api, world, prod_env):
        r = api.as_(world.personal).post("/api/jobs", self.BODY | {"client_id": world.synthetic_client,
                                                                   "reviewer_id": world.reviewer.id})
        assert r.status_code == 201, r.text


def test_cross_client_job_start_is_refused_and_logged(api, world, keep_settings):
    set_setting("client_visibility", "members_only")
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": "Margins fell last year.",
                                                "reviewer_id": world.reviewer.id})
    # Under row-level security the client does not exist for this person: refused as not found (never tell which).
    _refusal(r, 404, "NOT_FOUND")
    assert audit_rows(world.owner.id, "jobs.create")[-1][:2] == ("refused", "NOT_FOUND")
    r = api.as_(world.owner).get(f"/api/clients/{world.synthetic_client}")
    _refusal(r, 404, "NOT_FOUND")
    assert audit_rows(world.owner.id, "clients.get")[-1][0] == "refused"


@pytest.mark.parametrize("problem", ["", "short", "x" * 601])
def test_problem_length_is_checked(api, world, problem):
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "problem": problem,
                                                "reviewer_id": world.reviewer.id})
    _refusal(r, 422, "SCHEMA")


def test_an_uploaded_files_name_is_shown_decrypted(api, world):
    # Uploads store the name encrypted with the client's key (S3); the job and Home pages must show the name, never
    # the encrypted bytes (found 2026-11-03 on the Progress page).
    from pg.crypto.files import store_file
    from pg.db.connect import connect
    from services.api.routes.jobs import load_files
    draft_id = api.as_(world.owner).post("/api/jobs/drafts", {"client_id": world.synthetic_client}).json()["job"]["id"]
    with connect() as conn:
        fid = store_file(conn, draft_id, "sales_register_2025.csv", b"Date,Amount\n01-04-2025,100.00\n", "web",
                         world.owner.id)
        stored = conn.execute("SELECT original_name_enc FROM files WHERE id = %s", (fid,)).fetchone()[0]
        assert b"sales_register_2025" not in bytes(stored)               # stored encrypted
        assert [f["name"] for f in load_files(conn, draft_id) if f["id"] == fid] == ["sales_register_2025.csv"]


def test_an_admin_cancels_a_job_nothing_is_deleted_and_its_ai_work_stops(api, world):
    job = new_job(api, world)
    sql("""WITH s AS (INSERT INTO job_steps (job_id, client_id, step_no, status, max_attempts)
                      SELECT id, client_id, 1, 'waiting_ai', 3 FROM jobs WHERE id = %s RETURNING id, job_id, client_id)
           INSERT INTO tasks (job_id, client_id, job_step_id, step_no, kind, role_class, prompt_id, prompt_version, schema_id,
                              schema_version, vendor_required, model_tier, input_slice_ids, priority)
           SELECT s.job_id, s.client_id, s.id, 1, 'intake_test', 'tester', 'intake_test', 'v1', 'intake_check', 'v1',
                  'claude', 'light', '{}', 100 FROM s""", (job["id"],))
    r = api.as_(world.admin).post(f"/api/jobs/{job['id']}/cancel", {"reason": "Started on the wrong files."})
    assert r.status_code == 200, r.text
    assert sql("SELECT status::text FROM jobs WHERE id = %s", (job["id"],))[0][0] == "cancelled"
    assert sql("SELECT status::text FROM tasks WHERE job_id = %s", (job["id"],)) == [("cancelled",)]
    assert any(o == "ok" for o, *_ in audit_rows(world.admin.id, "jobs.cancel"))
    again = api.as_(world.admin).post(f"/api/jobs/{job['id']}/cancel", {"reason": "Pressed twice."})
    assert again.status_code == 200, again.text                                   # the action is idempotent


def test_only_an_admin_can_cancel_a_job(api, world):
    job = new_job(api, world)
    _refusal(api.as_(world.owner).post(f"/api/jobs/{job['id']}/cancel", {"reason": "No longer needed."}),
             403, "REFUSED_ROLE")
    assert sql("SELECT status::text FROM jobs WHERE id = %s", (job["id"],))[0][0] != "cancelled"


def test_a_delivered_job_cannot_be_cancelled(api, world):
    job = new_job(api, world)
    sql("UPDATE jobs SET status = 'delivered' WHERE id = %s", (job["id"],))
    _refusal(api.as_(world.admin).post(f"/api/jobs/{job['id']}/cancel", {"reason": "Too late."}),
             403, "REFUSED_STAGE_LOCKED")


# ---- re-check jobs (11-PROACTIVE §7.8, §9.3; 15-FORECAST-TEAM §11.4) ----------------------------------------------

def test_a_recheck_names_a_delivered_job_of_the_same_client(api, world):
    import uuid

    earlier = new_job(api, world)
    body = {"client_id": world.synthetic_client, "problem": "Did last quarter's forecast hold up?",
            "reviewer_id": world.reviewer.id}
    for bad in (earlier["id"], str(uuid.uuid4()), "not-a-uuid"):       # running, unknown, not an id
        err = _refusal(api.as_(world.owner).post("/api/jobs", body | {"recheck_of_job_id": bad}), 422, "SCHEMA")
        assert err["details"]["field_errors"][0]["field"] == "recheck_of_job_id"
    sql("UPDATE jobs SET status = 'delivered' WHERE id = %s", (earlier["id"],))
    check_schema("jobs.create", "request", body | {"recheck_of_job_id": earlier["id"]})
    job = new_job(api, world, problem=body["problem"], recheck_of_job_id=earlier["id"])
    assert sql("SELECT recheck_of_job_id::text FROM jobs WHERE id = %s", (job["id"],))[0][0] == earlier["id"]
    plain = new_job(api, world)
    assert sql("SELECT recheck_of_job_id FROM jobs WHERE id = %s", (plain["id"],))[0][0] is None


def test_a_scope_waiting_for_the_owner_is_on_what_we_need_from_you(api, world):
    # 04 step 2: the owner confirms the areas. The item must say so; before, nothing pointed at the card.
    job = new_job(api, world)
    sql("""INSERT INTO job_steps (job_id, client_id, step_no, status, max_attempts)
           SELECT id, client_id, 2, 'waiting_person', 3 FROM jobs WHERE id = %s""", (job["id"],))
    body = api.as_(world.owner).get(f"/api/jobs/{job['id']}").json()
    need = [n for n in body["needs"] if n["type"] == "scope"]
    assert need and need[0]["href"] == f"/jobs/{job['id']}#scope"
    check_schema("jobs.get", "response", body)
    assert not [n for n in api.as_(world.reviewer).get(f"/api/jobs/{job['id']}").json()["needs"] if n["type"] == "scope"]


def test_a_reading_plan_waiting_for_the_owner_is_on_what_we_need_from_you(api, world):
    from pg.crypto.files import store_file
    from pg.db.connect import connect
    job = new_job(api, world, files_complete=False)
    with connect() as conn:
        fid = store_file(conn, job["id"], "plan.csv", b"a,b\n1,2\n", "web", world.owner.id)
        conn.execute("""INSERT INTO job_steps (job_id, client_id, file_id, step_no, status, max_attempts)
                        SELECT id, client_id, %s, 3, 'waiting_person', 3 FROM jobs WHERE id = %s""", (fid, job["id"]))
    body = api.as_(world.owner).get(f"/api/jobs/{job['id']}").json()
    assert [n["href"] for n in body["needs"] if n["type"] == "format"] == [f"/jobs/{job['id']}/questions"]
    check_schema("jobs.get", "response", body)


def _stopped_step(world, job_id):
    from pg.crypto.files import store_file
    from pg.db.connect import connect
    from services.orchestrator import engine
    with connect() as conn:
        fid = store_file(conn, job_id, "stopped.csv", b"a,b\n1,2\n", "web", world.owner.id)
        step = conn.execute("""INSERT INTO job_steps (job_id, client_id, file_id, step_no, status, attempt, max_attempts)
                               SELECT id, client_id, %s, 3, 'working', 3, 3 FROM jobs WHERE id = %s RETURNING id::text""",
                            (fid, job_id)).fetchone()[0]
        job, row = engine._job(conn, job_id), engine._row(conn.execute(engine._ROW + " WHERE id = %s", (step,)).fetchone())
        engine._escalate(conn, job, row, "retry_limit")
    return step


def test_a_stopped_step_reaches_the_web_and_send_back_gives_one_more_try(api, world):
    job = new_job(api, world, files_complete=False)
    step = _stopped_step(world, job["id"])
    who = api.as_(world.owner)
    assert [n["type"] for n in who.get(f"/api/jobs/{job['id']}").json()["needs"]].count("decision") == 1
    body = who.get(f"/api/jobs/{job['id']}/questions").json()
    check_schema("questions.list", "response", body)
    card = body["escalationCards"][0]
    assert card["canDecide"] and card["fileName"] == "stopped.csv" and card["step"] == "3"
    assert {"send_back", "exclude_file"} <= {c["id"] for c in card["choices"]}
    assert "map_columns" not in {c["id"] for c in card["choices"]}               # the reading-plan card does that
    r = who.post(f"/api/escalations/{card['id']}/decide", {"choice": "send_back"})
    assert r.status_code == 200, r.text
    assert sql("SELECT status::text, max_attempts FROM job_steps WHERE id = %s", (step,)) == [("retrying", 4)]
    assert who.get(f"/api/jobs/{job['id']}/questions").json()["escalationCards"] == []


def test_only_the_owner_or_an_admin_decides_a_stopped_step(api, world):
    job = new_job(api, world, files_complete=False)
    _stopped_step(world, job["id"])
    eid = sql("SELECT e.id::text FROM escalations e JOIN job_steps s ON s.id = e.job_step_id WHERE s.job_id = %s", (job["id"],))[0][0]
    _refusal(api.as_(world.analyst2).post(f"/api/escalations/{eid}/decide", {"choice": "send_back"}), 403, "REFUSED_ROLE")


# ---- quarterly re-check (change request 2026-11-22; 11 §7.8) -----------------------------------------------------

def test_a_recheck_job_links_to_a_delivered_job_of_the_same_client(api, world):
    first = new_job(api, world)
    body = {"client_id": world.synthetic_client, "problem": "Margins fell last year.", "reviewer_id": world.reviewer.id,
            "recheck_of_job_id": first["id"]}
    check_schema("jobs.create", "request", body)
    err = _refusal(api.as_(world.owner).post("/api/jobs", body), 422, "SCHEMA")      # not delivered yet
    assert err["details"]["field_errors"][0]["field"] == "recheck_of_job_id"
    sql("UPDATE jobs SET delivered_at = now() WHERE id = %s", (first["id"],))
    r = api.as_(world.owner).post("/api/jobs", body)
    assert r.status_code == 201, r.text
    linked = sql("SELECT recheck_of_job_id::text FROM jobs WHERE id = %s", (r.json()["job"]["id"],))[0][0]
    assert linked == first["id"]
