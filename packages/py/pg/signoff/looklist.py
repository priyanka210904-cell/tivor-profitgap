"""The sign-off "Things to look at before you approve" list (04 §16; 05 §6.6), built by code from the job's records.

    doc = build(conn, job_id)        # {"job_id", "efm_sha256", "groups", "items", "recommendation", "look_list_sha256"}
    store(conn, job_id, doc)         # one signoff_lists row per distinct list (engine connection only)
    current(conn, job_id)            # the newest stored list for the job's current locked numbers, or None

The 17 groups of 04 §16 are always present in `groups`, in order, each with `built` (its data source exists today) and
a plain `note` when part of it has no data source yet, so nothing is left out silently. Each item carries its group
number `n`, a short `group` key, the text the reviewer reads, and, when it needs a judgement, the recommendation from
the approved rule table (registry/escalation_rules.yaml, section `signoff`; 04 §6.8). "Our recommendation for this
job" is *approve* when no item recommends a send-back, otherwise *send back* to the earliest step those items name,
with them as the proof.

The list is the same for every reviewer (the hash binds the approval to it): checks done by a person are listed by
name ("Priya did the reading check"), so the page can point out the viewer's own checks without changing the list.
Nothing here depends on the time of day, so the same records always give the same hash.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from decimal import Decimal
from typing import Any

from pg.core import canonical
from pg.core.registry import load_yaml

GROUPS: list[tuple[int, str, str]] = [
    (1, "couldnt_verify", "Couldn't verify"),
    (2, "one_source", "Checked: one source"),
    (3, "assumptions", "Assumptions"),
    (4, "decisions", "Choices a person made"),
    (5, "tester_findings", "Points from the separate checks that were not settled"),
    (6, "independence", "Who checked what"),
    (7, "chat_decisions", "Decided in chat"),
    (8, "final_check_flags", "Final-check flags not fixed"),
    (9, "ai_upgrade", "Second AI"),
    (10, "recommendation_not_followed", "Chose differently from our recommendation"),
    (11, "ai_coverage", "How much the AI checked"),
    (12, "solutions", "Tivor solutions shown and not shown"),
    (13, "build_checks", "Build-check answers"),
    (14, "dashboard_edits", "Dashboard edits"),
    (15, "radar", "Also worth your attention"),
    (16, "whats_coming", "What's coming"),
    (17, "restatements", "Restatements confirmed"),       # re-check jobs only (change request 2026-11-22 H-3)
]
# Parts of a group with no data source today (default, owner can change once the source exists).
NOT_RECORDED: dict[int, str] = {
    6: "Files whose footing differs only within declared rounding (FOOTING_ROUNDED) and model-tier mismatches are not "
       "recorded yet, so they cannot be listed.",
}
NO_REC = "We don't have a recommendation for this one."
GLYPH = {"approve": "!", "send_back": "!"}
SEND_BACK_WORDS = {5: "Send back to fix the numbers (step 5)", 10: "Send back to fix the analysis (step 10)",
                   12: "Send back to fix the wording (step 12)"}
OVERRIDE_KINDS = ("exclude_file", "mark_unproven", "retry", "refreeze", "reassign_writer", "map_columns",
                  "label_by_hand", "leave_unmatched", "judge_issue", "edit_wording", "edit_text", "edit_draft",
                  "skip_checklist", "choose_areas", "decide_label", "edit_dashboard")
SWITCH_ACTIONS = {"jobs.aiSwitch": lambda r: f"A person switched waiting AI work to the other AI ({r}).",
                  "jobs.checkEveryNumber": lambda r: f"A person turned \"Check every number\" {'on' if r == 'on' else 'off'}.",
                  "pg_job_check_every_number":
                      lambda r: f"A person turned \"Check every number\" {'on' if r == 'on' else 'off'}."}


# --- helpers ------------------------------------------------------------------------------------------------

def _plain(value: Any) -> Any:
    """JSON-able, no floats: datetimes as ISO text, decimals and ids as strings."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode("utf-8", "replace")
    return value


def _words(kind: str | None) -> str:
    return (kind or "").replace("_", " ")


def _text(blob) -> str:
    return bytes(blob).decode("utf-8", "replace") if blob is not None else ""


def _payload(blob) -> dict:
    try:
        out = json.loads(bytes(blob))
        return out if isinstance(out, dict) else {}
    except (TypeError, ValueError):
        return {}


def _day(ts) -> str:
    return ts.astimezone(dt.timezone.utc).strftime("%d %b %Y %H:%M UTC") if ts else ""


