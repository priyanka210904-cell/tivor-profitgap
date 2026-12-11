"""What a person sees of steps 13-15 (03 §8.6 #47, #48, #51, #52, #53; action `outputs.links`, 02 §19.5).

    render_link(conn, job, kind)      #47  a link to the rendered dashboard or playbook (gates G12, G13)
    final_checks(conn, job)           #48  code checks and visual-check flags (gate G13)
    ship_status(conn, job)            #51  publishing state, the logged-out probe, fingerprints, email draft (G15)
    email_link(conn, job, user_id)    #52  opens the client email draft in the person's own mail app (owner, G15)
    learn_status(conn, job)           #53  reading plans kept as templates, labels and facts (G15)

Honest state: steps 12, 12b, 13 and 15 are built (`pg.render`, services/orchestrator/dashboard_step.py,
`pg.final_checks`, services/orchestrator/ship_step.py and `pg.publish`). A render can still be absent for a job (a
check that needs a missing render reports "not run"); `publications` rows, the outside checks stored on them, the
client email draft (a `ship_email` submission) and what was learned are reported as they are. The rows these read
(`renders`, `publications`, `gate_results`, `findings`, `recipe_templates`, `label_memory`, `client_facts`) are read
as they are; when a gate has not been reached the call refuses with REFUSED_STAGE_LOCKED, and when it was reached but
nothing was made, the answer says so. No status is reported as passed unless a row says it passed. No link ever
carries a number; every link opens behind the person's login (S7).
"""

from __future__ import annotations

import os
from typing import Any

from pg.outputs import jobs as J

RENDER_KIND = {"dashboard": "dashboard_json", "playbook_pdf": "playbook_pdf", "playbook_docx": "playbook_docx"}
KIND_WORDS = {"dashboard": "the dashboard", "playbook_pdf": "the playbook (PDF)", "playbook_docx": "the playbook (Word)"}
NOT_RUN_13 = "No final checks have run yet for this job: they run once the writing step has passed."


def app_url() -> str:
    return os.environ.get("APP_URL", "http://localhost:5173").rstrip("/")


def dash_url() -> str:
    """The dashboard host (CLAUDE.md §9.2 item 21: `dash.`); local development by default."""
    return os.environ.get("DASH_URL", "http://localhost:5174").rstrip("/")


def _hex(value: Any) -> str | None:
    return None if value is None else bytes(value).hex()


def _latest_render(conn, job_id: str, render_kind: str) -> dict | None:
    row = conn.execute(
        """SELECT id::text, sha256, checks, created_at FROM renders WHERE job_id = %s AND kind = %s
           ORDER BY created_at DESC LIMIT 1""", (job_id, render_kind)).fetchone()
    return None if row is None else {"id": row[0], "sha256": _hex(row[1]), "checks": row[2],
                                     "created_at": row[3].isoformat()}


# --- #47 -------------------------------------------------------------------------------------------------------

def render_link(conn, job: dict, kind: str) -> dict:
    if kind not in RENDER_KIND:
        from pg.core.errors import TivorError
        raise TivorError("invalid", "SCHEMA", "That kind of output is not offered.",
                         "Use dashboard, playbook_pdf or playbook_docx.")
    if not J.step_done(conn, job["id"], "12"):
        raise J.stage_locked("The playbook and dashboard are not written yet for this job.",
                             "They open after the writing step and the final checks have passed.")
    if not J.step_done(conn, job["id"], "13"):
        raise J.stage_locked("The final checks have not passed yet, so there is nothing to open.",
                             "Ask with pg_final_check_status where the checks stand.")
    render = _latest_render(conn, job["id"], RENDER_KIND[kind])
    if render is None:
        raise J.not_ready(f"Nothing has been made for {KIND_WORDS[kind]} yet: making it is not built yet.",
                          "Open the job page on the Tivor web app to see what is ready.")
    link = (f"{dash_url()}/jobs/{job['code']}" if kind == "dashboard"
            else f"{app_url()}/jobs/{job['id']}#results-{kind}")
    return {"job_id": job["id"], "kind": kind, "link": link, "fingerprint": render["sha256"],
            "made_at": render["created_at"],
            "note": "The link opens on Tivor's site after sign-in. Figures load there, never through the chat."}


