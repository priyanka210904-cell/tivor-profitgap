"""Step 15 Ship and learn (04 step 15, §18.1-§18.3, §6.7a.5; 02 §13.3; build/modules/step-15-ship-and-learn.md).

The world is the analysis world (tests/analysis/conftest.build_world: a synthetic client, job, locked model v1),
carried to "step 14 passed": every step row before 15 is passed, step 13's renders exist (data.json with one figure,
provenance.json, a one-page PDF, a Word file) and the reviewer's approval of the current locked version is in
`approvals`. Then the engine runs ShipStep; publishing and the outside probes run through `run_ship` against the
in-process API app (SH-T01..SH-T04), exactly as the orchestrator loop calls them. Synthetic data only (S6).
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from types import SimpleNamespace

import pytest

from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.ship_step import ShipStep, email_problems, render_email, run_ship
from tests.analysis import step10_world as sw
from tests.analysis.conftest import _user, storage_dir  # noqa: F401  (fixture)

FIGURE = {"id": "revenue_invoiced", "period": "FY2025", "amount": "4523100.00", "currency": "USD",
          "display": "$4,523,100.00", "displayShort": "$4.5M", "tag": "V", "status": "verified", "prov": "pv_1"}


def _defs() -> dict:
    return {"15": ShipStep()}


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _settle(job_id: str) -> None:
    for _ in range(12):
        with connect() as conn:
            if not engine.tick(conn, job_id, _defs()):
                return
    raise AssertionError("the engine kept changing the job")


def _pdf() -> bytes:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument.new()
    pdf.new_page(200, 200)
    buf = io.BytesIO()
    pdf.save(buf)
    pdf.close()
    return buf.getvalue()


def _render(conn, w, kind: str, data: bytes) -> None:
    from pg.storage import put_bytes

    key = f"jobs/{w.job_id}/render/{kind}"
    put_bytes(key, data)
    conn.execute("""INSERT INTO renders (job_id, client_id, efm_id, kind, r2_key, sha256, checks)
                    VALUES (%s, %s, %s, %s, %s, %s, '[]'::jsonb)""",
                 (w.job_id, w.client_id, w.model_id, kind, key, hashlib.sha256(data).digest()))


def _approve(conn, w, decision: str = "approved", sha: str | None = None) -> None:
    conn.execute(
        """INSERT INTO approvals (job_id, client_id, reviewer_id, efm_sha256, look_list_sha256, decision, back_to_step,
                                  note_enc, via, step_up_at, signature, kms_sign_key_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'web', now(), %s, 'test-key')""",
        (w.job_id, w.client_id, w.reviewer_id, bytes.fromhex(sha or w.sha), b"\x02" * 32, decision,
         12 if decision == "sent_back" else None, b"note" if decision == "sent_back" else None, b"sig"))


@pytest.fixture()
def world(database, storage_dir, monkeypatch):  # noqa: F811
    """Step 14 passed (or about to), renders made, an admin probe account."""
    with connect() as conn:
        w = sw.make_world(conn)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        engine.start_job(conn, w.job_id)
        conn.execute("UPDATE job_steps SET status = 'passed', attempt = 1 WHERE job_id = %s AND step_no <> 15",
                     (w.job_id,))
        admin = _user(conn, "admin")
        worker = _user(conn, "analyst")
        _render(conn, w, "dashboard_json", json.dumps({"figures": [FIGURE], "efm_sha256": w.sha}).encode())
        _render(conn, w, "provenance_json", json.dumps({"pv_1": {"metric": "revenue_invoiced"}}).encode())
        _render(conn, w, "playbook_pdf", _pdf())
        _render(conn, w, "playbook_docx", b"PK\x03\x04 synthetic word file")
    monkeypatch.setenv("SHIP_PROBE_USER_ID", admin)
    monkeypatch.setenv("DASH_URL", "http://dash.local")
    return SimpleNamespace(**vars(w), admin=admin, worker=worker)


def _step(w) -> dict:
    row = _sql("""SELECT status::text, attempt, escalation_note FROM job_steps WHERE job_id = %s AND step_no = 15
                    AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (w.job_id,))[0]
    return dict(zip(("status", "attempt", "note"), row))


