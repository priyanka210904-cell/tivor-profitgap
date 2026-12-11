"""The client's permanent fact file (04 §8; 02 §5.4 `client_facts`; actions `facts.list` / `facts.add`, 02 §19;
"Things the owner told us", 05 §6.7.3).

    add(conn, client_id, form, user_id, via)    # one new fact, append-only; refuses one already saved
    current(conn, client_id)                    # the client's facts in the 04 §8 shape, with their derived status
    write_job_facts(conn, client_id, path)      # the job folder's facts.json that step 7 and later steps read

Facts are never edited or deleted, only added (the table is append-only by trigger). The body (statement, typed value,
scope, source) is encrypted with the client's data key and bound to its row (CLAUDE.md S3). Free text is never turned
into a number. Only the kinds below have a form so far; the other 04 §8 kinds (rates, formulas, facilities, ...) are
refused with a plain message until their typed forms are built.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pg.core import canonical
from pg.core.errors import TivorError
from pg.crypto.envelope import encrypt_value, open_text
from pg.crypto.keys import client_dek

# form kind -> (stored kind, fixed subject or None when the person names it, affects_numbers). 04 §8 kinds; how
# step 7 reads them: `related_party` (value = the name), `routing` with subject `lender` (value = the lender's name),
# `alias` (subject = the other spelling, value = the name it stands for), `classification` (subject = the name, value =
# a labels.yaml category), pg.labels.step7.
FORMS: dict[str, tuple[str, str | None, bool]] = {
    "owner_fact": ("owner_fact", "owner_fact", False),
    "goal": ("goal", "goal", False),
    "related_party": ("related_party", "related_party", True),
    "lender": ("routing", "lender", True),
    "alias": ("alias", None, False),
    "classification": ("classification", None, True),
}
# categories a person may pick for a name (labels.yaml); never the two that mean "not sorted"
NOT_PICKABLE = {"unknown", "unsorted_assumed"}
NAME_MAX = 120
TEXT_MAX = 500


def _invalid(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _text(form: dict, key: str, limit: int) -> str:
    v = form.get(key)
    v = v.strip() if isinstance(v, str) else ""
    if not v or len(v) > limit:
        raise _invalid(f"Fill in {key.replace('_', ' ')} (at most {limit} characters).", "Check the form and try again.")
    return v


def _shape(form: dict) -> dict[str, Any]:
    """The person's form as a 04 §8 fact: kind, subject, value, statement. Refuses kinds with no form yet."""
    kind = form.get("kind")
    if kind not in FORMS:
        raise _invalid("This kind of fact can't be added here yet.",
                       "Choose one of the kinds in the form: something about the business, a goal, a related company "
                       "or person, a lender, or another name for the same business.")
    stored, subject, affects = FORMS[kind]
    if kind in ("owner_fact", "goal"):
        text = _text(form, "text", TEXT_MAX)
        return {"kind": stored, "subject": subject, "affects_numbers": affects, "value": {"type": "text", "v": text},
                "statement": text}
    name = _text(form, "name", NAME_MAX)
    if kind == "classification":
        from pg.labels.registry import load_labels
        reg = load_labels()
        cat = form.get("category")
        if cat not in reg.categories or cat in NOT_PICKABLE:
            raise _invalid("Pick a category from the list.", "Choose one of the listed categories.")
        return {"kind": stored, "subject": name, "affects_numbers": affects, "value": {"type": "enum", "v": cat},
                "value_type": "enum", "statement": f"{name}: {reg.categories[cat].label}."}
    if kind == "alias":
        other = _text(form, "other_name", NAME_MAX)
        if other.casefold() == name.casefold():
            raise _invalid("The two names are the same.", "Give the other spelling and the name it stands for.")
        return {"kind": stored, "subject": other, "affects_numbers": affects, "value": {"type": "text", "v": name},
                "statement": f"{other} is another name for {name}."}
    statement = {"related_party": f"{name} is a related company or person.",
                 "lender": f"{name} is a lender: its loans, repayments and interest go through the bank."}[kind]
    return {"kind": stored, "subject": subject, "affects_numbers": affects, "value": {"type": "text", "v": name},
            "statement": statement}