def _names(conn, ids) -> dict[str, str]:
    ids = sorted({str(i) for i in ids if i})
    if not ids:
        return {}
    return {r[0]: r[1] or "A person" for r in conn.execute(
        "SELECT id::text, display_name FROM users WHERE id::text = ANY(%s)", (ids,)).fetchall()}


def _file_name(conn, file_id: str | None) -> str:
    if not file_id:
        return "a file"
    try:
        from pg.crypto.files import file_name
        return file_name(conn, file_id) or "a file"
    except Exception:                            # a key that cannot be opened here: name the file by its place
        return "a file"


def rules(registry_dir=None) -> dict[str, dict]:
    """The approved sign-off rules by item kind (registry/escalation_rules.yaml, section `signoff`)."""
    return {r["kind"]: r for r in load_yaml("escalation_rules.yaml", registry_dir).get("signoff") or []}


def _item(n: int, group: str, text: str, *, kind: str | None = None, judgement: bool = False, glyph: str = "!",
          detail: Any = None) -> dict:
    item = {"n": n, "group": group, "text": text, "kind": kind, "needs_judgement": judgement or kind is not None,
            "glyph": glyph}
    if detail is not None:
        item["detail"] = detail
    return item


# --- the groups --------------------------------------------------------------------------------------------

def _g1_couldnt_verify(conn, job_id: str) -> list[dict]:
    out = []
    for step, sub, file_id, area, status, note in conn.execute(
            """SELECT step_no, sub_step, file_id::text, area_key, status::text, escalation_note FROM job_steps
               WHERE job_id = %s AND status IN ('excluded_unproven', 'passed_marked')
               ORDER BY step_no, sub_step NULLS FIRST, file_id NULLS FIRST, area_key NULLS FIRST""",
            (job_id,)).fetchall():
        what = _file_name(conn, file_id) if file_id else (f"the {_words(area)} area" if area else f"step {step}{sub or ''}")
        out.append(_item(1, "couldnt_verify", f"Couldn't verify: {what} (step {step}{sub or ''}). If you approve, the "
                                              "client will see a clear warning next to those numbers.",
                         kind="couldnt_verify", glyph="✕"))
    return out


def _g2_one_source(conn, job_id: str) -> list[dict]:
    return [_item(2, "one_source", f"Only one version: {_file_name(conn, fid)}. The numbers add up, but there was no "
                                   "second copy to compare against.", kind="one_source", glyph="–")
            for (fid,) in conn.execute(
                """SELECT id::text FROM files WHERE job_id = %s AND trust = 'single'
                     AND status NOT IN ('excluded', 'accepted_not_read') ORDER BY uploaded_at, id""",
                (job_id,)).fetchall()]


def _g3_assumptions(conn, job_id: str) -> list[dict]:
    out = []
    (n,) = conn.execute("SELECT count(*) FROM questions WHERE job_id = %s AND status = 'assumed'", (job_id,)).fetchone()
    if n:
        out.append(_item(3, "assumptions", f"{n} question(s) were skipped: the careful option is used and marked as an "
                                           "assumption.", kind="assumption"))
    out += _g3_owner_facts(conn, job_id)
    (p,) = conn.execute("SELECT count(*) FROM projections WHERE job_id = %s", (job_id,)).fetchone()
    if p:
        out.append(_item(3, "assumptions", f"{p} projection(s) of what a solution could save are shown; each is a "
                                           "range worked out by code, not a measured figure.", kind="assumption"))
    out += _g3_registry_ranges(conn, job_id)
    return out


def _g3_owner_facts(conn, job_id: str) -> list[dict]:
    """04 §16 item 3, owner-stated levers (owner answer 2026-11-26): every active, number-changing fact the client's
    owner stated (client_facts_current; the job's own and the client-wide ones, as the freeze reads them), with its
    source. Facts proved by a document are not assumptions and are left out."""
    out = []
    rows = conn.execute(
        """SELECT f.fact_code, f.kind, f.subject, f.body_enc, f.source, f.channel, f.recorded_at
           FROM client_facts_current f JOIN jobs j ON j.client_id = f.client_id
           WHERE j.id = %s AND (f.job_id IS NULL OR f.job_id = j.id) AND f.status = 'active'
             AND f.affects_numbers AND f.confidence = 'owner_stated' ORDER BY f.recorded_at, f.id""",
        (job_id,)).fetchall()
    for code, kind, subject, body, who, channel, at in rows:
        said = (_payload(body).get("statement") or "").strip() or _words(subject)
        out.append(_item(3, "assumptions", f"{said} ({_words(kind)}, fact {code}): stated by the {who or 'owner'} "
                                           f"by {channel or 'an unknown channel'} on {_day(at)}, not proved by a "
                                           "document.", kind="assumption"))
    return out


