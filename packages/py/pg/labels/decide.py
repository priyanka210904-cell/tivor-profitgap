"""Step 7's payments to sort, and a person's categories for them (02 §19 `labels.queue`, `labels.decide`; 03 §8 #39
pg_label_queue, #40 pg_label_decide_prepare -> pg_label_decide; U7 parity, deviation D16).

    queue(conn, job_id)                                   # the open label questions, largest money first
    decide_check(conn, user, job_id, items)               # what the confirm card shows (nothing is written)
    decide_apply(conn, user, job_id, items, via)          # the person's categories, one decide_label row each

A category is recorded as a `human_decisions` row of kind `decide_label` whose payload names the question
(`{"q_id", "category"}`), encrypted with the client's key and bound to its row (S3): the form step 7 already reads
(pg.labels.db.read_answers; a decision replaces an option answer). Nothing here decides for a person and nothing
closes a question: step 7 runs again with the answers (its gate reads them) and works the figures out again.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

from pg.audit import append
from pg.core import canonical
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.crypto.envelope import encrypt_value, open_text
from pg.crypto.keys import client_dek
from pg.labels.db import _decisions, _sidecar, option_row
from pg.labels.names import normalise
from pg.labels.registry import load_labels

LABEL_FORK = "7:label:party:%"
# "Which class does this account belong to?" (owner decision A1 (a)): option B is "choose its class from the list",
# so the class itself comes from the same list-and-save as a category (2026-11-19: the web had no way to send it and
# step 7 waited for ever on a B answer). The decision payload is {"q_id", "account_class"} (pg.labels.db._one).
CLASS_FORK = "7:account_class:%"


def _job(conn, job_id: str) -> tuple[str, str, str]:
    try:
        row = conn.execute("""SELECT j.client_id::text, j.owner_id::text, c.currency FROM jobs j
                              JOIN clients c ON c.id = j.client_id WHERE j.id = %s::uuid""", (job_id,)).fetchone()
    except Exception:
        row = None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
    return row


def _names(conn, job_id: str) -> dict[str, str]:
    """Party key -> the name as printed (step 7's names; the job's files are still the stand-in, as for steps 6-8)."""
    from pg.efm.verify import job_dir_of
    path = job_dir_of(conn, job_id) / "step7" / "names.json"
    return {n["party_key"]: n["name_as_printed"] for n in json.loads(path.read_text(encoding="utf-8"))} \
        if path.exists() else {}


def _open_questions(conn, job_id: str, client_id: str, *, include_answered: bool = False,
                    fork: str = LABEL_FORK) -> list[dict[str, Any]]:
    """Open label questions no person has decided yet (a decision does not change the question's status; step 7 reads
    it as the answer, pg.labels.db.read_answers). `include_answered`: also the answered and decided ones, which a
    person may change until sign-off (decision 9). `fork`: CLASS_FORK for the account-class questions."""
    dek, _ = client_dek(conn, client_id, create=False)
    decided = _decisions(conn, dek, job_id)
    out = []
    for qid, fork in conn.execute("""SELECT id::text, fork_key FROM questions WHERE job_id = %s AND origin_step = 7
                                     AND fork_key LIKE %s AND status = ANY(%s) ORDER BY ordinal""",
                                  (job_id, fork, ["open", "answered", "assumed"] if include_answered
                                   else ["open"])).fetchall():
        if qid in decided and not include_answered:
            continue
        q = _sidecar(dek, client_id, job_id, qid)["question"]
        out.append({"q_id": qid, "party_key": fork.split(":", 3)[3].split(":")[0], "q": q})
    return out


def _directions(q: dict, reg) -> set[str]:
    """The money directions a question's answer may sort: its own direction (a name asked once per direction), else
    the directions of its options' categories, else both."""
    if q.get("direction"):
        return {q["direction"]}
    found = {reg.categories[o["category"]].direction for o in q.get("options", [])
             if o.get("category") in reg.categories} - {"both"}
    return found or {"in", "out"}


def choices(conn, job_id: str) -> dict[str, list[dict[str, str]]]:
    """Every category each open label question may take, by question id (the web's "choose another category")."""
    client_id, _, _ = _job(conn, job_id)
    reg = load_labels()
    out = {}
    for row in _open_questions(conn, job_id, client_id, include_answered=True):
        ways = _directions(row["q"], reg)
        out[row["q_id"]] = [{"key": k, "label": c.label} for k, c in reg.categories.items()
                            if c.direction in ways and k not in ("unknown", "unsorted_assumed")]
    for row in _open_questions(conn, job_id, client_id, include_answered=True, fork=CLASS_FORK):
        out[row["q_id"]] = [{"key": k, "label": a.label} for k, a in reg.account_classes.items()]
    return out


def queue(conn, job_id: str) -> dict[str, Any]:
    """The payments step 7's sorting passes did not agree on, largest money first, each with its options and the
    category each option stands for. The caller adds each question's recommendation (as pg_questions shows it)."""
    client_id, _, currency = _job(conn, job_id)
    dek, _ = client_dek(conn, client_id, create=False)
    names = _names(conn, job_id)
    items = []
    for row in _open_questions(conn, job_id, client_id):
        q, qid = row["q"], row["q_id"]
        labels = {k: open_text(dek, lab, table="question_options", column="label_enc", row_id=option_row(qid, k))
                  for k, lab in conn.execute("SELECT option_key, label_enc FROM question_options WHERE question_id = %s",
                                             (qid,)).fetchall()}
        items.append({"q_id": qid, "name": names.get(row["party_key"], row["party_key"]),
                      "money": fmt(Decimal(q["money"]), "money_full", currency=currency), "_money": Decimal(q["money"]),
                      "blocks_step": bool(q.get("blocks_gate")),
                      **({"direction": "money in" if q["direction"] == "in" else "money out"} if q.get("direction") else {}),
                      "options": [{"option_key": o["id"], "label": labels.get(o["id"]), "category": o.get("category")}
                                  for o in q["options"]]})
    items.sort(key=lambda i: (-i["_money"], i["name"]))
    for i in items:
        del i["_money"]
    return {"job_id": job_id, "client_id": client_id, "items": items}