def current(conn, client_id: str) -> list[dict[str, Any]]:
    """Every fact of a kind above, newest first, as 04 §8 objects (`status` from the client_facts_current view)."""
    dek = None
    rows = conn.execute(
        """SELECT f.id, f.fact_code, f.kind, f.subject, f.body_enc, f.confidence, f.source, f.channel, f.status,
                  f.recorded_at, coalesce(u.display_name, ''), f.recorded_by::text, f.job_id::text
           FROM client_facts_current f LEFT JOIN users u ON u.id = f.recorded_by
           WHERE f.client_id = %s AND f.kind = ANY(%s) ORDER BY f.recorded_at DESC, f.id DESC""",
        (client_id, sorted({v[0] for v in FORMS.values()} | {"question_answer", "rate"}))).fetchall()
    out = []
    for rid, code, kind, subject, body, conf, source, channel, status, at, who, by_id, job in rows:
        if dek is None:
            dek, _ = client_dek(conn, client_id, create=False)
        b = json.loads(open_text(dek, body, table="client_facts", column="body_enc", row_id=str(rid)))
        out.append({"fact_id": code, "client_id": str(client_id), "kind": kind, "subject": subject,
                    "statement": b.get("statement", ""), "value": b.get("value"), "scope": b.get("scope", {}),
                    "source": {"who": source, "channel": channel}, "confidence": conf, "status": status,
                    "recorded_by": who, "recorded_by_id": by_id, "recorded_at": at.isoformat(), "job_id": job})
    return out


def add(conn, client_id: str, form: dict, *, user_id: str, via: str, job_id: str | None = None) -> dict[str, Any]:
    """Append one fact. A fact already saved (same kind, subject and value, still active) is refused, never doubled."""
    fact = _shape(form)
    for f in current(conn, client_id):
        if (f["status"] == "active" and f["kind"] == fact["kind"] and f["subject"].casefold() == fact["subject"].casefold()
                and str((f["value"] or {}).get("v", "")).casefold() == fact["value"]["v"].casefold()):
            raise TivorError("changed", "ALREADY_SAVED", "This fact is already saved.", "Nothing to do.")
    n = conn.execute("SELECT count(DISTINCT fact_code) FROM client_facts WHERE client_id = %s", (client_id,)).fetchone()[0]
    code = f"F-{n + 1:04d}"
    while conn.execute("SELECT 1 FROM client_facts WHERE client_id = %s AND fact_code = %s",
                       (client_id, code)).fetchone():
        n += 1
        code = f"F-{n + 1:04d}"
    rid = conn.execute("SELECT nextval(pg_get_serial_sequence('client_facts', 'id'))").fetchone()[0]
    dek, _ = client_dek(conn, client_id)
    body = json.dumps({"statement": fact["statement"], "value": fact["value"], "scope": {"periods": []}},
                      sort_keys=True).encode("utf-8")
    conn.execute(
        """INSERT INTO client_facts (id, fact_code, client_id, kind, affects_numbers, subject, value_type, body_enc,
                                     confidence, source, channel, job_id, recorded_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'owner_stated', 'worker', %s, %s, %s)""",
        (rid, code, client_id, fact["kind"], fact["affects_numbers"], fact["subject"], fact.get("value_type", "text"),
         encrypt_value(dek, body, table="client_facts", column="body_enc", row_id=str(rid)),
         "chat" if via == "chat" else "web", job_id, user_id))
    return {"fact_id": code, "kind": fact["kind"], "subject": fact["subject"], "statement": fact["statement"]}


def categories() -> list[dict[str, str]]:
    """The categories the form offers for a `classification` fact, in labels.yaml order."""
    from pg.labels.registry import load_labels
    return [{"key": k, "label": c.label, "direction": c.direction}
            for k, c in load_labels().categories.items() if k not in NOT_PICKABLE]


def write_job_facts(conn, client_id: str, path: Path) -> list[dict[str, Any]]:
    """The client's facts as the job folder's facts.json (oldest first, so the file is the same on every run until a
    fact is added). Step 7 reads it before labelling (04 §8: checked before labelling and analysis)."""
    facts = sorted(current(conn, client_id), key=lambda f: f["fact_id"])
    # `recorded_by` = the person who entered it (a user id): step 7 counts only person-recorded facts as backing
    keep = [dict({k: f[k] for k in ("fact_id", "client_id", "kind", "subject", "statement", "value", "scope",
                                    "confidence", "status", "job_id")}, recorded_by=f["recorded_by_id"]) for f in facts]
    canonical.write(path, keep)
    return keep


