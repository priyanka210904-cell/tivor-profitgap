"""Step 11 (Attack, red team) in the job engine on the Postgres world (04 Step 11, §13; CLAUDE.md W1-W4, W13, D-43).

Step 10 passes for the job's current locked version (blind analysis + analysis accepted), then step 11:
both attackers are posted in fresh sessions on the claims_package route (different from the analysts), the
package carries nothing of the analyst's private fields (canary), an attack with a blocking issue keeps G11 shut
and sends the issue to the analyst, a fix that code verifies closes it (fixed_verified, by code), a judgment issue
waits for a person (pg_issue_judge), no AI submission ever closes an issue, and G11 passes on a clean round.

Submissions are checked by pg.attack.submit.handle_attack / handle_reply (the owner handlers of pg_submit_attack
and pg_submit_reply) and then recorded the way the submit pipeline records them. Needs DATABASE_URL. Synthetic
data only.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from types import SimpleNamespace

import psycopg
import pytest

from pg.attack import k1
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from tests.analysis import step10_world as sw
from tests.analysis.conftest import remove_world, storage_dir  # noqa: F401  (fixture)

CANARY = "ZEBRA-CANARY-7731"


def _defs() -> dict:
    from services.orchestrator.attack_step import AttackStep      # registered by the lead in steps_registry.py
    return {"10": AnalyseStep(), "11": AttackStep()}


@pytest.fixture()
def step10_registry(tmp_path, monkeypatch):
    """The real registry (Task G3): an approved copy of registry/metrics.yaml with a drift check."""
    from tests.registry_copy import use_real_registry

    return use_real_registry(tmp_path, monkeypatch)


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _settle(w) -> None:
    defs = _defs()
    for _ in range(12):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, defs):
                return
    raise AssertionError("the engine kept changing the job")


def _tasks(w, step_no: int | None = None) -> list[dict]:
    rows = _sql("""SELECT id::text, kind, status::text, role_class, route_required::text[], route_forbidden::text[],
                          differ_session_from::text[], prefer_other_person_from::text[], input_slice_ids::text[],
                          schema_id || '.' || schema_version, step_no, efm_version
                   FROM tasks WHERE job_id = %s ORDER BY created_at, id""", (w.job_id,))
    keys = ("id", "kind", "status", "role", "required", "forbidden", "differ", "prefer", "slices", "schema", "step",
            "v")
    out = [dict(zip(keys, r)) for r in rows]
    return [t for t in out if step_no is None or t["step"] == step_no]


def _step(w, no: int) -> str:
    return _sql("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = %s AND sub_step IS NULL
                     AND file_id IS NULL AND area_key IS NULL""", (w.job_id, no))[0][0]


def _accept(w, task_id: str, payload: dict, verdict: str = "accepted") -> None:
    with connect() as conn:
        sw.accept(conn, task_id, payload, w.owner_id, verdict)


def _analysis_with_canary() -> dict:
    a = sw.good_analysis()
    a["basis"] = f"My private reasoning {CANARY}."
    a["notes"] = {"text": f"private note {CANARY}"}
    a["hypotheses"].append(f"Private hypothesis {CANARY}.")
    a["tree"][0]["text"] = f"Root {CANARY}"
    return a


