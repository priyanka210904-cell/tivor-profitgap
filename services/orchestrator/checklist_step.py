"""Step 0 Client checklist as a StepDef (04 §3 step 0, gate G0). Not on the clock; runs before the files arrive.

    files already attached          -> skipped, skip_reason `files_attached` (04 step 0 "When it runs")
    the client has no sources yet   -> blocked: the checklist is built from the client's systems and accounts
    otherwise:
      worker  `checklist_email` (light): writes the email around two blocks code inserts, plus one line per source
              naming both versions; it sees the checklist rows (no client names, no account numbers)
      tester  `checklist_test` (standard), a fresh session, posted only after the draft passes code's checks: the
              rendered email (route rendered_text) and the system-to-exports table (route checklist)
      gate    code's checks (pg.checklist.build.gate_problems: both blocks once, a line per source naming both
              versions, the sentence word for word, no client name in AI text; the numeral scan ran at submit)
              and every checklist item of the tester `ok` with no blocking finding
Outputs: jobs/<job>/checklist/checklist.json and email.json, a DRAFT a person sends (the server sends nothing).
"""

from __future__ import annotations

import json

from pg.checklist.build import checklist_rows, exports_table_text, gate_problems, render, rows_for_ai
from pg.storage import put_bytes
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.routes import tester_routes

EMAIL = dict(kind="checklist_email", role_class="worker", prompt_id="checklist_email", prompt_version="v1",
             schema_id="correspondence", schema_version="v1", priority=300)
TEST = dict(kind="checklist_test", role_class="tester", prompt_id="checklist_test", prompt_version="v2",
            schema_id="test_findings", schema_version="v1", priority=300)


