"""rr_industry_benchmark reads the outside-data store (change request 2026-11-22 B-4; add-on C-10 §4; 11 §3): the
client's full calendar year against an owner-approved industry range for the same year; any other terms are said,
never guessed. The rule stays off in the registry (O-12): these tests switch it on in a copy. Synthetic figures."""

from __future__ import annotations

import copy
import os
import uuid
from dataclasses import replace
from decimal import Decimal

import psycopg
import pytest

from pg.ext import compare as X
from pg.ext import registry as REG
from pg.ext import store
from pg.prescribe.radar import load_rules, scan
from tests.prescribe.test_radar import _ctx, _m

RULE = "rr_industry_benchmark"
RANGE = {"range_id": "retail_margin_quartiles", "year": "2024", "low": Decimal("0.2"), "high": Decimal("0.35"),
         "low_printed": "20.0", "high_printed": "35.0", "publisher": "A Public Publisher",
         "series": ("Lower quartile (synthetic)", "Upper quartile (synthetic)"), "vintage": "data through 2024",
         "notice": None, "tag": "E"}


def _rules_on() -> dict:
    rules = copy.deepcopy(load_rules())
    rules["rules"] = [dict(r, enabled=True) if r["id"] == RULE else dict(r, enabled=False) for r in rules["rules"]]
    return rules


def _metrics(value: str, period: str = "FY2024") -> list[dict]:
    return [_m("contribution_pct", period, value, "pct"), _m("revenue_invoiced", period, "1000.000000", "money", "V")]


def test_the_rule_is_on_in_the_registry():
    """On since 2026-12-01 with the packs' owner-confirmed values (owner decision rr-1202, 2026-12-02: keep it as
    built); a public range is used only where the pack has no confirmed value (merge of 2026-12-02)."""
    (rule,) = [r for r in load_rules()["rules"] if r["id"] == RULE]
    assert rule["enabled"] is True


def test_a_figure_outside_the_range_fires_with_the_outside_figures_as_proof():
    result = scan(_ctx(_metrics("0.1500000000"), benchmarks={"contribution_pct": RANGE}), _rules_on())
    (c,) = [x for x in result.served if x["rule_id"] == RULE]
    assert c["subject"] == {"kind": "kpi", "key": "contribution_pct"}
    assert c["proof_refs"] and c["outside_proof"][0]["low_printed"] == "20.0"
    assert c["outside_proof"][0]["year"] == "2024" and c["outside_proof"][0]["tag"] == "E"
    assert "A Public Publisher" in c["fired_because_tpl"] and not any(ch.isdigit() for ch in
                                                                     c["fired_because_tpl"].split("}}")[-1])


def test_inside_the_range_nothing_fires():
    result = scan(_ctx(_metrics("0.3000000000"), benchmarks={"contribution_pct": RANGE}), _rules_on())
    assert not [x for x in result.served if x["rule_id"] == RULE]


@pytest.mark.parametrize("kw,metrics,why", [
    ({}, _metrics("0.15"), "no owner-approved industry range"),
    ({"fy_start_month": 4}, _metrics("0.15"), "calendar year"),
    ({}, _metrics("0.15", "FY2025"), "the industry range is for 2024"),
])
def test_other_terms_are_said_not_compared(kw, metrics, why):
    bench = {} if why.startswith("no owner") else {"contribution_pct": RANGE}
    result = scan(_ctx(metrics, benchmarks=bench, **kw), _rules_on())
    assert not [x for x in result.served if x["rule_id"] == RULE]
    notes = " ".join(str(x) for x in result.could_not_run if x.get("rule_id") == RULE)
    assert why in notes


# ---- the store side: ranges_for_job ---------------------------------------------------------------------------------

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


def _reg_with_range() -> REG.Registry:
    reg = REG.load()
    sources = {k: dict(v) for k, v in reg.sources.items()}
    for sid in ("census.cbp.payroll.retail_trade.us", "census.cbp.employees.retail_trade.us"):
        sources[sid].update(status="approved")
    rng = {"range_id": "r1", "client_metric": "contribution_pct", "low_source": "census.cbp.employees.retail_trade.us",
           "high_source": "census.cbp.payroll.retail_trade.us", "scale_to_client": "0.01", "industries": ["retail_ecom"],
           "naics_prefixes": ["44", "45"], "status": "approved", "confirmed_by": "owner"}
    return replace(reg, sources=sources, ranges={"r1": rng})


def _store_obs(conn, sid: str, values: dict[str, tuple[str | None, str | None]]) -> None:
    fid = conn.execute("""INSERT INTO ext_fetch (source_id, url, retrieved_on, route, raw_sha256, raw_r2_key, vintage)
                          VALUES (%s, 'https://api.census.gov/data/x', '2026-11-27', 'api', %s, 'k', 'data through 2023')
                          RETURNING fetch_id""", (sid, uuid.uuid4().bytes * 2)).fetchone()[0]
    for period, (value, flag) in values.items():
        conn.execute("""INSERT INTO ext_obs (source_id, period, value_printed, value_dec, flag, fetch_id)
                        VALUES (%s, %s, %s, %s, %s, %s)""", (sid, period, value or "0", value, flag, fid))


def test_ranges_come_from_the_newest_common_year_of_approved_series_for_the_clients_industry(conn):
    reg = _reg_with_range()
    store.sync_sources(conn)
    def user() -> str:
        return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                                   VALUES (%s, %s, 'P', '{admin}', '{"tz":"UTC","start":"00:00","end":"23:59"}')
                                   RETURNING id""", (f"t-{uuid.uuid4()}", f"r-{uuid.uuid4().hex[:8]}@tivor.local"))
                   .fetchone()[0])
    owner, reviewer = user(), user()
    for sid in ("census.cbp.payroll.retail_trade.us", "census.cbp.employees.retail_trade.us"):
        store.approve(conn, sid, owner)
    _store_obs(conn, "census.cbp.employees.retail_trade.us", {"2022": ("18", None), "2023": ("20", None)})
    _store_obs(conn, "census.cbp.payroll.retail_trade.us", {"2022": ("30", None), "2023": (None, "census_noise_J")})
    tag = uuid.uuid4().hex[:8].upper()
    client = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by) VALUES (%s, 'Shop (synthetic)', 'US', 'retail_ecom', 'USD', 1,
                   '{"decimal":".","grouping":"3","date_order":"MDY"}', true, %s) RETURNING id""",
        (f"C-B{tag}", owner)).fetchone()[0])
    job = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running') RETURNING id""",
        (client, f"J-B{tag}", owner, reviewer, b"synthetic")).fetchone()[0])
    assert X.ranges_for_job(conn, job, reg) == {}                         # no NAICS code confirmed yet
    conn.execute("""INSERT INTO ext_naics_map (client_id, naics_code, basis, confirmed_by, confirmed_at)
                    VALUES (%s, '452210', 'confirmed with the client', %s, now())""", (client, owner))
    got = X.ranges_for_job(conn, job, reg)["contribution_pct"]
    assert got["year"] == "2022"                                          # 2023's high side is flagged: never used
    assert (got["low"], got["high"]) == (Decimal("0.18"), Decimal("0.30"))
    assert X.ranges_for_job(conn, job, REG.load()) == {}                  # the registry as it is: none approved