def _tasks(w) -> dict:
    return {k: (i, s) for i, k, s in _sql("""SELECT id::text, kind, status::text FROM tasks WHERE job_id = %s
                                              AND step_no = 15 ORDER BY created_at""", (w.job_id,))}


def _pubs(w) -> list[dict]:
    rows = _sql("""SELECT id::text, status, probe_results FROM publications WHERE job_id = %s
                   ORDER BY coalesce(published_at, withdrawn_at)""", (w.job_id,))
    return [dict(zip(("id", "status", "results"), r)) for r in rows]


GOOD_EMAIL = {"subject": "Your dashboard and playbook are ready",
              "body": "Hello {{client_name}},\n\nYour dashboard is ready: {{link:dashboard}}\nThe playbook: "
                      "{{link:playbook_pdf}}\n\nBest wishes,\n{{reviewer_name}}",
              "per_system_lines": [], "basis": "the delivery facts", "model_self_report": "test model",
              "canaries_seen": []}


def _findings(ok: bool = True) -> dict:
    v = "ok" if ok else "problem"
    return {"checklist": {"matches_approved": {"verdict": v, "note": "" if ok else "the fingerprint differs"},
                          "logged_out_blocked": {"verdict": "ok", "note": ""}},
            "findings": [], "verifications": [], "verdict": "pass" if ok else "fail", "basis": "the live link and PDF",
            "model_self_report": "test model", "canaries_seen": []}


def _submit_both(w, email: dict = GOOD_EMAIL, tester_ok: bool = True) -> None:
    t = _tasks(w)
    with connect() as conn:
        sw.accept(conn, t["ship_email"][0], email, w.worker)
        sw.accept(conn, t["ship_test"][0], _findings(tester_ok), w.admin)


# --- the step: wait, publish, tasks, gate, delivery ---------------------------------------------------------------

def test_step15_stays_locked_until_step14_passed(world) -> None:
    with connect() as conn:
        conn.execute("UPDATE job_steps SET status = 'ready' WHERE job_id = %s AND step_no = 14", (world.job_id,))
        _approve(conn, world)
    _settle(world.job_id)
    assert _step(world)["status"] == "locked"
    assert run_ship(world.job_id)["did"] == "nothing"
    assert _pubs(world) == []


def test_step15_waits_for_a_valid_approval_of_the_current_version(world) -> None:
    _settle(world.job_id)
    st = _step(world)
    assert st["status"] == "working" and "sign-off" in (st["note"] or "")
    assert run_ship(world.job_id)["did"] == "nothing"
    with connect() as conn:                                  # an approval of another locked version does not count
        _approve(conn, world, sha="ab" * 32)
    _settle(world.job_id)
    assert "older version" in (_step(world)["note"] or "")
    with connect() as conn:                                  # the newest decision sent the job back
        _approve(conn, world, decision="sent_back")
    _settle(world.job_id)
    assert "sent the job back" in (_step(world)["note"] or "")
    assert run_ship(world.job_id)["did"] == "nothing" and _pubs(world) == [] and _tasks(world) == {}