def _range_rows() -> tuple[dict, dict, dict]:
    """Every registered lever range by id, the patterns by id, and the sources by id (registry/solution_patterns.yaml)."""
    from pg.prescribe.projection import load_patterns
    reg = load_patterns()
    ranges: dict[str, dict] = {}
    for rows in (reg.get("shared_ranges") or {}).values():
        for r in rows:
            ranges[r["range_id"]] = r
    patterns = {p["id"]: p for p in reg.get("patterns") or []}
    for p in patterns.values():
        for rows in (p.get("levers") or {}).values():
            for r in rows or []:
                if isinstance(r, dict):
                    ranges[r["range_id"]] = r
    return ranges, patterns, reg.get("sources") or {}


def recheck_note(source: dict, today: dt.date | None = None) -> str:
    """Owner answer 2f (2026-11-27, confirmed 2026-11-28): every source is re-checked yearly. A source past its
    `recheck_by` date says so on the sign-off list; a source with no date says nothing (client choice, Tivor's
    assumption)."""
    due = source.get("recheck_by")
    if not due:
        return ""
    when = dt.date.fromisoformat(str(due))
    return f" (due for a re-check since {when.isoformat()})" if (today or dt.date.today()) > when else ""


def _g3_registry_ranges(conn, job_id: str) -> list[dict]:
    """04 §16 item 3, industry defaults (owner answer 2026-11-26): every registered benchmark range a projection of
    this job uses (projections.levers), with its sources. A range the registry no longer has is listed as such."""
    used = conn.execute(
        """SELECT DISTINCT s.pattern_id, l->>'lever_id', l->>'range_id'
           FROM projections p JOIN solutions s ON s.id = p.solution_id, jsonb_array_elements(p.levers) l
           WHERE p.job_id = %s ORDER BY 1, 2, 3""", (job_id,)).fetchall()
    if not used:
        return []
    ranges, patterns, sources = _range_rows()
    out = []
    for pattern_id, lever_id, range_id in used:
        p = patterns.get(pattern_id) or {}
        label = (p.get("lever_labels") or {}).get(lever_id) or _words(lever_id)
        name = p.get("name") or _words(pattern_id)
        r = ranges.get(range_id)
        if r is None:
            out.append(_item(3, "assumptions", f"{name}: {label}: range {range_id} is not in the registry.",
                             kind="assumption"))
            continue
        src = [sources.get(s, {}) for s in r.get("sources") or []]
        names = "; ".join((s.get("publisher") or s.get("title") or sid) + recheck_note(s)
                          for s, sid in zip(src, r.get("sources") or [])) or "no source listed"
        unit = {"pct": "%", "days": " days"}.get(r.get("unit"), f" {r.get('unit')}" if r.get("unit") else "")
        span = r["min"] + unit if r.get("min") == r.get("max") else f"{r.get('min')} to {r.get('max')}{unit}"
        out.append(_item(3, "assumptions", f"{name}: {label}: {span} (range {range_id}, "
                                               f"{_words(r.get('confidence'))}); source: {names}.", kind="assumption"))
    return out


def _g4_decisions(conn, job_id: str) -> list[dict]:
    out = []
    rows = conn.execute(
        """SELECT d.kind, s.step_no::text || coalesce(s.sub_step, ''), d.payload_enc, d.decided_by::text, d.decided_at
           FROM human_decisions d LEFT JOIN job_steps s ON s.id = d.job_step_id
           WHERE d.job_id = %s AND d.kind = ANY(%s) ORDER BY d.decided_at, d.id""",
        (job_id, list(OVERRIDE_KINDS))).fetchall()
    names = _names(conn, [r[3] for r in rows])
    for kind, step, payload, who, at in rows:
        note = (_payload(payload).get("note") or "").strip()
        where = f"Step {step}: " if step else ""
        out.append(_item(4, "decisions", f"{where}{names.get(who, 'A person')} chose {_words(kind)}"
                                         + (f" ({note})." if note else "."), kind="person_override"))
    for action, reason in conn.execute(            # job switches a person made (03 #83, #105)
            """SELECT action, reason FROM audit_events WHERE job_id = %s AND outcome = 'ok' AND action = ANY(%s)
               ORDER BY seq""", (job_id, list(SWITCH_ACTIONS))).fetchall():
        out.append(_item(4, "decisions", SWITCH_ACTIONS[action](reason or ""), kind="person_override"))
    (n,) = conn.execute(                            # decision 9: a late or changed answer is listed for the reviewer
        """SELECT count(*) FROM (SELECT a.question_id FROM question_answers a JOIN questions q ON q.id = a.question_id
                                 WHERE q.job_id = %s GROUP BY a.question_id
                                 HAVING count(*) >= 2 AND bool_or(a.answered_by IS NOT NULL)) x""", (job_id,)).fetchone()
    if n:
        out.append(_item(4, "changed_answers", f"{n} question(s) were answered again after their first answer (late or "
                                               "changed); the steps ran again with the new answers.",
                         kind="person_override"))
    return out


