"""Stand-ins for the AI sessions and the person, used only by the local pipeline. Each one says what it is.

In production every one of these is a fresh AI session served through the MCP queue, or a person in the web app
(CLAUDE.md W1-W3). Here they let a run go from step 4 to Prepare on a laptop with no AI connection:

  step 5 tester     code compares every value in the tester's coverage set between reader A and reader B (a different
                    engine). It does NOT look at page images, so the visual checklist is answered by code, not seen.
  step 7 votes      the sample's recorded AI answers (development-and-testing/testdata/<sample>/replay/), played back
  step 7 person     the sample's recorded answers to step 7's questions
  step 8 tester     the sample's recorded AI answers to step 8's check, whose queries really run
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pg.checks import extraction_gate, layer_d

STEP5_TESTER = ("Step 5 tester: stand-in. Code compared every value in the tester's coverage set with reader B's "
                "reading (a different engine). No AI looked at the page images, so the 7-item visual checklist was "
                "answered by code, not by looking.")
STEP7_VOTES = ("Step 7 votes and check: stand-in. The three AI votes, the person votes and the separate AI check are "
               "the sample's recorded answers, played back.")
STEP7_PERSON = "Step 7 questions: stand-in. A person's answers are the sample's recorded answers."
STEP8_TESTER = ("Step 8 check: stand-in. The separate AI check is the sample's recorded answer; its queries are run "
                "for real against the locked numbers. Both calculation engines are real.")
NO_AI = ("No AI answers are available for these files: steps 7 and 8 need AI sessions (connect an AI through MCP) or "
         "a sample with recorded answers.")


def step5_submission(task: dict, ext_a: dict, ext_b: dict) -> dict[str, Any]:
    """What the stand-in tester sends back for one file: every value in the coverage set, checked against reader B."""
    b_records = {r["seq"]: r for r in ext_b.get("records", [])}
    a_records = {r["record_id"]: r for r in ext_a.get("records", [])}
    verified = []
    for batch in task["verify"]:
        for value_id in batch:
            verified.append(_compare(value_id, a_records, b_records, ext_a, ext_b))
    return {"checklist": {item: "pass" for item in task["checklist"]}, "verified": verified, "findings": [],
            "model_self_report": "standin-code", "basis": STEP5_TESTER}


def _compare(value_id: str, a_records: dict, b_records: dict, ext_a: dict, ext_b: dict) -> dict:
    head, _, fieldname = value_id.rpartition(".")
    if value_id.startswith("controls."):
        a_val = _dig(ext_a["controls"], value_id.removeprefix("controls."))
        b_val = _dig(ext_b["controls"], value_id.removeprefix("controls."))
    else:
        rec = a_records.get(head)
        a_val = rec.get(fieldname) if rec else None
        b_rec = b_records.get(rec["seq"]) if rec else None
        b_val = b_rec.get(fieldname) if b_rec else None
    if a_val is not None and a_val == b_val:
        return {"value_id": value_id, "result": "match"}
    return {"value_id": value_id, "result": "differs", "page_shows": "" if b_val is None else str(b_val),
            "expected": None if a_val is None else str(a_val)}


def _dig(controls: dict, dotted: str):
    """A control by its dotted id: "closing_balance", "total1.amount_out" (printed_totals[0]), and the rest the way
    the gate names them ("group_totals.fees.total", "daily_balances.4"), through the gate's own resolver."""
    parts = dotted.split(".")
    if parts[0].startswith("total") and parts[0][5:].isdigit():
        totals = controls.get("printed_totals", [])
        k = int(parts[0][5:]) - 1
        return totals[k]["fields"].get(parts[1]) if k < len(totals) and len(parts) > 1 else None
    value: Any = layer_d._control(controls, dotted)
    return value if not isinstance(value, (dict, list)) else None


def run_step5_tester(job: dict, f: dict) -> dict | None:
    """Answer the file's tester task with the stand-in, if the gate is waiting for it. Returns the new gate report."""
    folder = extraction_gate.readings_dir(job["id"], f["id"], job.get("readings_root"))
    task = extraction_gate.tester_task(job, f)
    if task is None or (folder / "tester.json").exists():
        return None
    ext_a = json.loads((folder / "extraction_a.json").read_text(encoding="utf-8"))
    ext_b = json.loads((folder / "extraction_b.json").read_text(encoding="utf-8"))
    return extraction_gate.submit_tester(job, f, step5_submission(task, ext_a, ext_b))


def replay_dir(sample_dir: Path | None) -> Path | None:
    """The sample's recorded AI answers, if it has them."""
    folder = sample_dir / "replay" if sample_dir else None
    return folder if folder and (folder / "label_vote_1.json").is_file() else None
