"""The re-read service behind the hook `locator_reread` (pg.checks.locator): a cited place in a job's stored original
gives its printed characters only when exactly one cell is there; another job's file is never read. Before
2026-11-27 the hook pointed at a module that did not exist, so every proof citing a place in a file was refused."""

from __future__ import annotations

import uuid

from pg.checks.locator import reread
from pg.crypto.files import store_file
from pg.db.connect import connect
from services.orchestrator import hooks
from tests.api.conftest import new_job

CSV = b"Date,Narration,Amount\n01/04/2024,Opening,100.00\n02/04/2024,Sale to buyer,4210.50\n"


def test_a_cited_place_is_read_from_the_stored_original(api, world):
    job = new_job(api, world)["id"]
    with connect() as conn:
        fid = store_file(conn, job, "bank.csv", CSV + f"# {uuid.uuid4().hex}\n".encode(), "web", world.owner.id)
        assert reread(conn, job, {"file_id": fid, "kind": "csv", "line": 3, "field": 3}) == "4210.50"
        assert reread(conn, job, {"file_id": fid, "kind": "csv", "line": 9, "field": 3}) is None     # nothing there
        assert reread(conn, job, {"file_id": fid, "kind": "csv"}) is None                         # many cells: no guess
        assert hooks.get("locator_reread") is reread                                              # the hook resolves


def test_another_jobs_file_is_never_read(api, world):
    job, other = new_job(api, world)["id"], new_job(api, world)["id"]
    with connect() as conn:
        fid = store_file(conn, other, "bank.csv", CSV + f"# {uuid.uuid4().hex}\n".encode(), "web", world.owner.id)
        assert reread(conn, job, {"file_id": fid, "kind": "csv", "line": 3, "field": 3}) is None