def _g5_findings(conn, job_id: str) -> list[dict]:
    out = []
    row = conn.execute(                            # 04 §3.18 row 12b: a person decided the dashboard check's points
        """SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
           WHERE s.job_id = %s AND s.step_no = 12 AND s.sub_step = 'b' AND g.passed
           ORDER BY g.decided_at DESC LIMIT 1""", (job_id,)).fetchone()
    for c in (row[0] if row else None) or []:
        if c.get("check_id") == "tester" and c.get("decided_by_person"):
            for point in c.get("open_points") or []:
                out.append(_item(5, "tester_findings", "A point from the separate check of the dashboard was decided "
                                                       f"by a person, not fixed by a new check: {point}",
                                 kind="tester_finding_blocking" if str(point).startswith("blocking")
                                 else "tester_finding_minor"))
    for severity, category, status, step in conn.execute(
            """SELECT f.severity, f.category, f.status, t.step_no FROM findings f JOIN tasks t ON t.id = f.task_id
               WHERE f.job_id = %s AND f.status IN ('open', 'not_confirmed') AND t.step_no <> 13
               ORDER BY f.created_at, f.id""", (job_id,)).fetchall():
        blocking = severity == "blocking" and status == "open"
        word = "still open" if status == "open" else "not confirmed"
        out.append(_item(5, "tester_findings", f"A point from the separate check at step {step} is {word}: "
                                               f"{_words(category)} ({severity}).",
                         kind="tester_finding_blocking" if blocking else "tester_finding_minor"))
    for severity, kind, fkind in conn.execute(
            """SELECT severity, kind, finding_kind FROM issues WHERE job_id = %s AND status IN ('open', 'replied')
               ORDER BY round, id""", (job_id,)).fetchall():
        out.append(_item(5, "tester_findings", f"A red-team point is still open: {_words(fkind or kind)} ({severity}).",
                         kind="open_issue"))
    for key, kind, reasons in conn.execute(
            """SELECT s.payload_r2_key, t.kind, s.reasons FROM submissions s JOIN tasks t ON t.id = s.task_id
               WHERE t.job_id = %s AND s.verdict = 'accepted' ORDER BY s.received_at, s.id""", (job_id,)).fetchall():
        if any(isinstance(r, dict) and r.get("flag") == "owner_checks_not_built" for r in reasons or []):
            out.append(_item(6, "checks_missing", f"The {_words(kind)} work was stored before its code checks existed.",
                             judgement=True))
        try:
            from pg.crypto import sealed
            notes = json.loads(sealed.get(conn, key)).get("notes") or {}
        except (FileNotFoundError, OSError, ValueError, AttributeError):
            notes = {}
        if isinstance(notes, dict) and notes.get("injection_suspect") == "yes":
            out.append(_item(5, "injection_suspect",
                             f"The {_words(kind)} session reported that a client document seemed to give it "
                             "instructions. Nothing in the job follows such instructions; please look.",
                             judgement=True))
    return out


def _g6_independence(conn, job_id: str) -> list[dict]:
    out = []
    for (kind,) in conn.execute("SELECT kind FROM tasks WHERE job_id = %s AND same_person ORDER BY created_at, id",
                                (job_id,)).fetchall():
        out.append(_item(6, "same_person", f"The {_words(kind)} check was done by the same person in a separate "
                                           "session.", kind="same_person"))
    rows = conn.execute(
        """SELECT DISTINCT t.kind, s.user_id::text FROM submissions s JOIN tasks t ON t.id = s.task_id
           WHERE t.job_id = %s AND t.role_class = 'tester' AND s.verdict = 'accepted' ORDER BY 1, 2""",
        (job_id,)).fetchall()
    names = _names(conn, [r[1] for r in rows])
    for kind, who in rows:                         # tester work is allowed for the approver and listed (item 22)
        out.append(_item(6, "tester_by_person", f"{names.get(who, 'A person')} did the {_words(kind)} check on this "
                                                "job.", glyph="–", detail={"user_id": who}))
    rows = conn.execute(
        """SELECT s.step_no::text || coalesce(s.sub_step, ''), d.decided_by::text, d.payload_enc, d.decided_at
           FROM human_decisions d JOIN job_steps s ON s.id = d.job_step_id
           WHERE d.job_id = %s AND d.kind = 'send_back' ORDER BY d.decided_at, d.id""", (job_id,)).fetchall()
    names = _names(conn, [r[1] for r in rows])
    for step, who, payload, _at in rows:
        note = (_payload(payload).get("note") or "").strip()
        out.append(_item(6, "extra_try", f"Step {step}: {names.get(who, 'A person')} granted one more try after it "
                                         "stopped" + (f" ({note})." if note else "."), kind="person_override"))
    return out


