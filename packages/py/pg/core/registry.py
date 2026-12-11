"""Reading the versioned registry files in `registry/` (02-ARCHITECTURE.md §4).

    from pg.core.registry import load_yaml, settings, registry_sha
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[4]
REGISTRY_DIR = ROOT / "registry"


def load_yaml(name: str, directory: Path | None = None) -> Any:
    path = (directory or REGISTRY_DIR) / name
    with path.open(encoding="utf-8") as f:
        # BaseLoader keeps every scalar as a string, so a value like 0.5 can never become a float.
        return yaml.load(f, Loader=yaml.BaseLoader)


def settings(directory: Path | None = None) -> dict[str, Any]:
    """Each setting's default: {key: default}. `settings.yaml` is the 02 §5.6 list of rows (key, default, allowed, …)
    that also seeds the database's settings table; an older plain {key: value} file is read as it is."""
    loaded = load_yaml("settings.yaml", directory)
    if isinstance(loaded, list):
        return {row["key"]: row["default"] for row in loaded}
    return loaded


MODEL_REGISTRY_FILES = ["metrics.yaml", "labels.yaml", "settings.yaml"]   # what a locked model is built with (step 8)


def registry_sha(names: list[str], directory: Path | None = None) -> str:
    """One fingerprint over the named registry files, in the given order (every EFM records it)."""
    h = hashlib.sha256()
    for name in names:
        h.update(name.encode())
        h.update(((directory or REGISTRY_DIR) / name).read_bytes())
    return h.hexdigest()


# The metric registry a model is built with (04 §10.2), as one fingerprint: step 8 records it in the model, and a job
# records its own when it starts (owner, 2026-11-12). The analysis input gate compares the two independently recorded
# values; neither is ever copied from the other.
METRIC_REGISTRY_FILES = ("metrics.yaml", "labels.yaml", "settings.yaml")


def metric_registry_sha(directory: Path | None = None) -> str:
    """The metric registry's fingerprint, worked out from the registry files themselves."""
    return registry_sha(list(METRIC_REGISTRY_FILES), directory)


def industry_config(pack_id: str | None, directory: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    """04 §10.7: the industry config of a client's industry pack (`registry/industry/<pack id>.yaml`; owner 2026-10-26)
    and the model's `built_from.industry_config` text, "<group>@<version>:<sha>", or (None, "none") when the client
    has no industry or no file exists for it. A range must have string `min` ≤ `max`, a `unit` and a `per`."""
    if not pack_id:
        return None, "none"
    path = (directory or REGISTRY_DIR) / "industry" / f"{pack_id}.yaml"
    if not path.exists():
        return None, "none"
    cfg = load_yaml(f"industry/{pack_id}.yaml", directory)
    if cfg.get("group") != pack_id:
        raise ValueError(f"industry/{pack_id}.yaml names group {cfg.get('group')!r}")
    from decimal import Decimal
    for r in cfg.get("physical_ranges") or []:
        if not (r.get("id") and r.get("unit") and r.get("per")) or Decimal(r["min"]) > Decimal(r["max"]):
            raise ValueError(f"industry/{pack_id}.yaml: bad physical range {r!r}")
    return cfg, f"{pack_id}@{cfg['version']}:{hashlib.sha256(path.read_bytes()).hexdigest()}"


def as_int(value: str) -> int:
    return int(value)


def as_bool(value: str) -> bool:
    if value not in ("true", "false"):
        raise ValueError(f"expected true or false, got {value!r}")
    return value == "true"
