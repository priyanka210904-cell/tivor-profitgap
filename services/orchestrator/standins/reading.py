"""The two readings of a file (04 §3 steps 3-5): which recipe each reader runs, on which engine.

    plans(conn, job_id, file_id)        # {"fingerprint", "recipe_a", "recipe_b" (template only), "template_id",
                                        #  "recipe_task_ids"} or None when no confirmed plan exists yet
    reading_a(conn, file_id, recipe)    # code: recipe A on the primary exact engine
    reading_b(conn, file_id, recipe)    # code: recipe B on the second engine
"""

from __future__ import annotations

import json

from pg.intake.fingerprint import layout_fingerprint
from pg.standins.inventory_b import load_inventory_b
from pg.standins.interpret import interpret, load_inventory


def template(conn, fingerprint: str) -> dict | None:
    row = conn.execute(
        """SELECT t.id::text, a.body, b.body, a.id::text, b.id::text FROM recipe_templates t
           JOIN recipes a ON a.id = t.recipe_a_id JOIN recipes b ON b.id = t.recipe_b_id
           WHERE t.format_fingerprint = %s AND t.status = 'active' ORDER BY t.created_at DESC LIMIT 1""",
        (fingerprint,)).fetchone()
    return None if row is None else {"template_id": row[0], "recipe_a": row[1], "recipe_b": row[2],
                                     "recipe_a_id": row[3], "recipe_b_id": row[4]}


def recipe_tasks(conn, job_id: str, file_id: str) -> list[str]:
    return [r[0] for r in conn.execute(
        """SELECT t.id::text FROM tasks t JOIN job_steps s ON s.id = t.job_step_id
           WHERE t.job_id = %s AND s.step_no = 3 AND s.file_id = %s AND t.kind IN ('recipe', 'recipe_test')""",
        (job_id, file_id))]


def plans(conn, job_id: str, file_id: str) -> dict | None:
    fingerprint = layout_fingerprint(load_inventory(conn, file_id))
    found = template(conn, fingerprint)
    tasks = recipe_tasks(conn, job_id, file_id)
    if found:
        return {"fingerprint": fingerprint, **found, "recipe_task_ids": tasks}
    row = conn.execute(
        """SELECT r.id::text, r.body FROM recipes r WHERE r.format_fingerprint = %s
             AND r.status IN ('confirmed', 'template')
           ORDER BY (r.proposed_task_id = ANY(%s::uuid[])) IS TRUE DESC, r.version DESC LIMIT 1""",
        (fingerprint, tasks or [None])).fetchone()
    if row is None:
        return None
    return {"fingerprint": fingerprint, "template_id": None, "recipe_a_id": row[0], "recipe_a": row[1],
            "recipe_b": None, "recipe_task_ids": tasks}


def reading_a(conn, file_id: str, recipe: dict):
    inv = load_inventory(conn, file_id)
    return inv, interpret(recipe, inv)


def reading_b(conn, file_id: str, recipe: dict):
    inv = load_inventory_b(conn, file_id)
    return inv, interpret(recipe, inv)


def dump(value) -> bytes:
    return json.dumps(value, sort_keys=True, indent=1, default=str).encode()
