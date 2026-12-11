"""The re-read service `locator.reread` (02 §11.2, 04 §6.2, §6.8 rule 1, A-12): what is printed at one place of a
job's stored original. The hook `locator_reread` (services/orchestrator/hooks.py) points here; until 2026-11-27 this
module did not exist, so every proof that cited a place in a file was refused ("the re-read service is not
available") at steps 10b and 12b (pg.prescribe.recommend._confirm_locator).

    reread(conn, job_id, {"file_id": ..., "kind": "csv", "line": 12, "field": 3}) -> "4,21,300.00" | None

The place is matched against engine A's cell inventory of the original bytes (the one step 4 stored): every key of the locator (except
`file_id`) must equal the cell's own locator. Exactly one cell there gives its printed characters; none, or more than
one, gives None (never a guess). A file of another job is never read.
"""

from __future__ import annotations

from collections import OrderedDict

_CACHE: OrderedDict[str, dict | None] = OrderedDict()      # sha256 -> inventory (a sign-off reads the same files often)
_CACHE_SIZE = 8


def _inventory(conn, file_id: str) -> dict | None:
    """Step 4's stored inventory (pg.inventories); for a job read before inventories were stored, engine A's
    inventory built again from the original."""
    from pg import inventories
    from pg.crypto.files import read_file
    from pg.parsers import inventory_a

    if (stored := inventories.load(conn, file_id, "A")) is not None:
        return stored

    row = conn.execute("SELECT format::text, encode(sha256, 'hex') FROM files WHERE id = %s", (file_id,)).fetchone()
    if row is None:
        return None
    fmt, sha = row
    if sha in _CACHE:
        _CACHE.move_to_end(sha)
        return _CACHE[sha]
    try:
        inv = inventory_a(read_file(conn, file_id), fmt, sha, render_check=False)
    except FileNotFoundError:
        inv = None
    _CACHE[sha] = inv
    if len(_CACHE) > _CACHE_SIZE:
        _CACHE.popitem(last=False)
    return inv


def reread(conn, job_id: str, locator: dict) -> str | None:
    if not isinstance(locator, dict):
        return None
    file_id = locator.get("file_id")
    place = {k: v for k, v in locator.items() if k != "file_id"}
    if not file_id or not place:
        return None
    if conn.execute("SELECT 1 FROM files WHERE id = %s AND job_id = %s", (str(file_id), job_id)).fetchone() is None:
        return None
    inv = _inventory(conn, str(file_id))
    if not inv:
        return None
    hits = [c["printed_text"] for c in inv["cells"].values()
            if all(c.get("locator", {}).get(k) == v for k, v in place.items())]
    return hits[0] if len(hits) == 1 else None
