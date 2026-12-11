"""A scripted MCP worker (no AI) and a replay recorder (KM-15; 06 §7.3b replay fixtures).

The scripted worker does exactly what a person's AI session does, through the real MCP server: start a fresh work
session per task, list, claim, read the brief, fetch every input, submit. Its answers come from recorded fixtures
(one JSON payload per task kind), so CI can run whole jobs with no AI. It never confirms anything for a person.

    python app.py scripted --user analyst@tivor.local --fixtures development-and-testing/tests/fixtures/replay/demo [--kinds scope,recipe]
    python app.py record-replay --job <job_id> --out development-and-testing/tests/fixtures/replay/<name>

Recording copies the accepted submission payload of each task kind of a job (synthetic jobs only: client data
never goes into fixtures, CLAUDE.md S6).
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

SUBMIT_TOOL = {
    "scope": "pg_submit_scope", "scope_blind": "pg_submit_scope", "recipe": "pg_submit_recipe",
    "read_b": "pg_submit_recipe",   # step 4 posts read_b as recipe.v1 (item 59); records → "_tool"
    "resolve_third": "pg_submit_resolution", "label_vote": "pg_submit_labels",
    "compute_test": "pg_submit_recompute", "questions_write": "pg_submit_questions", "analyse": "pg_submit_analysis",
    "analyse_blind": "pg_submit_analysis", "attack_story": "pg_submit_attack", "attack_claims": "pg_submit_attack",
    "analyst_reply": "pg_submit_reply", "write_playbook": "pg_submit_draft", "write_panel": "pg_submit_draft",
}
TESTER_KINDS = {"checklist_test", "recipe_test", "extraction_test", "freeze_test", "label_test", "questions_test",
                "write_test", "final_visual_test", "ship_test", "radar_test", "solution_test", "dashboard_test",
                "forecast_test"}


def submit_tool(kind: str) -> str:
    return "pg_submit_test_findings" if kind in TESTER_KINDS else SUBMIT_TOOL[kind]


def load_fixtures(folder: str | Path) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(folder).glob("*.json"))}


async def _work(url: str, token: str, fixtures: dict[str, dict], kinds: set[str] | None, max_tasks: int) -> list[dict]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    done: list[dict] = []
    async with create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}) as http:
        async with streamable_http_client(url, http_client=http) as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()

                async def call(name: str, args: dict[str, Any]) -> dict:
                    r = await s.call_tool(name, args)
                    body = r.structured_content if not r.is_error else json.loads(r.content[0].text)
                    return {"error": r.is_error, **(body or {})}

                for _ in range(max_tasks):
                    ws = (await call("pg_session_start", {"surface": "claude_code",
                                                         "model_self_report": "scripted (no AI)"}))["session_id"]
                    listed = await call("pg_tasks_list", {"session_id": ws})
                    task = next((t for t in listed.get("tasks", []) if t["kind"] in fixtures
                                 and (kinds is None or t["kind"] in kinds)), None)
                    if task is None:
                        break                                     # nothing this script can do: stop, never loop
                    claim = await call("pg_task_claim", {"session_id": ws, "task_id": task["task_id"]})
                    if claim["error"]:
                        done.append({"task_id": task["task_id"], "kind": task["kind"],
                                     "result": claim["error"]["reason"]})
                        continue
                    brief = await call("pg_task_brief", {"task_id": task["task_id"], "session_id": ws})
                    for ref in brief["inputs"]:
                        await call("pg_task_inputs", {"task_id": task["task_id"], "session_id": ws,
                                                      "slice": ref["slice_id"]})
                    payload = {**fixtures[task["kind"]], "model_self_report": "scripted (no AI)", "canaries_seen": []}
                    tool = payload.pop("_tool", None) or submit_tool(task["kind"])     # a fixture may name its tool
                    out = await call(tool, {"task_id": task["task_id"], "session_id": ws, **payload})
                    done.append({"task_id": task["task_id"], "kind": task["kind"],
                                 "result": out["error"]["reason"] if out["error"] else out["verdict"]})
    return done


def run(url: str, token: str, fixtures: dict[str, dict], kinds: set[str] | None = None, max_tasks: int = 20) -> list[dict]:
    """Do every queued task this script has an answer for. Returns [{task_id, kind, result}]."""
    return asyncio.run(_work(url, token, fixtures, kinds, max_tasks))


def record(job_id: str, out_dir: str | Path) -> list[str]:
    """Save the accepted submission of each task kind of a synthetic job as a replay fixture."""
    from pg.db.connect import connect
    from services.orchestrator.queue.results import accepted_payload

    with connect() as conn:
        synthetic = conn.execute("""SELECT c.is_synthetic FROM jobs j JOIN clients c ON c.id = j.client_id
                                    WHERE j.id = %s""", (job_id,)).fetchone()
        if synthetic is None or not synthetic[0]:
            raise SystemExit("Only synthetic jobs can be recorded (client data never goes into fixtures).")
        tasks = conn.execute("""SELECT DISTINCT ON (kind) id::text, kind FROM tasks WHERE job_id = %s
                                  AND status IN ('submitted', 'accepted') ORDER BY kind, created_at DESC""",
                             (job_id,)).fetchall()
        written = []
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        for task_id, kind in tasks:
            payload = accepted_payload(conn, task_id)
            if payload is None:
                continue
            payload = {k: v for k, v in payload.items() if k not in ("model_self_report", "canaries_seen")}
            path = Path(out_dir) / f"{kind}.json"
            path.write_text(json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
            written.append(str(path))
    return written


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scripted")
    s.add_argument("--user", default="analyst@tivor.local")
    s.add_argument("--fixtures", required=True)
    s.add_argument("--kinds", default="")
    s.add_argument("--url", default="http://127.0.0.1:8001/mcp")
    r = sub.add_parser("record-replay")
    r.add_argument("--job", required=True)
    r.add_argument("--out", required=True)
    args = parser.parse_args()
    if args.cmd == "scripted":
        from services.mcp.dev_config import DEV_CLIENT
        from services.mcp.dev_tokens import mint_dev_token

        kinds = set(args.kinds.split(",")) if args.kinds else None
        for row in run(args.url, mint_dev_token(args.user, DEV_CLIENT), load_fixtures(args.fixtures), kinds):
            print(f"{row['kind']:<16} {row['task_id']}  {row['result']}")
    else:
        for path in record(args.job, args.out):
            print(f"recorded {path}")


if __name__ == "__main__":
    main()
