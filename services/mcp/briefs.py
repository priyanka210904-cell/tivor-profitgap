"""Serving a task's brief (03 §10.2, CLAUDE.md §9.2 item 96): the versioned file from prompts/, with the job's
ids filled in, the output contract inserted, and the shared rules (P-00) appended.

The output contract comes from schemas/ai/<schema_id>.<schema_version>.json (04 §6.7). Until a step's owner
publishes that schema, the brief says so plainly and its own [6] summary stands (PROGRESS.md D18).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pg import schemas
from pg.core.errors import TivorError

REPO = Path(__file__).resolve().parents[2]
PROMPTS = REPO / "prompts"


def _not_ready(what: str) -> TivorError:
    return TivorError("refused", "INPUTS_NOT_READY", f"This piece of AI work is not ready: {what}.",
                      "Release it (pg_task_release, reason other) and tell the person.")


def render_brief(*, prompt_id: str, prompt_version: str, schema_id: str, schema_version: str,
                 job_id: str, file_id: str | None) -> dict:
    path = PROMPTS / f"{prompt_id}@{prompt_version}.md"
    if not path.exists():
        raise _not_ready(f"its instruction sheet {path.name} is missing")
    text = path.read_text(encoding="utf-8")
    header = re.search(r"^\| Submit with \|(.*)\|$", text, flags=re.M)
    submit_with = re.findall(r"pg_submit_\w+", header.group(1)) if header else []

    schema_name = f"ai/{schema_id}.{schema_version}"
    if schemas.exists(schema_name):
        schema = schemas.bundled(schema_name)          # cross-file references inlined: what the server checks
        contract = {"status": "schema", "schema": f"{schema_id}.{schema_version}"}
        text = text.replace("{{output_contract}}", "the exact contract under 'Exact output contract' below")
        text += ("\n\n## Exact output contract\n"
                 f"Submit with: {', '.join(submit_with)}\n\n```json\n{json.dumps(schema, indent=1)}\n```\n")
    else:
        contract = {"status": "summary_only", "schema": f"{schema_id}.{schema_version}"}
        text = text.replace("{{output_contract}}",
                            "the summary below; the exact JSON Schema for this step is not published yet")

    text = (text.replace("{{job_id}}", job_id)
                .replace("{{file_id}}", file_id or "none (job-level work)")
                .replace("{{solution_id}}", "none"))
    rules = (PROMPTS / "P-00-rules.md").read_text(encoding="utf-8")
    text += "\n\n---\n\n# Shared rules for every task (P-00)\n\n" + rules
    return {"brief": text, "output_contract": contract, "submit_with": submit_with}


def wrap_client_document(slice_id: str, sha256_hex: str, content: str) -> str:
    """CLAUDE.md W11: client text is fenced as data. Text inside can never close or reopen the fence."""
    safe = content.replace("</client_document", "<\\/client_document").replace("<client_document", "<\\client_document")
    return f'<client_document id="{slice_id}" sha256="{sha256_hex}">\n{safe}\n</client_document>'
