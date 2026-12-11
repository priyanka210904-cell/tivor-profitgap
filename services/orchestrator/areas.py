"""The fixed list of areas step 2 proposes from (04 §12.1), served to scope tasks as the `area_list` slice.

Read from registry/areas.yaml, the approved list (04 §12.4, CLAUDE.md §9.2 item 101); until 2026-12-02 this module kept
its own copy. Its ids must equal the `area_id` enum of schemas/ai/scoping.v1.json (development-and-testing/tests/mcp/test_schemas.py).
"""

from __future__ import annotations

from pg.diagnose import registry

AREAS: tuple[tuple[str, str, str], ...] = tuple((a["id"], a["label"], a["trigger"]) for a in registry.areas().values())

def area_list_text() -> str:
    lines = ["Fixed list of areas (choose only from these ids):"]
    lines += [f"{area_id} | {name} | typical trigger: \"{trigger}\"" for area_id, name, trigger in AREAS]
    return "\n".join(lines)