# --- #48 -------------------------------------------------------------------------------------------------------

def _gate(conn, step: dict | None) -> dict | None:
    if step is None:
        return None
    row = conn.execute("""SELECT attempt, passed, checks, decided_at FROM gate_results WHERE job_step_id = %s
                          ORDER BY attempt DESC LIMIT 1""", (step["id"],)).fetchone()
    return None if row is None else {"attempt": str(row[0]), "passed": bool(row[1]), "checks": row[2] or [],
                                     "decided_at": row[3].isoformat()}


def final_checks(conn, job: dict) -> dict:
    from pg.final_checks.signoff import check_state

    if not J.step_reached(conn, job["id"], "13"):
        raise J.stage_locked("The final checks have not started: they run after the dashboard is composed.",
                             "Check again once the dashboard step has passed.")
    step = J.step_row(conn, job["id"], "13")
    gate = _gate(conn, step)
    code_checks = [{"check": str(c.get("check_id", "")), "passed": c.get("pass") is True,
                    "state": check_state(c),
                    "note": str(c.get("note") or "")}
                   for c in (gate or {}).get("checks", []) if c.get("check_id") != "summary"]
    not_run = [c["check"] for c in code_checks if c["state"] == "not_run"]
    for_reviewer = [c["check"] for c in code_checks if c["state"] == "for_reviewer"]
    flags = [{"severity": r[0], "kind": r[1], "status": r[2]} for r in conn.execute(
        """SELECT f.severity, f.category, f.status FROM findings f JOIN tasks t ON t.id = f.task_id
           WHERE f.job_id = %s AND t.kind = 'final_visual_test' ORDER BY f.created_at""", (job["id"],)).fetchall()]
    passed = bool(gate and gate["passed"] and step["status"] in J.DONE)
    return {"job_id": job["id"], "state": J.step_text(step["status"]), "passed": passed,
            "code_checks": code_checks, "visual_check_flags": flags,
            "not_run": not_run, "shown_to_reviewer": for_reviewer,
            "note": NOT_RUN_13 if gate is None else
                    ("Not every final check has passed; read each one." if not passed else
                     "Every final check passed." if not (not_run or for_reviewer) else
                     f"Every final check that ran passed. {len(not_run)} could not run here and "
                     f"{len(for_reviewer)} visual flag(s) remain; each is on the sign-off list for the reviewer.")}


# --- #51 -------------------------------------------------------------------------------------------------------

def _g15(conn, job: dict, what: str) -> None:
    if job["status"] not in J.AFTER_APPROVAL and not J.step_reached(conn, job["id"], "15"):
        raise J.stage_locked(f"{what} starts only after the reviewer approves on the web sign-off page.",
                             "Check again after sign-off.")


def _email_draft(conn, job_id: str) -> dict | None:
    row = conn.execute(
        """SELECT s.id::text, s.received_at FROM submissions s JOIN tasks t ON t.id = s.task_id
           WHERE t.job_id = %s AND t.kind = 'ship_email' AND s.verdict = 'accepted'
           ORDER BY s.received_at DESC LIMIT 1""", (job_id,)).fetchone()
    return None if row is None else {"submission_id": row[0], "made_at": row[1].isoformat()}


def _outside(results) -> dict:
    """The outside checks stored on a publication, in plain words: passed only when every round that ran passed."""
    r = results or {}
    rounds = {k: r[k] for k in ("probes", "final", "after_rollback") if isinstance(r.get(k), dict)}
    failed = [c.get("note", "") for v in rounds.values() for c in v.get("checks", []) if c.get("pass") is not True]
    return {"ran": sorted(rounds), "passed": bool(rounds.get("probes")) and all(v.get("passed") for k, v in
                                                                               rounds.items() if k != "after_rollback"),
            "failed": failed[:10], "rollback": r.get("rollback")}


