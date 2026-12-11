"""Task inputs ("slices", 03 §6.4): the only units an AI session can read. Every input of a task, file or not,
is one slice with one route. What the server serves under a lease is recorded in `slice_serves`; that record,
never what the AI says, decides the route a piece of work used (03 §6.4, CLAUDE.md W2).

    from services.orchestrator.queue.slices import add_slice
    slice_id = add_slice(conn, job_id=job, kind="problem", route="blind", content=problem_text)
"""

from __future__ import annotations

import hashlib
import json

from pg.storage import get_bytes, put_bytes

MAX_SLICE_TOKENS = 20_000            # 03 §4.8; also a CHECK on slices.token_estimate
CHARS_PER_TOKEN = 4                  # estimate used for the limit


def token_estimate(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


PNG = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10])     # the 8-byte PNG signature


def image_tokens(png: bytes) -> int:
    """Claude's image cost estimate: width x height / 750 tokens."""
    width, height = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    return -(-(width * height) // 750)


def add_slice(conn, *, job_id: str, kind: str, route: str, content: str | bytes, file_id: str | None = None,
              locator_range: dict | None = None) -> str:
    """Store one task input and return its slice id. Text, or a PNG page image (route page_image). Content over the
    token limit must be split by the caller."""
    if isinstance(content, bytes):
        if not content.startswith(PNG):
            raise ValueError("a binary slice must be a PNG image")
        tokens, data = image_tokens(content), content
    else:
        tokens, data = token_estimate(content), content.encode("utf-8")
    if tokens > MAX_SLICE_TOKENS:
        raise ValueError(f"slice is about {tokens} tokens; split it into slices of at most {MAX_SLICE_TOKENS}")
    digest = hashlib.sha256(data).digest()
    key = f"slices/{digest.hex()}"
    put_bytes(key, data)
    client_id = conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    return str(conn.execute(
        """INSERT INTO slices (kind, file_id, job_id, client_id, route, locator_range, r2_key, sha256, token_estimate)
           VALUES (%s, %s, %s, %s, %s::route_t, %s::jsonb, %s, %s, %s) RETURNING id""",
        (kind, file_id, job_id, client_id, route, json.dumps(locator_range or {}), key, digest, tokens),
    ).fetchone()[0])


def read_slice(conn, slice_id: str) -> tuple[dict, str | bytes]:
    """(meta, content): content is text, or the PNG bytes of a page image (meta["image"] is True)."""
    row = conn.execute(
        "SELECT kind, route::text, r2_key, sha256, locator_range FROM slices WHERE id = %s", (slice_id,)
    ).fetchone()
    data = get_bytes(row[2])
    meta = {"kind": row[0], "route": row[1], "sha256": bytes(row[3]).hex(), "locator_range": row[4],
            "image": data.startswith(PNG)}
    return meta, data if meta["image"] else data.decode("utf-8")


def record_serve(conn, lease_id: str, slice_id: str, page: int) -> None:
    conn.execute("INSERT INTO slice_serves (lease_id, slice_id, page) VALUES (%s, %s, %s)", (lease_id, slice_id, page))


def served_routes(conn, task_id: str) -> set[str]:
    """Every route served to any lease of this task: the route evidence of 03 §6.4."""
    rows = conn.execute(
        """SELECT DISTINCT s.route::text FROM slice_serves v JOIN leases l ON l.id = v.lease_id
           JOIN slices s ON s.id = v.slice_id WHERE l.task_id = %s""", (task_id,),
    ).fetchall()
    return {r[0] for r in rows}
