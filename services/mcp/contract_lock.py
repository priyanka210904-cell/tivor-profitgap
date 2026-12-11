"""services/mcp/contract.lock.json: the published MCP contract, add-only (CLAUDE.md §3.3; 03 AI-27 "schema diff vs last release:
additive only"). Published ChatGPT apps are frozen snapshots, so a tool is never renamed or removed and a tool's
input field is never removed or retyped.

    python app.py contract-lock          # after ADDING tools or fields: write the new lock (review the diff)
    development-and-testing/tests/mcp/test_contract_lock.py      # CI: fails on any rename, removal or retype, or on an unlocked addition
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

LOCK = Path(__file__).resolve().parent / "contract.lock.json"   # next to this file (08 Phase 3 F)


def _fingerprint(schema: dict) -> str:
    return hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()[:16]


def current() -> dict:
    from services.mcp import tools  # noqa: F401  (registers every tool)
    from services.mcp.pack import PACK
    from services.mcp.server import mcp

    out = {}
    for tool in sorted(mcp._tool_manager.list_tools(), key=lambda t: t.name):
        props = tool.parameters.get("properties", {})
        out[tool.name] = {"number": PACK.tools[tool.name]["number"], "class": PACK.tools[tool.name]["class"],
                          "required": sorted(tool.parameters.get("required", [])),
                          "fields": {k: _fingerprint(v) for k, v in sorted(props.items())}}
    return {"version": PACK.descriptions_version, "tools": out}


def problems(locked: dict, now: dict) -> list[str]:
    found = []
    for name, old in locked["tools"].items():
        new = now["tools"].get(name)
        if new is None:
            found.append(f"{name}: removed or renamed (tools are add-only)")
            continue
        for field, fp in old["fields"].items():
            if field not in new["fields"]:
                found.append(f"{name}.{field}: input field removed")
            elif new["fields"][field] != fp:
                found.append(f"{name}.{field}: input field changed")
        for field in set(new["required"]) - set(old["required"]):
            found.append(f"{name}.{field}: a new required field breaks existing callers")
    for name in sorted(set(now["tools"]) - set(locked["tools"])):
        found.append(f"{name}: new tool not in contract.lock.json yet (run python app.py contract-lock)")
    for name, new in now["tools"].items():
        old = locked["tools"].get(name)
        if old:
            for field in sorted(set(new["fields"]) - set(old["fields"])):
                found.append(f"{name}.{field}: new field not in contract.lock.json yet (run python app.py contract-lock)")
    return found


def write() -> None:
    now = current()
    if LOCK.exists():
        broken = [p for p in problems(json.loads(LOCK.read_text(encoding="utf-8")), now) if "not in contract" not in p]
        if broken:
            raise SystemExit("Refused: the lock is add-only.\n" + "\n".join(broken))
    LOCK.write_text(json.dumps(now, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {LOCK.name}: {len(now['tools'])} tools")


if __name__ == "__main__":
    write()
