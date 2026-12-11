"""Sub-step 12b (Compose the dashboard) in the job engine on the Postgres world (04 step 12b, §2.4, §6.7a.1;
09 §5; CLAUDE.md N1, N2, W1-W5).

The world is the step-11 world (tests/orchestrator/test_attack_step.py) with extra synthetic figures so that four of
the generic industry design's key numbers are proved and one section (sales and spending by month) can be drawn.
Step 10 passes on locked version 1 and a clean attack round passes step 11. Step 12's writer chain is covered by
test_write_step.py; here step 12 is marked passed on version 1 and its checked Solution panel is stored, which is
exactly what 12b reads from it. Then: 12b waits for G12 on the current version; the composer is served the allowed
sections and never the tester's view; a submission code refuses is a failed try; the separate check reads the built
page as text (screenshots honestly recorded as not taken); a blocking finding fails the gate; three tries, then a
person; too few provable key numbers go to a person at once; a person's edit is re-checked by code and listed.

Composer submissions go through pg.prescribe.dashboard_spec.handle_dashboard_spec (the owner handler of
pg_submit_dashboard_spec) and are then recorded the way the submit pipeline records them. Needs DATABASE_URL.
Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from tests.analysis import model_builder as mb
from tests.analysis import step10_world as sw
from tests.analysis.conftest import remove_world, storage_dir  # noqa: F401  (storage_dir is a fixture)
from tests.orchestrator.test_attack_step import _accept, _attack, _open, _package, _submit

Q = mb.YEARS[-1]                                  # the main period: the latest fiscal year
COMPOSER_CANARY = "HERON-CANARY-2291"


def _defs() -> dict:
    from services.orchestrator.attack_step import AttackStep
    from services.orchestrator.dashboard_step import DashboardStep
    return {"10": AnalyseStep(), "11": AttackStep(), "12b": DashboardStep()}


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


def _doc(*, kpis: bool = True) -> dict:
    doc = sw.step10_doc()
    if kpis:
        doc["metrics"] += [mb.derived("gross_margin_pct", Q, "0.2500000000", ["revenue_invoiced"], "ratio"),
                           mb.derived("margin_after_interest_pct", Q, "0.0800000000", ["revenue_invoiced"], "ratio"),
                           mb.derived("days_sales_outstanding", Q, "41", ["revenue_invoiced"], "count"),
                           # the world's spending categories (all operating in labels.yaml) add up to it: 650 + 310 + 40
                           # (the page's self-test DATA-02 checks this, 04 §19.4)
                           mb.proven("operating_spend", Q, "1000.000000")]
        doc["tables"]["month_wise"] = {Q: [{"period_id": Q, "revenue_invoiced": "1200.000000",
                                            "operating_spend": "1000.000000", "operating_net": "200.000000"}]}
    return doc


@pytest.fixture()
def registry12b(tmp_path, monkeypatch):
    from tests.registry_copy import use_real_registry_with_key_number_drafts

    return use_real_registry_with_key_number_drafts(tmp_path, monkeypatch)


def _world(doc: dict) -> Iterator:
    with connect() as conn:
        w = sw.make_world(conn, doc)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        # These tests run the text way on purpose; the default (wait for real screenshots, owner 2026-11-24) has its
        # own test: test_12b_waits_for_real_screenshots_unless_the_job_says_otherwise.
        conn.execute("""UPDATE jobs SET settings_snapshot = coalesce(settings_snapshot, '{}'::jsonb)
                          || '{"dashboard_needs_browser_checks": false}'::jsonb WHERE id = %s""", (w.job_id,))
        engine.start_job(conn, w.job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                          AND ((step_no < 10 AND step_no <> 9) OR (step_no = 10 AND sub_step IS NOT NULL))""",
                     (w.job_id,))
        w.extra_users = []
    _settle(w)
    blind = _sql("SELECT id::text FROM tasks WHERE job_id = %s AND step_no = 10", (w.job_id,))[0][0]
    _accept(w, blind, sw.good_breadth())
    _settle(w)
    analyse = _sql("SELECT id::text FROM tasks WHERE job_id = %s AND kind = 'analyse'", (w.job_id,))[0][0]
    _accept(w, analyse, sw.good_analysis())
    _settle(w)
    pkg = _package(w, 1)                                        # a clean attack round: G11 passes on version 1
    story, claims = _open(w, "attack_story"), _open(w, "attack_claims")
    _submit(w, story, _attack(w, story, pkg))
    _submit(w, claims, _attack(w, claims, pkg))
    _settle(w)
    yield w
    with connect() as conn:
        j = (w.job_id,)
        conn.execute("DELETE FROM dashboard_spec_edits WHERE job_id = %s", j)
        conn.execute("DELETE FROM dashboard_specs WHERE job_id = %s", j)
        conn.execute("""DELETE FROM recommendation_evidence WHERE rec_id IN
                        (SELECT id FROM recommendations WHERE job_id = %s)""", j)
        conn.execute("DELETE FROM recommendations WHERE job_id = %s", j)
        conn.execute("DELETE FROM issues WHERE job_id = %s", j)
        conn.execute("DELETE FROM verify_queries WHERE job_id = %s", j)
        # an escalation points at the person's decision (escalations_decision_id_fkey): unlink it first
        conn.execute("UPDATE escalations SET decision_id = NULL WHERE job_id = %s", j)
        remove_world_and_keys(conn, w)