def _g7_chat(conn, job_id: str) -> list[dict]:
    out = []
    rows = conn.execute(
        """SELECT kind, decided_by::text, decided_at FROM human_decisions
           WHERE job_id = %s AND via IN ('panel', 'elicitation') ORDER BY decided_at, id""", (job_id,)).fetchall()
    names = _names(conn, [r[1] for r in rows])
    for kind, who, at in rows:
        out.append(_item(7, "chat_decisions", f"Decided in chat: {names.get(who, 'A person')} chose {_words(kind)} "
                                              f"on {_day(at)}.", kind="chat_decision"))
    rows = conn.execute(
        """SELECT a.answered_by::text, count(*), max(a.answered_at) FROM question_answers a
           JOIN questions q ON q.id = a.question_id WHERE q.job_id = %s AND a.via IN ('panel', 'elicitation')
           GROUP BY a.answered_by ORDER BY 1""", (job_id,)).fetchall()
    names = _names(conn, [r[0] for r in rows])
    for who, n, at in rows:
        out.append(_item(7, "chat_decisions", f"Decided in chat: {names.get(who, 'A person')} answered {n} "
                                              f"question(s) in chat (last on {_day(at)}).", kind="chat_decision"))
    return out


def _unmeasured_xtests(conn, job_id: str) -> list[dict]:
    """Every blocking cross-check of the locked model that could not be run for want of records (step 8 and step 13
    pass them as not failed, G8's rule; PROGRESS D167): listed so the approval covers each one, with its reason.
    When the model cannot be read, one item says so (never a silent gap)."""
    row = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    if row is None:
        return []
    try:
        from pg.render.load import load_world

        model = load_world(conn, job_id, int(row[0])).job.model
    except Exception as exc:                        # noqa: BLE001 - listed, never hidden
        return [_item(8, "final_check_flags", "The cross-checks of the locked numbers could not be read for this "
                                              f"list ({type(exc).__name__}); ask an admin before approving.",
                      kind="final_check_flag")]
    return [_item(8, "final_check_flags",
                  f"A cross-check that must hold could not be run: {x.get('id')} for {x.get('period')} "
                  f"({(x.get('detail') or {}).get('reason') or 'no reason recorded'}). Its figures stay not measurable.",
                  kind="final_check_flag", detail={"xtest": x.get("id"), "period": x.get("period")})
            for x in model.get("xtests") or []
            if isinstance(x, dict) and x.get("type") == "block" and x.get("result") == "not_measurable"]


def _g8_final_flags(conn, job_id: str) -> tuple[list[dict], str | None]:
    out = [_item(8, "final_check_flags", f"A final-check flag was not fixed: {_words(category)} ({severity}).",
                 kind="final_check_flag")
           for category, severity in conn.execute(
               """SELECT f.category, f.severity FROM findings f JOIN tasks t ON t.id = f.task_id
                  WHERE f.job_id = %s AND t.step_no = 13 AND f.status IN ('open', 'not_confirmed')
                  ORDER BY f.created_at, f.id""", (job_id,)).fetchall()]
    # The final checks step 13 passed without (not run where it ran) and the tester's unconfirmed wording, so the
    # hashed list binds the approval to them too (until 2026-11-24 only the chat list showed them). A tester flag
    # shown to the reviewer (`visual:<finding id>`) is already listed above from its findings row.
    from pg.final_checks.signoff import check_state, open_checks, why_not_run

    for c in open_checks(conn, job_id):
        if check_state(c) == "not_run":
            why = why_not_run(c)
            out.append(_item(8, "final_check_flags", f"A final check did not run: {c.get('check_id')} ({why}).",
                             detail={"check_id": c.get("check_id")}))
        elif c.get("check_id") == "visual:wording":
            out.append(_item(8, "final_check_flags", f"The final visual check did not confirm the wording: "
                             f"{c.get('note')}", detail={"check_id": c.get("check_id")}))
    out += _unmeasured_xtests(conn, job_id)
    (testers,) = conn.execute("""SELECT count(*) FROM tasks WHERE job_id = %s AND step_no = 13
                                 AND role_class = 'tester'""", (job_id,)).fetchone()
    note = None if testers else ("No final-check tester task is recorded for this job, so there are no tester flags "
                                 "to list.")
    return out, note


