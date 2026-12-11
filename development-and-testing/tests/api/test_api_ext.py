"""Outside sources on the web (change request 2026-11-22 B1-B4; add-on 03 C-10 §7): every member reads the list; only
an admin asks an approved source again, through the web role's narrow grant (a request row; the orchestrator fetches).
Public series only: no client data. The test puts the shared rows back as it found them."""

from __future__ import annotations

from pg.ext import store
from tests.api.conftest import audit_rows, sql

SOURCE = "bls.ces.avg_hourly_earnings.retail_trade.nsa"


def _load() -> None:
    from pg.db.connect import connect
    with connect() as conn:
        store.sync_sources(conn)


def test_members_read_the_list_and_nothing_is_approved_from_a_screen(api, world):
    _load()
    r = api.as_(world.owner).get("/api/external/sources")
    assert r.status_code == 200, r.text
    rows = {s["sourceId"]: s for s in r.json()["sources"]}
    assert rows[SOURCE]["status"] in ("pending", "approved") and "canApprove" not in rows[SOURCE]
    assert api.as_(world.admin).post(f"/api/external/sources/{SOURCE}/approve", {}).status_code in (404, 405)


def test_only_an_admin_asks_and_only_for_an_approved_source(api, world):
    _load()
    before = sql("SELECT status, approved_by, approved_at FROM ext_source WHERE source_id = %s", (SOURCE,))[0]
    try:
        sql("UPDATE ext_source SET status = 'pending', approved_by = NULL, approved_at = NULL WHERE source_id = %s",
            (SOURCE,), fetch=False)
        r = api.as_(world.admin).post(f"/api/external/sources/{SOURCE}/refresh", {})
        assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_STAGE_LOCKED", r.text
        sql("""UPDATE ext_source SET status = 'approved', approved_by = %s, approved_at = now()
               WHERE source_id = %s""", (world.admin.id, SOURCE), fetch=False)
        r = api.as_(world.owner).post(f"/api/external/sources/{SOURCE}/refresh", {})
        assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE", r.text
        r = api.as_(world.admin).post(f"/api/external/sources/{SOURCE}/refresh", {})
        assert r.status_code == 200 and r.json()["state"] == "waiting", r.text
        assert sql("""SELECT count(*) FROM ext_refresh_requests WHERE source_id = %s AND done_at IS NULL
                      AND requested_by = %s""", (SOURCE, world.admin.id)) == [(1,)]
        assert any(o == "ok" for o, *_ in audit_rows(world.admin.id, "ext.refresh"))
        assert api.as_(world.admin).post("/api/external/sources/https%3A%2F%2Fexample.com/refresh", {}).status_code \
            == 404                                                      # a web address is never a source id
    finally:
        sql("DELETE FROM ext_refresh_requests WHERE source_id = %s", (SOURCE,), fetch=False)
        sql("UPDATE ext_source SET status = %s, approved_by = %s, approved_at = %s WHERE source_id = %s",
            (*before, SOURCE), fetch=False)


def test_a_public_figure_from_an_uploaded_table_is_read_by_code(api, world):
    """ext.register: the body has no value; the web role records the figure under the client's row-level security."""
    import io

    import openpyxl

    from pg.crypto.files import store_file
    from pg.db.connect import connect
    from tests.api.conftest import new_job

    wb = openpyxl.Workbook()
    wb.active.title = "Table 1"
    wb.active["B5"] = 61.4
    buf = io.BytesIO()
    wb.save(buf)
    job = new_job(api, world)
    with connect() as conn:
        store.sync_sources(conn)
        fid = store_file(conn, job["id"], "soi.xlsx", buf.getvalue(), "web", world.owner.id)
    irs = "irs.soi.manual_file"
    before = sql("SELECT status, approved_by, approved_at FROM ext_source WHERE source_id = %s", (irs,))[0]
    body = {"file_id": fid, "source_id": irs, "client_metric": "contribution_pct", "label": "Synthetic share",
            "period": "2025", "unit": "percent", "downloaded_on": "2026-11-20", "sheet": "Table 1", "cell": "B5"}
    path = f"/api/clients/{world.synthetic_client}/references"
    try:
        sql("""UPDATE ext_source SET status = 'approved', approved_by = %s, approved_at = now()
               WHERE source_id = %s""", (world.admin.id, irs), fetch=False)
        assert api.as_(world.owner).post(path, {**body, "value": "99"}).status_code == 422   # no value field at all
        assert api.as_(world.reviewer).post(path, body).json()["error"]["reason"] == "REFUSED_ROLE"
        r = api.as_(world.owner).post(path, body)
        assert r.status_code == 200 and r.json()["printed"] == "61.4", r.text
        assert sql("SELECT value_printed, recorded_by::text FROM ext_client_reference WHERE id = %s",
                   (r.json()["referenceId"],)) == [("61.4", world.owner.id)]
        assert any(o == "ok" for o, *_ in audit_rows(world.owner.id, "ext.register"))
        other = api.as_(world.owner).post(f"/api/clients/{world.real_client}/references", body)
        assert other.status_code in (403, 404)                       # the file is not that client's
    finally:
        sql("DELETE FROM ext_client_reference WHERE client_id = %s", (world.synthetic_client,), fetch=False)
        sql("UPDATE ext_source SET status = %s, approved_by = %s, approved_at = %s WHERE source_id = %s",
            (*before, irs), fetch=False)