def remove_world_and_keys(conn, w) -> None:
    """remove_world, after the client data key that the encrypted dashboard versions created."""
    conn.execute("DELETE FROM client_keys WHERE client_id = %s", (w.client_id,))
    remove_world(conn, w)


@pytest.fixture()
def pre(database, storage_dir, registry12b) -> Iterator:  # noqa: F811
    """G11 passed on version 1; step 12 has not passed yet."""
    yield from _world(_doc())


@pytest.fixture()
def job(pre) -> Iterator:
    """Step 12 passed on version 1 and its checked Solution panel is stored."""
    _pass_step12(pre)
    _settle(pre)
    yield pre


def _pass_step12(w, *, panel: bool = True) -> None:
    from pg.prescribe.dashspec import panel_key
    from pg.storage import put_bytes

    _sql("""UPDATE job_steps SET status = 'passed', efm_version = 1 WHERE job_id = %s AND step_no = 12
              AND sub_step IS NULL""", (w.job_id,))
    if panel:
        put_bytes(panel_key(w.job_id, 1), json.dumps({
            "section_id": "panel", "efm_version": 1, "markdown_with_placeholders":
                "## Bottom line\n\nRent was {{m:category_out[rent]@FY2023}} in the last full year.\n",
            "filled": "## Bottom line\n\nRent was $650 in the last full year.\n", "quiet_link": None}).encode())


def _tasks(w) -> list[dict]:
    rows = _sql("""SELECT id::text, kind, status::text, role_class, model_tier::text, schema_id, schema_version,
                          differ_session_from::text[], prefer_other_person_from::text[], input_slice_ids::text[],
                          route_required::text[], route_forbidden::text[], efm_version
                   FROM tasks WHERE job_id = %s AND step_no = 12 AND kind IN ('compose_dashboard', 'dashboard_test')
                   ORDER BY created_at, id""",
                (w.job_id,))
    keys = ("id", "kind", "status", "role", "tier", "schema", "schema_v", "differ", "prefer", "slices", "required",
            "forbidden", "v")
    return [dict(zip(keys, r)) for r in rows]


def _step(w) -> dict:
    row = _sql("""SELECT status::text, attempt, max_attempts, escalation_note FROM job_steps WHERE job_id = %s
                    AND step_no = 12 AND sub_step = 'b' AND file_id IS NULL""", (w.job_id,))[0]
    return dict(zip(("status", "attempt", "max", "note"), row))


def _served(slice_ids: list[str]) -> tuple[list[str], str]:
    from services.orchestrator.queue.slices import read_slice

    routes, texts = [], []
    with connect() as conn:
        for sid in slice_ids:
            meta, content = read_slice(conn, sid)
            routes.append(meta["route"])
            texts.append(content if isinstance(content, str) else "")
    return routes, "\n".join(texts)


def _open_task(w, kind: str) -> dict:
    hits = [t for t in _tasks(w) if t["kind"] == kind and t["status"] == "queued"]
    assert len(hits) == 1, f"expected one queued {kind}, got {[(t['kind'], t['status']) for t in _tasks(w)]}"
    return hits[0]


def layout() -> dict:
    """A composer submission that passes every code check on this world (synthetic)."""
    return {
        "industry_pack_id": "generic",
        "kpis": [{"metric_ref": f"{m}@{Q}"} for m in ("revenue_invoiced", "gross_margin_pct",
                                                       "margin_after_interest_pct", "days_sales_outstanding")],
        "branch_chips": [
            {"node_id": "n1", "label_tpl": "Sales grew", "status": "proved", "finding_ids": ["F1"], "missing_tpl": None},
            {"node_id": "n2", "label_tpl": "Spending", "status": "cant_tell", "finding_ids": [],
             "missing_tpl": "rent contracts"},
            {"node_id": "n3", "label_tpl": "Where the cash went", "status": "proved", "finding_ids": ["F2"],
             "missing_tpl": None},
            {"node_id": "n4", "label_tpl": "Staff hours", "status": "cant_tell", "finding_ids": [],
             "missing_tpl": "staff rota"}],
        "modules": [
            {"module_id": "base.monthly_revenue_spend", "role": "hero", "node_id": "n1",
             "metric_refs": [f"revenue_invoiced@{Q}", f"operating_spend@{Q}"],
             "title_tpl": "Sales and spending by month", "subtitle_tpl": "Sales billed and money spent, each month",
             "finding_tpl": f"Sales were {{{{m:revenue_invoiced@{Q}}}}} in the latest quarter.",
             "finding_ids": ["F1"], "tag": "VERIFIED", "proof": [{"kind": "metric", "ref": f"revenue_invoiced@{Q}"}]}],
        "branch_gaps": [{"node_id": "n2", "reason": "not_measurable", "missing_tpl": "rent contracts"},
                        {"node_id": "n3", "reason": "no_registered_module", "missing_tpl": "a cash flow list"},
                        {"node_id": "n4", "reason": "not_measurable", "missing_tpl": "staff rota"}],
        "solution_order": [],
        "basis": f"The monthly bars answer the sales branch {COMPOSER_CANARY}.",
        "model_self_report": "test-model", "canaries_seen": []}