def ship_status(conn, job: dict) -> dict:
    _g15(conn, job, "Publishing")
    pubs = [{"state": r[0], "published_at": r[1].isoformat() if r[1] else None,
             "withdrawn_at": r[2].isoformat() if r[2] else None, "fingerprint": _hex(r[3]),
             "outside_check": _outside(r[4])} for r in conn.execute(
        """SELECT status, published_at, withdrawn_at, efm_sha256, probe_results FROM publications WHERE job_id = %s
           ORDER BY coalesce(published_at, withdrawn_at) DESC NULLS LAST""", (job["id"],)).fetchall()]
    renders = {k: (_latest_render(conn, job["id"], v) or {}).get("sha256") for k, v in RENDER_KIND.items()}
    draft = _email_draft(conn, job["id"])
    step15 = J.step_status(conn, job["id"], "15")
    note = []
    if not pubs:
        note.append("Nothing has been published yet: publishing starts after sign-off, and the outside check runs "
                    "right after it.")
    elif pubs[0]["state"] == "live":
        note.append("The dashboard is live behind the sign-in." + (" The outside check passed."
                    if pubs[0]["outside_check"]["passed"] else " The outside check has not finished."))
    else:
        note.append("The last publication is offline (" + pubs[0]["state"].replace("_", " ") + "): "
                    + (pubs[0]["outside_check"]["rollback"] or "it was taken down") + ".")
    if draft is None:
        note.append("No client email draft has been made yet.")
    return {"job_id": job["id"], "job_state": job["status"], "step_state": J.step_text(step15),
            "publications": pubs, "fingerprints": renders,
            "email_draft": "ready" if draft else "not made yet",
            "note": " ".join(note) or "Read each line as given; the outside check is the logged-out probe."}


# --- #52 -------------------------------------------------------------------------------------------------------

def email_link(conn, job: dict, user_id: str) -> dict:
    from pg.core.errors import TivorError

    if user_id != job["owner_id"]:
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running this job can open the client email draft.",
                         "Ask the person running the job to open it.")
    _g15(conn, job, "The client email")
    draft = _email_draft(conn, job["id"])
    if draft is None:
        raise J.not_ready("There is no client email draft for this job yet: it is written after the dashboard "
                          "is live.", "Check again in a few minutes, or write the email yourself in your mail app.")
    return {"job_id": job["id"], "link": f"{app_url()}/jobs/{job['id']}#client-email",
            "message": "Open the link, check the draft, add anyone to copy, and press send in your own mail app. "
                       "Tivor never sends it, and neither will the AI."}


# --- #53 -------------------------------------------------------------------------------------------------------

def learn_status(conn, job: dict) -> dict:
    _g15(conn, job, "Learning from this job")
    templates = [{"format": r[0][:12], "proof": "two sources agree" if r[1] == "full" else "one source",
                  "kept_since": r[2].isoformat()} for r in conn.execute(
        """SELECT t.format_fingerprint, t.proof, t.created_at FROM recipe_templates t JOIN files f
             ON f.id = t.proven_on_file_id WHERE f.job_id = %s AND t.status = 'active' ORDER BY t.created_at""",
        (job["id"],)).fetchall()]
    labels = conn.execute("SELECT count(*) FROM label_memory WHERE job_id = %s AND retired_at IS NULL",
                          (job["id"],)).fetchone()[0]
    facts = conn.execute("SELECT count(*) FROM client_facts WHERE job_id = %s", (job["id"],)).fetchone()[0]
    learned = bool(templates or labels or facts)
    return {"job_id": job["id"], "reading_plans_kept": templates, "labels_remembered": str(labels),
            "facts_recorded": str(facts),
            "note": ("Only files that passed all four checks give a reusable reading plan." if learned else
                     "Nothing has been kept from this job yet: learning runs when the job is delivered.")}