def test_ship_publishes_probes_and_delivers(world) -> None:
    from pg.outputs import delivery as D
    from pg.publish import followup

    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    assert "Waiting for code to publish" in (_step(world)["note"] or "")
    out = run_ship(world.job_id)
    assert out["did"] == "probes" and out["passed"] is True, _pubs(world)
    pub = _pubs(world)[0]
    assert pub["status"] == "live"
    checks = {c["check_id"]: c for c in pub["results"]["probes"]["checks"]}
    assert all(c["pass"] for c in checks.values()), checks
    for key in ("protection_before_publish", "logged_out_blocked", "served:data.json", "served:provenance.json",
                "served:spec.json", "served:locked_numbers", "no_stale_deploy", "bundle:secrets",
                "bundle:no_server_code", "bundle:no_figures"):
        assert key in checks
    _settle(world.job_id)
    t = _tasks(world)
    assert set(t) == {"ship_email", "ship_test"} and _step(world)["status"] == "waiting_ai"
    task = _sql("""SELECT model_tier::text, route_required::text[], differ_session_from::text[] FROM tasks
                   WHERE id = %s""", (t["ship_test"][0],))[0]
    assert task[0] == "standard" and set(task[1]) == {"screenshot", "page_image"} and task[2] == [t["ship_email"][0]]
    assert _sql("SELECT model_tier::text FROM tasks WHERE id = %s", (t["ship_email"][0],))[0][0] == "light"
    routes = _sql("""SELECT s.route::text FROM tasks t, unnest(t.input_slice_ids) sid JOIN slices s ON s.id = sid
                     WHERE t.id = %s""", (t["ship_test"][0],))
    assert ("page_image",) in routes
    _submit_both(world)
    _settle(world.job_id)
    assert "last outside check" in (_step(world)["note"] or "")
    assert run_ship(world.job_id)["did"] == "final"
    _settle(world.job_id)
    assert _step(world)["status"] == "passed"
    job = _sql("SELECT status::text, delivered_at FROM jobs WHERE id = %s", (world.job_id,))[0]
    assert job[0] == "delivered" and job[1] is not None
    gate = _sql("""SELECT g.passed, g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                   WHERE s.job_id = %s AND s.step_no = 15 ORDER BY g.decided_at DESC LIMIT 1""", (world.job_id,))[0]
    names = {c["check_id"] for c in gate[1]}
    assert gate[0] is True and {"template_rule", "email_draft", "ship_test", "learned", "final:served:data.json"} <= names
    assert _sql("SELECT 1 FROM audit_events WHERE job_id = %s AND action = 'ship.learned'", (world.job_id,))
    # what the console and chat now read (#51, #52, #53)
    with connect() as conn:
        j = dict(zip(("id", "client_id", "code", "owner_id", "reviewer_id", "status", "delivered_at", "current_efm_id"),
                     conn.execute("""SELECT id::text, client_id::text, code, owner_id::text, reviewer_id::text,
                                            status::text, delivered_at, current_efm_id::text FROM jobs WHERE id = %s""",
                                  (world.job_id,)).fetchone()))
        status = D.ship_status(conn, j)
        assert status["publications"][0]["state"] == "live" and status["publications"][0]["outside_check"]["passed"]
        assert "not built" not in status["note"] and status["email_draft"] == "ready"
        assert D.email_link(conn, j, world.owner_id)["link"].endswith("#client-email")
        assert "not built" not in D.learn_status(conn, j)["note"]
    # after delivery: the follow-up plan (never held delivery)
    with connect() as conn:
        posted = followup.followup_pass(conn)
    assert any(p.get("job_id") == world.job_id and p.get("posted") for p in posted)
    fu = _sql("""SELECT model_tier::text, schema_id, status::text FROM tasks WHERE job_id = %s
                 AND kind = 'followup_plan'""", (world.job_id,))
    assert fu == [("standard", "followup_plan", "queued")]
    with connect() as conn:                                  # an open plan is not posted twice
        followup.followup_pass(conn)
    assert len(_sql("SELECT 1 FROM tasks WHERE job_id = %s AND kind = 'followup_plan'", (world.job_id,))) == 1


def test_sh_t01_logged_out_requests_are_blocked_after_publish(world) -> None:
    from pg.publish.probe import data_paths, in_process_fetcher, page_paths

    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    assert run_ship(world.job_id)["passed"] is True
    fetch = in_process_fetcher()
    code = _sql("SELECT code FROM jobs WHERE id = %s", (world.job_id,))[0][0]
    for path in data_paths(code):
        assert fetch(path, None).status == 401
    for path in page_paths(code):
        r = fetch(path, None)
        assert r.status == 302 and r.headers["location"].startswith("http://dash.local/login")