def _compose(w, task: dict, payload: dict) -> None:
    """The owner handler, then the pipeline's record: accepted when it returns, rejected when it raises."""
    from pg.prescribe.dashboard_spec import handle_dashboard_spec

    sctx = SimpleNamespace(task={"id": task["id"], "job_id": w.job_id}, payload=payload, flags=[])
    try:
        with connect() as conn:
            handle_dashboard_spec(conn, sctx)
    except TivorError:
        _accept(w, task["id"], payload, "rejected")
        raise
    _accept(w, task["id"], payload)


def _tester_payload(findings=()) -> dict:
    from services.orchestrator.dashboard_step import CHECKLIST

    checklist = {k: {"verdict": "ok", "note": "checked"} for k in CHECKLIST}
    checklist["phone_readable"] = {"verdict": "not_applicable", "note": "no phone screenshot was served"}
    return {"checklist": checklist, "findings": list(findings), "verifications": [],
            "verdict": "fail" if findings else "pass", "basis": "The page as text.",
            "model_self_report": "test-model", "canaries_seen": []}


BLOCKING = {"finding_id": "D1", "severity": "blocking", "kind": "module_order", "locator": None,
            "printed_value": None, "extracted_value": None, "record_ids": [], "rule": None,
            "text": "The main picture does not answer a part of the question."}


def _through_compose(w) -> dict:
    _compose(w, _open_task(w, "compose_dashboard"), layout())
    _settle(w)
    return _open_task(w, "dashboard_test")


def _gate_checks(w) -> list[dict]:
    rows = _sql("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                   WHERE s.job_id = %s AND s.step_no = 12 AND s.sub_step = 'b' ORDER BY g.decided_at""",
                (w.job_id,))
    return rows[-1][0]


# --- the tests ----------------------------------------------------------------------------------------------------

def test_waits_for_g12_on_the_current_version_and_for_the_stored_panel(pre):
    assert _step(pre)["status"] == "locked" and _tasks(pre) == []              # step 12 has not passed
    _pass_step12(pre, panel=False)
    _settle(pre)
    step = _step(pre)
    assert step["status"] == "working" and "Solution panel" in (step["note"] or "") and _tasks(pre) == []
    from services.api.progress import _built
    assert "12b" in _built()                                                   # no longer "not built yet"
    with connect() as conn:
        assert not [b for b in engine.status(conn, pre.job_id)["blocked"] if b["why"] == "not built yet"
                    and b["step"] == "12b"]
    _pass_step12(pre)
    _settle(pre)
    tasks = _tasks(pre)
    assert [(t["kind"], t["role"], t["tier"], t["schema"], t["schema_v"], t["v"]) for t in tasks] == [
        ("compose_dashboard", "worker", "judgment", "dashboard_spec", "v2", 1)]          # owner item J2, 2026-12-03
    assert _step(pre)["status"] == "waiting_ai"


def _no_browser(monkeypatch) -> None:
    """This server cannot draw, whatever the machine running the test has (owner D1a, 2026-12-02): the no-browser path
    is pinned here; the same tests with a real browser are the `_real_browser` ones below (CI job dashboard-browser)."""
    from pg.render import pageshot

    monkeypatch.setattr(pageshot, "why_not", lambda: "no headless browser here (pinned by the test)")


def test_12b_waits_for_real_screenshots_unless_the_job_says_otherwise(pre, monkeypatch):
    """Owner, 2026-11-24: no task opens and nothing passes while this server cannot take screenshots."""
    _no_browser(monkeypatch)
    _sql("UPDATE jobs SET settings_snapshot = settings_snapshot - 'dashboard_needs_browser_checks' WHERE id = %s",
         (pre.job_id,))
    _pass_step12(pre)
    _settle(pre)
    step = _step(pre)
    assert _tasks(pre) == [] and step["status"] != "passed"
    assert "needs screenshots" in (step["note"] or ""), step
    _sql("""UPDATE jobs SET settings_snapshot = settings_snapshot || '{"dashboard_needs_browser_checks": false}'::jsonb
            WHERE id = %s""", (pre.job_id,))
    _settle(pre)
    assert [t["kind"] for t in _tasks(pre)] == ["compose_dashboard"]


def test_a_step_12_pass_on_an_older_version_does_not_open_12b(pre):
    _pass_step12(pre)
    _sql("UPDATE job_steps SET efm_version = 0 WHERE job_id = %s AND step_no = 12 AND sub_step IS NULL",
         (pre.job_id,))
    _settle(pre)
    assert _tasks(pre) == [] and "locked version 1" in (_step(pre)["note"] or "")


