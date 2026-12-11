"""Outside sources: the actions shared by the web routes (services/api/routes/ext.py), the chat tools
(services/mcp/tools/ext_sources.py) and the orchestrator's scheduled refresh, so every door gives the same answer (U7).
Change request 2026-11-22 B1-B4; add-on C-10 §5, §7 (actions ext.sources.list, ext.refresh; tools #172, #174).

    sources_list(conn)                          every registry source, its approval and its newest fetch (all members)
    refresh_check(conn, roles, source_id)       who may ask the publisher again, and for what
    refresh_apply(conn, user_id, roles, source_id)   records the request; the engine fetches it (migration 0039)
    refresh_due(conn, today=None)               the engine's pass: registry sources loaded, open requests fetched,
                                                then approved fetching sources not asked for N days

Approval stays the owner's (C7 #31) and is made in the registry (registry/benchmarks.yaml, or the draft until it is
copied there): status approved, with the owner's sign-in email and the date. The engine's pass records it on the
source row (store.sync_sources). No screen or tool approves a source (03 §8.10: no tool name may contain "approve").
The web and chat roles only read the store: a person's refresh is a request row, and the orchestrator (which runs the read-only adapter:
fixed host, GET only) fetches it on its next pass. No action takes a URL (CT-82), no AI fetches anything (W8), and a
new fetch is stored only when the publisher's bytes changed.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pg.core.errors import TivorError, not_found
from pg.core.log import get_logger
from pg.ext import registry as REG
from pg.ext import store

log = get_logger(__name__)

REFRESH_DAYS = 7          # default of setting ext_refresh_days (owner can change)
RETRY_AFTER = 3600        # seconds: a scheduled fetch that failed is not tried again sooner (the loop runs often)
_failed_at: dict[str, int] = {}  # source id -> time.monotonic_ns() of its last failed scheduled fetch
YEARS = 3                 # calendar years asked each time: enough for the same quarter last year and its revisions


def _admin(roles) -> None:
    if "admin" not in (roles or []):
        raise TivorError("refused", "REFUSED_ROLE", "Only an admin can ask an outside source again.",
                         "Ask an admin to do this in Settings → Outside sources.")


def _source(source_id: str, reg: REG.Registry) -> dict:
    s = reg.sources.get(source_id or "")
    if s is None:
        raise not_found("outside source")
    return s


def sources_list(conn, reg: REG.Registry | None = None) -> dict[str, Any]:
    """Read only (the web and chat roles cannot write the store): a registry source the engine has not loaded yet
    shows as "not loaded yet"; the engine loads it on its next pass (refresh_due)."""
    reg = reg or REG.load()
    rows = {r[0]: r[1:] for r in conn.execute(
        """SELECT s.source_id, s.status, s.approved_at, f.fetch_id, f.vintage, f.retrieved_on, f.twin_fetch_id IS NULL,
                  q.requested_at, q.done_at, q.outcome
             FROM ext_source s
             LEFT JOIN LATERAL (SELECT fetch_id, vintage, retrieved_on, twin_fetch_id FROM ext_fetch
                                 WHERE source_id = s.source_id AND route <> 'page_twin'
                                 ORDER BY fetch_id DESC LIMIT 1) f ON true
             LEFT JOIN LATERAL (SELECT requested_at, done_at, outcome FROM ext_refresh_requests
                                 WHERE source_id = s.source_id ORDER BY requested_at DESC LIMIT 1) q ON true"""
    ).fetchall()}
    out = []
    for sid, s in sorted(reg.sources.items()):
        loaded = sid in rows
        status, approved_at, fetch_id, vintage, retrieved_on, one_route, asked_at, done_at, outcome = \
            rows.get(sid, ("not_loaded",) + (None,) * 8)
        fetching = s.get("adapter") in store.ADAPTERS
        out.append({
            "source_id": sid, "publisher": s["publisher"], "series_title": s["series_title"],
            "series_code": str(s["series_code"]), "frequency": s["frequency"], "unit": s["unit"],
            "notice": s.get("endorsement_notice"), "registry_status": s.get("status"),
            "status": status if loaded else "not_loaded",
            "approved_on": approved_at.date().isoformat() if approved_at else None,
            "how": "fetched by code" if fetching else "uploaded by a person",
            "latest": None if fetch_id is None else {"fetch_id": str(fetch_id), "vintage": vintage,
                                                      "retrieved_on": retrieved_on.isoformat(),
                                                      "routes": "one source" if one_route else "two sources agree"},
            "last_request": None if asked_at is None else {
                "asked_on": asked_at.date().isoformat(), "state": "waiting" if done_at is None else outcome},
            "waiting_for": None if status == "approved" else
            ("the owner's approval" if s.get("status") != "approved" else
             f"a Tivor account for {s.get('approved_by')}, who approved it" if loaded else
             "Tivor to load it (within a few minutes)"),
            "can_refresh": loaded and status == "approved" and fetching,
        })
    return {"registry": reg.where, "sources": out,
            "note": "Nothing is shown to a client until the owner approves a source and how it is compared."}


def refresh_check(conn, roles, source_id: str, reg: REG.Registry | None = None) -> dict[str, Any]:
    _admin(roles)
    reg = reg or REG.load()
    s = _source(source_id, reg)
    if s.get("adapter") not in store.ADAPTERS:
        raise TivorError("invalid", "SCHEMA", "This source comes as a file a person uploads, not by fetch.",
                         "Upload the downloaded file instead.")
    row = conn.execute("SELECT status FROM ext_source WHERE source_id = %s", (source_id,)).fetchone()
    if row is None or row[0] != "approved":
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This source is not approved yet.",
                         "The owner approves each outside source first.")
    return {"source_id": source_id, "summary": f"Ask {s['publisher']} again for {s['series_title']}."}


def refresh_apply(conn, user_id: str, roles, source_id: str, reg: REG.Registry | None = None) -> dict[str, Any]:
    """Record the request; the engine fetches it on its next pass. One open request per source (asking twice while
    one waits returns the waiting one)."""
    refresh_check(conn, roles, source_id, reg)
    row = conn.execute("""INSERT INTO ext_refresh_requests (source_id, requested_by) VALUES (%s, %s)
                          ON CONFLICT (source_id) WHERE done_at IS NULL DO NOTHING RETURNING id::text""",
                       (source_id, user_id)).fetchone()
    if row is None:
        row = conn.execute("SELECT id::text FROM ext_refresh_requests WHERE source_id = %s AND done_at IS NULL",
                           (source_id,)).fetchone()
    return {"source_id": source_id, "request_id": row[0], "state": "waiting",
            "note": "Asked. Tivor fetches it within a few minutes; the list shows the result."}


def _refresh_days(conn) -> int:
    row = conn.execute("SELECT value FROM settings WHERE key = 'ext_refresh_days'").fetchone()
    try:
        return int(row[0]) if row and row[0] is not None else REFRESH_DAYS
    except (TypeError, ValueError):
        return REFRESH_DAYS


def _fetch_one(c, sid: str, today: date, opener) -> tuple[str, int | None, str | None]:
    try:
        with c.transaction():
            r = store.refresh(c, sid, years=YEARS, opener=opener, today=today)
        return ("changed" if r["changed"] else "unchanged"), r["fetch_id"], None
    except Exception as e:                      # an outage or a refusal: said, kept for the next pass
        log.warning("outside source %s could not be refreshed: %s", sid, type(e).__name__)
        return "failed", None, type(e).__name__


def refresh_due(conn=None, today: date | None = None, *, opener=None, reg: REG.Registry | None = None) -> dict:
    """The engine's pass (add-on C-10 §5 "Fetch (scheduled, code)"): load registry sources not yet in the store; fetch
    every open request a person made (and close it with its outcome); then ask again each approved source with a
    fetching adapter whose newest fetch is older than ext_refresh_days, or that has none. Code only; one failing
    source never stops the others; nothing is raised (the next pass tries again)."""
    from pg.db.connect import connect

    today = today or date.today()
    reg = reg or REG.load()
    done = {"asked": 0, "changed": 0, "failed": 0, "requests": 0}
    with (connect() if conn is None else _same(conn)) as c:
        store.sync_sources(c, reg)
        for rid, sid in c.execute("""SELECT id::text, source_id FROM ext_refresh_requests WHERE done_at IS NULL
                                     ORDER BY requested_at""").fetchall():
            outcome, fid, why = _fetch_one(c, sid, today, opener) \
                if (reg.sources.get(sid) or {}).get("adapter") in store.ADAPTERS else ("failed", None, "no adapter")
            c.execute("""UPDATE ext_refresh_requests SET done_at = now(), outcome = %s, fetch_id = %s, note = %s
                         WHERE id = %s""", (outcome, fid, why, rid))
            done["requests"] += 1
            done["changed"] += outcome == "changed"
            done["failed"] += outcome == "failed"
        days = _refresh_days(c)
        due = [r[0] for r in c.execute(
            """SELECT s.source_id FROM ext_source s
                WHERE s.status = 'approved' AND s.route = 'api'
                  AND NOT EXISTS (SELECT 1 FROM ext_fetch f WHERE f.source_id = s.source_id AND f.route = 'api'
                                    AND f.retrieved_on > %s::date - %s)
                ORDER BY s.source_id""", (today, days)).fetchall()]
        import time
        for sid in due:
            if (reg.sources.get(sid) or {}).get("adapter") not in store.ADAPTERS:
                continue
            if sid in _failed_at and time.monotonic_ns() - _failed_at[sid] < RETRY_AFTER * 1_000_000_000:
                continue                        # failed less than an hour ago: not hammered on every pass
            done["asked"] += 1
            outcome, _, _ = _fetch_one(c, sid, today, opener)
            if outcome == "failed":
                _failed_at[sid] = time.monotonic_ns()
            else:
                _failed_at.pop(sid, None)
            done["changed"] += outcome == "changed"
            done["failed"] += outcome == "failed"
    return done


class _same:
    """A caller's own connection, used as the `with` target without closing it."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False
