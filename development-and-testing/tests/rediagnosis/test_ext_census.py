"""The Census County Business Patterns adapter (change request 2026-11-22 B2; add-on C-10, CT-80, CT-81): recorded
responses only, never the network. Values below are made up in the CBP response shape (synthetic, S6)."""

from __future__ import annotations

import io
import json
import os
import urllib.error
import uuid
from datetime import date

import psycopg
import pytest

from pg.ext import registry as REG
from pg.ext import store
from pg.ext.adapters import census
from pg.ext.adapters.bls import AdapterRefused

CODE = "cbp:PAYANN:NAICS2017=44-45:us"
SOURCE = "census.cbp.payroll.retail_trade.us"


def body(value: str, noise: str = "G", var: str = "PAYANN", naics: str = "44-45") -> bytes:
    return json.dumps([[var, f"{var}_N", "NAICS2017", "us"], [value, noise, naics, "1"]]).encode()


class Recorded:
    """Answers per year from a dict; a missing year answers 404 like Census for a year not published yet."""

    def __init__(self, years: dict[int, bytes | int]):
        self.years, self.urls = years, []

    def __call__(self, req, timeout=None):
        self.urls.append((req.get_method(), req.full_url))
        year = int(req.full_url.split("/data/")[1].split("/")[0])
        answer = self.years.get(year, 404)
        if isinstance(answer, int):
            raise urllib.error.HTTPError(req.full_url, answer, "error", {}, io.BytesIO(b"error: unknown variable"))
        return store._Bytes(answer)


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("CENSUS_API_KEY", "census-test-key")


def test_without_its_key_the_adapter_refuses_before_any_request(monkeypatch):     # CT-81
    monkeypatch.delenv("CENSUS_API_KEY", raising=False)
    op = Recorded({2022: body("100")})
    with pytest.raises(AdapterRefused, match="CENSUS_API_KEY"):
        census.fetch_raw(CODE, 2021, 2023, opener=op)
    assert op.urls == []


def test_get_only_to_census_one_request_per_year_and_the_key_never_kept(key):
    op = Recorded({2021: body("10"), 2022: body("11")})
    raw, url = census.fetch_raw(CODE, 2021, 2023, opener=op)
    assert [m for m, _ in op.urls] == ["GET"] * 3
    assert all(u.startswith("https://api.census.gov/data/") for _, u in op.urls)
    assert "census-test-key" not in url and "census-test-key" not in raw.decode()
    assert json.loads(raw)["years"]["2022"] == body("11").decode()            # each year's body kept byte for byte


def test_a_year_not_published_is_skipped_and_never_filled(key):
    raw, _ = census.fetch_raw(CODE, 2021, 2023, opener=Recorded({2021: body("10"), 2023: body("12")}))
    obs, vintage = census.parse(raw, CODE)
    assert [p for p, *_ in obs] == ["2021", "2023"] and vintage == "data through 2023"


@pytest.mark.parametrize("value,noise,flag", [
    ("0", "D", "not_published"),            # withheld: never a zero
    ("1500", "S", "not_published"),         # not published: kept as a flag
    ("N", "", "not_published"),             # not a plain whole number
    ("1500", "H", "census_noise_H"),        # moderate noise: printed kept, never compared
    ("1500", "J", "census_noise_J"),
])
def test_withheld_noisy_or_odd_cells_are_flags_never_values(key, value, noise, flag):     # CT-80
    raw, _ = census.fetch_raw(CODE, 2022, 2022, opener=Recorded({2022: body(value, noise)}))
    (period, printed, dec, got), = census.parse(raw, CODE)[0]
    assert dec is None and got == flag and printed == value


def test_low_noise_is_used_as_published(key):
    raw, _ = census.fetch_raw(CODE, 2022, 2022, opener=Recorded({2022: body("1234567")}))
    obs, _ = census.parse(raw, CODE)
    assert obs == [("2022", "1234567", census.Decimal("1234567"), None)]


def test_bad_codes_other_naics_and_refusals_are_said(key):
    with pytest.raises(AdapterRefused, match="not a Census CBP series code"):
        census.url_for("https://example.com/x", 2022, with_key=False)
    raw, _ = census.fetch_raw(CODE, 2022, 2022, opener=Recorded({2022: body("1", naics="72")}))
    with pytest.raises(AdapterRefused, match="NAICS 72"):
        census.parse(raw, CODE)
    with pytest.raises(AdapterRefused, match="refused"):
        census.fetch_raw(CODE, 2022, 2022, opener=Recorded({2022: 400}))
    with pytest.raises(AdapterRefused, match="no year"):
        census.fetch_raw(CODE, 2025, 2026, opener=Recorded({}))


def test_the_draft_registry_has_census_sources_with_the_notice():
    reg = REG.load()
    for sid in (SOURCE, "census.cbp.employees.retail_trade.us"):
        s = reg.sources[sid]
        assert s["adapter"] == "census" and "not endorsed or certified" in s["endorsement_notice"]
        assert s["status"] == "pending"                                          # the owner approves (C7 #31)
        census.url_for(str(s["series_code"]), 2022, with_key=False)              # a valid series code


@pytest.fixture
def conn(database, tmp_path, monkeypatch):
    from pg.crypto.fake_kms import create_key_file
    k = tmp_path / "kms.key"
    create_key_file(k)
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(k))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("CENSUS_API_KEY", "census-test-key")
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()


def test_refresh_through_the_store_asks_six_years_and_keeps_flags(conn):
    store.sync_sources(conn)
    email = f"ext-{uuid.uuid4().hex[:10]}@tivor.local"
    uid = conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                          VALUES (%s, %s, 'Owner', '{admin}', '{"tz":"UTC","start":"00:00","end":"23:59"}')
                          RETURNING id::text""", (f"test-{email}", email)).fetchone()[0]
    store.approve(conn, SOURCE, uid)
    op = Recorded({2022: body("900", "H"), 2023: body("1000")})
    r = store.refresh(conn, SOURCE, opener=op, today=date(2026, 11, 27))
    assert r["changed"] and len(op.urls) == 6 and op.urls[0][1].startswith("https://api.census.gov/data/2021/")
    rows = conn.execute("""SELECT period, value_printed, value_dec::text, flag FROM ext_obs WHERE fetch_id = %s
                           ORDER BY period""", (r["fetch_id"],)).fetchall()
    assert rows == [("2022", "900", None, "census_noise_H"), ("2023", "1000", "1000.0000000000", None)]
    assert conn.execute("SELECT vintage FROM ext_fetch WHERE fetch_id = %s", (r["fetch_id"],)).fetchone()[0] \
        == "data through 2023"
    assert store.refresh(conn, SOURCE, opener=Recorded({2022: body("900", "H"), 2023: body("1000")}),
                         today=date(2026, 11, 27))["changed"] is False