def sources(conn, job_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT s.id::text, s.kind, s.system FROM client_sources s JOIN jobs j ON j.client_id = s.client_id
           WHERE j.id = %s AND s.retired_at IS NULL ORDER BY s.added_at, s.id""", (job_id,)).fetchall()
    return [{"id": r[0], "kind": r[1], "system": r[2]} for r in rows]


def labels(conn, job_id: str) -> dict[str, str]:
    """The client's own names for its sources, decrypted for code's record list only (never served to an AI)."""
    from pg.crypto.envelope import COLUMN_VERSION, decrypt_value
    from pg.crypto.keys import client_dek

    out = {}
    rows = conn.execute(
        """SELECT s.id::text, s.client_id::text, s.label_enc FROM client_sources s JOIN jobs j ON j.client_id = s.client_id
           WHERE j.id = %s AND s.retired_at IS NULL AND s.label_enc IS NOT NULL""", (job_id,)).fetchall()
    for sid, client_id, blob in rows:
        blob = bytes(blob)
        if blob.startswith(COLUMN_VERSION):
            dek, _ = client_dek(conn, client_id, create=False)
            out[sid] = decrypt_value(dek, blob, table="client_sources", column="label_enc", row_id=sid).decode("utf-8")
        else:
            out[sid] = blob.decode("utf-8", "replace")
    return out


def _has_files(conn, job_id: str) -> bool:
    return conn.execute("SELECT 1 FROM files WHERE job_id = %s LIMIT 1", (job_id,)).fetchone() is not None


def pack_extra(conn, job_id: str, rows: list[dict]) -> list[str]:
    """The client's industry pack's required records that no source gives (11 §5.5), as code-written lines."""
    from pg.checklist.build import industry_lines
    from pg.prescribe.dashboard_spec import load_pack, pack_ids

    row = conn.execute("""SELECT c.dashboard_pack FROM jobs j JOIN clients c ON c.id = j.client_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    pid = row[0] if row and row[0] in pack_ids() else "generic"
    return industry_lines(load_pack(pid)[0], rows)


class ChecklistStep:
    key = "0"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        conn, job_id = ctx.conn, ctx.job["id"]
        if _has_files(conn, job_id):
            return []
        src = sources(conn, job_id)
        if not src:
            return []
        rows_slice = add_slice(conn, job_id=job_id, kind="checklist_rows", route="checklist",
                               content=rows_for_ai(checklist_rows(src)))
        return [dict(input_slice_ids=[rows_slice], independence_group=f"{job_id}/checklist", **EMAIL)]

    def followups(self, ctx: StepCtx) -> list[dict]:
        conn, job_id = ctx.conn, ctx.job["id"]
        by_kind = {t["kind"]: t for t in ctx.tasks}
        if "checklist_test" in by_kind or "checklist_email" not in by_kind:
            return []
        draft = accepted_payload(conn, by_kind["checklist_email"]["id"])
        if draft is None:
            return []
        rows, names = checklist_rows(sources(conn, job_id)), labels(conn, job_id)
        if gate_problems(draft, rows, names):
            return []                                         # the gate fails this try; no tester is spent on it
        email = render(draft, rows, names, pack_extra(conn, job_id, rows))
        inputs = [add_slice(conn, job_id=job_id, kind="rendered_text", route="rendered_text",
                            content=f"Subject: {email['subject']}\n\n{email['body']}"),
                  add_slice(conn, job_id=job_id, kind="checklist_rows", route="checklist", content=exports_table_text())]
        return [dict(input_slice_ids=inputs, independence_group=f"{job_id}/checklist",
                     differ_session_from=[by_kind["checklist_email"]["id"]],
                     prefer_other_person_from=[by_kind["checklist_email"]["id"]], **tester_routes("0"), **TEST)]

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        if _has_files(conn, job_id):
            return GateResult.skipped("files_attached")
        src = sources(conn, job_id)
        if not src:
            return GateResult.blocked("the checklist is built from the client's systems and bank accounts; add them "
                                      "to the client first")
        by_kind = {t["kind"]: t for t in ctx.tasks}
        draft = accepted_payload(conn, by_kind["checklist_email"]["id"]) if "checklist_email" in by_kind else None
        if draft is None:
            return GateResult.failed([{"check_id": "email_draft", "pass": False, "note": "no accepted email draft"}])
        rows, names = checklist_rows(src), labels(conn, job_id)
        problems = gate_problems(draft, rows, names)
        if problems:
            return GateResult.failed([{"check_id": "email_rules", "pass": False, "note": p} for p in problems])
        findings = accepted_payload(conn, by_kind["checklist_test"]["id"]) if "checklist_test" in by_kind else None
        if findings is None:
            return GateResult.failed([{"check_id": "checklist_test", "pass": False, "note": "no accepted check"}])
        bad = [k for k, v in findings["checklist"].items() if v.get("verdict") == "problem"]
        blocking = [f for f in findings.get("findings", []) if f.get("severity") == "blocking"]
        if bad or blocking:
            return GateResult.failed(
                [{"check_id": f"checklist:{k}", "pass": False, "note": findings["checklist"][k].get("note", "")}
                 for k in bad] + [{"check_id": f"finding:{f.get('kind')}", "pass": False, "note": f.get("text", "")}
                                  for f in blocking])
        email = render(draft, rows, names, pack_extra(conn, job_id, rows))
        put_bytes(f"jobs/{job_id}/checklist/checklist.json", json.dumps(
            [{k: r[k] for k in ("system_id", "kind", "system", "record", "say_1", "say_2", "two_versions")}
             for r in rows], sort_keys=True, indent=1).encode())
        put_bytes(f"jobs/{job_id}/checklist/email.json", json.dumps(email, sort_keys=True, indent=1).encode())
        return GateResult.passed([
            {"check_id": "every_source_has_a_line", "pass": True, "note": f"{len(rows)} source(s), each with a line"},
            {"check_id": "two_versions", "pass": True,
             "note": f"{sum(r['two_versions'] for r in rows)} line(s) ask for two versions of the same records"},
            {"check_id": "best_practice_sentence", "pass": True, "note": "the sentence is in the email word for word"},
            {"check_id": "checked", "pass": True, "note": "a separate check agreed on every item"},
            {"check_id": "draft_ready", "pass": True, "evidence_key": f"jobs/{job_id}/checklist/email.json",
             "note": "the email is a draft: a person sends it"},
        ])