def _record(conn, client_id: str, job_id: str, *, kind: str, subject: str, value: dict, statement: str,
            scope: dict, user_id: str) -> str | None:
    """One person-recorded fact for this job; None when an active one with this kind, subject and value exists."""
    if any(f["kind"] == kind and f["subject"] == subject and f.get("job_id") == job_id and f["status"] == "active"
           and (f["value"] or {}).get("v") == value["v"] for f in current(conn, client_id)):
        return None
    code = f"F-{conn.execute('SELECT count(DISTINCT fact_code) FROM client_facts WHERE client_id = %s', (client_id,)).fetchone()[0] + 1:04d}"
    while conn.execute("SELECT 1 FROM client_facts WHERE client_id = %s AND fact_code = %s", (client_id, code)).fetchone():
        code = f"F-{int(code[2:]) + 1:04d}"
    rid = conn.execute("SELECT nextval(pg_get_serial_sequence('client_facts', 'id'))").fetchone()[0]
    dek, _ = client_dek(conn, client_id)
    body = json.dumps({"statement": statement, "value": value, "scope": scope}, sort_keys=True).encode("utf-8")
    conn.execute(
        """INSERT INTO client_facts (id, fact_code, client_id, kind, affects_numbers, subject, value_type, body_enc,
                                     confidence, source, channel, job_id, recorded_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'owner_stated', 'question_answer', 'web', %s, %s)""",
        (rid, code, client_id, kind, kind == "rate", subject, value["type"],
         encrypt_value(dek, body, table="client_facts", column="body_enc", row_id=str(rid)), job_id, user_id))
    return code


def record_go_ahead(conn, client_id: str, job_id: str, period: str, *, user_id: str) -> str | None:
    """Owner decision E: a named person's "go ahead without bank records" for one fiscal year of one job, the answer
    to step 8's question `xtest:no_bank_records@<period>` (pg.xtests reads it from facts.json). None if already saved."""
    from pg.xtests import GO_AHEAD
    return _record(conn, client_id, job_id, kind="question_answer", subject=f"xtest:no_bank_records@{period}",
                   value={"type": "enum", "v": GO_AHEAD}, statement=f"Go ahead without bank records for {period}.",
                   scope={"periods": [period]}, user_id=user_id)


def record_sales_go_ahead(conn, client_id: str, job_id: str, period: str, *, user_id: str) -> str | None:
    """Owner rule 2026-11-19 (as decision E for bank records): a named person's "go ahead without this year's sales
    records" for one fiscal year of one job. Step 10's input gate (S09) then waives the sales minimum for that year
    only; the year's sales stay not measurable and the go-ahead is listed for sign-off. None if already saved."""
    return _record(conn, client_id, job_id, kind="question_answer", subject=f"analysis:no_sales_records@{period}",
                   value={"type": "enum", "v": "go_ahead"}, statement=f"Go ahead without sales records for {period}.",
                   scope={"periods": [period]}, user_id=user_id)


def record_rate(conn, client_id: str, job_id: str, file_id: str, currency: str, rate: str, *,
                user_id: str) -> str | None:
    """A named person's rate for one sales register's currency into the job's currency, for a file that prints its
    converted totals but not the rate (pg.compute.inputs.with_person_rates). `rate` is an exact decimal string."""
    from decimal import Decimal, InvalidOperation
    try:
        if Decimal(rate) <= 0:
            raise InvalidOperation
    except InvalidOperation:
        raise _invalid(f"{rate!r} is not a rate.", "Give the rate as a positive decimal, e.g. 90 or 81.5.") from None
    return _record(conn, client_id, job_id, kind="rate", subject=f"sales_rate:{file_id}:{currency}",
                   value={"type": "ratio", "v": rate}, statement=f"{currency} converts to the job's currency at {rate}.",
                   scope={"file_id": file_id}, user_id=user_id)

__all__ = ["FORMS", "add", "categories", "current", "record_go_ahead", "record_rate", "record_sales_go_ahead",
           "write_job_facts"]
