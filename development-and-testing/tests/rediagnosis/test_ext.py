"""Industry comparison (change request Part B, B1-B3, H-11; add-on C-00, C-10, C-11): the registry, the read-only BLS
adapter (never a live call here: a recorded response), the store with checksums and vintages, like-for-like lines on
both engines, the sign-off re-check and India by file. Synthetic data; everything on the database is rolled back."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from pg.ext import compare as X
from pg.ext import registry as REG
from pg.ext import store
from pg.ext.adapters import bls

SERIES = "CEU4200000003"
SOURCE = "bls.ces.avg_hourly_earnings.retail_trade.nsa"


def bls_json(values: dict[str, str], series: str = SERIES, extra=()) -> bytes:
    data = [{"year": k[:4], "period": f"M{k[5:]}", "value": v, "footnotes": [{}]} for k, v in values.items()]
    data += list(extra)
    return json.dumps({"status": "REQUEST_SUCCEEDED", "message": [],
                       "Results": {"series": [{"seriesID": series, "data": data}]}}).encode()


QUARTERS = {"2025-07": "22.10", "2025-08": "22.20", "2025-09": "22.30",
            "2026-07": "23.10", "2026-08": "23.40", "2026-09": "23.70"}


class Opener:
    def __init__(self, raw: bytes):
        self.raw, self.urls = raw, []

    def __call__(self, req, timeout=None):
        self.urls.append((req.get_method(), req.full_url))
        return store._Bytes(self.raw)


# ---- registry and adapter -----------------------------------------------------------------------------------------

def test_the_draft_registry_loads_and_nothing_is_usable_until_approved():
    reg = REG.load()
    assert reg.where.startswith("draft")
    assert reg.usable_pairings() == []                     # O-12: owner-confirmed benchmarks only
    assert all(s["seasonal_adjustment"] == "nsa" for s in reg.sources.values() if s["adapter"] == "bls")


def test_registry_refuses_a_census_source_without_its_notice():
    doc = {"sources": [{"source_id": "census.cbp", "publisher": "U.S. Census Bureau", "series_title": "t",
                        "series_code": "CBP", "adapter": "census", "unit": "u", "frequency": "annual",
                        "seasonal_adjustment": "none", "licence": "l", "attribution": "a", "terms_url": "u",
                        "status": "pending"}], "pairings": [],
           "lines": {"compared": "x", "not_comparable": "x", "outage": "x", "not_published": "x"}}
    assert any("not endorsed or certified" in p for p in REG.check(doc))


def test_the_adapter_refuses_to_start_without_its_key(monkeypatch):
    monkeypatch.delenv("BLS_API_KEY", raising=False)
    with pytest.raises(bls.AdapterRefused, match="BLS_API_KEY"):
        bls.fetch_raw(SERIES, 2025, 2026, opener=Opener(b""))


def test_get_only_to_bls_and_the_key_never_stored(monkeypatch):
    monkeypatch.setenv("BLS_API_KEY", "secret-key-123")
    op = Opener(bls_json(QUARTERS))
    raw, url = bls.fetch_raw(SERIES, 2025, 2026, opener=op)
    assert op.urls[0][0] == "GET" and op.urls[0][1].startswith("https://api.bls.gov/")
    assert "secret-key-123" not in url and "registrationkey" not in url


def test_parse_skips_annual_rows_and_keeps_unpublished_months_as_flags():
    extra = [{"year": "2026", "period": "M13", "value": "99.9"}, {"year": "2025", "period": "M10", "value": "-"}]
    obs, vintage = bls.parse(bls_json(QUARTERS, extra=extra), SERIES)
    periods = {p: (d, f) for p, _, d, f in obs}
    assert "2026-13" not in periods and periods["2025-10"] == (None, "not_published")
    assert periods["2026-09"] == (Decimal("23.70"), None) and vintage == "data through 2026-09"


# ---- like for like (B3, H-11) ---------------------------------------------------------------------------------------

def _pairing():
    reg = REG.load()
    p = dict(reg.pairings["retail_payroll_vs_payroll_cost"], status="approved", confirmed_by="owner",
             source_id=SOURCE)
    s = dict(reg.sources[p["source_id"]])
    return reg, p, s


CLIENT = {"comparable": True, "period_before": "FY25-26Q2", "period_after": "FY26-27Q2", "pct_change": "0.0600000000"}
OBS = {k: Decimal(v) for k, v in QUARTERS.items()}


def test_one_fixed_sentence_with_source_and_as_of():
    reg, p, s = _pairing()
    line = X.build_line(reg, p, s, CLIENT, OBS, (7, "data through 2026-09"), country="IN", fy_start_month=4,
                        metric_name="pay per hour")
    assert line.comparable and line.months == ("2025-07", "2025-08", "2025-09", "2026-07", "2026-08", "2026-09")
    mean_b, mean_a = Decimal("22.2"), Decimal("23.4")
    assert Decimal(line.outside_pct) == ((mean_a - mean_b) / mean_b).quantize(Decimal("1e-10"))
    assert line.text.startswith("Your pay per hour rose 6.0% on the same quarter last year; for retail employers "
                                "across the US it rose 5.4% over the same months (U.S. Bureau of Labor Statistics")
    assert "as of 2026-09" in line.text and "Context, not a target." in line.text


@pytest.mark.parametrize("change,why", [
    (lambda r, p, s, c, o: (r, p, dict(s, seasonal_adjustment="sa"), c, o), "seasonally adjusted"),
    (lambda r, p, s, c, o: (r, p, s, dict(c, comparable=False), o), "no like-for-like change"),
    (lambda r, p, s, c, o: (r, p, s, c, {**o, "2026-08": None}), "did not publish 2026-08"),
    (lambda r, p, s, c, o: (r, p, dict(s, frequency="annual"), c, o), "annual"),
])
def test_no_comparison_when_the_terms_differ(change, why):
    reg, p, s, c, o = change(*_pairing(), CLIENT, OBS)
    line = X.build_line(reg, p, s, c, o, (7, "data through 2026-09"), country="IN", fy_start_month=4,
                        metric_name="pay per hour")
    assert not line.comparable and why in line.text and line.outside_pct is None


def test_both_engines_give_the_same_outside_change():
    for b, a in (([Decimal("1"), Decimal("2"), Decimal("2")], [Decimal("2")] * 3),
                 ([Decimal("100.001")] * 3, [Decimal("99.999"), Decimal("100"), Decimal("100.5")])):
        assert X.pct_sql(b, a, "mean") == X.pct(X.aggregate(b, "mean"), X.aggregate(a, "mean"))


# ---- the store (database) -------------------------------------------------------------------------------------------

@pytest.fixture
def conn(database, tmp_path, monkeypatch):
    from pg.crypto.fake_kms import create_key_file
    key = tmp_path / "kms.key"
    create_key_file(key)
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(key))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("BLS_API_KEY", "test-key")
    monkeypatch.delenv("PG_ENV", raising=False)
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()


def _approver(conn):
    email = f"ext-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, 'Owner', '{admin}', '{"tz":"UTC","start":"00:00","end":"23:59"}')
                               RETURNING id""", (f"test-{email}", email)).fetchone()[0])


