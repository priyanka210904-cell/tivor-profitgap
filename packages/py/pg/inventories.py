"""The stored cell inventory ("layer 0", 04 §6.6; table `inventories`, 02 §5.4): what each engine found in a file.

    save(conn, file_id, inventory)          # after step 4 reads the file: encrypted object + one `inventories` row
    load(conn, file_id, "A")                # the inventory engine A wrote at step 4, or None if none was stored
    printed_cells(conn, file_id, ids)       # {cell id: printed characters} of the ids that exist in engine A's
    write_sidecar(original, inv)            # step 6: engine A's inventory beside the original in the job folder
    read_sidecar(original)                  # steps 6-8: that inventory, only if made from exactly those bytes

Why it is stored instead of built again: a record's `inventory_ids` (04 §6.2) name cells of the inventory the
reader actually used at step 4. Re-reading the original later with no recipe can give a different inventory (a
fixed-width `.txt` read as delimited text), so later steps must look the ids up in the stored one.

Storage: the inventory holds the client's printed values, so it is encrypted with the client's data key (CLAUDE.md
S3), bound to the file and the engine, at `c/<client>/j/<job>/inv/<file>/<engine>.json`. The row keeps the SHA-256 of
the plaintext, the number of cells and the number of flagged cells.

Load refuses, never guesses: an inventory whose bytes do not match the row's SHA-256, or that was made from other
bytes than the file's recorded SHA-256, raises InventoryMismatch. "Nothing stored" is None (the caller decides).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from pg import storage
from pg.core import canonical
from pg.crypto.envelope import decrypt_object, encrypt_object
from pg.crypto.keys import client_dek

ROLES = ("A", "B")


class InventoryMismatch(Exception):
    """A stored inventory does not match its row or its file: it is never used."""


def _plain(value: Any) -> Any:
    """Canonical-JSON-safe: Decimals as their exact digits, dates as ISO, tuples as lists."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _role(engine: str) -> str:
    role = engine.split(":", 1)[0]
    if role not in ROLES or ":" not in engine:
        raise ValueError(f"an inventory's engine must start with 'A:' or 'B:', not {engine!r}")
    return role


def _bind(file_id: str, engine: str) -> str:
    return f"inventories:{file_id}:{engine}"


def _file(conn, file_id: str) -> tuple[str, str, str]:
    row = conn.execute("SELECT client_id::text, job_id::text, encode(sha256, 'hex') FROM files WHERE id = %s",
                       (str(file_id),)).fetchone()
    if row is None:
        raise FileNotFoundError(f"no stored file {file_id!r}")
    return row


def cell_count(inventory: dict) -> tuple[int, int]:
    """(cells, flagged cells) of an inventory."""
    cells = inventory.get("cells") or {}
    values = cells.values() if isinstance(cells, dict) else cells
    values = list(values)
    return len(values), sum(1 for c in values if c.get("flags"))


def save(conn, file_id: str, inventory: dict | None) -> str | None:
    """Store one engine's inventory of a file (replacing that engine's earlier one). Returns the storage key, or
    None when the reader produced no inventory (cannot extract)."""
    if not inventory:
        return None
    engine = inventory.get("engine") or ""
    _role(engine)
    client_id, job_id, file_sha = _file(conn, file_id)
    if inventory.get("file_sha256") and inventory["file_sha256"] != file_sha:
        raise InventoryMismatch(f"the {engine} inventory was made from other bytes than file {file_id}")
    data = canonical.dumps(_plain(inventory))
    dek, key_version = client_dek(conn, client_id)
    key = f"c/{client_id}/j/{job_id}/inv/{file_id}/{re.sub(r'[^A-Za-z0-9._@-]', '_', engine)}.json"
    storage.put_bytes(key, encrypt_object(dek, data, key_version=key_version, bind=_bind(file_id, engine)))
    cells, flagged = cell_count(inventory)
    conn.execute("DELETE FROM inventories WHERE file_id = %s AND engine LIKE %s AND engine <> %s",
                 (str(file_id), _role(engine) + ":%", engine))     # one inventory per role: the latest reading's
    conn.execute(
        """INSERT INTO inventories (file_id, engine, r2_key, sha256, cells, flagged)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (file_id, engine) DO UPDATE SET r2_key = EXCLUDED.r2_key, sha256 = EXCLUDED.sha256,
               cells = EXCLUDED.cells, flagged = EXCLUDED.flagged, created_at = now()""",
        (str(file_id), engine, key, hashlib.sha256(data).digest(), cells, flagged))
    return key


def load(conn, file_id: str, role: str = "A") -> dict | None:
    """The inventory engine `role` wrote for this file at step 4, or None when none was stored."""
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    row = conn.execute(
        """SELECT engine, r2_key, sha256 FROM inventories WHERE file_id = %s AND engine LIKE %s
           ORDER BY created_at DESC LIMIT 1""", (str(file_id), role + ":%")).fetchone()
    if row is None:
        return None
    engine, key, want = row
    client_id, _, file_sha = _file(conn, file_id)
    dek, _ = client_dek(conn, client_id, create=False)
    data = decrypt_object(dek, storage.get_bytes(key), bind=_bind(file_id, engine))
    if hashlib.sha256(data).digest() != bytes(want):
        raise InventoryMismatch(f"the stored {engine} inventory of file {file_id} does not match its record")
    inventory = json.loads(data)
    if inventory.get("file_sha256") not in (None, file_sha):
        raise InventoryMismatch(f"the stored {engine} inventory of file {file_id} was made from other bytes")
    return inventory


SIDECAR = ".inventory_a.json"


def sidecar_path(original: Path) -> Path:
    """Where step 6 puts engine A's stored inventory in the job folder: beside the original it describes."""
    return original.with_name(original.name + SIDECAR)


def write_sidecar(original: Path, inventory: dict) -> None:
    """Step 6: engine A's stored inventory beside its original, for steps 6-8 (they work in the job folder)."""
    sidecar_path(original).write_bytes(canonical.dumps(_plain(inventory)))


def read_sidecar(original: Path) -> dict | None:
    """The inventory beside an original, only when it was made from exactly these bytes. None when there is none
    (a job read before inventories were stored: the caller builds one as before). InventoryMismatch when it belongs
    to other bytes: it is never used."""
    path = sidecar_path(original)
    if not path.is_file() or not original.is_file():
        return None
    inventory = json.loads(path.read_bytes())
    if inventory.get("file_sha256") != hashlib.sha256(original.read_bytes()).hexdigest():
        raise InventoryMismatch(f"the inventory beside {original.name} was made from other bytes")
    return inventory


def printed_cells(conn, file_id: str, ids: list[str], role: str = "A") -> dict[str, str] | None:
    """{cell id: printed characters} of the given ids that exist in the stored inventory (unknown ids are left out,
    so the caller sees they are missing). None when no inventory is stored."""
    inventory = load(conn, file_id, role)
    if inventory is None:
        return None
    cells = inventory.get("cells") or {}
    return {i: cells[i]["printed_text"] for i in ids if i in cells}
