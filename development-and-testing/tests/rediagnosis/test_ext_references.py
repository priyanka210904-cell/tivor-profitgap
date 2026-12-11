"""Public figures from a downloaded file (change request 2026-11-22 B-4; add-on 03 C-10 IRS SOI, C-11 RBI; action
ext.register, tools #175): code reads the cell with both engines, the person never types the value, the figure is kept
for one client and shown only in the same terms. Synthetic files and clients (S6)."""

from __future__ import annotations

import io
import os
import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal

import openpyxl
import psycopg
import pytest

from pg.core.errors import TivorError
from pg.ext import compare as X
from pg.ext import references as R
from pg.ext import registry as REG
from pg.ext import store

IRS = "irs.soi.manual_file"


def xlsx(cells: dict[str, object], sheet: str = "Table 1") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    ws["A1"] = "Synthetic table in the IRS SOI shape"
    for ref, v in cells.items():
        ws[ref] = v
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def conn(database, tmp_path, monkeypatch):
    from pg.crypto.fake_kms import create_key_file
    key = tmp_path / "kms.key"
    create_key_file(key)
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(key))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()


def _user(conn, roles="{admin}") -> str:
    email = f"ref-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, 'Person', %s, '{"tz":"UTC","start":"00:00","end":"23:59"}')
                               RETURNING id""", (f"test-{email}", email, roles)).fetchone()[0])


@pytest.fixture
def world(conn):
    from pg.crypto.files import store_file
    owner, reviewer = _user(conn), _user(conn)
    tag = uuid.uuid4().hex[:8].upper()
    client = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by)
           VALUES (%s, 'US Shop (synthetic)', 'US', 'retail_ecom', 'USD', 1,
                   '{"decimal":".","grouping":"3","date_order":"MDY"}', true, %s) RETURNING id""",
        (f"C-R{tag}", owner)).fetchone()[0])
    job = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running') RETURNING id""",
        (client, f"J-R{tag}", owner, reviewer, b"synthetic")).fetchone()[0])
    file_id = store_file(conn, job, "soi-table.xlsx", xlsx({"A5": "Cost of goods sold, percent of receipts",
                                                            "B5": Decimal("61.4"), "B6": "n/a"}), "web", owner)
    store.sync_sources(conn)
    store.approve(conn, IRS, owner)
    return {"owner": owner, "client": client, "job": job, "file": file_id}


def args(w, **over) -> dict:
    return {"file_id": w["file"], "source_id": IRS, "client_metric": "contribution_pct",
            "label": "Cost of goods sold, percent of receipts", "period": "2025", "unit": "percent",
            "downloaded_on": "2026-11-20", "sheet": "Table 1", "cell": "B5", **over}


def test_the_value_is_read_twice_from_the_cell_never_typed(conn, world):
    info = R.register_check(conn, ["analyst"], world["client"], args(world))
    assert info["reading"]["printed"] == "61.4" and info["reading"]["value"] == Decimal("61.4")
    assert "read twice" in info["summary"] and "this client only" in info["summary"]
    out = R.register_apply(conn, world["owner"], ["admin"], world["client"], {**args(world), "value": "99"})
    row = conn.execute("""SELECT value_printed, value_dec::text, publisher, source_id, client_metric, locator->>'cell',
                                 licence_scope FROM ext_client_reference WHERE id = %s""",
                       (out["reference_id"],)).fetchone()
    assert row == ("61.4", "61.400000", "Internal Revenue Service, Statistics of Income", IRS, "contribution_pct",
                   "B5", "this_client_only")                                # a typed "value" is ignored
    with pytest.raises(TivorError, match="already recorded"):
        R.register_check(conn, ["admin"], world["client"], args(world))


@pytest.mark.parametrize("over,match", [
    ({"cell": "B6"}, "not a plain number"),
    ({"cell": "C9"}, "no value at"),
    ({"sheet": "Other"}, "no value at"),
    ({"unit": "percent of something"}, "unit"),
    ({"period": "FY2025"}, "period"),
    ({"client_metric": "not_a_metric"}, "not one Tivor knows"),
    ({"downloaded_on": "2999-01-01"}, "future"),
    ({"source_id": "bls.cpi_u.all_items.us_city_avg.nsa"}, "fetched by Tivor"),
])
def test_each_bad_request_is_refused_and_nothing_recorded(conn, world, over, match):
    with pytest.raises(TivorError, match=match):
        R.register_apply(conn, world["owner"], ["admin"], world["client"], args(world, **over))
    assert conn.execute("SELECT count(*) FROM ext_client_reference WHERE client_id = %s",
                        (world["client"],)).fetchone()[0] == 0


