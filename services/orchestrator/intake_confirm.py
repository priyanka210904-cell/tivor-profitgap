"""`intake.confirm` (02 §19, 03 tool #25; 04 step 1 "Unknown files go to the person with a suggested label; the person
picks the label (a choice from a list, never free typing of numbers)"; 04 §3.18 `label_by_hand`).

A value code and the check cannot settle is never passed by code (pg.intake.compare; N5, W1). After a try of step 1
has failed, the job owner may say what the file is. Same code for the web route and the chat tools (U7):

    card(conn, file_id, user_id)                         # the card to show, or None
    apply(conn, user_id, file_id, label, twin_of, via)   # saves the person's label; the check then runs once more
    confirmed(job_id, file_id)                           # the saved label ({} when none)
    with_label(facts, label), honour(checks, label)      # what the step-1 gate does with it

Only the values the person picked count: a check on any other value still has to pass by itself. Every label is a
`confirm_intake` decision (encrypted) on the audit trail, and the gate's check says a person confirmed it.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

from pg.core.errors import TivorError
from pg.intake.identify import KINDS
from pg.recipes.grammar import DOC_TYPE_FIELDS
from pg.storage import get_bytes, put_bytes

# what code's title rules name, plus every record type step 3 can read (04 §6.3), so the person can always pick the
# one the file is (a workbook of a company's statements is `financial_statements`)
KIND_IDS = tuple(dict.fromkeys([name for name, _ in KINDS] + ["bank_book"] + sorted(DOC_TYPE_FIELDS)))
UNITS = ("units", "thousands", "millions", "lakhs", "crores")
CURRENCIES = ("INR", "USD", "EUR", "GBP")
OPEN_STATUSES = ("working", "waiting_ai", "retrying", "escalated", "ready")
MAX_TEXT = 80                                         # the free-text names: system and account (no figures)


def _key(job_id: str, file_id: str) -> str:
    return f"jobs/{job_id}/files/{file_id}/intake_confirmed.json"


def confirmed(job_id: str, file_id: str) -> dict:
    try:
        return json.loads(get_bytes(_key(job_id, file_id)))
    except (FileNotFoundError, OSError, ValueError):
        return {}


def with_label(facts: dict, label: dict) -> dict:
    """The file's facts with the person's values in place, each marked as coming from a person."""
    if not label:
        return facts
    out = dict(facts)
    if label.get("kind"):
        out["kind"] = label["kind"]
    if label.get("period"):
        out["period_from"], out["period_to"], out["period_basis"] = label["period"]["from"], label["period"]["to"], "person"
    if label.get("currency"):
        out["currency"], out["currency_basis"] = label["currency"], "person"
    if label.get("units"):
        out["units"], out["units_basis"] = label["units"], "person"
    return out


def honour(checks: list[dict], label: dict) -> list[dict]:
    """A failed check on a value the person confirmed passes, and says so. Every other check is left as it is."""
    out = []
    for c in checks:
        if not c["pass"] and label.get(c["check_id"]):
            c = {**c, "pass": True, "note": f"a person confirmed this ({c['note']})"}
        out.append(c)
    return out


def _file(conn, file_id: str) -> dict | None:
    try:
        uuid.UUID(str(file_id))
    except ValueError:
        return None
    row = conn.execute(
        """SELECT f.id::text, f.job_id::text, f.client_id::text, j.code, j.owner_id::text, s.id::text, s.status::text
           FROM files f JOIN jobs j ON j.id = f.job_id
           LEFT JOIN job_steps s ON s.job_id = f.job_id AND s.file_id = f.id AND s.step_no = 1
           WHERE f.id = %s""", (file_id,)).fetchone()
    keys = ("id", "job_id", "client_id", "job_code", "owner_id", "step_id", "step_status")
    return dict(zip(keys, row)) if row else None


def _failed(conn, step_id: str | None) -> list[dict]:
    """The checks of the file's latest try, when that try did not pass; [] before any try has failed."""
    if step_id is None:
        return []
    row = conn.execute("""SELECT passed, checks FROM gate_results WHERE job_step_id = %s
                          ORDER BY attempt DESC LIMIT 1""", (step_id,)).fetchone()
    return [] if row is None or row[0] else [c for c in row[1] if not c.get("pass")]


def card(conn, file_id: str, user_id: str) -> dict | None:
    """What the person needs to decide: the file, what could not be settled, and the suggested label."""
    from pg.crypto.files import file_name
    from services.orchestrator.intake_step import _facts

    f = _file(conn, file_id)
    if f is None or f["step_status"] not in OPEN_STATUSES:
        return None
    problems = _failed(conn, f["step_id"])
    if not problems:
        return None
    label = confirmed(f["job_id"], file_id)
    try:
        facts = with_label(_facts(f["job_id"], file_id), label)
    except (FileNotFoundError, OSError, ValueError):
        facts = with_label({}, label)
    disputed = {c["check_id"] for c in problems}
    def shown(check: str, value):                     # a value the check disputed is never filled in for the person:
        return value if check not in disputed or label.get(check) else None   # they pick it (their own pick shows)
    return {"saved": bool(label) and all(label.get(c["check_id"]) for c in problems),  # waits for the next check
            "fileId": file_id, "fileName": file_name(conn, file_id), "problems": [c["note"] for c in problems],
            "suggested": {"kind": shown("kind", facts.get("kind")),
                          "periodFrom": shown("period", facts.get("period_from")),
                          "periodTo": shown("period", facts.get("period_to")),
                          "currency": shown("currency", facts.get("currency")), "units": shown("units", facts.get("units"))},
            "kinds": [{"id": k, "label": k.replace("_", " ").capitalize()} for k in KIND_IDS],
            "units": list(UNITS), "currencies": list(CURRENCIES), "canConfirm": user_id == f["owner_id"]}