def _viewer_browser(monkeypatch, client_id: str, invited_by: str):
    import secrets

    from fastapi.testclient import TestClient

    from services.api.main import create_app
    from tests.security.auth.viewer_kit import make_viewer, sign_in

    monkeypatch.setenv("WEB_SESSION_SECRET", secrets.token_urlsafe(48))
    with connect() as conn:
        v = make_viewer(conn, client_id, invited_by)
    browser = TestClient(create_app())
    sign_in(browser, v)
    return browser, v


def test_at_7_1_a_viewer_is_served_their_own_clients_dashboard(world, monkeypatch) -> None:
    """02 §13.3 step 4: the viewer's client = the job's client and a live publication exists -> the approved bytes."""
    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    assert run_ship(world.job_id)["passed"] is True
    code = _sql("SELECT code FROM jobs WHERE id = %s", (world.job_id,))[0][0]
    browser, v = _viewer_browser(monkeypatch, world.client_id, world.admin)
    r = browser.get(f"/v1/dashboards/{code}")
    assert r.status_code == 200, r.text
    assert r.json()["efm_sha256"] == world.sha                   # served hash = the approved locked model
    data = browser.get(f"/v1/dashboards/{code}/data.json")
    assert data.status_code == 200 and json.loads(data.content)["figures"] == [FIGURE]
    page = browser.get(f"/j/{code}", follow_redirects=False)
    assert page.status_code == 200                                # the shell, not the sign-in redirect
    rows = _sql("""SELECT actor_kind::text, outcome::text FROM audit_events WHERE user_id = %s
                     AND action = 'dashboards.get'""", (v["id"],))
    assert rows == [("client_viewer", "ok"), ("client_viewer", "ok")]


def test_at_7_1_a_viewer_of_another_client_gets_403_and_an_audit_row(world, monkeypatch) -> None:
    """08 AT-7.1, 02 §13.3 probe "a viewer of client X asking for client Y's job -> 403 (and logged)"; CLAUDE.md S3."""
    from tests.security.auth.viewer_kit import make_client

    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    assert run_ship(world.job_id)["passed"] is True
    code = _sql("SELECT code FROM jobs WHERE id = %s", (world.job_id,))[0][0]
    with connect() as conn:
        other = make_client(conn, world.admin)
    browser, v = _viewer_browser(monkeypatch, other, world.admin)
    for path in (f"/v1/dashboards/{code}", f"/v1/dashboards/{code}/data.json"):
        r = browser.get(path)
        assert r.status_code == 403 and r.json()["error"]["reason"] == "NOT_MEMBER", path
        assert "4523100" not in r.text
    rows = _sql("""SELECT actor_kind::text, outcome::text, client_id::text, job_id::text FROM audit_events
                    WHERE user_id = %s AND action = 'dashboards.get' ORDER BY seq""", (v["id"],))
    assert rows == [("client_viewer", "refused", other, world.job_id)] * 2


def test_d160_the_viewer_function_answers_only_for_the_viewers_own_client(world, monkeypatch) -> None:
    """D160 (owner, 2026-12-01): the viewer's database role reads through one function. For its own client it
    returns the live publication; for another client's job it says only that the job is not theirs (no publication,
    no fingerprint, no files)."""
    from services.api.routes.viewers import Viewer, viewer_conn
    from tests.security.auth.viewer_kit import make_client

    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    assert run_ship(world.job_id)["passed"] is True
    code = _sql("SELECT code FROM jobs WHERE id = %s", (world.job_id,))[0][0]
    with connect() as conn:
        other = make_client(conn, world.admin)
    cols = "belongs, job_id::text, client_id::text, publication_id, efm_sha256, files, is_current"
    with viewer_conn(Viewer("00000000-0000-4000-8000-000000000001", world.client_id, "x@example.test")) as conn:
        own = conn.execute(f"SELECT {cols} FROM viewer_dashboard(%s)", (code,)).fetchall()
    with viewer_conn(Viewer("00000000-0000-4000-8000-000000000002", other, "y@example.test")) as conn:
        theirs = conn.execute(f"SELECT {cols} FROM viewer_dashboard(%s)", (code,)).fetchall()
    assert len(own) == 1 and own[0][:3] == ("own", world.job_id, world.client_id)
    assert own[0][3] is not None and bytes(own[0][4]).hex() == world.sha and "data.json" in own[0][5]
    assert own[0][6] is True
    assert theirs == [("other", world.job_id, None, None, None, None, None)]


