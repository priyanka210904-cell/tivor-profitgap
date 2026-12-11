"""Put a sample's fact file (04 §8 fact objects, e.g. development-and-testing/testdata/sample_in/facts.json) into the
client's fact file in the database, as the team records them (table client_facts; synthetic clients only, S6).

    add_facts(conn, client_id, facts, recorded_by)

Idempotent: a fact code the client already has is left as it is (the table is append-only).
"""

from __future__ import annotations

import json

CHANNELS = {"call", "email", "web", "chat", "document"}


def add_facts(conn, client_id: str, facts: list[dict], recorded_by: str) -> int:
    added = 0
    for f in facts:
        if conn.execute("SELECT 1 FROM client_facts WHERE client_id = %s AND fact_code = %s",
                        (client_id, f["fact_id"])).fetchone():
            continue
        body = {"statement": f.get("statement"), "value": f["value"], "scope": f.get("scope") or {}}
        src = f.get("source") or {}
        conn.execute(
            """INSERT INTO client_facts (fact_code, client_id, kind, affects_numbers, subject, value_type, body_enc,
                                         confidence, source, channel, job_id, recorded_by)
               VALUES (%s, %s, %s, true, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (f["fact_id"], client_id, f["kind"], f["subject"], f["value"]["type"],
             json.dumps(body, sort_keys=True).encode(), f.get("confidence") or "owner_stated",
             src.get("who") if src.get("who") in ("owner", "client", "worker") else "owner",
             src.get("channel") if src.get("channel") in CHANNELS else "call", f.get("job_id"), recorded_by))
        added += 1
    return added
