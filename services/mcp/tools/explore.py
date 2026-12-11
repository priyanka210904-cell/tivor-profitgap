"""Explore in chat (03 §8.8; panel C8): #72 pg_explore_ledger, #73 pg_provenance, #74 pg_recon. Read-only, members
of the client, after the numbers are locked (G6). Summary path only (03 §9.4): a short page here; the panel loads
more straight from Tivor. The code is pg.outputs.explore, shared with the web twins `explore.*`.
"""

from __future__ import annotations

from typing import TypedDict

from pg.db.connect import connect
from pg.outputs import explore as E
from pg.outputs import jobs as J
from services.mcp.caller import current_caller, require_client
from services.mcp.server import mcp


def _job(conn, me, job_id: str) -> dict:
    job = J.load_job(conn, job_id)
    require_client(conn, me, job["client_id"])
    return job


class Ledger(TypedDict):
    job_id: str
    locked_version: str
    fingerprint: str
    total: str
    page: str
    has_more: bool
    rows: list[dict]
    note: str


@mcp.catalog_tool
def pg_explore_ledger(job_id: str, filter: dict[str, str] | None = None, page: int = 1) -> Ledger:
    me = current_caller()
    with connect() as conn:
        return E.ledger(conn, _job(conn, me, job_id), filter, page)


@mcp.catalog_tool
def pg_provenance(job_id: str, figure_id: str | None = None, record_id: str | None = None) -> dict:
    me = current_caller()
    with connect() as conn:
        return E.provenance(conn, _job(conn, me, job_id), figure_id, record_id)


class Recon(TypedDict, total=False):
    job_id: str
    name: str
    built: bool
    locked_version: str
    matched: list[dict]
    unmatched: list[dict]
    note: str


@mcp.catalog_tool
def pg_recon(job_id: str, name: str) -> Recon:
    me = current_caller()
    with connect() as conn:
        return E.recon(conn, _job(conn, me, job_id), name)


__all__ = ["pg_explore_ledger", "pg_provenance", "pg_recon"]