def test_sh_t02_a_tampered_figure_fails_the_hash_probe_and_rolls_back(world) -> None:
    from pg.crypto.envelope import decrypt_object, encrypt_object
    from pg.crypto.keys import client_dek
    from pg.storage import get_bytes, put_bytes

    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    assert run_ship(world.job_id)["passed"] is True
    _settle(world.job_id)
    key = _pubs(world)[0]["results"]["files"]["data.json"]["key"]
    with connect() as conn:                                  # one figure changed in the deployed data.json
        dek, version = client_dek(conn, world.client_id)
        data = decrypt_object(dek, get_bytes(key), bind=key)
        put_bytes(key, encrypt_object(dek, data.replace(b"4523100.00", b"4523101.00"), key_version=version, bind=key))
    _submit_both(world)
    _settle(world.job_id)
    out = run_ship(world.job_id)
    assert out["did"] == "final" and out["passed"] is False and out["after_rollback"] is True
    pub = _pubs(world)[0]
    assert pub["status"] == "failed_probe" and "rollback" in pub["results"]
    failed = [c["check_id"] for c in pub["results"]["final"]["checks"] if not c["pass"]]
    assert "served:data.json" in failed
    told = {r[0] for r in _sql("""SELECT user_id::text FROM notifications WHERE job_id = %s AND kind = 'escalated'
                                    AND text LIKE 'Publishing job%%rolled back%%'""", (world.job_id,))}
    assert world.owner_id in told
    _settle(world.job_id)                                    # the job comes to a person, no automatic retry
    assert _step(world)["status"] == "escalated"
    assert _sql("SELECT status::text FROM jobs WHERE id = %s", (world.job_id,))[0][0] == "escalated"


def test_protection_missing_before_publish_never_goes_live(world) -> None:
    from pg.publish.probe import Response

    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    out = run_ship(world.job_id, fetch=lambda path, cookie: Response(200, {}, b"open"))
    assert out["passed"] is False
    pub = _pubs(world)[0]
    assert pub["status"] == "failed_probe" and pub["results"]["after_rollback"]["passed"] is False
    _settle(world.job_id)
    assert _step(world)["status"] == "escalated"


def test_a_tester_problem_rolls_back_and_comes_to_a_person(world) -> None:
    with connect() as conn:
        _approve(conn, world)
    _settle(world.job_id)
    run_ship(world.job_id)
    _settle(world.job_id)
    _submit_both(world, tester_ok=False)
    _settle(world.job_id)
    assert _step(world)["status"] == "escalated"
    assert _pubs(world)[0]["status"] == "withdrawn"


# --- SH-T03: the template rule -----------------------------------------------------------------------------------

def test_sh_t03_template_verdict() -> None:
    from pg.publish.learn import template_verdict

    full = {"result": "PASSED", "layers": {"a": "pass", "b": "pass", "c": "pass", "d": "pass"}}
    one = {"result": "PASSED", "layers": {"a": "pass", "b": "pass", "c": "n/a_single_format", "d": "pass"}}
    failed_b = {"result": "PASSED", "layers": {"a": "pass", "b": "fail", "c": "pass", "d": "pass"}}
    assert template_verdict(full, "passed")[:2] == (True, "full")
    assert template_verdict(one, "passed")[:2] == (True, "single_source")
    assert template_verdict(failed_b, "passed")[0] is False and "(b)" in template_verdict(failed_b, "passed")[2]
    assert template_verdict(full, "escalated")[0] is False
    assert template_verdict(None, "passed")[0] is False


