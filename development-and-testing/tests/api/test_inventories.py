"""The stored cell inventory (04 §6.6 layer 0, table `inventories`; pg.inventories): step 4 stores each engine's
inventory encrypted with the client's key, later steps read that one back, and anything that does not match its
record or its file is refused, never used.

Before 2026-12-02 nothing wrote the `inventories` table: both inventories went to storage as plain JSON
(services/orchestrator/reading.save_readings), and later steps built engine A's inventory again from the original
with no recipe."""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace

import pytest

from pg import inventories, storage
from pg.crypto import DecryptError
from pg.crypto.files import store_file
from pg.db.connect import connect
from pg.parsers import inventory_a
from pg.parsers_b import inventory_b
from services.orchestrator import read_step
from tests.api.conftest import new_job

CSV = b"Date,Narration,Amount\n01/04/2024,Opening,100.00\n02/04/2024,Sale to buyer,4210.50\n"


def _file(api, world, conn) -> tuple[str, str, bytes]:
    job = new_job(api, world)["id"]
    data = CSV + f"# {uuid.uuid4().hex}\n".encode()
    return job, store_file(conn, job, "bank.csv", data, "web", world.owner.id), data


def _invs(data: bytes) -> tuple[dict, dict]:
    sha = hashlib.sha256(data).hexdigest()
    return inventory_a(data, "csv", sha), inventory_b(data, "csv", sha)


def test_both_engines_inventories_are_stored_and_read_back(api, world):
    with connect() as conn:
        _, fid, data = _file(api, world, conn)
        inv_a, inv_b = _invs(data)
        key_a, key_b = inventories.save(conn, fid, inv_a), inventories.save(conn, fid, inv_b)
        assert inventories.load(conn, fid, "A") == inv_a and inventories.load(conn, fid, "B") == inv_b
        rows = conn.execute("SELECT engine, cells, flagged FROM inventories WHERE file_id = %s ORDER BY engine",
                            (fid,)).fetchall()
        assert rows == [(inv_a["engine"], len(inv_a["cells"]), 0), (inv_b["engine"], len(inv_b["cells"]), 0)]
        for key in (key_a, key_b):                      # S3: the client's printed values are never stored in clear
            blob = storage.get_bytes(key)
            assert b"4210.50" not in blob and b"Sale to buyer" not in blob
        assert inventories.printed_cells(conn, fid, ["C000009", "C999999"]) == {"C000009": "4210.50"}


def test_nothing_stored_is_none_not_a_guess(api, world):
    with connect() as conn:
        _, fid, _ = _file(api, world, conn)
        assert inventories.load(conn, fid, "A") is None and inventories.printed_cells(conn, fid, ["C000001"]) is None


def test_a_reading_again_replaces_the_inventory_of_that_engine(api, world):
    with connect() as conn:
        _, fid, data = _file(api, world, conn)
        inv_a, _ = _invs(data)
        inventories.save(conn, fid, inv_a)
        newer = {**inv_a, "engine": "A:stdlib-csv@9.9"}
        inventories.save(conn, fid, newer)
        assert [r[0] for r in conn.execute("SELECT engine FROM inventories WHERE file_id = %s", (fid,))] == \
            ["A:stdlib-csv@9.9"]
        assert inventories.load(conn, fid, "A")["engine"] == "A:stdlib-csv@9.9"


def test_an_inventory_of_other_bytes_is_refused(api, world):
    with connect() as conn:
        _, fid, data = _file(api, world, conn)
        inv_a, _ = _invs(data + b"another line\n")
        with pytest.raises(inventories.InventoryMismatch):
            inventories.save(conn, fid, inv_a)
        assert inventories.load(conn, fid, "A") is None


def test_a_changed_stored_inventory_is_refused(api, world):
    with connect() as conn:
        _, fid, data = _file(api, world, conn)
        inv_a, _ = _invs(data)
        key = inventories.save(conn, fid, inv_a)
        conn.execute("UPDATE inventories SET sha256 = %s WHERE file_id = %s", (b"\x00" * 32, fid))
        with pytest.raises(inventories.InventoryMismatch):      # the row no longer matches the stored bytes
            inventories.load(conn, fid, "A")
        inventories.save(conn, fid, inv_a)
        blob = bytearray(storage.get_bytes(key))
        blob[-1] ^= 1
        storage.put_bytes(key, bytes(blob))
        with pytest.raises(DecryptError):                       # the encrypted object was changed
            inventories.load(conn, fid, "A")


def test_an_inventory_cannot_be_moved_to_another_file(api, world):
    """The encryption is bound to the file and the engine: a copied object does not open as another file's."""
    with connect() as conn:
        _, fid, data = _file(api, world, conn)
        job2, fid2, _ = _file(api, world, conn)
        inventories.save(conn, fid, _invs(data)[0])
        row = conn.execute("SELECT engine, r2_key, sha256 FROM inventories WHERE file_id = %s", (fid,)).fetchone()
        conn.execute("INSERT INTO inventories (file_id, engine, r2_key, sha256, cells, flagged) "
                     "VALUES (%s, %s, %s, %s, 1, 0)", (fid2, row[0], row[1], row[2]))
        with pytest.raises((DecryptError, inventories.InventoryMismatch)):
            inventories.load(conn, fid2, "A")


def test_step_4_stores_both_inventories(api, world, monkeypatch):
    """Step 4's gate stores what both engines read, whether or not the readings then pass."""
    with connect() as conn:
        job, fid, data = _file(api, world, conn)
        monkeypatch.setattr(read_step, "plans", lambda c, j, f: {"template_id": "t", "recipe_a": None,
                                                                 "recipe_b": None})
        monkeypatch.setattr(read_step, "save_readings", lambda *a, **k: None)
        ctx = SimpleNamespace(conn=conn, job={"id": job, "client_id": None}, step={"file_id": fid}, tasks=[])
        read_step.ReadStep().gate(ctx)
        inv_a, inv_b = _invs(data)
        assert inventories.load(conn, fid, "A")["cells"] == inv_a["cells"]
        assert inventories.load(conn, fid, "B")["cells"] == inv_b["cells"]
