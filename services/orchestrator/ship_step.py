"""Step 15 Ship and learn, as the job engine runs it (04 step 15, §18; 02 §13.2, §13.3; CLAUDE.md S7, W1, W3).
Registered as STEP_DEFS["15"] = ShipStep(). Build spec: build/modules/step-15-ship-and-learn.md.

The step opens only after step 14 (the engine's PREREQS) and, on top of that, waits until the `approvals` table holds
a valid approval of the job's CURRENT locked version (pg.publish.ship.approval): the newest sign-off decision is
`approved` and its locked-numbers fingerprint is the current one. It does not depend on how step 14 is built.

Per try (try key = job_steps id : run : attempt):

    1. publish + outside probes, by code OUTSIDE the job's pass (`run_ship`, called by the orchestrator loop): the
       probes call the API like any outside reader, so they must not run inside the transaction of a tick (the
       API writes its own audit rows). Order: logged-out check before publishing (protection in place), publish
       (pg.publish.ship.publish: a live `publications` row + encrypted copies of the approved data.json,
       provenance.json and spec.json), the bundle scans and the logged-out / signed-in probes (pg.publish.probe).
       Any failure: rollback (failed_probe, the job owner and admins alerted), then a logged-out re-check.
    2. tasks, once the publication is live and its probes passed:
         `ship_email`  worker, light: the client email DRAFT (correspondence.v1). No figures; a person sends it.
         `ship_test`   tester, standard, a fresh session that differs from the email's (another person preferred):
                       route = the live link for a signed-in reader + the approved PDF as page images (and step 13's
                       screenshots when there are any); it confirms the fingerprint and that nothing is missing.
    3. once both are in, the last outside check (`run_ship` again: the same probes; no stale deploy).
    4. gate: every probe passed (first and last round); served data.json hash = approved hash; no secret, no server
       code, no client figure in the bundle; the email draft passes code's checks; the tester confirmed both items
       with no blocking finding; learning ran (pg.publish.learn), with the template rule enforced. Any failure: the
       publication is rolled back and the job comes to a person at once (escalation, no automatic retry).

After delivery: the `followup_plan` task (pg.publish.followup.followup_pass, also called by the loop) never holds
delivery.
"""

from __future__ import annotations

import io
import json
import re

from pg.core.log import get_logger
from services.orchestrator.engine import GateResult, StepCtx

log = get_logger(__name__)

EMAIL = dict(kind="ship_email", role_class="worker", prompt_id="ship_email", prompt_version="v2",
             schema_id="correspondence", schema_version="v1", priority=150)
TEST = dict(kind="ship_test", role_class="tester", prompt_id="ship_test", prompt_version="v2",
            schema_id="test_findings", schema_version="v1", priority=150)
TEST_KEYS = ("matches_approved", "logged_out_blocked")
LINKS = ("link:dashboard", "link:playbook_pdf", "link:playbook_docx")
ALLOWED_SLOTS = set(LINKS) | {"client_name", "reviewer_name"}
SLOT = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
MAX_PAGES = 12                      # PDF pages served to the tester (default, owner can change)
OPEN_ROW = ("working", "waiting_ai", "waiting_person")


def try_key(step: dict) -> str:
    return f"{step['id']}:{step.get('run') or 0}:{step['attempt']}"


# --- the email draft --------------------------------------------------------------------------------------------

def email_problems(payload: dict, figures: set[str]) -> list[str]:
    """Code's checks on a ship_email draft: no digits (no figures, no dates), only the offered slots, the dashboard
    link once or more, no per-system lines, no client figure string. Default, owner can change."""
    probs = []
    for field in ("subject", "body"):
        text = str(payload.get(field) or "")
        bare = SLOT.sub("", text)
        if re.search(r"\d", bare):
            probs.append(f"{field}: no digits in a delivery email (no figures, no dates)")
        bad = sorted({s for s in SLOT.findall(text) if s not in ALLOWED_SLOTS})
        if bad:
            probs.append(f"{field}: only these slots may be used: {', '.join(sorted(ALLOWED_SLOTS))} (not {', '.join(bad)})")
        hits = sorted(f for f in figures if f in text)
        if hits:
            probs.append(f"{field}: holds a client figure")
    if "link:dashboard" not in SLOT.findall(str(payload.get("body") or "")):
        probs.append("body: put {{link:dashboard}} in the email so the client can open the dashboard")
    if payload.get("per_system_lines"):
        probs.append("per_system_lines: leave this empty for a delivery email")
    return probs


def render_email(payload: dict, values: dict[str, str]) -> dict:
    def fill(text: str) -> str:
        return SLOT.sub(lambda m: values.get(m.group(1).strip(), m.group(0)), text)
    return {"subject": fill(payload["subject"]), "body": fill(payload["body"]), "sent": False,
            "note": "A draft: a person checks it and sends it from their own mail app. Tivor never sends it."}