def _template(conn, w, file_id: str, fp: str, proof: str) -> str:
    ids = []
    for _ in range(2):
        v = conn.execute("SELECT coalesce(max(version), 0) + 1 FROM recipes WHERE format_fingerprint = %s",
                         (fp,)).fetchone()[0]
        ids.append(conn.execute("""INSERT INTO recipes (client_id, format_fingerprint, version, body, status,
                                                        proven_on_file_id)
                                   VALUES (%s, %s, %s, '{}'::jsonb, 'template', %s) RETURNING id::text""",
                                (w.client_id, fp, v, file_id)).fetchone()[0])
    return conn.execute("""INSERT INTO recipe_templates (format_fingerprint, recipe_a_id, recipe_b_id, proof,
                                                         proven_on_file_id, client_id, status)
                           VALUES (%s, %s, %s, %s, %s, %s, 'active') RETURNING id::text""",
                        (fp, ids[0], ids[1], proof, file_id, w.client_id)).fetchone()[0]


def test_sh_t03_a_file_that_failed_layer_b_keeps_no_template(world) -> None:
    from pg.publish import learn
    from pg.storage import put_bytes

    fp_bad, fp_good = f"fp-{uuid.uuid4().hex}", f"fp-{uuid.uuid4().hex}"
    with connect() as conn:
        files = [r[0] for r in conn.execute("SELECT id::text FROM files WHERE job_id = %s ORDER BY uploaded_at, id",
                                            (world.job_id,)).fetchall()]
        bad, good = files[0], files[1]
        for fid in (bad, good):
            conn.execute("""INSERT INTO job_steps (job_id, client_id, step_no, file_id, status, attempt, max_attempts)
                            VALUES (%s, %s, 5, %s, 'passed', 1, 3)""", (world.job_id, world.client_id, fid))
        put_bytes(f"jobs/{world.job_id}/files/{bad}/gate_report.json", json.dumps(
            {"result": "PASSED", "layers": {"a": "pass", "b": "fail", "c": "pass", "d": "pass"}}).encode())
        put_bytes(f"jobs/{world.job_id}/files/{good}/gate_report.json", json.dumps(
            {"result": "PASSED", "layers": {"a": "pass", "b": "pass", "c": "pass", "d": "pass"}}).encode())
        t_bad = _template(conn, world, bad, fp_bad, "single_source")
        t_good = _template(conn, world, good, fp_good, "single_source")
        out = learn.templates(conn, {"id": world.job_id, "client_id": world.client_id})
        assert out["retired"] == 1 and out["upgraded"] == 1
        assert conn.execute("SELECT status FROM recipe_templates WHERE id = %s", (t_bad,)).fetchone()[0] == "retired"
        assert conn.execute("SELECT status, proof FROM recipe_templates WHERE id = %s",
                            (t_good,)).fetchone() == ("active", "full")


def test_learn_runs_once_per_approval_and_writes_timings(world) -> None:
    from pg.publish import learn
    from pg.storage import get_bytes

    job = {"id": world.job_id, "client_id": world.client_id}
    with connect() as conn:
        first = learn.learn(conn, job, "appr-1")
        assert all(i["done"] for i in first), first
        assert {i["what"] for i in first} == {"templates", "labels", "facts", "improvements", "timings",
                                              "build_checks"}
        assert learn.learn(conn, job, "appr-1")[0]["note"] == "already learned from this approval"
    metrics = json.loads(get_bytes(f"jobs/{world.job_id}/metrics.json"))
    assert metrics["job_id"] == world.job_id and metrics["steps"]


def test_labels_learn_only_confirmed_decisions(world, tmp_path, monkeypatch) -> None:
    from pg.publish import learn

    d = tmp_path / "step7"
    d.mkdir()
    (d / "gate.json").write_text(json.dumps({"status": "passed"}))
    (d / "labels.json").write_text(json.dumps({
        "r1": {"party_key": "P1", "category": "customer_receipts", "label_source": "person"},
        "r2": {"party_key": "P2", "category": "rent", "label_source": "vote:unanimous"},
        "r3": {"party_key": "P3", "category": "rent", "label_source": "vote:majority"},
        "r4": {"party_key": "P4", "category": "rent", "label_source": "memory:client"}}))
    (d / "names.json").write_text(json.dumps([{"party_key": k, "normalised": f"name {k.lower()}"}
                                              for k in ("P1", "P2", "P3", "P4")]))
    monkeypatch.setattr(learn, "_step7_dir", lambda conn, job_id: d)
    with connect() as conn:
        out = learn.labels(conn, {"id": world.job_id, "client_id": world.client_id})
        assert out["learned"] == 2
        rows = conn.execute("""SELECT category, source FROM label_memory WHERE client_id = %s AND job_id = %s
                               ORDER BY category""", (world.client_id, world.job_id)).fetchall()
        assert rows == [("customer_receipts", "person"), ("rent", "unanimous_vote")]
        assert learn.labels(conn, {"id": world.job_id, "client_id": world.client_id})["learned"] == 0


