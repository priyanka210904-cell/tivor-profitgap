"""The benchmark registry: registry/benchmarks.yaml when it exists (owner-approved), else the draft in
build/registry-drafts/ (said so in every result). A source or pairing is usable only when approved; a pairing also
needs the person who confirmed it (open item O-12)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[4]
APPROVED = REPO / "registry" / "benchmarks.yaml"
DRAFT = REPO / "build" / "registry-drafts" / "benchmarks.yaml"
MEASURES = ("pct_change_same_months",)
AGGREGATES = ("mean", "sum", "none")
METRICS = REPO / "registry" / "metrics.yaml"
STALE_DAYS = 120                    # add-on C-10 §8 `ext.benchmark_stale_days` (default, owner can change)


@dataclass(frozen=True)
class Registry:
    where: str
    sources: dict[str, dict]
    pairings: dict[str, dict]
    lines: dict[str, str]
    words: dict[str, str]
    stale_days: int = STALE_DAYS
    ranges: dict[str, dict] | None = None

    def usable_ranges(self) -> list[dict]:
        """Industry ranges for the radar rule rr_industry_benchmark: approved, confirmed by a named person, and both
        the low and the high series from approved sources (C7 #31, O-12)."""
        return [r for r in (self.ranges or {}).values() if r.get("status") == "approved" and r.get("confirmed_by")
                and all((self.sources.get(r[k]) or {}).get("status") == "approved" for k in ("low_source", "high_source"))]

    def usable_pairings(self) -> list[dict]:
        return [p for p in self.pairings.values() if p.get("status") == "approved" and p.get("confirmed_by")
                and (self.sources.get(p["source_id"]) or {}).get("status") == "approved"]


def applies(pairing: dict, industry_group: str | None, naics_codes) -> bool:
    """A pairing compares a client only with its own industry (B3: same terms; C-10: never a guessed NAICS): the
    client's industry pack is one of the pairing's `industries`, and a person has confirmed a NAICS code for the client
    (ext_naics_map) that starts with one of the pairing's `naics_prefixes`."""
    if industry_group not in (pairing.get("industries") or []):
        return False
    prefixes = tuple(str(x) for x in pairing.get("naics_prefixes") or [])
    return bool(prefixes) and any(str(code).startswith(prefixes) for code in naics_codes)


def _metric_ids() -> set[str]:
    raw = yaml.safe_load(METRICS.read_text("utf-8")) or {}
    return {m["id"] for m in raw.get("metrics") or [] if isinstance(m, dict) and "id" in m}


def check(doc: dict, metric_ids: set[str] | None = None) -> list[str]:
    problems = []
    sources = {s.get("source_id"): s for s in doc.get("sources") or []}
    for sid, s in sources.items():
        for k in ("publisher", "series_title", "series_code", "adapter", "unit", "frequency", "seasonal_adjustment",
                  "licence", "attribution", "terms_url", "status"):
            if not s.get(k) and s.get(k) != 0:
                problems.append(f"source {sid}: {k} is missing")
        if s.get("publisher", "").startswith("U.S. Census") and "not endorsed or certified" not in \
                str(s.get("endorsement_notice") or ""):
            problems.append(f"source {sid}: Census sources need the 'not endorsed or certified' notice")
        if s.get("status") == "approved" and not (s.get("approved_by") and s.get("approved_on")):
            problems.append(f"source {sid}: approved without approved_by (the owner's sign-in email) and approved_on")
    for p in doc.get("pairings") or []:
        if p.get("source_id") not in sources:
            problems.append(f"pairing {p.get('pairing_id')}: unknown source {p.get('source_id')}")
        if p.get("measure") not in MEASURES:
            problems.append(f"pairing {p.get('pairing_id')}: measure must be one of {MEASURES}")
        if p.get("aggregate") not in AGGREGATES:
            problems.append(f"pairing {p.get('pairing_id')}: aggregate must be one of {AGGREGATES}")
        if p.get("status") == "approved" and not p.get("confirmed_by"):
            problems.append(f"pairing {p.get('pairing_id')}: approved without the person who confirmed it")
        if p.get("status") == "approved":
            if p.get("client_metric") not in (metric_ids if metric_ids is not None else _metric_ids()):
                problems.append(f"pairing {p.get('pairing_id')}: client metric {p.get('client_metric')} is not in "
                                "registry/metrics.yaml, so no line could ever be made")
            if not p.get("industries") or not p.get("naics_prefixes"):
                problems.append(f"pairing {p.get('pairing_id')}: approved without industries and naics_prefixes")
    for r in doc.get("ranges") or []:
        rid = r.get("range_id")
        for k in ("low_source", "high_source"):
            src = sources.get(r.get(k))
            if src is None:
                problems.append(f"range {rid}: unknown {k} {r.get(k)}")
            elif src.get("frequency") != "annual":
                problems.append(f"range {rid}: {k} must be an annual series (the client's full year is compared)")
        try:
            from decimal import Decimal
            if Decimal(str(r.get("scale_to_client", "1"))) <= 0:
                raise ValueError
        except Exception:
            problems.append(f"range {rid}: scale_to_client must be a positive decimal, written as a string")
        if r.get("status") == "approved":
            if not r.get("confirmed_by"):
                problems.append(f"range {rid}: approved without the person who confirmed it")
            if r.get("client_metric") not in (metric_ids if metric_ids is not None else _metric_ids()):
                problems.append(f"range {rid}: client metric {r.get('client_metric')} is not in registry/metrics.yaml")
            if not r.get("industries") or not r.get("naics_prefixes"):
                problems.append(f"range {rid}: approved without industries and naics_prefixes")
    for k in ("compared", "not_comparable", "outage", "not_published", "one_source", "older_data", "reference"):
        if not (doc.get("lines") or {}).get(k):
            problems.append(f"line {k} is missing")
    return problems


@lru_cache(maxsize=4)
def load(path: str | None = None) -> Registry:
    p = Path(path) if path else (APPROVED if APPROVED.exists() else DRAFT)
    doc: dict[str, Any] = yaml.safe_load(p.read_text("utf-8"))
    problems = check(doc)
    if problems:
        raise ValueError(f"{p.name}: " + "; ".join(problems))
    where = "registry" if p == APPROVED else f"draft ({p.relative_to(REPO).as_posix()})" if p.is_relative_to(REPO) \
        else str(p)
    return Registry(where, {s["source_id"]: s for s in doc.get("sources") or []},
                    {x["pairing_id"]: x for x in doc.get("pairings") or []}, dict(doc.get("lines") or {}),
                    dict(doc.get("words") or {}), int(doc.get("stale_days") or STALE_DAYS),
                    {x["range_id"]: x for x in doc.get("ranges") or []})
