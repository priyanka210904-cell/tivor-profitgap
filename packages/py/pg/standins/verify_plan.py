"""The AI verification pass coverage set (04 §4.5a, `verify.plan`): which extracted values the step-5 tester must
check against the original, decided by code, never by the AI. Defaults (owner can change, Settings → Rules,
`verification_coverage`): every control figure; every flagged value; every value of files with up to 1,000
records; for larger files the largest amounts covering 95% of the money, every boundary record, and a random sample
of 919 records seeded by job id + file sha256. Batches of at most 400 values.
"""

from __future__ import annotations

import hashlib
import random
from decimal import Decimal

from pg.standins.interpret import DATE_FIELDS, MONEY_FIELDS, Reading

FULL_CHECK_MAX_RECORDS = 1000
MONEY_SHARE = Decimal("0.95")
SAMPLE_SIZE = 919          # n = ceil(ln 0.01 / ln 0.995): 99% sure the error rate is <= 0.5% (04 §4.5a)
BATCH = 400


def _values(record: dict) -> list[dict]:
    out = []
    for name, value in record["fields"].items():
        if (name in MONEY_FIELDS or name in DATE_FIELDS) and value is not None:
            out.append({"inventory_id": record["inventory_ids"][name], "record_id": record["record_id"], "field": name,
                        "extracted": str(value), "printed": record["printed"].get(name)})
    return out


def plan(reading: Reading, job_id: str, file_sha256: str, check_every_number: bool = False) -> dict:
    records = reading.records
    chosen: dict[str, dict] = {}
    subsets = {"controls": 0, "flagged": 0, "all": 0, "money_95": 0, "boundaries": 0, "random_records": 0}

    def take(values: list[dict], subset: str) -> None:
        for v in values:
            if v["inventory_id"] not in chosen:
                chosen[v["inventory_id"]] = {**v, "subset": subset}
                subsets[subset] += 1

    take([{"inventory_id": c["inventory_id"], "record_id": f"control:{n}", "field": n, "extracted": str(c["value"]),
           "printed": c["printed"]} for n, c in reading.controls.items()], "controls")
    for t in reading.totals:
        take([{"inventory_id": cid, "record_id": f"total:{t['row']}", "field": f, "extracted": str(t["fields"][f]),
               "printed": t["printed"].get(f)} for f, cid in t["inventory_ids"].items()
              if f in MONEY_FIELDS and t["fields"].get(f) is not None], "controls")
    take([v for r in records if r["flags"] for v in _values(r)], "flagged")
    if check_every_number or len(records) <= FULL_CHECK_MAX_RECORDS:
        take([v for r in records for v in _values(r)], "all")
    else:
        by_size = sorted(records, key=lambda r: -max((abs(v) for k, v in r["fields"].items()
                                                      if k in MONEY_FIELDS and v is not None), default=Decimal(0)))
        total = sum((abs(v) for r in records for k, v in r["fields"].items() if k in MONEY_FIELDS and v is not None),
                    Decimal(0))
        covered = Decimal(0)
        for r in by_size:
            if total and covered >= total * MONEY_SHARE:
                break
            take(_values(r), "money_95")
            covered += sum((abs(v) for k, v in r["fields"].items() if k in MONEY_FIELDS and v is not None), Decimal(0))
        edges = {}
        for r in records:
            edges.setdefault(r["sheet"], []).append(r)
        for rows in edges.values():
            take(_values(rows[0]) + _values(rows[-1]), "boundaries")
        rest = [r for r in records if not any(v["inventory_id"] in chosen for v in _values(r))]
        seed = int(hashlib.sha256(f"{job_id}{file_sha256}".encode()).hexdigest()[:16], 16)
        for r in random.Random(seed).sample(rest, min(SAMPLE_SIZE, len(rest))):
            take(_values(r), "random_records")
    values = list(chosen.values())
    every_value = {v["inventory_id"] for r in records for v in _values(r)}               # records' money and dates
    every_value |= {c["inventory_id"] for c in reading.controls.values()}               # control figures
    every_value |= {cid for t in reading.totals for f, cid in t["inventory_ids"].items()  # printed totals
                    if f in MONEY_FIELDS and t["fields"].get(f) is not None}
    total_values = len(every_value)
    return {"mode": "all" if check_every_number else "coverage", "values_total": total_values,
            "values_checked": len(values), "subsets": subsets,
            "batches": [values[i:i + BATCH] for i in range(0, len(values), BATCH)]}