# --- SH-T04 and the other pure checks -------------------------------------------------------------------------------

def test_sh_t04_bundle_scan(tmp_path) -> None:
    from pg.publish.probe import figure_strings, load_bundle, scan_bundle

    figures = figure_strings(json.dumps({"figures": [FIGURE]}).encode())
    assert {"$4,523,100.00", "$4.5M", "4523100"} <= figures
    clean = tmp_path / "clean"
    (clean / "assets").mkdir(parents=True)
    (clean / "index.html").write_text("<!doctype html><main id=app></main>")
    (clean / "assets" / "app.js").write_text("fetch('https://api.example/v1/dashboards/' + code)")
    assert all(c["pass"] for c in scan_bundle(load_bundle(clean, True), figures))
    dirty = tmp_path / "dirty"
    (dirty / "api").mkdir(parents=True)
    (dirty / "index.html").write_text("<p>$4,523,100.00</p>")
    (dirty / "api" / "data.js").write_text("export default function handler(req, res) {}")
    (dirty / "app.js").write_text("const k = 'AKIA" + "ABCDEFGHIJKLMNOP'; const u = process.env.SECRET_URL;")
    result = {c["check_id"]: c["pass"] for c in scan_bundle(load_bundle(dirty, True), figures)}
    assert result == {"bundle:secrets": False, "bundle:no_server_code": False, "bundle:no_env": False,
                      "bundle:no_figures": False}
    empty = scan_bundle(load_bundle(tmp_path / "missing", True), figures)
    assert empty and not any(c["pass"] for c in empty)          # a check that could not run never passes


def test_email_rules() -> None:
    assert email_problems(GOOD_EMAIL, {"$4,523,100.00"}) == []
    assert any("digits" in p for p in email_problems(dict(GOOD_EMAIL, body=GOOD_EMAIL["body"] + " by 30 June"), set()))
    assert any("slots" in p for p in email_problems(dict(GOOD_EMAIL, body="{{m:revenue}} {{link:dashboard}}"), set()))
    assert any("link:dashboard" in p for p in email_problems(dict(GOOD_EMAIL, body="Hello."), set()))
    assert any("figure" in p for p in email_problems(dict(GOOD_EMAIL, subject="Revenue $4.5M"), {"$4.5M"}))
    out = render_email(GOOD_EMAIL, {"link:dashboard": "https://dash/j/J-1", "client_name": "Acme",
                                    "reviewer_name": "Rae", "link:playbook_pdf": "https://app/p"})
    assert "https://dash/j/J-1" in out["body"] and "{{" not in out["body"] and out["sent"] is False


# --- follow-ups: code's dates and coverage (04 §6.7a.5) -------------------------------------------------------------

def test_followup_due_dates_are_computed_by_code() -> None:
    from datetime import date

    from pg.prescribe import followups as F

    doc, _ = F.rules()
    by_id = F.rule_index(doc)
    d = date(2026, 11, 20)
    assert F.due_on(by_id["fu_checkin_30"], delivered_on=d) == date(2026, 12, 20)
    assert F.due_on(by_id["fu_checkin_90"], delivered_on=d) == date(2027, 2, 18)
    assert F.due_on(by_id["fu_action_due"], delivered_on=d, anchor=date(2026, 12, 31)) == date(2027, 1, 1)
    assert F.due_on(by_id["fu_action_due"], delivered_on=d, anchor=date(2026, 11, 1)) == date(2026, 11, 27)
    assert F.due_on(by_id["fu_radar_recheck"], delivered_on=d, severity="medium") == date(2027, 1, 19)
    assert F.period_end_after(date(2026, 11, 20), "next_quarter_end", 4) == date(2026, 12, 31)
    assert F.period_end_after(date(2026, 11, 20), "set_at_review", 4) is None


