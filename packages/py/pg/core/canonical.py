"""Canonical JSON and hashing: the same data always gives the same bytes and the same SHA-256.

Used for the frozen data fingerprint (step 6), the two compute engines' outputs (step 8, compared
byte for byte) and the locked model hash (04-PIPELINE.md §10.4 rule 2).

Rules: keys sorted, no spaces, UTF-8, and no floats anywhere (money and ratios travel as strings).
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any


def _check(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float):
        raise TypeError(f"float at {path}: money and ratios must be decimal strings")
    if isinstance(obj, Decimal):
        raise TypeError(f"Decimal at {path}: convert to a fixed string first (pg.core.decimal_ctx.fixed)")
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise TypeError(f"non-string key at {path}")
            _check(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _check(v, f"{path}[{i}]")


def dumps(obj: Any) -> bytes:
    """Canonical bytes of a JSON-able object."""
    _check(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(obj: Any) -> str:
    return sha256_hex(dumps(obj))


def write(path: Path, obj: Any) -> str:
    """Write canonical JSON to `path` and return its SHA-256."""
    data = dumps(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha256_hex(data)


def read(path: Path) -> Any:
    return json.loads(path.read_bytes().decode("utf-8"))