def test_role_approval_and_client_are_checked(conn, world):
    with pytest.raises(TivorError) as e:
        R.register_check(conn, ["reviewer"], world["client"], args(world))
    assert e.value.reason == "REFUSED_ROLE"
    other = str(conn.execute("SELECT id FROM clients WHERE id <> %s LIMIT 1", (world["client"],)).fetchone()[0])
    with pytest.raises(TivorError, match="not found"):                         # a file of another client
        R.register_check(conn, ["admin"], other, args(world))
    conn.execute("UPDATE ext_source SET status = 'pending', approved_by = NULL, approved_at = NULL "
                 "WHERE source_id = %s", (IRS,))
    with pytest.raises(TivorError, match="not approved"):
        R.register_check(conn, ["admin"], world["client"], args(world))


def test_two_readings_that_disagree_record_nothing(conn, world, monkeypatch):
    import pg.parsers_b as B
    real = B.inventory_b

    def shifted(data, fmt, sha):
        inv = real(data, fmt, sha)
        for c in inv["cells"].values():
            if c["locator"].get("cell") == "B5":
                c["value"] = "61.5"
        return inv

    monkeypatch.setattr(B, "inventory_b", shifted)
    with pytest.raises(TivorError, match="disagree"):
        R.register_apply(conn, world["owner"], ["admin"], world["client"], args(world))


def _diff(conn, w, metric="contribution_pct", period="FY2025"):
    base = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status)
           SELECT client_id, code || 'B', owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status
             FROM jobs WHERE id = %s RETURNING id""", (w["job"],)).fetchone()[0])
    conn.execute(
        """INSERT INTO rediag_diffs (client_id, job_id, baseline_job_id, efm_sha256_before, efm_sha256_after,
               metric_id, view, period_before, period_after, value_before, value_after, display_before, display_after,
               tag_before, tag_after, basis_before, basis_after, comparable, change_kind, change_dec, pct_change,
               direction, wording, engines_equal, rule_version)
           VALUES (%s, %s, %s, '\\x01', '\\x02', %s, 'year_on_year', 'FY2024', %s, 0.3, 0.32, '30%%', '32%%', 'V', 'V',
                   '{}'::jsonb, '{}'::jsonb, true, 'change', 0.02, 0.066, 'improved', 'improved', true,
                   'rediagnosis@1')""", (w["client"], w["job"], base, metric, period))


def test_the_line_is_made_only_in_the_same_terms(conn, world):
    reg = REG.load()
    R.register_apply(conn, world["owner"], ["admin"], world["client"], args(world))
    assert R.reference_lines(conn, world["job"], reg) == []                   # the job compares nothing yet
    _diff(conn, world)
    (line,) = R.reference_lines(conn, world["job"], reg)
    assert line["comparable"] and line["text"].startswith("For context, Cost of goods sold, percent of receipts was "
                                                          "61.4 percent for 2025. Source: Internal Revenue Service")
    assert "one source" in line["text"] and "not a target" in line["text"]
    R.register_apply(conn, world["owner"], ["admin"], world["client"], args(world, period="2024", label="Older"))
    lines = {x["text"].split(":")[0]: x for x in R.reference_lines(conn, world["job"], reg)}
    older = [x for x in lines.values() if not x["comparable"]]
    assert len(older) == 1 and "covers 2024" in older[0]["reason"]


def test_compare_job_stores_the_reference_line_with_its_publisher(conn, world):
    R.register_apply(conn, world["owner"], ["admin"], world["client"], args(world))
    _diff(conn, world)
    reg = REG.load()
    X.compare_job(conn, world["job"], replace(reg, pairings={}))           # no pairing approved: references still go
    (stored,) = X.stored_lines(conn, world["job"])
    assert stored["source"] == "Internal Revenue Service, Statistics of Income" and stored["comparable"]
    assert stored["as_of"] == "downloaded 20 Nov 2026" and stored["line"].startswith("For context,")
    X.compare_job(conn, world["job"], replace(reg, pairings={}))           # again: replaced, not doubled
    assert conn.execute("SELECT count(*) FROM ext_comparison WHERE job_id = %s", (world["job"],)).fetchone()[0] == 1


def test_a_csv_figure_is_read_at_its_line_and_field(conn, world):
    from pg.crypto.files import store_file
    fid = store_file(conn, world["job"], "soi.csv", b"Item,2025\nReceipts per return,1520\n", "web", world["owner"])
    out = R.register_check(conn, ["admin"], world["client"],
                           args(world, file_id=fid, sheet=None, cell=None, line="2", field="2", unit="count",
                                label="Receipts per return"))
    assert out["reading"]["printed"] == "1520"


def test_today_is_the_limit_for_the_download_date(conn, world):
    R.register_check(conn, ["admin"], world["client"], args(world, downloaded_on=date.today().isoformat()))