def test_followup_plan_coverage_is_checked_by_code() -> None:
    from pg.prescribe import followups as F
    from pg.prescribe.dashboard_spec import Figures

    doc, _ = F.rules()
    by_id = F.rule_index(doc)
    figs = Figures.from_doc({"metrics": [{"id": "revenue_invoiced", "period": "FY2025", "value": "1", "tag": "V",
                                          "status": "verified"}], "periods": ["FY2025"]}, 1)

    def fu(key, kind, rule, ref="job"):
        return {"followup_key": key, "kind": kind, "rule_id": rule, "source_ref": ref, "owner_role": "owner",
                "metric_refs": ["revenue_invoiced@FY2025"], "title_tpl": "Check-in", "what_to_check_tpl": "Ask.",
                "data_needed_tpl": None, "next_step_tpl": "Call."}

    plan = {"followups": [fu("c30", "checkin", "fu_checkin_30"), fu("c60", "checkin", "fu_checkin_60"),
                          fu("c90", "checkin", "fu_checkin_90"), fu("a1", "action_due", "fu_action_due", "action:A1")],
            "skipped": [{"source_ref": "action:A2", "reason": "no_date", "note_tpl": "No date."}]}
    args = dict(rules_by_id=by_id, cadence=(30, 60, 90), actions={"A1": "next_quarter_end", "A2": "next_month_end"},
                radar_ids=set(), forecast_refs=set(), figs=figs, banned=())
    assert F.check_plan(plan, **args) == []
    missing = dict(plan, followups=plan["followups"][1:], skipped=[])
    probs = F.check_plan(missing, **args)
    assert any("fu_checkin_30" in p for p in probs) and any("A2" in p for p in probs)


def test_followup_inputs_serve_the_cadence_rules_only(world) -> None:
    from pg.publish.followup import inputs_text

    with connect() as conn:
        conn.execute("""UPDATE jobs SET settings_snapshot = settings_snapshot || '{"followup_cadence_days": [30, 90]}'
                        WHERE id = %s""", (world.job_id,))
        doc = json.loads(inputs_text(conn, {"id": world.job_id, "code": "J-T"}))
    ids = {r["rule_id"] for r in doc["rules_served"]}
    assert {"fu_checkin_30", "fu_checkin_90"} <= ids and "fu_checkin_60" not in ids and "fu_checkin_120" not in ids
    assert doc["forecast_thresholds_served"] == []


def test_followup_plan_retries_then_tells_the_owner(world) -> None:
    from pg.publish import followup

    with connect() as conn:
        conn.execute("UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 15", (world.job_id,))
        conn.execute("UPDATE jobs SET status = 'delivered', delivered_at = now() WHERE id = %s", (world.job_id,))
    for _ in range(followup.TRIES):
        with connect() as conn:
            followup.followup_pass(conn)
            tid = conn.execute("""SELECT id::text FROM tasks WHERE job_id = %s AND kind = 'followup_plan'
                                  AND status = 'queued'""", (world.job_id,)).fetchone()[0]
            conn.execute("UPDATE tasks SET status = 'rejected' WHERE id = %s", (tid,))
    with connect() as conn:
        followup.followup_pass(conn)
        followup.followup_pass(conn)
    assert len(_sql("SELECT 1 FROM tasks WHERE job_id = %s AND kind = 'followup_plan'", (world.job_id,))) == 3
    notes = _sql("""SELECT user_id::text FROM notifications WHERE job_id = %s AND kind = 'heads_up'
                    AND text LIKE 'The follow-up plan%%'""", (world.job_id,))
    assert notes == [(world.owner_id,)]