def test_fetch_stores_source_vintage_and_checksum_and_refetch_is_identical(conn):
    store.sync_sources(conn)
    with pytest.raises(bls.AdapterRefused, match="not approved"):
        store.fetch(conn, SOURCE, 2025, 2026, opener=Opener(bls_json(QUARTERS)))
    store.approve(conn, SOURCE, _approver(conn))
    first = store.fetch(conn, SOURCE, 2025, 2026, opener=Opener(bls_json(QUARTERS)), today=date(2026, 11, 27))
    row = conn.execute("""SELECT f.vintage, f.url, s.licence FROM ext_fetch f JOIN ext_source s USING (source_id)
                          WHERE fetch_id = %s""", (first,)).fetchone()
    assert row[0] == "data through 2026-09" and "test-key" not in row[1] and row[2].startswith("US public domain")
    assert store.verify_fetch(conn, first)
    assert store.recheck(conn, first, opener=Opener(bls_json(QUARTERS))) is None        # fetched twice: same values
    revised = store.recheck(conn, first, opener=Opener(bls_json({**QUARTERS, "2026-09": "23.80"})))
    assert revised is not None and revised != first
    vals = dict(conn.execute("SELECT period, value_dec::text FROM ext_obs WHERE fetch_id = %s", (revised,)).fetchall())
    assert vals["2026-09"] == "23.8000000000"


