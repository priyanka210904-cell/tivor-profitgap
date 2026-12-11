"""The Census Bureau County Business Patterns adapter (add-on C-10; change request B2): GET only, api.census.gov only.

    raw, url = fetch_raw("cbp:PAYANN:NAICS2017=44-45:us", 2021, 2023)   # every year's body as received; URL keyless
    obs, vintage = parse(raw, "cbp:PAYANN:NAICS2017=44-45:us")          # [(year, value_printed, value_dec | None, flag)]

Series code (the registry's series_code for a Census source): `cbp:<VARIABLE>:<NAICS predicate>=<code>:<geography>`,
for example `cbp:EMP:NAICS2017=72:us` or `cbp:PAYANN:NAICS2017=44-45:state:06`. CBP is published once a year, one
dataset per year (`/data/<year>/cbp`), so one fetch asks each year separately; a year Census has not published yet
answers 204 or 404 and is skipped, never filled. The stored raw bytes are a small JSON envelope that keeps each year's
body byte for byte as a string, so the checksum covers exactly what Census sent.

The key is the secret CENSUS_API_KEY (07 §5.2; the API answers "Missing Key" without one): without it the adapter
refuses to start (CT-81). From 2017 every CBP cell carries a noise flag (`<VAR>_N`): G (low noise) is used as
published; H and J (moderate and high noise) are kept with their printed value but flagged, so no comparison uses
them; any other letter, a withheld cell, or a value that is not a plain whole number is kept as a flag, never as zero
(CT-80). Before 2017 a non-empty `<VAR>_F` marks a withheld cell (an employment-size range in place of the value).
[assumption: the letters are as the CBP 2017+ documentation was understood here; they are not re-read live. An
unknown letter can only refuse more, never compare more.]
Every line made from this data carries the notice that it is "not endorsed or certified by the Census Bureau"
(the registry refuses a Census source without it).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal

from pg.ext.adapters.bls import AdapterRefused

HOST = "api.census.gov"
BASE = f"https://{HOST}/data/"
SERIES = re.compile(r"^cbp:(?P<var>[A-Z_]{2,20}):(?P<pred>NAICS(?:2012|2017|2022))=(?P<naics>[0-9]{2}(?:-[0-9]{2})?|"
                    r"[0-9]{3,6}):(?P<geo>us|state:[0-9]{2})$")
WHOLE = re.compile(r"^[0-9]{1,15}$")
TIMEOUT = 30
NOT_PUBLISHED = (204, 404)
YEARS = 6                   # CBP comes out about two years after the year it covers: a refresh asks the last six
USED = ("G",)               # low noise: used as published
KEPT = ("H", "J")           # moderate or high noise: printed value kept, flagged, never compared


def _key() -> str:
    from pg.core.env import MissingSettingError, require_env
    try:
        return require_env("CENSUS_API_KEY")
    except MissingSettingError as e:
        raise AdapterRefused("CENSUS_API_KEY is not set: the Census adapter does not start without its key "
                             "(07 §5.2)") from e


def _series(series_code: str) -> dict[str, str]:
    m = SERIES.match(series_code or "")
    if not m:
        raise AdapterRefused(f"not a Census CBP series code: {series_code!r}")
    return m.groupdict()


def url_for(series_code: str, year: int, *, with_key: bool) -> str:
    s = _series(series_code)
    if not 1986 <= year < 2200:
        raise AdapterRefused(f"no CBP year {year}")
    geo = "us:*" if s["geo"] == "us" else s["geo"]
    q = [("get", f"{s['var']},{s['var']}_N" if year >= 2017 else f"{s['var']},{s['var']}_F"),
         ("for", geo), (s["pred"], s["naics"])]
    if with_key:
        q.append(("key", _key()))
    return f"{BASE}{year}/cbp?" + urllib.parse.urlencode(q, safe=":*,")


def fetch_raw(series_code: str, start_year: int, end_year: int, opener=urllib.request.urlopen) -> tuple[bytes, str]:
    if not start_year <= end_year or end_year - start_year > 19:
        raise AdapterRefused("ask Census for at most 20 years at a time")
    _key()                                                         # refuse before any request when the key is missing
    bodies: dict[str, str] = {}
    for year in range(start_year, end_year + 1):
        url = url_for(series_code, year, with_key=True)
        if urllib.parse.urlparse(url).hostname != HOST:
            raise AdapterRefused("the Census adapter only talks to api.census.gov")
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "tivor-benchmarks/1"})
        try:
            with opener(req, timeout=TIMEOUT) as resp:
                if getattr(resp, "status", 200) in NOT_PUBLISHED:
                    continue
                body = resp.read()
        except urllib.error.HTTPError as e:
            if e.code in NOT_PUBLISHED:
                continue                                           # not published yet (or no such year): skipped
            if e.code == 400:                                      # e.g. that year's dataset names NAICS differently
                raise AdapterRefused(f"Census refused {series_code} for {year}: "
                                     f"{e.read()[:160].decode('utf-8', 'replace').strip()}") from e
            raise
        if not body.strip():
            continue
        bodies[str(year)] = body.decode("utf-8")
    if not bodies:
        raise AdapterRefused(f"Census returned no year of {series_code} between {start_year} and {end_year}")
    raw = json.dumps({"series": series_code, "years": bodies}, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return raw, url_for(series_code, start_year, with_key=False) + f"#years={start_year}-{end_year}"


def parse(raw: bytes, series_code: str) -> tuple[list[tuple[str, str | None, Decimal | None, str | None]], str]:
    s = _series(series_code)
    doc = json.loads(raw)
    if doc.get("series") != series_code:
        raise AdapterRefused(f"stored Census data is for {doc.get('series')}, not {series_code}")
    out = []
    for year, body in sorted((doc.get("years") or {}).items()):
        try:
            table = json.loads(body)
        except json.JSONDecodeError as e:                          # Census answers errors as plain text
            raise AdapterRefused(f"Census refused the request for {year}: {body.strip()[:120]}") from e
        if not isinstance(table, list) or len(table) != 2 or not isinstance(table[0], list):
            raise AdapterRefused(f"Census returned {max(len(table) - 1, 0) if isinstance(table, list) else 'no'} rows "
                                 f"for {series_code} in {year}; exactly one is expected")
        row = dict(zip(table[0], table[1]))
        if row.get(s["pred"], s["naics"]) != s["naics"]:
            raise AdapterRefused(f"Census returned NAICS {row.get(s['pred'])} for {s['naics']}")
        printed = None if row.get(s["var"]) is None else str(row[s["var"]])
        noise = str(row.get(f"{s['var']}_N") or "").strip()
        withheld = str(row.get(f"{s['var']}_F") or "").strip()
        if printed is None or not WHOLE.match(printed) or withheld or (noise and noise not in USED + KEPT):
            out.append((year, printed, None, "not_published"))
        elif noise in KEPT:
            out.append((year, printed, None, f"census_noise_{noise}"))      # printed kept; never compared
        else:
            out.append((year, printed, Decimal(printed), None))
    usable = [p for p, _, v, _ in out if v is not None]
    if not out:
        raise AdapterRefused(f"Census returned no year for {series_code}")
    return out, f"data through {max(usable)}" if usable else "no usable year"
