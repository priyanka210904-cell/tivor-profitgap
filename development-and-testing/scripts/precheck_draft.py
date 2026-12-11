"""Check an AI draft for typed numbers BEFORE it is submitted (dev aid for `app.py drive`, 2026-12-02).

    python development-and-testing/scripts/precheck_draft.py draft.json

The draft is the JSON payload the worker is about to send with a pg_submit_* tool. Every prose field is run through
the same numeral scan the server runs (pg.render.numeral_scan via pg.diagnose.placeholders.numeral_scan: digits
outside placeholders and number words such as two, twice, double, half, lakh). Each hit is printed with the field it
is in, so the worker fixes it before a try is lost. Exit code 1 when anything is found, 0 when clean.

It checks only typed numbers; the server still runs every other check. It never submits anything.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages" / "py")]

PROSE_KEYS = {"text", "markdown_with_placeholders", "body", "line", "explanation", "basis_tpl", "label", "title",
              "claim_template_with_placeholders", "summary", "why", "headline", "subtitle", "note"}


def _is_prose(key: str) -> bool:
    return key.endswith("_tpl") or key in PROSE_KEYS or "template" in key


def walk(node, path: str = "", key: str = ""):
    if isinstance(node, str):
        if _is_prose(key):
            yield path, node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from walk(v, f"{path}.{k}" if path else k, k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            label = v.get("finding_id") or v.get("rec_id") or v.get("node_id") or v.get("issue_id") \
                if isinstance(v, dict) else None
            yield from walk(v, f"{path}[{label or i}]", key)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    from pg.diagnose.placeholders import numeral_scan

    payload = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    found = 0
    for path, text in walk(payload):
        hits = numeral_scan(text)
        if hits:
            found += len(hits)
            print(f"{path}: typed number(s) {', '.join(sorted(set(hits)))}")
    if found:
        print(f"FIX BEFORE SUBMITTING: {found} typed number(s). Use a {{{{m:<metric>@<period>}}}} placeholder, or "
              "rewrite in words with no count (both, a pair, repeated, more than once, several).")
        return 1
    print("CLEAN: no typed numbers in the prose fields.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
