"""The New job screen's confidence statements (01 §3.2; 06 U-CONF-04; R-011).

`evidence/confidence.yaml` holds, per data type, the statement, its "Not yet tested" text, what backs the statement
and which of the two the card shows (`shown`). The server reads only that file (`cards`); the check of the backing
(`check`) runs in CI and in `development-and-testing/scripts/confidence_check.py`, because the design-phase documents
and the runners' result files are not in the server image.

Backing kinds:
  design_result  a document whose text must contain `quote` word for word
  test_result    a runner's result file (06 §2.4) that must say "passed": true
A statement with any backing missing or failing shows its "Not yet tested" text.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
FILE = ROOT / "evidence" / "confidence.yaml"
KINDS = ("design_result", "test_result")


def load(path: Path = FILE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _holds(item: dict, root: Path) -> bool:
    kind = item.get("kind")
    if kind not in KINDS:
        raise ValueError(f"unknown backing kind {kind!r} (allowed: {', '.join(KINDS)})")
    path = root / str(item.get("path") or "")
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    if kind == "design_result":
        return bool(item.get("quote")) and str(item["quote"]) in text
    try:
        return json.loads(text).get("passed") is True
    except (ValueError, AttributeError):
        return False


def check(doc: dict, root: Path = ROOT) -> dict[str, str]:
    """Per data type, the text its backing allows: "statement" only when it has backing and all of it holds."""
    out = {}
    for s in doc["sources"]:
        backing = s.get("backing") or []
        held = [_holds(b, root) for b in backing]          # every item is checked, so an unknown kind always fails
        out[s["key"]] = "statement" if backing and all(held) else "not_yet_tested"
    return out


def write_shown(doc: dict, root: Path = ROOT) -> dict:
    """A copy of `doc` whose `shown` follows the check."""
    new = copy.deepcopy(doc)
    result = check(new, root)
    for s in new["sources"]:
        s["shown"] = result[s["key"]]
    return new


def cards(doc: dict | None = None) -> dict[str, dict]:
    """What each card says: {key: {"short", "why"}}, from the committed `shown`."""
    doc = doc if doc is not None else load()
    return {s["key"]: {"short": s[s["shown"]]["short"], "why": s[s["shown"]]["why"]} for s in doc["sources"]}