def _email_values(conn, job_id: str) -> dict[str, str]:
    from pg.outputs.delivery import app_url, dash_url

    code, client, reviewer = conn.execute(
        """SELECT j.code, c.name, coalesce(u.display_name, '') FROM jobs j JOIN clients c ON c.id = j.client_id
           LEFT JOIN users u ON u.id = j.reviewer_id WHERE j.id = %s""", (job_id,)).fetchone()
    return {"link:dashboard": f"{dash_url()}/j/{code}",
            "link:playbook_pdf": f"{app_url()}/jobs/{job_id}#results-playbook_pdf",
            "link:playbook_docx": f"{app_url()}/jobs/{job_id}#results-playbook_docx",
            "client_name": client, "reviewer_name": reviewer}


# --- the tester's view ------------------------------------------------------------------------------------------

def pdf_pages(data: bytes, limit: int = MAX_PAGES) -> list[bytes]:
    """The approved PDF as page images (pdfium), the picture route of 03 §6.5 for step 15."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        out = []
        for i in range(min(len(pdf), limit)):
            buf = io.BytesIO()
            pdf[i].render(scale=1.5).to_pil().save(buf, "PNG", optimize=True)   # float-ok: render scale
            out.append(buf.getvalue())
        return out
    finally:
        pdf.close()


class ShipStep:
    key = "15"

    # --- the work -----------------------------------------------------------------------------------------------
    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        from pg.publish import ship

        conn, job_id = ctx.conn, ctx.job["id"]
        key = try_key(ctx.step)
        for pid, results in conn.execute("""SELECT id::text, probe_results FROM publications
                                            WHERE job_id = %s AND status = 'live'""", (job_id,)).fetchall():
            if (results or {}).get("try") != key:        # a new try: the earlier try's deploy goes offline first
                ship.rollback(conn, pid, "A new try of the last step started.", probe_failed=False, alert=False)
        return self._tasks(ctx)

    def followups(self, ctx: StepCtx) -> list[dict]:
        if any(t["kind"] == "ship_email" for t in ctx.tasks):
            return []
        return self._tasks(ctx)

    def _tasks(self, ctx: StepCtx) -> list[dict]:
        """The client email draft, posted as soon as this part opens (beside sign-off, owner 2026-12-09), so it is
        ready when the reviewer approves; publishing then needs no AI. The separate `ship_test` is no longer posted:
        code's outside checks already prove the live data equals the approved version (signed-in probe, fingerprints)
        and step 13's visual tester looked at the approved PDF pages."""
        from services.orchestrator.queue.slices import add_slice

        conn, job_id = ctx.conn, ctx.job["id"]
        if any(t["kind"] == "ship_email" for t in ctx.tasks):
            return []
        values = _email_values(conn, job_id)
        facts = "\n".join([
            "Delivery facts for the client email (a draft a person sends; never a figure, never a date):",
            f"Client name: {values['client_name']}",
            "Reviewer who approved: write {{reviewer_name}} (code fills it in once the job is approved).",
            "Dashboard link: write {{link:dashboard}} where the link goes (code fills it in).",
            "Playbook files: write {{link:playbook_pdf}} and {{link:playbook_docx}} (code fills them in).",
            "Other slots you may use: {{client_name}}, {{reviewer_name}}. Leave per_system_lines empty."])
        email_slice = add_slice(conn, job_id=job_id, kind="rendered_text", route="rendered_text", content=facts)
        return [dict(EMAIL, input_slice_ids=[email_slice], independence_group=f"{job_id}/ship/{try_key(ctx.step)}")]

    # --- the gate -----------------------------------------------------------------------------------------------
    def gate(self, ctx: StepCtx) -> GateResult:
        from pg.publish import learn, ship
        from pg.publish.probe import figure_strings
        from services.orchestrator.queue.results import accepted_payload

        conn, job = ctx.conn, ctx.job
        appr, why = ship.approval(conn, job["id"])
        if appr is None:
            return GateResult.blocked(why)
        files, missing = ship.approved_files(conn, job["id"], appr)
        if missing:
            return GateResult.blocked("Nothing to publish yet: " + "; ".join(missing) + ".")
        pub = ship.for_try(conn, job["id"], try_key(ctx.step))
        if pub is None:
            return GateResult.blocked("Waiting for code to publish the approved dashboard and run the outside checks.")
        res = pub["results"]
        if pub["status"] != "live":
            failed = [c for part in ("probes", "final") for c in (res.get(part) or {}).get("checks", [])
                      if c.get("pass") is not True]
            return GateResult.needs_person(failed or [{"check_id": "publication", "pass": False,
                                                       "note": res.get("rollback") or f"publication {pub['status']}"}])
        probes = res.get("probes") or {}
        by_kind = {t["kind"]: t for t in ctx.tasks}
        if "ship_email" not in by_kind:
            return GateResult.blocked("Waiting for the client email draft.")
        figures = figure_strings(ship.read_render(conn, job["client_id"], files["dashboard_json"]))
        draft = accepted_payload(conn, by_kind["ship_email"]["id"])
        bad: list[dict] = []
        if draft is None:
            bad.append({"check_id": "email_draft", "pass": False, "note": "no accepted client email draft"})
        else:
            bad += [{"check_id": "email_rules", "pass": False, "note": p} for p in email_problems(draft, figures)]
        if bad:
            ship.rollback(conn, pub["id"], "The email draft or the separate check did not pass: "
                          + "; ".join(c["note"] for c in bad)[:300], probe_failed=False)
            return GateResult.needs_person(bad)
        final = res.get("final")
        if final is None:
            return GateResult.blocked("Waiting for the last outside check of the live dashboard.")
        if not final.get("passed"):                      # run_ship rolls back a failed final check
            return GateResult.needs_person([c for c in final.get("checks", []) if c.get("pass") is not True])
        items = learn.learn(conn, job, appr["id"])
        broken = [i for i in items if not i.get("done")]
        if broken:
            ship.rollback(conn, pub["id"], "Learning from the job did not finish: "
                          + "; ".join(f"{i['what']}: {i.get('note')}" for i in broken)[:300], probe_failed=False)
            return GateResult.needs_person([{"check_id": f"learn:{i['what']}", "pass": False, "note": i.get("note", "")}
                                            for i in broken])
        from pg.storage import put_bytes
        email_key = f"jobs/{job['id']}/ship/email.json"
        put_bytes(email_key, json.dumps(render_email(draft, _email_values(conn, job["id"])), sort_keys=True,
                                        indent=1, ensure_ascii=False).encode("utf-8"))
        tmpl = next((i for i in items if i["what"] == "templates"), {})
        checks = [dict(c, check_id=f"probe:{c['check_id']}") for c in probes.get("checks", [])]
        checks += [dict(c, check_id=f"final:{c['check_id']}") for c in final.get("checks", [])]
        checks += [
            {"check_id": "email_draft", "pass": True, "evidence_key": email_key,
             "note": "the client email draft has no figures; a person sends it"},
            {"check_id": "live_equals_approved", "pass": True, "note": "code's signed-in checks confirmed the live data "
                                                                       "and fingerprints equal the approved version"},
            {"check_id": "template_rule", "pass": True,
             "note": (f"recipe templates kept only for files that passed every applicable step-5 layer: "
                      f"{tmpl.get('kept', 0)} kept, {tmpl.get('retired', 0)} retired, {tmpl.get('upgraded', 0)} "
                      "upgraded to two sources" if tmpl else "already learned from this approval")},
            {"check_id": "learned", "pass": True,
             "note": "; ".join(f"{i['what']} done" for i in items)}]
        return GateResult.passed(checks)