def _g9_upgrade(conn, job_id: str) -> list[dict]:
    mode, vendor = conn.execute("SELECT ai_mode, ai_vendor::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    shown = {"claude": "Claude", "chatgpt": "ChatGPT"}.get(vendor or "", "your team's AI")
    if mode == "cross_vendor":
        return [_item(9, "ai_upgrade", "Second AI used for: the separate checks (the optional upgrade).", glyph="✓")]
    return [_item(9, "ai_upgrade", f"Checked on one AI: {shown}, in separate sessions and different ways.", glyph="–")]


def _g10_against(conn, job_id: str) -> list[dict]:
    from pg.labels.step7 import NO_RECOMMENDATION_PROVED
    from pg.prescribe.recommend import signoff_group10

    out = []
    for g in signoff_group10(conn, job_id):
        if g["kind"] == "blocked":                       # 06 W-21: the fixed words first, then what and why
            out.append(_item(10, "recommendation_blocked",
                             f"{NO_RECOMMENDATION_PROVED} (a {_words(g['subject_type'])}): {g['reason']}",
                             judgement=True, detail=g))
        else:
            out.append(_item(10, "recommendation_not_followed",
                             f"A {_words(g['subject_type'])} was decided against our recommendation: {g['reason']}",
                             kind="decided_against", detail=g))
    rows = conn.execute(                            # step-7 escalation choices keep followed/recommended in the payload
        """SELECT s.step_no::text, d.kind, d.payload_enc, d.decided_by::text FROM human_decisions d
           JOIN job_steps s ON s.id = d.job_step_id WHERE d.job_id = %s ORDER BY d.decided_at, d.id""",
        (job_id,)).fetchall()
    names = _names(conn, [r[3] for r in rows])
    for step, kind, payload, who in rows:
        p = _payload(payload)
        if p.get("followed") is False and p.get("recommended"):
            out.append(_item(10, "recommendation_not_followed",
                             f"Step {step}: we recommended {_words(p['recommended'])}; {names.get(who, 'a person')} "
                             f"chose {_words(kind)}: '{(p.get('note') or '').strip()}'", kind="decided_against"))
    return out


def _g11_coverage(conn, job_id: str) -> list[dict]:
    out = []
    for fid, total, checked, why, every, mismatches in conn.execute(
            """SELECT DISTINCT ON (file_id) file_id::text, total_values, ai_checked, coverage_reason,
                      check_every_number, mismatches
               FROM file_verification WHERE job_id = %s ORDER BY file_id, attempt DESC""", (job_id,)).fetchall():
        how = {"all_values_small_file": "every number (small file)", "check_every_number": "every number (switch on)",
               "risk_based": "all totals, flagged values, 95% of the money, boundaries and a random sample",
               "expanded_after_mismatch": "expanded to a full check after a difference"}.get(why, _words(why))
        diff = "No differences." if not mismatches else f"{mismatches} difference(s) found and settled."
        kind = "coverage_differences" if mismatches or why == "expanded_after_mismatch" else "coverage"
        out.append(_item(11, "ai_coverage", f"{_file_name(conn, fid)}: AI checked {checked} of {total} numbers ({how})."
                                            f" {diff}", kind=kind, glyph="✓" if kind == "coverage" else "!"))
    return out


def _g13_build_checks(conn, job_id: str) -> list[dict]:
    out = []
    rows = conn.execute(
        """SELECT s.name_enc, b.answer, b.answered_by::text, b.answered_at, b.weeks_low, b.weeks_high, b.currency,
                  b.cost_low, b.cost_high, b.running_monthly, b.reason_enc, r.followed
           FROM build_checks b JOIN solutions s ON s.id = b.solution_id
           LEFT JOIN recommendations r ON r.id = b.rec_id
           WHERE b.job_id = %s AND b.status = 'answered' AND s.status <> 'superseded'
           ORDER BY s.ordinal, b.opened_at, b.id""", (job_id,)).fetchall()
    names = _names(conn, [r[2] for r in rows])
    for name, answer, who, at, wl, wh, cur, cl, ch, run, why, followed in rows:
        said = "Yes, we can build it" if answer == "yes" else "Not now"
        text = f"{_text(name) or 'A solution'}: {names.get(who, 'A builder')} answered '{said}' on {_day(at)}."
        if answer == "yes":
            text += (f" {wl}–{wh} weeks; build cost {cur} {cl}–{ch}; running {cur} {run} a month."
                     if wl is not None else "")
        if followed is False and why is not None:
            text += f" Differs from our recommendation: {_text(why)}"
        out.append(_item(13, "build_checks", text, glyph="–"))
    return out


def _g14_dashboard_edits(conn, job_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT op, module_id, edited_by::text, edited_at FROM dashboard_spec_edits WHERE job_id = %s
           ORDER BY edited_at, id""", (job_id,)).fetchall()
    names = _names(conn, [r[2] for r in rows])
    words = {"add": "added", "remove": "removed", "reorder": "moved", "retitle": "renamed", "pin_hero": "made the main "
             "picture"}
    return [_item(14, "dashboard_edits", f"The dashboard was changed by {names.get(who, 'a person')}: "
                                         f"{words.get(op, op)} '{_words(module)}' on {_day(at)}.", kind="person_override")
            for op, module, who, at in rows]


# --- the whole list ----------------------------------------------------------------------------------------------

def _g17_restatements(conn, job_id: str) -> list[dict]:
    """04 §16 group 17 (re-check jobs only; H-3, H-11): every figure of last quarter that changed in this quarter's
    records, with both values, both sources, who confirmed it and when; the figures not compared, with their reason;
    any industry line whose source revised its value at sign-off."""
    out = []
    rows = conn.execute(
        """SELECT r.metric_id, r.period, r.value_before::text, r.value_after::text, r.source_before, r.source_after,
                  r.confirmed_by::text, r.confirmed_at, jb.code, ja.code
             FROM rediag_restatements r JOIN jobs jb ON jb.id = r.baseline_job_id JOIN jobs ja ON ja.id = r.job_id
            WHERE r.job_id = %s ORDER BY r.metric_id, r.period""", (job_id,)).fetchall()
    names = _names(conn, [r[6] for r in rows])

    def src(code, s) -> str:
        sha = str((s or {}).get("efm_sha256") or "")
        return f"{code} (locked numbers {sha[:12]})" if sha else str(code)

    for metric, period, before, after, sb, sa, who, at, code_b, code_a in rows:
        text = (f"{metric} for {period} changed from {Decimal(before).normalize():f} in {src(code_b, sb)} to "
                f"{Decimal(after).normalize():f} in {src(code_a, sa)}")
        if who:
            out.append(_item(17, "restatements", f"{text}; confirmed by {names.get(who, 'A person')} on {_day(at)}.",
                             glyph="–"))
        else:                                       # approval waits for this (approval.build_check_wait)
            out.append(_item(17, "restatements", f"{text}; not confirmed yet.", kind="restatement_unconfirmed"))
    for metric, view, period, reason in conn.execute(
            """SELECT DISTINCT metric_id, view, period_after, not_comparable_reason FROM rediag_diffs
                WHERE job_id = %s AND NOT comparable ORDER BY metric_id, view, period_after""", (job_id,)).fetchall():
        out.append(_item(17, "not_comparable", f"{metric} ({view}, {period}): not comparable ({reason}).", glyph="–"))
    (revised,) = conn.execute("SELECT count(*) FROM ext_comparison WHERE job_id = %s AND revised_at_signoff",
                              (job_id,)).fetchone()
    if revised:
        out.append(_item(17, "industry_revised", f"{revised} industry line(s): the source revised its value since it "
                                                 "was fetched, so the line shows the revision.", glyph="–"))
    return out


def efm_sha256(conn, job_id: str) -> bytes | None:
    """The hash of the job's current locked numbers (jobs.current_efm_id; else its newest version)."""
    row = conn.execute("""SELECT e.sha256 FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    if row is None:
        row = conn.execute("SELECT sha256 FROM efm_versions WHERE job_id = %s ORDER BY version DESC LIMIT 1",
                           (job_id,)).fetchone()
    return bytes(row[0]) if row else None


def _recommend(items: list[dict], table: dict[str, dict]) -> None:
    for item in items:
        rule = table.get(item["kind"] or "")
        if rule is None:
            item["rec"] = None
            if item["needs_judgement"]:
                item["no_recommendation"] = NO_REC
            continue
        back = int(rule["back_to_step"]) if rule.get("back_to_step") else None
        item["rec"] = {"rule_id": rule["id"], "recommend": rule["recommend"], "back_to_step": back,
                       "strength": rule["strength"], "text": rule["text_tpl"], "why": rule.get("reasoning_tpl") or ""}


def _job_recommendation(items: list[dict]) -> dict:
    backs = [i for i in items if (i.get("rec") or {}).get("recommend") == "send_back"]
    if not backs:
        return {"decision": "approve", "back_to_step": None, "text": "Approve",
                "why": "No item on the list recommends a send-back.", "proof": []}
    step = min(i["rec"]["back_to_step"] for i in backs)
    return {"decision": "send_back", "back_to_step": step, "text": f"Send back to step {step}",
            "why": SEND_BACK_WORDS.get(step, f"Send back to step {step}") + ": the items below recommend it.",
            "proof": [i["text"] for i in backs]}


def build(conn, job_id: str, registry_dir=None) -> dict:
    """The whole list for one job, with its hash. Pure reading: writes nothing."""
    from pg.prescribe import handoff

    efm = efm_sha256(conn, job_id)
    items: list[dict] = []
    notes: dict[int, str | None] = dict(NOT_RECORDED)
    items += _g1_couldnt_verify(conn, job_id)
    items += _g2_one_source(conn, job_id)
    items += _g3_assumptions(conn, job_id)
    items += _g4_decisions(conn, job_id)
    items += _g5_findings(conn, job_id)
    items += _g6_independence(conn, job_id)
    items += _g7_chat(conn, job_id)
    flags, notes[8] = _g8_final_flags(conn, job_id)
    items += flags
    items += _g9_upgrade(conn, job_id)
    items += _g10_against(conn, job_id)
    items += _g11_coverage(conn, job_id)
    items += [dict(i, n=12, kind=None, needs_judgement=False, glyph="–") for i in handoff.signoff_group12(conn, job_id)]
    items += _g13_build_checks(conn, job_id)
    edits = _g14_dashboard_edits(conn, job_id)
    if not edits:
        notes[14] = "No edits."
    items += edits
    items += [dict(i, n=15, kind=None, needs_judgement=False, glyph="–") for i in handoff.signoff_group15(conn, job_id)]
    items += [dict(i, n=16, kind=None, needs_judgement=False, glyph="–")
              for i in handoff.signoff_group16_items(conn, job_id)]
    items += _g17_restatements(conn, job_id)
    items.sort(key=lambda i: i["n"])                # stable: keeps each group's own order
    _recommend(items, rules(registry_dir))
    counts: dict[int, int] = {}
    for i in items:
        counts[i["n"]] = counts.get(i["n"], 0) + 1
    groups = [{"n": n, "key": key, "title": title, "built": True, "count": counts.get(n, 0), "note": notes.get(n)}
              for n, key, title in GROUPS]
    doc = _plain({"job_id": str(job_id), "efm_sha256": efm.hex() if efm else None, "groups": groups, "items": items,
                  "recommendation": _job_recommendation(items)})
    doc["look_list_sha256"] = canonical.digest(doc)
    return doc


def digest(doc: dict) -> str:
    """The list's hash: sha256 of its canonical JSON without the hash field itself."""
    return canonical.digest({k: v for k, v in doc.items() if k != "look_list_sha256"})


def store(conn, job_id: str, doc: dict) -> str:
    """Keep the list (engine connection): a new row whenever it differs from the job's newest one (a list that changes
    back is stored again, so the newest row is always the list code built last). Returns the hash (hex)."""
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    if doc.get("efm_sha256") is None:
        raise ValueError("a sign-off list needs the job's locked numbers")
    sha = bytes.fromhex(doc["look_list_sha256"])
    newest = conn.execute("""SELECT look_list_sha256 FROM signoff_lists WHERE job_id = %s
                             ORDER BY created_at DESC, id DESC LIMIT 1""", (job_id,)).fetchone()
    if newest is not None and bytes(newest[0]) == sha:
        return doc["look_list_sha256"]
    client_id = str(conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])
    row_id = str(uuid.uuid4())
    dek, _ = client_dek(conn, client_id)
    body = encrypt_value(dek, canonical.dumps(doc), table="signoff_lists", column="list_enc", row_id=row_id)
    rec = doc["recommendation"]
    conn.execute(
        """INSERT INTO signoff_lists (id, job_id, client_id, efm_sha256, look_list_sha256, list_enc, recommendation,
                                      back_to_step, created_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())""",
        (row_id, job_id, client_id, bytes.fromhex(doc["efm_sha256"]), sha, body, rec["decision"],
         rec["back_to_step"]))
    return doc["look_list_sha256"]


def current(conn, job_id: str) -> dict | None:
    """The newest stored list for the job's current locked numbers (None while there is none)."""
    from pg.crypto.envelope import decrypt_value
    from pg.crypto.keys import client_dek

    efm = efm_sha256(conn, job_id)
    if efm is None:
        return None
    row = conn.execute(
        """SELECT id::text, client_id::text, list_enc FROM signoff_lists WHERE job_id = %s AND efm_sha256 = %s
           ORDER BY created_at DESC, id DESC LIMIT 1""", (job_id, efm)).fetchone()
    if row is None:
        return None
    dek, _ = client_dek(conn, row[1], create=False)
    return json.loads(decrypt_value(dek, row[2], table="signoff_lists", column="list_enc", row_id=row[0]))
