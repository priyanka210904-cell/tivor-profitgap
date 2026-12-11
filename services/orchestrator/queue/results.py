"""Reading what an AI submitted (the stored payload behind an accepted submission)."""

from __future__ import annotations

import json

from pg.crypto import sealed


def accepted_payload(conn, task_id: str) -> dict | None:
    row = conn.execute(
        """SELECT payload_r2_key FROM submissions WHERE task_id = %s AND verdict = 'accepted'
           ORDER BY attempt DESC LIMIT 1""", (task_id,)).fetchone()
    if row is None:
        return None
    payload = json.loads(sealed.get(conn, row[0]))
    if isinstance(payload.get("recipe"), dict) and payload.get("recipe_extensions"):
        from pg.recipes import with_extensions
        payload = {**payload, "recipe": with_extensions(payload["recipe"], payload["recipe_extensions"])}
    return payload