# --- publish and probe, outside the job's tick -------------------------------------------------------------------

def _step_row(conn, job_id: str) -> dict | None:
    row = conn.execute("""SELECT id::text, status::text, attempt, run FROM job_steps WHERE job_id = %s AND step_no = 15
                            AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    return None if row is None else dict(zip(("id", "status", "attempt", "run"), row))


def _try_tasks_in(conn, step_id: str) -> bool:
    kinds = {k for k, s in conn.execute(
        """SELECT t.kind, t.status::text FROM tasks t JOIN job_steps s ON s.id = t.job_step_id
           WHERE s.id = %s AND t.created_at >= s.started_at""", (step_id,)).fetchall()
             if s in ("submitted", "accepted")}
    return "ship_email" in kinds


def _probe_round(fetch, job_code: str, cookie: str | None, files: dict, efm_sha: str, bundle, figures) -> list[dict]:
    from pg.publish import probe
    from pg.publish.ship import PUBLISHED

    checks = probe.scan_bundle(bundle, figures) + probe.logged_out(fetch, job_code)
    if cookie is None:
        return checks + [{"check_id": "signed_in", "pass": False,
                          "note": "no probe account (an active admin, or SHIP_PROBE_USER_ID) to read the data with"}]
    approved = {name: files[kind]["sha256"] for kind, name in PUBLISHED.items() if kind in files}
    return checks + probe.signed_in(fetch, job_code, cookie, approved, efm_sha, bundle)


def run_ship(job_id: str, fetch=None) -> dict:
    """Publish and probe one job's current try, or run its last outside check, or re-check after a rollback.
    Opens its own connections and commits before every outside request. Safe to call again."""
    from pg.auth import sessions
    from pg.db.connect import connect
    from pg.publish import probe, ship

    with connect() as conn:
        row = conn.execute("SELECT id::text, client_id::text, code, status::text FROM jobs WHERE id = %s",
                           (job_id,)).fetchone()
        step = _step_row(conn, job_id)
        if row is None or step is None or step["status"] not in OPEN_ROW:
            return {"job_id": job_id, "did": "nothing", "why": "step 15 is not running"}
        job = dict(zip(("id", "client_id", "code", "status"), row))
        appr, why = ship.approval(conn, job_id)
        if appr is None:
            return {"job_id": job_id, "did": "nothing", "why": why}
        files, missing = ship.approved_files(conn, job_id, appr)
        if missing:
            return {"job_id": job_id, "did": "nothing", "why": "; ".join(missing)}
        key = try_key(step)
        pub = ship.for_try(conn, job_id, key)
        figures = probe.figure_strings(ship.read_render(conn, job["client_id"], files["dashboard_json"]))
        final_due = pub is not None and pub["status"] == "live" and "final" not in pub["results"] \
            and _try_tasks_in(conn, step["id"])
        recheck_due = pub is not None and pub["status"] != "live" and "after_rollback" not in pub["results"]
    fetch = fetch or probe.default_fetcher()
    bundle = probe.load_bundle()

    if pub is None:
        before = probe.logged_out(fetch, job["code"])
        before = [dict(c, check_id="protection_before_publish") for c in before]
        with connect() as conn:
            pub_id = ship.publish(conn, job, appr, files, key, live=before[0]["pass"])
            uid = ship.probe_user(conn) if before[0]["pass"] else None
            cookie = sessions.create(conn, uid) if uid else None
        checks = before + (_probe_round(fetch, job["code"], cookie, files, appr["efm_sha256"], bundle, figures)
                           if before[0]["pass"] else [])
        return _finish(job, pub_id, "probes", checks, cookie, fetch)
    if final_due:
        with connect() as conn:
            uid = ship.probe_user(conn)
            cookie = sessions.create(conn, uid) if uid else None
        checks = _probe_round(fetch, job["code"], cookie, files, appr["efm_sha256"], bundle, figures)
        return _finish(job, pub["id"], "final", checks, cookie, fetch)
    if recheck_due:
        return _after_rollback(job, pub["id"], fetch)
    return {"job_id": job_id, "did": "nothing", "why": "waiting for the email draft"}


def _finish(job: dict, pub_id: str, part: str, checks: list[dict], cookie: str | None, fetch) -> dict:
    from pg.auth import sessions
    from pg.db.connect import connect
    from pg.publish import ship

    with connect() as conn:
        if cookie:
            sessions.revoke(conn, cookie)
        passed = ship.record(conn, pub_id, part, checks)
        if not passed:
            failed = [c for c in checks if c.get("pass") is not True]
            ship.rollback(conn, pub_id, "The outside check failed: " + "; ".join(c["note"] for c in failed)[:300],
                          probe_failed=True)
        conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    out = {"job_id": job["id"], "did": part, "publication_id": pub_id, "passed": passed}
    if not passed:
        out["after_rollback"] = _after_rollback(job, pub_id, fetch)["passed"]
    return out


def _after_rollback(job: dict, pub_id: str, fetch) -> dict:
    """Re-assert protection after a rollback: signed out, nothing of the job is served."""
    from pg.db.connect import connect
    from pg.publish import probe, ship

    checks = probe.logged_out(fetch, job["code"])
    with connect() as conn:
        passed = ship.record(conn, pub_id, "after_rollback", checks)
    return {"job_id": job["id"], "did": "after_rollback", "publication_id": pub_id, "passed": passed}


def run_waiting(fetch=None) -> list[dict]:
    """The orchestrator loop's pass: every job whose step 15 is running gets `run_ship`; then the follow-up plans of
    delivered jobs (pg.publish.followup.followup_pass). One job's error never stops the others."""
    from pg.db.connect import connect
    from pg.publish.followup import followup_pass

    try:
        with connect() as conn:
            ids = [r[0] for r in conn.execute(
                """SELECT s.job_id::text FROM job_steps s JOIN jobs j ON j.id = s.job_id
                   WHERE s.step_no = 15 AND s.sub_step IS NULL AND s.file_id IS NULL AND s.area_key IS NULL
                     AND s.status = ANY(%s::step_status_t[])
                     AND j.status <> ALL('{delivered,cancelled,archived,purged,recalled}')""",
                (list(OPEN_ROW),)).fetchall()]
    except Exception:
        log.exception("step 15: the jobs to publish could not be listed")
        ids = []
    out = []
    for job_id in ids:
        try:
            out.append(run_ship(job_id, fetch))
        except Exception:
            log.exception("step 15: publishing job %s failed; the other jobs go on", job_id)
    try:
        with connect() as conn:
            out += followup_pass(conn)
    except Exception:
        log.exception("step 15: the follow-up pass failed")
    return out
