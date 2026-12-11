"""#26 pg_file_view_link and #103 pg_evidence_open (03 §8; class L): a link that opens the original on Tivor's site,
never through the AI (02 §13 "Raw downloads", "Proof links"; S7-3, owner 2026-10-27). The same code as the web
twins `files.viewLink` and `evidence.open` (`pg.db.view_links`): single use, 5 minutes, only for the person who
asked. The link opens the original and names the place in words; when a place is named, `marked_link` (the same
single-use token) opens the server-drawn page with that place marked, only where code can locate it exactly.
"""

from __future__ import annotations

from typing import NotRequired, TypedDict

from pg.db import view_links as V
from pg.db.connect import connect
from pg.db.questions import is_uuid
from pg.core.errors import TivorError
from services.mcp.caller import current_caller, require_client
from services.mcp.server import mcp


class ViewLink(TypedDict):
    link: str
    expires_at: str
    place: str
    single_use: bool
    marked_link: NotRequired[str]     # only when a place is named: the same token, the place marked


def _client_of(conn, table: str, row_id: str) -> str:
    row = conn.execute(f"SELECT client_id::text FROM {table} WHERE id = %s::uuid",   # noqa: S608 (fixed table names)
                       (row_id,)).fetchone() if is_uuid(row_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That was not found.", "Check the id and try again.")
    return row[0]


@mcp.catalog_tool
def pg_file_view_link(file_id: str, page: str | None = None) -> ViewLink:
    me = current_caller()
    with connect() as conn:
        require_client(conn, me, _client_of(conn, "files", file_id))
        return V.for_file(conn, me, file_id, page)


@mcp.catalog_tool
def pg_evidence_open(rec_id: str, evidence_ordinal: int) -> ViewLink:
    me = current_caller()
    with connect() as conn:
        require_client(conn, me, _client_of(conn, "recommendations", rec_id))
        return V.for_evidence(conn, me, rec_id, evidence_ordinal)