def _job_world(analysis: dict, before_analysis=None) -> Iterator:
    with connect() as conn:
        w = sw.make_world(conn)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        engine.start_job(conn, w.job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                          AND (step_no < 10 AND step_no <> 9)""", (w.job_id,))   # steps 0-8a done (8a: Match review)
    if before_analysis:
        before_analysis(w)
    _settle(w)
    blind = _tasks(w, 10)[0]
    _accept(w, blind["id"], sw.good_breadth())
    _settle(w)
    analyse = [t for t in _tasks(w, 10) if t["kind"] == "analyse"][0]
    _accept(w, analyse["id"], analysis)
    _settle(w)
    yield w
    with connect() as conn:
        j = (w.job_id,)
        conn.execute("""DELETE FROM recommendation_evidence WHERE rec_id IN
                        (SELECT id FROM recommendations WHERE job_id = %s)""", j)
        conn.execute("DELETE FROM recommendations WHERE job_id = %s", j)
        conn.execute("DELETE FROM issues WHERE job_id = %s", j)
        conn.execute("DELETE FROM verify_queries WHERE job_id = %s", j)
        people = ([w.owner_id, w.reviewer_id],)            # rows a test that prepares over MCP leaves behind
        conn.execute("DELETE FROM intents WHERE client_id = %s OR user_id = ANY(%s::uuid[])", (w.client_id, *people))
        for table in ("idempotency_keys", "presence", "ai_connections"):
            conn.execute(f"DELETE FROM {table} WHERE user_id = ANY(%s::uuid[])", people)
        remove_world(conn, w)


@pytest.fixture()
def job(database, storage_dir, step10_registry) -> Iterator:  # noqa: F811
    yield from _job_world(_analysis_with_canary())


# --- a job whose sales registers are frozen (J-2026-F221E9: no quantity, unit or rate in any record) ---------------

QTY_CLAIM = {"finding_id": "F5", "claim_template_with_placeholders": "The sales registers carry no quantity.",
             "cites": ["schema:sales_register.qty"], "tag": "VERIFIED"}


def _frozen_sales(data_dir, w, *, one_qty: bool) -> None:
    """A locked fact store (step6/fact_store/v1) with one sales_register file of three frozen records whose invoice
    lines are empty, as some export registers are; with one_qty, one record has one line with a quantity."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from pg.freeze.store import SCHEMAS, _row

    file_id = _sql("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256,
                                         size_bytes, period_from, period_to, original_ext, status, via,
                                         kind_detected)
                      VALUES (%s, %s, 'export', 'xlsx', %s, %s, 1, '2024-01-01', '2024-03-31', '.xlsx', 'checked',
                              'web', 'sales_register')
                      RETURNING id::text""",
                   (w.job_id, w.client_id, b"synthetic register", hashlib.sha256(w.job_id.encode()).digest()))[0][0]
    recs = []
    for n in range(3):
        lines = [{"qty": "5", "unit": None, "rate": None, "value": None, "description": None}] \
            if (one_qty and n == 1) else None
        recs.append(_row({"record_id": f"R-{n:04d}", "seq": n, "locator": {"kind": "xlsx", "line": n + 2},
                          "printed": {"invoice_no": f"INV-{n}", "amount": "100.00", "description": ""},
                          "invoice_no": f"INV-{n}", "date": "2023-05-01", "customer": "{{p:c1}}",
                          "amount": "100.00", "units_from_text": None if n else "  ", "lines": lines},
                         file_id, "sales_register", "INR"))
    store = data_dir / "jobs" / w.job_code / "step6" / "fact_store" / "v1"
    (store / "records").mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(recs, schema=SCHEMAS["sales_register"]),
                   store / "records" / f"{file_id}.parquet")
    (store / "manifest.json").write_text(json.dumps({"files": [{"file_id": file_id, "doc_type": "sales_register"}]}),
                                         encoding="utf-8")


def _sales_world(tmp_path, monkeypatch, one_qty: bool) -> Iterator:
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path / "data"))
    analysis = _analysis_with_canary()
    analysis["findings"].append(QTY_CLAIM)
    yield from _job_world(analysis, lambda w: _frozen_sales(tmp_path / "data", w, one_qty=one_qty))


@pytest.fixture()
def sales_job(database, storage_dir, step10_registry, tmp_path, monkeypatch) -> Iterator:  # noqa: F811
    yield from _sales_world(tmp_path, monkeypatch, one_qty=False)


@pytest.fixture()
def sales_job_with_qty(database, storage_dir, step10_registry, tmp_path, monkeypatch) -> Iterator:  # noqa: F811
    yield from _sales_world(tmp_path, monkeypatch, one_qty=True)


# --- helpers: the attackers' and the analyst's submissions ------------------------------------------------------

def _open(w, kind: str) -> dict:
    hits = [t for t in _tasks(w, 11) if t["kind"] == kind and t["status"] == "queued"]
    assert len(hits) == 1, f"expected one queued {kind}, got {[(t['kind'], t['status']) for t in _tasks(w, 11)]}"
    return hits[0]


def _package(w, round_no: int) -> dict:
    from pg.attack import package
    from pg.attack.pgjob import PgJob

    with connect() as conn:
        return package.load(PgJob(conn, w.job_id), round_no)


def _vq(w, task_id: str, n: int = 1) -> str:
    """A stored pg_verify query of that task (what pg.efm.verify.run_query writes)."""
    qid = f"VQ-{task_id}-{n:04d}"
    rows = json.dumps([{"synthetic": "row"}]).encode()
    with connect() as conn:
        conn.execute("""INSERT INTO verify_queries (id, job_id, client_id, task_id, mode, fn, args, result_r2_key,
                                                    result_sha256, efm_sha256)
                        VALUES (%s, %s, %s, %s, 'normal', 'recompute',
                                '{"metric_id":"revenue_invoiced","period_id":"FY2023"}'::jsonb, 'verify/none', %s,
                                %s)""",
                     (qid, w.job_id, w.client_id, task_id, hashlib.sha256(rows).digest(), bytes.fromhex(w.sha)))
    return qid


def _attack(w, task: dict, pkg: dict, *, issues=(), unsupported=(), confirmations=None) -> dict:
    q = _vq(w, task["id"]) if task["kind"] == "attack_claims" else None
    issues = [dict(i, query_ids=[q] if (q and i["kind"] == "evidence") else []) for i in issues]
    out = {"issues": issues,
           "absence_checks": [{"claim_id": a["claim_id"], "ref": a["ref"], "true_per_files": "yes"}
                              for a in pkg["absence_claims"]],
           "recommendation_checks": [{"rec_id": r["rec_id"], "follows_evidence": "yes", "strongest_chosen": "yes",
                                      "counter_evidence_considered": "yes", "options_neutral": "yes"}
                                     for r in pkg["recommendations"]],
           "k1_checks": [{"pattern": p, "result": "clear"} for p in k1.IDS],
           "basis": "The claims package and pg_verify.", "model_self_report": "test-model", "canaries_seen": []}
    if task["kind"] == "attack_claims":
        out["checks"] = [{"claim_id": c["claim_id"], "supported": "no" if c["claim_id"] in unsupported else "yes",
                          "query_ids": [q]} for c in pkg["claims"]]
    if confirmations is not None:
        out["confirmations"] = confirmations
    return out


def _submit(w, task: dict, payload: dict, handler: str = "handle_attack") -> None:
    """The owner handler, then the pipeline's record: accepted when it returns, rejected when it raises."""
    from pg.attack import submit

    try:
        with connect() as conn:
            getattr(submit, handler)(conn, {"id": task["id"]}, payload)
    except TivorError:
        _accept(w, task["id"], payload, "rejected")
        raise
    _accept(w, task["id"], payload)


def _issues(w) -> list[dict]:
    rows = _sql("""SELECT id::text, severity, kind, finding_kind, status, closed_by_code, closed_by_user::text, round,
                          convert_from(text_enc, 'UTF8') FROM issues WHERE job_id = %s ORDER BY round, id""",
                (w.job_id,))
    keys = ("id", "severity", "kind", "finding_kind", "status", "by_code", "by_user", "round", "text")
    return [dict(zip(keys, r)) for r in rows]


def _g11(w) -> dict:
    from services.orchestrator.attack_step import g11

    with connect() as conn:
        return g11(conn, w.job_id)


BLOCKER = {"issue_id": "I-1", "severity": "blocker", "kind": "evidence", "finding_kind": "direction",
           "claim_id": "F1", "text": "The direction word is not supported by the figures served."}


def _round1_with_blocker(w) -> None:
    pkg = _package(w, 1)
    story, claims = _open(w, "attack_story"), _open(w, "attack_claims")
    _submit(w, story, _attack(w, story, pkg))
    _submit(w, claims, _attack(w, claims, pkg, issues=[BLOCKER], unsupported=["F1"]))
    _settle(w)


# --- the tests ------------------------------------------------------------------------------------------------------

def test_both_attackers_are_posted_after_step10_in_fresh_sessions_on_the_claims_route(job):
    assert _step(job, 10) == "passed"
    analysts = [t["id"] for t in _tasks(job, 10)]
    attack = _tasks(job, 11)
    assert sorted((t["kind"], t["status"], t["role"], t["schema"], t["v"]) for t in attack) == [
        ("attack_claims", "queued", "tester", "redteam_claims.v3", 1),
        ("attack_story", "queued", "tester", "redteam.v3", 1)]
    for t in attack:
        assert set(analysts) <= set(t["differ"]) and set(analysts) <= set(t["prefer"])   # sessions != both analysts
        assert "claims_package" in t["required"] and t["forbidden"] == ["records_of"]
    claims = [t for t in attack if t["kind"] == "attack_claims"][0]
    assert set(claims["required"]) == {"claims_package", "verify_api"}
    assert _step(job, 11) == "waiting_ai"
    assert _g11(job)["passed"] is False


def test_the_claims_package_never_carries_the_analysts_private_fields(job):
    from services.orchestrator.queue.slices import read_slice

    texts = []
    with connect() as conn:
        for t in _tasks(job, 11):
            for sid in t["slices"]:
                meta, content = read_slice(conn, sid)
                assert meta["route"] in ("claims_package", "verify_api")
                texts.append(content if isinstance(content, str) else content.decode("utf-8"))
    served = "\n".join(texts)
    assert CANARY not in served
    assert "My private reasoning" not in served and "hypotheses" not in served
    assert '"claim_id": "F1"' in served or '"claim_id":"F1"' in served           # the claims themselves are there
    pkg = _package(job, 1)
    assert CANARY not in json.dumps(pkg) and {"basis", "notes", "tree", "hypotheses"}.isdisjoint(pkg)


def test_a_blocking_issue_keeps_g11_shut_and_goes_to_the_analyst_in_a_fresh_session(job):
    _round1_with_blocker(job)
    rows = _issues(job)
    assert [(i["severity"], i["kind"], i["finding_kind"], i["status"], i["round"]) for i in rows] == [
        ("blocker", "evidence", "direction", "open", 1)]
    gate = _g11(job)
    assert gate["passed"] is False and any("blocker" in p for p in gate["problems"])
    assert _step(job, 11) != "passed"
    reply = _open(job, "analyst_reply")
    assert reply["role"] == "worker" and reply["schema"] == "analyst_respond.v2"
    attackers = [t["id"] for t in _tasks(job, 11) if t["kind"].startswith("attack_")]
    assert set(attackers) <= set(reply["differ"])
    from services.orchestrator.queue.slices import read_slice
    with connect() as conn:
        served = "".join(read_slice(conn, s)[1] for s in reply["slices"])
    assert "ISS-1-C-1" in served and CANARY not in served


def test_a_fix_that_code_verifies_closes_the_issue_and_g11_then_passes(job):
    _round1_with_blocker(job)
    reply = _open(job, "analyst_reply")
    fixed = {"finding_id": "F1", "claim_template_with_placeholders":
             "Sales went from {{m:revenue_invoiced@FY2022}} to {{m:revenue_invoiced@FY2023}}.",
             "cites": ["m:revenue_invoiced@FY2022", "m:revenue_invoiced@FY2023"], "tag": "VERIFIED"}
    _submit(job, reply, {"replies": [{"issue_id": "ISS-1-C-1", "action": "fix", "evidence_ids": [],
                                      "revised_finding": fixed, "revised_recommendation": None,
                                      "text": "The sentence now says only what the figures show.",
                                      "recommendation": None}],
                         "basis": "The issue ledger.", "model_self_report": "test-model", "canaries_seen": []},
            "handle_reply")
    assert [i["status"] for i in _issues(job)] == ["replied"]          # an AI reply never closes it
    _settle(job)
    pkg2 = _package(job, 2)
    assert [i["id"] for i in pkg2["open_issues"]] == ["ISS-1-C-1"]
    assert "Sales went from" in json.dumps(pkg2)                         # the revised block, rendered by code
    conf = [{"issue_id": "ISS-1-C-1", "fixed": "yes"}]
    story, claims = _open(job, "attack_story"), _open(job, "attack_claims")
    _submit(job, story, _attack(job, story, pkg2, confirmations=conf))
    _submit(job, claims, _attack(job, claims, pkg2, confirmations=conf))
    _settle(job)
    rows = _issues(job)
    assert [(i["status"], i["by_code"], i["by_user"]) for i in rows] == [("fixed_verified", True, None)]
    assert _g11(job)["passed"] is True
    assert _step(job, 11) == "passed"


def test_no_submission_can_close_an_issue(job):
    _round1_with_blocker(job)
    reply = _open(job, "analyst_reply")
    q = _vq(job, reply["id"])
    _submit(job, reply, {"replies": [{"issue_id": "ISS-1-C-1", "action": "evidence", "evidence_ids": [q],
                                      "revised_finding": None, "revised_recommendation": None,
                                      "text": "The query shows the claim holds.", "recommendation": None}],
                         "basis": "The issue ledger.", "model_self_report": "test-model", "canaries_seen": []},
            "handle_reply")
    assert [i["status"] for i in _issues(job)] == ["replied"]
    _settle(job)
    conf = [{"issue_id": "ISS-1-C-1", "fixed": "yes"}]
    pkg2 = _package(job, 2)
    story, claims = _open(job, "attack_story"), _open(job, "attack_claims")
    _submit(job, story, _attack(job, story, pkg2, confirmations=conf))
    _submit(job, claims, _attack(job, claims, pkg2, confirmations=conf))
    _settle(job)
    # both attackers said "fixed", but that only triggers code's re-check; the query cannot be re-run here, so the
    # issue is open again, never closed by an AI
    rows = _issues(job)
    assert [(i["status"], i["by_code"], i["by_user"]) for i in rows] == [("open", False, None)]
    assert _step(job, 11) != "passed"
    # and the table itself refuses a closed status without code or a named person (D-43)
    with pytest.raises(psycopg.errors.CheckViolation), connect() as conn:
        conn.execute("UPDATE issues SET status = 'fixed_verified' WHERE id = %s", (rows[0]["id"],))


def test_a_reply_cannot_judge_and_a_stale_or_wrong_task_is_refused(job):
    pkg = _package(job, 1)
    story = _open(job, "attack_story")
    with pytest.raises(TivorError):                                       # an attacker task is not a reply
        _submit(job, story, {"replies": [], "basis": "x", "model_self_report": "m", "canaries_seen": []},
                "handle_reply")
    bad = _attack(job, story, pkg)
    bad["k1_checks"] = bad["k1_checks"][:-1]                              # K-1: all 12 patterns, each once
    claims = _open(job, "attack_claims")
    with pytest.raises(TivorError) as err:
        _submit(job, claims, _attack(job, claims, pkg) | {"k1_checks": bad["k1_checks"]})
    assert "K1-12" in json.dumps(err.value.details)
    assert _issues(job) == []


def _replied_judgment_issue(job) -> list[dict]:
    """Round 1 raises one judgment issue and the analyst replies "a judgment call": it waits for a person."""
    pkg = _package(job, 1)
    story, claims = _open(job, "attack_story"), _open(job, "attack_claims")
    judgment = {"issue_id": "I-1", "severity": "major", "kind": "judgment", "finding_kind": "alternative_cause_missing",
                "claim_id": "F1", "text": "Another cause of the change in sales is not considered."}
    _submit(job, story, _attack(job, story, pkg, issues=[judgment]))
    _submit(job, claims, _attack(job, claims, pkg))
    _settle(job)
    reply = _open(job, "analyst_reply")
    rec = {"recommended_option_key": "uphold", "strength": "moderate",
           "reasoning_tpl": "The sales figures come from the bank records of both years.",
           "evidence": [{"kind": "metric", "ref": "revenue_invoiced@FY2023"}],
           "counter_evidence_tpl": "A price change could explain part of the change.",
           "would_change_if_tpl": "A price list showing a rise."}
    _submit(job, reply, {"replies": [{"issue_id": "ISS-1-S-1", "action": "judgment", "evidence_ids": [],
                                      "revised_finding": None, "revised_recommendation": None,
                                      "text": "This is a judgment call.", "recommendation": rec}],
                         "basis": "The issue ledger.", "model_self_report": "test-model", "canaries_seen": []},
            "handle_reply")
    _settle(job)
    rows = _issues(job)
    assert [(i["kind"], i["status"]) for i in rows] == [("judgment", "replied")]
    assert _step(job, 11) == "waiting_person"                            # never passes on its own
    shown = _sql("""SELECT option_id, status FROM recommendations WHERE subject_type = 'issue' AND subject_id = %s""",
                 (rows[0]["id"],))
    assert shown == [("uphold", "shown")]                                 # W13: code confirmed the proof first
    return rows


def test_a_judgment_issue_waits_for_a_person_then_g11_passes(job):
    rows = _replied_judgment_issue(job)
    from services.mcp.tools.pipeline_decisions import _issue_apply       # what pg_issue_judge commits
    me = SimpleNamespace(user_id=job.owner_id, roles=["analyst"])
    with connect() as conn:
        _issue_apply(conn, me, {"job_id": job.job_id, "issue_id": rows[0]["id"], "decision": "uphold_with_caveat",
                                "reason": "The owner confirmed prices rose."}, "web")
    _settle(job)
    rows = _issues(job)
    assert [(i["status"], i["by_user"]) for i in rows] == [("judged", job.owner_id)]
    assert _g11(job)["passed"] is True
    assert _step(job, 11) == "passed"


def test_the_model_cannot_judge_an_issue_by_calling_the_commit_itself(job, mcp_url):
    """AT-6.6 / W4: a real, open judgment issue; the model prepares a genuine judgement (no person confirms) and then
    calls the pg_issue_judge commit itself with the real intent id. It is refused, with no nonce and with a guessed
    one, and the issue stays open: only the person's own confirmation (form or panel) can close it."""
    from services.mcp.dev_tokens import mint_dev_token
    from tests.conftest import session_call

    rows = _replied_judgment_issue(job)
    email = _sql("SELECT email FROM users WHERE id = %s", (job.owner_id,))[0][0]

    def call(name: str, args: dict):
        return session_call(mcp_url, lambda s: s.call_tool(name, args), mint_dev_token(email, "claude-code-dev"))

    prepared = call("pg_issue_judge_prepare", {"job_id": job.job_id, "issue_id": rows[0]["id"],
                                               "decision": "uphold", "reason": ""})
    assert not prepared.is_error, prepared.content[0].text if prepared.content else prepared
    out = prepared.structured_content
    assert out["status"] in ("pending", "not_confirmed") and "nonce" not in json.dumps(out)
    for args in ({"intent_id": out["intent_id"]}, {"intent_id": out["intent_id"], "nonce": "guess"},
                 {"intent_id": out["intent_id"], "nonce": out["intent_id"]}):
        r = call("pg_issue_judge", args)
        assert r.is_error and json.loads(r.content[0].text)["error"]["reason"] == "NONCE_MISSING", args
    assert [(i["status"], i["by_user"]) for i in _issues(job)] == [("replied", None)]
    assert _sql("""SELECT count(*) FROM human_decisions WHERE job_id = %s AND kind = 'judge_issue'""",
                (job.job_id,))[0][0] == 0
    _settle(job)
    assert _step(job, 11) == "waiting_person"


def test_g11_passes_on_a_clean_round(job):
    pkg = _package(job, 1)
    story, claims = _open(job, "attack_story"), _open(job, "attack_claims")
    _submit(job, story, _attack(job, story, pkg))
    _submit(job, claims, _attack(job, claims, pkg))
    _settle(job)
    assert _issues(job) == []
    assert _g11(job)["passed"] is True
    assert _step(job, 11) == "passed"
    checks = _sql("""SELECT g.passed, g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                     WHERE s.job_id = %s AND s.step_no = 11 ORDER BY g.decided_at DESC LIMIT 1""", (job.job_id,))
    assert checks[0][0] is True and {c["check_id"] for c in checks[0][1]} >= {"g11"}


# --- J-2026-F221E9 (2026-11-21): the record schema is what the locked records fill; no other task's query ids --------

def test_a_field_every_locked_record_leaves_empty_is_absent_at_step10_and_step11(sales_job):
    from pg.analysis import step10_data as D
    from services.orchestrator.analyse_step import record_schema_text

    with connect() as conn:
        schema = D.record_schema(conn, sales_job.job_id)
        text = record_schema_text(conn, sales_job.job_id)
    assert {"qty", "unit", "rate", "lines", "units_from_text"}.isdisjoint(schema["sales_register"])
    assert {"invoice_no", "date", "customer", "amount"} <= set(schema["sales_register"])
    assert schema["bank_statement"] == sorted(D.DOC_TYPE_FIELDS["bank_statement"] | D.COMMON_FIELDS | D.SIGN_ANY)
    assert "qty" not in next(ln for ln in text.splitlines() if ln.startswith("sales_register:"))
    for fld in ("qty", "unit", "rate"):                                    # step 10's check (AN-T07)
        assert D.schema_field_absent(schema, f"sales_register.{fld}") == (True, "")
    assert D.schema_field_absent(schema, "sales_register.amount")[0] is False
    pkg = _package(sales_job, 1)                                            # step 11: both attackers say true
    assert {"claim_id": "F5", "ref": "schema:sales_register.qty"} in pkg["absence_claims"]
    assert "qty" not in pkg["record_schema"]["sales_register"]
    story, claims = _open(sales_job, "attack_story"), _open(sales_job, "attack_claims")
    _submit(sales_job, story, _attack(sales_job, story, pkg))
    _submit(sales_job, claims, _attack(sales_job, claims, pkg))
    _settle(sales_job)
    assert _issues(sales_job) == []


def test_a_field_one_locked_record_fills_is_still_carried(sales_job_with_qty):
    from pg.analysis import step10_data as D

    with connect() as conn:
        schema = D.record_schema(conn, sales_job_with_qty.job_id)
    assert {"qty", "lines"} <= set(schema["sales_register"])
    assert "unit" not in schema["sales_register"] and "rate" not in schema["sales_register"]
    assert D.schema_field_absent(schema, "sales_register.qty")[0] is False
    pkg = _package(sales_job_with_qty, 1)
    story = _open(sales_job_with_qty, "attack_story")
    with pytest.raises(TivorError) as err:                                 # "true" is wrong here
        _submit(sales_job_with_qty, story, _attack(sales_job_with_qty, story, pkg))
    assert "ABSENCE_CHECK_WRONG F5 (schema:sales_register.qty)" in json.dumps(err.value.details)


def test_the_story_attacker_is_never_served_another_tasks_query_ids(job):
    from pg.attack import ledger, package
    from pg.attack.pgjob import PgJob
    from services.orchestrator.queue.slices import read_slice

    _round1_with_blocker(job)
    claims_q = _sql("""SELECT q.id FROM verify_queries q JOIN tasks t ON t.id = q.task_id
                       WHERE q.job_id = %s AND t.kind = 'attack_claims'""", (job.job_id,))[0][0]
    reply = _open(job, "analyst_reply")
    fixed = {"finding_id": "F1", "claim_template_with_placeholders":
             "Sales went from {{m:revenue_invoiced@FY2022}} to {{m:revenue_invoiced@FY2023}}.",
             "cites": ["m:revenue_invoiced@FY2022", "m:revenue_invoiced@FY2023"], "tag": "VERIFIED"}
    _submit(job, reply, {"replies": [{"issue_id": "ISS-1-C-1", "action": "fix", "evidence_ids": [],
                                      "revised_finding": fixed, "revised_recommendation": None,
                                      "text": "The sentence now says only what the figures show.",
                                      "recommendation": None}],
                         "basis": "The issue ledger.", "model_self_report": "test-model", "canaries_seen": []},
            "handle_reply")
    _settle(job)
    story = _open(job, "attack_story")
    with connect() as conn:
        served = [read_slice(conn, s)[1] for s in story["slices"]]
        via_inputs = json.dumps(ledger.inputs(PgJob(conn, job.job_id), "attack_story"))
    pkg2 = _package(job, 2)
    assert [i["id"] for i in pkg2["open_issues"]] == ["ISS-1-C-1"]         # the ledger is still carried
    for text in served + [via_inputs, json.dumps(pkg2)]:
        assert claims_q not in text and "VQ-" not in text
    with connect() as conn:                                                 # code's own re-check keeps the ids
        assert claims_q in json.dumps(ledger.issues(PgJob(conn, job.job_id)))
    # an id in issue text is not served either
    view = package.attacker_view({"open_issues": [{"id": "X", "text": f"see {claims_q}", "query_ids": [claims_q],
                                                   "reply": {"query_ids": [claims_q], "reply": "fix"}}]})
    assert claims_q not in json.dumps(view)
    # a cited id of another task is still refused (independence), with the way out in the message
    bad = _attack(job, story, pkg2, issues=[dict(BLOCKER)], confirmations=[{"issue_id": "ISS-1-C-1", "fixed": "yes"}])
    bad["issues"][0]["query_ids"] = [claims_q]
    with pytest.raises(TivorError) as err:
        _submit(job, story, bad)
    assert "run the query again with your own pg_verify call" in json.dumps(err.value.details)