def test_india_reference_is_used_only_in_the_same_terms(conn):
    from pg.ext import india
    owner = _approver(conn)
    tag = uuid.uuid4().hex[:8].upper()
    client = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by)
           VALUES (%s, 'India Traders (synthetic)', 'IN', 'wholesale', 'INR', 4,
                   '{"decimal":".","grouping":"2-2-3","date_order":"DMY"}', true, %s) RETURNING id""",
        (f"C-I{tag}", owner)).fetchone()[0])
    rid = india.record_reference(conn, client_id=client, user_id=owner, label="Wholesale price index, all commodities",
                                 period="FY26-27Q2", value_printed="154.2", unit="index", raw=b"rbi file",
                                 downloaded_on=date(2026, 11, 20))
    ok = india.reference_line(conn, rid, client_period="FY26-27Q2", client_unit="index", metric_name="prices")
    assert ok["comparable"] and "Source: Reserve Bank of India, downloaded 20 Nov 2026" in ok["line"]
    assert "Public data, one route" in ok["line"] and ok["tag"] == "E"
    no = india.reference_line(conn, rid, client_period="FY26-27Q1", client_unit="index", metric_name="prices")
    assert not no["comparable"] and "different period" in no["line"]


def test_the_registry_draft_parses_without_problems():
    assert REG.check(__import__("yaml").safe_load(REG.DRAFT.read_text("utf-8"))) == []


def test_usable_pairings_need_an_approved_source_and_a_person():
    reg = REG.load()
    p = dict(reg.pairings["retail_payroll_vs_payroll_cost"], status="approved", confirmed_by=None)
    r2 = replace(reg, pairings={p["pairing_id"]: p})
    assert r2.usable_pairings() == []


# ---- 2026-12-02: own industry only, a confirmed NAICS code, honest labels ----------------------------------------------

def test_a_pairing_applies_only_to_its_industry_and_a_confirmed_naics_code():
    p = REG.load().pairings["retail_payroll_vs_payroll_cost"]
    assert REG.applies(p, "retail_ecom", ["452210"])
    assert not REG.applies(p, "restaurants", ["452210"])          # another industry pack: never compared with retail
    assert not REG.applies(p, "retail_ecom", [])                  # no code confirmed by a person: no guess
    assert not REG.applies(p, "retail_ecom", ["722511"])          # a code outside retail trade
    assert not REG.applies(dict(p, naics_prefixes=[]), "retail_ecom", ["452210"])


def test_an_approved_pairing_must_name_a_real_metric_and_its_industry():
    import yaml
    doc = yaml.safe_load(REG.DRAFT.read_text("utf-8"))
    p = doc["pairings"][0]
    p.update(status="approved", confirmed_by="owner", client_metric="pay_per_unicorn")
    problems = REG.check(doc, metric_ids={"revenue_invoiced"})
    assert any("pay_per_unicorn is not in registry/metrics.yaml" in x for x in problems)
    p.update(client_metric="payroll_cost")
    assert not [x for x in REG.check(doc) if "not in registry/metrics.yaml" in x]      # payroll_cost is measured
    p.update(client_metric="revenue_invoiced", naics_prefixes=[])
    assert any("without industries and naics_prefixes" in x for x in REG.check(doc, metric_ids={"revenue_invoiced"}))


def test_one_route_and_older_data_are_said_in_the_line():
    reg, p, s = _pairing()
    args = dict(country="IN", fy_start_month=4, metric_name="pay per hour")
    fresh = X.build_line(reg, p, s, CLIENT, OBS, (7, "data through 2026-09"), **args, today=date(2026, 11, 27))
    assert fresh.text.endswith(" Public data, one source.") and "Older data" not in fresh.text
    twin = X.build_line(reg, p, s, CLIENT, OBS, (7, "data through 2026-09"), **args, one_route=False,
                        today=date(2026, 11, 27))
    assert "one source" not in twin.text
    old = X.build_line(reg, p, s, CLIENT, OBS, (7, "data through 2026-09"), **args, today=date(2027, 3, 1))
    assert old.text.endswith("Older data: the newest U.S. Bureau of Labor Statistics figures here are through 2026-09.")


def test_compare_job_skips_a_client_of_another_industry_or_without_a_confirmed_code(conn):
    owner, reviewer = _approver(conn), _approver(conn)
    reg = REG.load()
    p = dict(reg.pairings["retail_payroll_vs_payroll_cost"], status="approved", confirmed_by="owner", source_id=SOURCE)
    usable = replace(reg, pairings={p["pairing_id"]: p},
                     sources={k: dict(v, status="approved") for k, v in reg.sources.items()})
    store.sync_sources(conn)
    store.approve(conn, SOURCE, owner)

    def job_for(industry):
        tag = uuid.uuid4().hex[:8].upper()
        client = str(conn.execute(
            """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                    is_synthetic, created_by)
               VALUES (%s, 'US Shop (synthetic)', 'US', %s, 'USD', 1,
                       '{"decimal":".","grouping":"3","date_order":"MDY"}', true, %s) RETURNING id""",
            (f"C-X{tag}", industry, owner)).fetchone()[0])
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot,
                                 status) VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running') RETURNING id""",
            (client, f"J-X{tag}", owner, reviewer, b"synthetic")).fetchone()[0])
        return client, job

    _, restaurant_job = job_for("restaurants")
    assert X.compare_job(conn, restaurant_job, usable) == []
    retail, retail_job = job_for("retail_ecom")
    assert X.compare_job(conn, retail_job, usable) == []                       # no NAICS code confirmed yet
    conn.execute("""INSERT INTO ext_naics_map (client_id, naics_code, basis, confirmed_by, confirmed_at)
                    VALUES (%s, '452210', 'confirmed with the client', %s, now())""", (retail, owner))
    (line,) = X.compare_job(conn, retail_job, usable)
    assert line.pairing_id == p["pairing_id"] and not line.comparable          # no client change yet: said, not guessed
    n = conn.execute("SELECT count(*) FROM ext_comparison WHERE job_id = %s", (retail_job,)).fetchone()[0]
    assert n == 1
