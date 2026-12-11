"""A pg_verify query id must fit every AI contract that cites it (J-2026-F221E9, 2026-11-20: the red-team claims
check could never be submitted because 'VQ-<task uuid>-NNNN' is one character too long for ^VQ-[A-Za-z0-9_-]{1,40}$)."""

import json
import re
import uuid
from pathlib import Path

from pg.efm.verify import _query_id

SCHEMAS = Path(__file__).resolve().parents[3] / "schemas" / "ai"


def _vq_patterns() -> set[str]:
    found = set()
    for path in SCHEMAS.glob("*.json"):
        found |= set(re.findall(r'"pattern":\s*"(\^VQ-[^"]*)"', path.read_text(encoding="utf-8")))
    return found


def test_a_task_query_id_fits_every_contract_pattern_that_cites_query_ids():
    patterns = _vq_patterns()
    assert patterns, "no contract cites a VQ id"
    for n in (1, 30, 9999, 10000):
        qid = _query_id(str(uuid.uuid4()), n)
        for p in patterns:
            assert re.fullmatch(json.loads(f'"{p}"'), qid), (qid, p)


def test_query_ids_stay_unique_per_owner():
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    assert _query_id(a, 1) != _query_id(b, 1) and _query_id(a, 1) != _query_id(a, 2)