def test_the_composer_is_served_what_step_12b_lists(job):
    t = _open_task(job, "compose_dashboard")
    routes, served = _served(t["slices"])
    assert set(routes) == {"claims_package"}
    for part in ("The question the client asked", "The issue tree", "n1 | root | Sales", "Attacked findings",
                 "F1 | VERIFIED |", "Storyline order", "Industry design: generic", "Key-number set",
                 f"revenue_invoiced | Revenue | proved", "Allowed sections", "base.monthly_revenue_spend | bars",
                 "Rent was {{m:category_out[rent]@FY2023}}", "Tested solutions", "max_modules: 8"):
        assert part in served, part
    assert served.rstrip().endswith("submit it with pg_submit_dashboard_spec.")    # the task line comes last
    assert "base.margin_ladder |" not in served                                   # not offered: figures missing


def test_a_submission_code_refuses_is_a_failed_try(job):                         # P12b-1, P12b-2, P12b-3
    bad = layout()
    bad["modules"][0]["module_id"] = "lib.made_up_chart"
    with pytest.raises(TivorError) as err:
        _compose(job, _open_task(job, "compose_dashboard"), bad)
    assert "V-06" in err.value.message
    _settle(job)
    assert (_step(job)["attempt"], _step(job)["status"]) == (2, "waiting_ai")
    again = _open_task(job, "compose_dashboard")
    first = [t["id"] for t in _tasks(job) if t["status"] == "rejected"]
    assert set(first) <= set(again["differ"])                                     # a fresh session
    _, served = _served(again["slices"])
    assert "Problems to fix from the last try" in served
    for change, check in (("order", "V-08"), ("gap", "V-12"), ("figure", "V-09")):
        bad = layout()
        if change == "order":
            bad["modules"].append(dict(copy.deepcopy(bad["modules"][0]), role="hero"))
        elif change == "gap":
            bad["branch_gaps"] = bad["branch_gaps"][1:]
        else:
            bad["modules"][0]["metric_refs"] = [f"cash_buffer_days@{Q}"]
        with connect() as conn:
            from pg.outputs import jobs as J
            from pg.prescribe import dashboard_spec as DS
            ctx, _ = DS.context_for_job(conn, J.load_job(conn, job.job_id))
        fails = {c["check_id"] for c in DS.failures(DS.validate(bad, ctx))}
        assert check in fails or (change == "order" and "V-07" in fails), (change, fails)