def decide_check(conn, user, job_id: str, items: list[dict]) -> dict[str, Any]:
    client_id, owner_id, _ = _job(conn, job_id)
    roles = set(getattr(user, "roles", ()) or ())
    if user.user_id != owner_id and "analyst" not in roles and "admin" not in roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an analyst on the job sorts payments.",
                         "Ask the job owner.")
    if conn.execute("SELECT 1 FROM approvals WHERE job_id = %s AND decision = 'approved'", (job_id,)).fetchone():
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The job is signed off: its answers can no longer change.",
                         "Start a new job to look at this again.")              # decision 9
    if not items:
        raise TivorError("invalid", "SCHEMA", "No payments were given.", "Pass at least one name and its category.")
    reg = load_labels()
    names = _names(conn, job_id)
    open_rows = _open_questions(conn, job_id, client_id, include_answered=True)
    by_id = {r["q_id"]: r for r in open_rows}
    by_name: dict[str, list[dict]] = {}
    for r in open_rows:
        by_name.setdefault(normalise(names.get(r["party_key"], r["party_key"]), reg), []).append(r)
    classes = {r["q_id"]: r for r in _open_questions(conn, job_id, client_id, include_answered=True, fork=CLASS_FORK)}
    chosen, lines = [], []
    for it in items:
        name, category = str((it or {}).get("name") or ""), str((it or {}).get("category") or "")
        account_class = str((it or {}).get("account_class") or "")
        cls_row = classes.get(str((it or {}).get("q_id") or ""))
        if cls_row is not None:          # an account-class question: the chosen key is the account's class
            key = account_class or category
            if key not in reg.account_classes:
                raise TivorError("invalid", "SCHEMA", f"{key!r} is not one of the account classes.",
                                 "Choose a class from the list.")
            if any(c["q_id"] == cls_row["q_id"] for c in chosen):
                raise TivorError("invalid", "SCHEMA", "That account is given twice.", "Give each account once.")
            name = cls_row["q"].get("account") or cls_row["party_key"]
            chosen.append({"q_id": cls_row["q_id"], "name": name, "account_class": key})
            lines.append(f"{name} -> {reg.account_classes[key].label}")
            continue
        if category not in reg.categories or category == "unknown":
            raise TivorError("invalid", "SCHEMA", f"{category!r} is not one of the categories.",
                             "Pass a category as pg_label_queue shows it in each option.")
        way = reg.categories[category].direction
        if (it or {}).get("q_id"):
            row = by_id.get(str(it["q_id"]))
        else:   # a name asked once per direction: the category's direction picks the question
            rows = by_name.get(normalise(name, reg), [])
            row = next((r for r in rows if way in _directions(r["q"], reg)), rows[0] if rows else None)
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", f"No payments to sort are waiting under the name {name!r}.",
                             "List them with pg_label_queue and pass the name as shown there.")
        name = names.get(row["party_key"], row["party_key"]) if not name else name
        if way != "both" and way not in _directions(row["q"], reg):
            raise TivorError("invalid", "SCHEMA", f"{reg.categories[category].label!r} does not fit this money's "
                             "direction (money in or money out).", "Choose a category for the same direction.")
        if any(c["q_id"] == row["q_id"] for c in chosen):
            raise TivorError("invalid", "SCHEMA", f"The name {name!r} is given twice.", "Give each name once.")
        chosen.append({"q_id": row["q_id"], "name": name, "category": category})
        lines.append(f"{name} -> {reg.categories[category].label}")
    return {"client_id": client_id, "items": chosen,
            "summary": "Sort these payments: " + "; ".join(lines) + ". The figures are worked out again."}


def decide_apply(conn, user, job_id: str, items: list[dict], via: str, *, audit: bool = True) -> dict[str, Any]:
    """`audit`: the MCP commit writes its own audit row; the web route's pipeline writes one for the action."""
    info = decide_check(conn, user, job_id, items)
    dek, _ = client_dek(conn, info["client_id"])
    step = conn.execute("""SELECT id FROM job_steps WHERE job_id = %s AND step_no = 7 AND sub_step IS NULL
                           AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    saved = []
    for c in info["items"]:
        did = str(uuid.uuid4())
        what = {"account_class": c["account_class"]} if "account_class" in c else {"category": c["category"]}
        payload = json.dumps({"q_id": c["q_id"], **what}, sort_keys=True).encode("utf-8")
        conn.execute("""INSERT INTO human_decisions (id, job_id, job_step_id, kind, payload_enc, decided_by, via)
                        VALUES (%s, %s, %s, 'decide_label', %s, %s, %s)""",
                     (did, job_id, step[0] if step else None,
                      encrypt_value(dek, payload, table="human_decisions", column="payload_enc", row_id=did),
                      user.user_id, via))
        saved.append({"q_id": c["q_id"], **what, "decision_id": did})
    if audit:
        append(conn, actor_kind="person", channel="mcp", action="labels.decide", outcome="ok", job_id=job_id,
               client_id=info["client_id"], user_id=user.user_id,
               output_sha256=bytes.fromhex(canonical.digest(saved)))
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    return {"job_id": job_id, "saved": saved}