def cards(conn, job_id: str, user_id: str) -> list[dict]:
    rows = conn.execute("SELECT id::text FROM files WHERE job_id = %s AND status <> 'excluded' ORDER BY uploaded_at, id",
                        (job_id,)).fetchall()
    return [c for (fid,) in rows if (c := card(conn, fid, user_id)) is not None]


def _invalid(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _clean(label: dict | None) -> dict:
    """The label as stored: picked values only. Dates are real dates; nothing else takes a typed number."""
    label = label or {}
    kind = label.get("kind")
    if kind not in KIND_IDS:
        raise _invalid("Pick what kind of file this is.", "Choose one from the list.")
    units, currency = label.get("units") or None, label.get("currency") or None
    if units is not None and units not in UNITS:
        raise _invalid("Pick the units from the list.", f"Choose one of: {', '.join(UNITS)}.")
    if currency is not None and currency not in CURRENCIES:
        raise _invalid("Pick the currency from the list.", f"Choose one of: {', '.join(CURRENCIES)}.")
    period = label.get("period") or None
    if period is not None:
        try:
            first, last = dt.date.fromisoformat(period.get("from") or ""), dt.date.fromisoformat(period.get("to") or "")
        except (TypeError, ValueError, AttributeError):
            raise _invalid("Give the period's first and last date.", "Use the date boxes.") from None
        if last < first:
            raise _invalid("The period ends before it starts.", "Check the two dates.")
        period = {"from": first.isoformat(), "to": last.isoformat()}
    out = {"kind": kind, "period": period, "currency": currency, "units": units}
    for name in ("system", "account"):
        text = str(label.get(name) or "").strip()
        if len(text) > MAX_TEXT:
            raise _invalid(f"The {name} is too long.", f"Use at most {MAX_TEXT} characters.")
        out[name] = text or None
    return out


def check(conn, user_id: str, file_id: str, label: dict | None, twin_of: str | None) -> dict:
    """Refuses what may not be saved. Returns {"file", "label", "summary"}. Changes nothing."""
    f = _file(conn, file_id)
    if f is None:
        raise TivorError("not_found", "NOT_FOUND", "That file was not found.", "Open the job again.")
    if user_id != f["owner_id"]:
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job can say what a file is.",
                         "Ask the job owner.")
    if f["step_status"] not in OPEN_STATUSES:
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This file is not waiting for a label.", "Open the job again.")
    if not _failed(conn, f["step_id"]):
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The check on this file has not failed.",
                         "Wait for the check; a person picks the label only if it cannot settle the file.")
    clean = _clean(label)
    if twin_of is not None:
        other = _file(conn, twin_of)
        if other is None or other["id"] == f["id"] or other["job_id"] != f["job_id"]:
            raise _invalid("That is not another file of this job.", "Pick the file that holds the same records.")
    return {"file": f, "label": clean, "summary": f"Label one file of job {f['job_code']}: "
            f"{clean['kind'].replace('_', ' ')}" + (". It is paired with its second version." if twin_of else ".")}


def apply(conn, user_id: str, file_id: str, label: dict | None, twin_of: str | None, via: str) -> dict:
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    from services.orchestrator import engine

    checked = check(conn, user_id, file_id, label, twin_of)
    f, clean = checked["file"], checked["label"]
    conn.execute("UPDATE files SET kind_detected = %s, status = 'fingerprinted' WHERE id = %s", (clean["kind"], file_id))
    if clean["period"]:
        conn.execute("UPDATE files SET period_from = %s, period_to = %s WHERE id = %s",
                     (clean["period"]["from"], clean["period"]["to"], file_id))
    if clean["currency"]:
        conn.execute("UPDATE files SET currency = %s WHERE id = %s", (clean["currency"], file_id))
    if clean["units"]:
        conn.execute("UPDATE files SET scale_note = %s WHERE id = %s", (clean["units"], file_id))
    decision_id = str(uuid.uuid4())
    dek, _ = client_dek(conn, f["client_id"])
    payload = encrypt_value(dek, json.dumps({"file_id": file_id, "label": clean, "twin_of": twin_of},
                                            sort_keys=True).encode(), table="human_decisions", column="payload_enc",
                            row_id=decision_id)
    conn.execute("""INSERT INTO human_decisions (id, job_id, job_step_id, kind, payload_enc, decided_by, via)
                    VALUES (%s, %s, %s, 'confirm_intake', %s, %s, %s)""",
                 (decision_id, f["job_id"], f["step_id"], payload, user_id, via))
    put_bytes(_key(f["job_id"], file_id), json.dumps({**clean, "twin_of": twin_of}, sort_keys=True).encode())
    esc = conn.execute("SELECT id::text FROM escalations WHERE job_step_id = %s AND closed_at IS NULL",
                       (f["step_id"],)).fetchone()
    if esc is not None:                                 # 04 §3.18: one more try, with the person's label
        engine.decide_escalation(conn, esc[0], decided_by=user_id, kind="label_by_hand", via=via, audit=False)
    conn.execute("SELECT pg_notify('job_changed', %s)", (f["job_id"],))
    return {"job_id": f["job_id"], "client_id": f["client_id"], "file_id": file_id,
            "label": {k: v for k, v in clean.items() if k != "account"}, "twin_of": twin_of}
