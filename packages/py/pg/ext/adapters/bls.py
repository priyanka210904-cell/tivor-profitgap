"""The BLS Public Data API adapter (add-on C-10; change request B2): GET only, api.bls.gov only.

    raw, url = fetch_raw("CUUR0000SA0", 2024, 2026)          # bytes as received, and the URL without the key
    obs, vintage = parse(raw, "CUUR0000SA0")                   # [(period, value_printed, value_dec | None, flag)]

v2 needs the free registration key (500 queries a day, 20 years). The key is the secret BLS_API_KEY (07 §5.2); without
it the adapter refuses to start rather than fall back to v1 silently. The API's "Annual" rows (M13, A01) are never
used; a month BLS did not publish (value "-") is kept as a flag, never as zero.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

HOST = "api.bls.gov"
BASE = f"https://{HOST}/publicAPI/v2/timeseries/data/"
SERIES = re.compile(r"^[A-Z0-9]{4,30}$")
TIMEOUT = 30


class AdapterRefused(RuntimeError):
    """The adapter will not run (no key, a bad series id, a host outside its allowlist)."""


def _key() -> str:
    from pg.core.env import MissingSettingError, require_env
    try:
        return require_env("BLS_API_KEY")
    except MissingSettingError as e:
        raise AdapterRefused("BLS_API_KEY is not set: the BLS adapter does not start without its key (07 §5.2)") from e


def url_for(series_code: str, start_year: int, end_year: int, *, with_key: bool) -> str:
    if not SERIES.match(series_code):
        raise AdapterRefused(f"not a BLS series id: {series_code!r}")
    if not (1900 < start_year <= end_year < 2200) or end_year - start_year > 19:
        raise AdapterRefused("BLS v2 serves at most 20 years per request")
    q = {"startyear": str(start_year), "endyear": str(end_year)}
    if with_key:
        q["registrationkey"] = _key()
    return BASE + series_code + "?" + urllib.parse.urlencode(q)


def fetch_raw(series_code: str, start_year: int, end_year: int, opener=urllib.request.urlopen) -> tuple[bytes, str]:
    url = url_for(series_code, start_year, end_year, with_key=True)
    if urllib.parse.urlparse(url).hostname != HOST:
        raise AdapterRefused("the BLS adapter only talks to api.bls.gov")
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "tivor-benchmarks/1"})
    with opener(req, timeout=TIMEOUT) as resp:
        return resp.read(), url_for(series_code, start_year, end_year, with_key=False)


def parse(raw: bytes, series_code: str) -> tuple[list[tuple[str, str | None, Decimal | None, str | None]], str]:
    doc = json.loads(raw)
    if doc.get("status") != "REQUEST_SUCCEEDED":
        raise AdapterRefused(f"BLS refused the request: {'; '.join(doc.get('message') or []) or doc.get('status')}")
    series = [s for s in (doc.get("Results") or {}).get("series") or [] if s.get("seriesID") == series_code]
    if len(series) != 1:
        raise AdapterRefused(f"BLS returned no series {series_code}")
    out = []
    for d in series[0].get("data") or []:
        p, year = str(d.get("period") or ""), str(d.get("year") or "")
        if p in ("M13", "A01") or p.startswith("S"):          # annual averages and half-years: never used
            continue
        if p.startswith("M"):
            period = f"{year}-{p[1:]}"
        elif p.startswith("Q"):
            period = f"{year}-Q{int(p[1:])}"
        else:
            continue
        printed = str(d.get("value") or "")
        try:
            dec = Decimal(printed.replace(",", ""))
            out.append((period, printed, dec, None))
        except InvalidOperation:
            out.append((period, printed or None, None, "not_published"))
    if not out:
        raise AdapterRefused(f"BLS returned no monthly or quarterly values for {series_code}")
    latest = max(p for p, _, v, _ in out if v is not None)
    return sorted(out), f"data through {latest}"