def test_the_check_reads_the_built_page_and_the_gate_passes(job, monkeypatch):
    from pg.outputs import jobs as J
    from pg.prescribe import dashboard_spec as DS

    _no_browser(monkeypatch)
    t = _through_compose(job)
    composer = [x["id"] for x in _tasks(job) if x["kind"] == "compose_dashboard"]
    assert t["role"] == "tester" and t["tier"] == "standard" and (t["schema"], t["schema_v"]) == ("test_findings", "v1")
    assert set(composer) <= set(t["differ"]) and set(composer) <= set(t["prefer"])
    assert t["required"] == ["rendered_text"] and t["forbidden"] == ["records_of"]   # screenshots cannot be taken
    routes, served = _served(t["slices"])
    assert set(routes) == {"rendered_text"}
    assert "Screenshots were NOT taken" in served and "phone_readable" in served
    assert "Gate test client" not in served                                      # aliases (02 §14.2, D147)
    assert "Sales were $1,200" in served and "{{m:" not in served.split("The findings list")[0]
    assert "Not measurable from these files: staff rota" in served
    assert "Rent was $650 in the last full year." in served                     # the panel, filled by code
    assert COMPOSER_CANARY not in served and "basis" not in served             # never the composer's reasons
    assert _sql("SELECT status FROM dashboard_specs WHERE job_id = %s", (job.job_id,)) == [("draft",)]

    _accept(job, t["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] == "passed"
    checks = {c["check_id"]: c for c in _gate_checks(job)}
    assert checks["code_checks"]["pass"] and checks["self_test"]["pass"] and checks["tester"]["pass"]
    for name in ("screenshots", "self_test_in_browser"):                         # recorded, never passed
        assert checks[name]["pass"] is None and checks[name]["not_run"] and checks[name]["note"].startswith("NOT RUN")
    rows = _sql("SELECT status, valid, self_test_passed, tester_task::text FROM dashboard_specs WHERE job_id = %s",
                (job.job_id,))
    assert rows == [("current", True, None, t["id"])]
    with connect() as conn:
        built = DS.read_built(conn, J.load_job(conn, job.job_id), 1)
    assert built["frame"][:2] == ["header", "solutions_panel"] and built["version"] == 1
    assert [m["module_id"] for m in built["evidence"]["modules"]] == ["base.monthly_revenue_spend"]
    assert len(built["evidence"]["gaps"]) == 3
    _the_page_files_are_made_by_code(job, built)


def _page_files(w) -> dict:
    from pg.outputs import jobs as J
    from pg.prescribe import dashdata

    with connect() as conn:
        files = dashdata.read(conn, J.load_job(conn, w.job_id), 1)
    return {n: json.loads(b) for n, b in files.items()} | {"_bytes": files}


def _the_page_files_are_made_by_code(w, built) -> None:
    from pg.crypto.envelope import is_encrypted_object
    from pg.prescribe import dashdata
    from pg.storage import get_bytes

    files = _page_files(w)
    data, entries = files["data.json"], files["provenance.json"]["entries"]
    by = {f"{f['id']}@{f['period']}": f for f in data["metrics"]}
    assert data["efm_sha256"] == built["efm_sha256"] == files["spec.json"]["efm_sha256"]
    sales = by["revenue_invoiced@FY2023"]
    assert (sales["amount"], sales["display"], sales["tag"]) == ("1200.000000", "$1,200", "V")
    places = entries["revenue_invoiced@FY2023"]["records"]
    assert places == [{"file": "synthetic name", "sheet": "Sales", "cell": f"B{n}"} for n in (2, 3, 4)]
    nm = by["days_receivable@FY2023"]
    assert (nm["amount"], nm["display"], entries[nm["prov"]]["check"]) == (None, "—", dashdata.NOT_THERE)
    assert entries["interest_cost@FY2023"]["check"] == dashdata.ASSUMED
    assert set(entries) == {f["prov"] for f in data["metrics"]}
    assert not set(dashdata.INTERNAL) & set(files["spec.json"])                # team notes are never served
    for name in dashdata.FILES:                                                # encrypted with the client's key
        assert is_encrypted_object(get_bytes(dashdata.file_key(w.job_id, 1, name)))
    side = dashdata.crosscheck_input(files["_bytes"])
    assert side["figures"]["revenue_invoiced@FY2023"] == sales and side["manifest"]["efm_sha256"] == data["efm_sha256"]


def test_a_figure_whose_places_cannot_be_found_never_passes_12b(job):
    from pg.analysis.input_gate import contract
    from pg.prescribe import dashdata
    from pg.storage import get_bytes, put_bytes

    model_key = _sql("SELECT r2_key FROM efm_versions WHERE job_id = %s", (job.job_id,))[0][0]
    key = contract.provenance_key(model_key, "prov/revenue_invoiced/FY2023.json")
    put_bytes(key, json.dumps(json.loads(get_bytes(key))[:-1]).encode())         # one record's place is missing
    _accept(job, _through_compose(job)["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] != "passed"
    check = [c for c in _gate_checks(job) if c["check_id"] == "page_files"][0]
    assert check["pass"] is False and "revenue_invoiced@FY2023: 2 places found for 3 records" in check["note"]
    with connect() as conn:
        assert dashdata.read(conn, {"id": job.job_id, "client_id": job.client_id}, 1) is None   # nothing stored


def test_record_renders_hashes_the_stored_files_once_and_holds_the_spec(job):
    """The two faults of the recording on testing-mvp: spec.json was never recorded, and the fingerprint was of
    re-written JSON, not of the stored file (pg.publish.ship.read_render compares the stored file's)."""
    import hashlib

    from pg.prescribe import dashdata
    from services.orchestrator.final_step import record_renders

    _accept(job, _through_compose(job)["id"], _tester_payload())
    _settle(job)
    files = _page_files(job)["_bytes"]
    book = {"playbook.docx": b"word", "playbook.pdf": b"pdf"}
    try:
        for _ in range(2):                                                     # a second run adds nothing
            with connect() as conn:
                record_renders(conn, job.job_id, 1, files, book)
        rows = {k: (key, bytes(sha)) for k, key, sha in _sql(
            "SELECT kind, r2_key, sha256 FROM renders WHERE job_id = %s", (job.job_id,))}
        assert _sql("SELECT count(*) FROM renders WHERE job_id = %s", (job.job_id,)) == [(5,)]
        for name, kind in dashdata.RENDER_KINDS.items():
            assert rows[kind] == (dashdata.file_key(job.job_id, 1, name), hashlib.sha256(files[name]).digest())
        assert rows["playbook_pdf"][1] == hashlib.sha256(b"pdf").digest()
        with connect() as conn:                                                # a changed file is a new row
            record_renders(conn, job.job_id, 1, files, dict(book, **{"playbook.pdf": b"new"}))
        assert _sql("SELECT count(*) FROM renders WHERE job_id = %s", (job.job_id,)) == [(6,)]
    finally:
        _sql("DELETE FROM renders WHERE job_id = %s", (job.job_id,))


def test_a_blocking_finding_fails_the_gate_and_after_three_tries_a_person_decides(job):
    t = _through_compose(job)
    _accept(job, t["id"], _tester_payload([BLOCKING]))
    _settle(job)
    assert (_step(job)["status"], _step(job)["attempt"]) == ("waiting_ai", 2)
    assert _sql("SELECT status FROM dashboard_specs WHERE job_id = %s", (job.job_id,)) == [("rejected",)]
    assert not [c for c in _gate_checks(job) if c["check_id"] == "tester"][0]["pass"]
    bad = layout()                                                             # try 2: refused by code (a new failure)
    bad["kpis"] = bad["kpis"][:3]
    with pytest.raises(TivorError):
        _compose(job, _open_task(job, "compose_dashboard"), bad)
    _settle(job)
    assert _step(job)["attempt"] == 3
    t = _through_compose(job)                                                  # try 3: blocking again
    _accept(job, t["id"], _tester_payload([BLOCKING]))
    _settle(job)
    assert _step(job)["status"] == "escalated"
    assert _sql("SELECT reason, choices FROM escalations WHERE job_id = %s", (job.job_id,)) == [
        ("retry_limit", ["edit_dashboard", "send_back"])]                       # 04 §3.18 row 12b


def test_a_person_takes_the_dashboard_over_code_rechecks_it_and_the_points_go_to_sign_off(job):
    """04 §3.18 row 12b `edit_dashboard`, §2.1: after the tries, the job owner decides the separate check's open points;
    no new AI work is posted, every code check runs again on the latest page, the points are listed for sign-off."""
    from pg.signoff.looklist import _g4_decisions, _g5_findings
    from services.orchestrator import engine

    for n in range(3):
        if n == 1:
            bad = layout()
            bad["kpis"] = bad["kpis"][:3]
            with pytest.raises(TivorError):
                _compose(job, _open_task(job, "compose_dashboard"), bad)
        else:
            _accept(job, _through_compose(job)["id"], _tester_payload([BLOCKING]))
        _settle(job)
    assert _step(job)["status"] == "escalated"
    (esc,) = _sql("SELECT id::text FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job.job_id,))[0]
    with pytest.raises(TivorError, match="job owner or an admin"), connect() as conn:   # a reviewer cannot decide it
        engine.decide_escalation(conn, esc, decided_by=job.reviewer_id, kind="edit_dashboard", via="web")
    before = len(_tasks(job))
    with connect() as conn:
        engine.decide_escalation(conn, esc, decided_by=job.owner_id, kind="edit_dashboard", via="web",
                                 note="I will fix the wording in the editor")
    _settle(job)
    assert _step(job)["status"] == "passed" and len(_tasks(job)) == before           # no new AI try
    checks = {c["check_id"]: c for c in _gate_checks(job)}
    assert checks["code_checks"]["pass"] and checks["self_test"]["pass"] and checks["page_files"]["pass"]
    assert checks["tester"]["pass"] and checks["tester"]["decided_by_person"]
    assert any(str(p).startswith("blocking") for p in checks["tester"]["open_points"])
    with connect() as conn:
        listed = [i["text"] for i in _g5_findings(conn, job.job_id)]
        decided = [i["text"] for i in _g4_decisions(conn, job.job_id)]
    assert any("decided by a person" in t and "blocking" in t for t in listed)
    assert any("edit dashboard" in t.lower() for t in decided), decided


def test_a_persons_edit_is_rechecked_by_code_and_listed(job):                    # P12b-4
    from pg.prescribe import dashboard_spec as DS

    _accept(job, _through_compose(job)["id"], _tester_payload())
    _settle(job)
    owner = SimpleNamespace(user_id=job.owner_id, roles=["analyst"])
    with pytest.raises(TivorError, match="digit"), connect() as conn:
        DS.edit_apply(conn, owner, {"job_id": job.job_id, "spec_version": 1, "edits": [
            {"op": "retitle", "module_id": "base.monthly_revenue_spend", "title": "Top 3 months"}]}, "web")
    with pytest.raises(TivorError, match="not allowed"), connect() as conn:
        DS.edit_apply(conn, owner, {"job_id": job.job_id, "spec_version": 1, "edits": [
            {"op": "add", "module_id": "lib.made_up_table", "position": 1}]}, "web")
    with connect() as conn:
        out = DS.edit_apply(conn, owner, {"job_id": job.job_id, "spec_version": 1, "edits": [
            {"op": "retitle", "module_id": "base.monthly_revenue_spend", "title": "Money in and out by month"}]},
            "web")
    assert out["version"] == "2"
    assert _sql("SELECT version, status, source FROM dashboard_specs WHERE job_id = %s ORDER BY version",
                (job.job_id,)) == [(1, "superseded", "composer"), (2, "current", "person_edit")]
    assert _sql("SELECT op, module_id FROM dashboard_spec_edits WHERE job_id = %s", (job.job_id,)) == [
        ("retitle", "base.monthly_revenue_spend")]
    from pg.outputs import jobs as J
    with connect() as conn:
        view = DS.get_spec(conn, J.load_job(conn, job.job_id), None)
        built = DS.read_built(conn, J.load_job(conn, job.job_id), 2)
    assert [e["op"] for e in view["edits"]] == ["retitle"] and view["version"] == "2"
    assert built["evidence"]["modules"][0]["title"] == "Money in and out by month" and built["version"] == 2
    assert any(c.get("not_run") for c in view["validation"])                     # the browser check is listed
    assert _page_files(job)["spec.json"]["evidence"]["modules"][0]["title"] == "Money in and out by month"


@pytest.fixture()
def few_kpis(database, storage_dir, registry12b) -> Iterator:  # noqa: F811
    yield from _world(_doc(kpis=False))


def test_one_proved_key_number_opens_the_composer_with_the_fewer_tiles_rule(few_kpis):
    """Owner item J2 (2026-12-03): fewer than four proved key numbers no longer go to a person; the composer is told to
    use every proved one, and that code prints the fixed line."""
    from pg.prescribe.dashboard_spec import FEWER_KEY_NUMBERS

    _pass_step12(few_kpis)
    _settle(few_kpis)
    task = _open_task(few_kpis, "compose_dashboard")
    assert (task["schema"], task["schema_v"]) == ("dashboard_spec", "v2")
    _routes, text = _served(task["slices"])
    assert "Key numbers (kpis): 1 to 6" in text and FEWER_KEY_NUMBERS in text


def test_no_usable_key_number_goes_to_a_person_at_once(few_kpis, monkeypatch):
    """The one proved key number of this world is named by an open red-team label issue, so none is usable."""
    from pg.prescribe import dashboard_spec as DS

    monkeypatch.setattr(DS, "label_issue_metrics", lambda conn, job_id, v: frozenset({"revenue_invoiced"}))
    _pass_step12(few_kpis)
    _settle(few_kpis)
    assert _tasks(few_kpis) == []
    step = _step(few_kpis)
    assert step["status"] == "escalated" and step["attempt"] == 1
    assert "can't fill the key numbers" in [c for c in _gate_checks(few_kpis) if c["check_id"] == "V-03"][0]["note"]


# --- with a browser (pg.render.pageshot replaced by a stand-in that writes real PNGs) ----------------------------

def _browser(monkeypatch, *, passed: bool = True) -> list:
    """This server can draw: pageshot.why_not says so and draw() writes grey screenshots and a probe per view."""
    from PIL import Image

    from pg.render import pageshot

    calls = []

    def draw(files, out, views=None):
        calls.append((set(files), list(views) if views is not None else None, dict(files)))
        d = pageshot.Drawn()
        for w, t in views or [(w, t) for w in pageshot.WIDTHS for t in pageshot.THEMES]:
            png = pageshot.Path(out) / f"{w}-{t}.png"
            Image.new("RGB", (w, 2500), (240, 240, 240)).save(png)
            d.shots[(w, t)], d.colour_pixels[(w, t)] = png, 0
            d.probe[(w, t)] = {"done": True, "errors": [], "failed": [], "scroll_width": w, "inner_width": w,
                               "charts": 1, "empty_charts": 0, "periods": []}
            d.self_test[(w, t)] = {"passed": passed, "failures": [] if passed else [{"rule": "DATA-02"}]}
        return d

    monkeypatch.setattr(pageshot, "why_not", lambda: None)
    monkeypatch.setattr(pageshot, "draw", draw)
    return calls


def test_with_a_browser_the_check_gets_screenshots_and_the_gate_checks_the_drawn_page(job, monkeypatch):
    """04 step 12b, 09 §5: route page_image. The separate check is served desktop and phone screenshots of the page
    files code made (cut into parts), with the question, its parts and the findings as text; never the composer's
    basis and never the text view. The gate draws the files it stores and records O5 and O7 as passed."""
    from services.orchestrator.routes import tester_routes

    calls = _browser(monkeypatch)
    t = _through_compose(job)
    assert t["required"] == tester_routes("12b")["route_required"] and t["forbidden"] == ["records_of"]
    routes, served = _served(t["slices"])
    assert routes[0] == "rendered_text" and set(routes[1:]) == {"page_image"}
    assert len(routes) == 1 + 2 + 2                                  # 2500 px tall: two parts each, desktop and phone
    assert "image 1: desktop, 1440 wide, light, part 1 of 2" in served
    assert "image 4: phone, 390 wide, light, part 2 of 2" in served
    assert "Screenshots were NOT taken" not in served and "The page, top to bottom" not in served
    assert "The findings list" in served and COMPOSER_CANARY not in served and "basis" not in served
    assert calls[0][:2] == ({"data.json", "provenance.json", "spec.json"}, [(1440, "light"), (390, "light")])
    from services.orchestrator.dashboard_step import page_strings
    seen = page_strings(calls[0][2])                                 # 02 §14.2, D147: the tester's copy has aliases
    assert "Gate test client" not in seen and "The client" in seen

    _accept(job, t["id"], _tester_payload())
    _settle(job)
    assert _step(job)["status"] == "passed"
    checks = {c["check_id"]: c for c in _gate_checks(job)}
    assert checks["screenshots"]["pass"] is True and checks["screenshots"]["note"].startswith("O5")
    assert checks["self_test_in_browser"]["pass"] is True and not checks["screenshots"].get("not_run")
    assert calls[-1][1] is None                                      # the gate draws every width and theme
    assert "Gate test client" in page_strings(calls[-1][2])          # the client's own page keeps its name


# --- with a real browser (Chromium and the built bundle; CI job dashboard-browser, owner D1a 2026-12-02) -----------

REQUIRE = os.environ.get("PG_REQUIRE_DOC_TOOLS") == "1"


def _real_browser() -> None:
    """Skips without Chromium and a built bundle; fails instead under PG_REQUIRE_DOC_TOOLS=1 (CI)."""
    from pg.render import pageshot

    why = pageshot.why_not()
    if why:
        if REQUIRE:
            pytest.fail(why)
        pytest.skip(why)


def test_with_a_real_browser_12b_opens_without_the_job_setting(pre):
    """The browser-present twin of test_12b_waits_for_real_screenshots_unless_the_job_says_otherwise: where this
    server can take screenshots, 12b posts its compose task with no job setting to let it go without them."""
    _real_browser()
    _sql("UPDATE jobs SET settings_snapshot = settings_snapshot - 'dashboard_needs_browser_checks' WHERE id = %s",
         (pre.job_id,))
    _pass_step12(pre)
    _settle(pre)
    assert [t["kind"] for t in _tasks(pre)] == ["compose_dashboard"]
    assert "needs screenshots" not in (_step(pre)["note"] or "")


def test_with_a_real_browser_the_check_is_served_screenshots_of_the_drawn_page(job):
    """The browser-present twin of test_the_check_reads_the_built_page_and_the_gate_passes: route page_image. The
    separate check gets the findings as text and screenshots of the page drawn in Chromium, never the text view."""
    from services.orchestrator.routes import tester_routes

    _real_browser()
    t = _through_compose(job)
    assert t["required"] == tester_routes("12b")["route_required"] and t["forbidden"] == ["records_of"]
    routes, served = _served(t["slices"])
    assert routes[0] == "rendered_text" and len(routes) > 1 and set(routes[1:]) == {"page_image"}
    assert "image 1: desktop, 1440 wide, light, part 1 of" in served
    assert any("phone, 390 wide, light" in line for line in served.splitlines())
    assert "Screenshots were NOT taken" not in served and "The page, top to bottom" not in served
    assert "The findings list" in served and COMPOSER_CANARY not in served


def _cash_world(closing: str) -> Iterator:
    """The usual world plus the four money-basics figures of the main period in the locked model (fixture EFM):
    opening 100 + money in 1,200 - money out 1,000 = closing 300 when they tie."""
    doc = _doc()
    doc["metrics"] += [mb.proven("opening_cash", Q, "100.000000"), mb.proven("money_in", Q, "1200.000000"),
                       mb.proven("money_out", Q, "1000.000000"), mb.proven("closing_cash", Q, closing)]
    for w in _world(doc):
        _pass_step12(w)
        _settle(w)
        yield w


@pytest.fixture()
def cash_ties(database, storage_dir, registry12b) -> Iterator:  # noqa: F811
    yield from _cash_world("300.000000")


@pytest.fixture()
def cash_planted_mismatch(database, storage_dir, registry12b) -> Iterator:  # noqa: F811
    yield from _cash_world("350.000000")                # planted: 100 + 1,200 - 1,000 is 300, not 350


def test_at_7_3_a_total_mismatch_planted_in_the_locked_model_fails_the_dashboard_build(cash_planted_mismatch):
    """AT-7.3 (R-098): the mismatch is in the fixture EFM, not in data.json; code's own self-test on the built
    dashboard refuses it (SELF-12, 04 §19.4) before any page file is made, and no dashboard version is kept."""
    w = cash_planted_mismatch
    with pytest.raises(TivorError) as err:
        _compose(w, _open_task(w, "compose_dashboard"), layout())
    assert "SELF-12" in str(err.value) and "opening + money in" in str(err.value)
    assert _sql("SELECT count(*) FROM dashboard_specs WHERE job_id = %s", (w.job_id,))[0][0] == 0


def test_at_7_3_control_the_same_figures_that_tie_build(cash_ties):
    """The control for the test above: the same world with a closing balance that ties builds, and its money basics
    are shown (so the refusal above comes from the planted figure alone)."""
    w = cash_ties
    _compose(w, _open_task(w, "compose_dashboard"), layout())
    assert ("draft",) in _sql("SELECT status FROM dashboard_specs WHERE job_id = %s", (w.job_id,))


def test_with_a_browser_a_failed_self_test_on_the_drawn_page_fails_the_gate(job, monkeypatch):
    """Negative: the drawn page's own self-test fails (DATA-02); the gate fails and the draft is rejected."""
    _browser(monkeypatch, passed=False)
    t = _through_compose(job)
    _accept(job, t["id"], _tester_payload())
    _settle(job)
    checks = {c["check_id"]: c for c in _gate_checks(job)}
    assert checks["self_test_in_browser"]["pass"] is False and "DATA-02" in checks["self_test_in_browser"]["note"]
    assert ("rejected",) in _sql("SELECT status FROM dashboard_specs WHERE job_id = %s", (job.job_id,))
