"""Planted-defect regression suite for the step-12 writer gate (Task B, 2026-11-20; corrected in Task B2; 01 §10
lessons 7, 8, 10, 11, 12; 04 §14.3, §14.4, §15; 06 §6).

Each defect in tests/fixtures/playbook/defects/ plants one defect against a clean writer draft (baseline.json) of
the synthetic job in tests/render/render_world.py, and names one pack identifier (manifest.json): a refusal reason
(02 §19.4), a tester finding kind (04 §6.7) or a final-check id (04 §15).

- stage "writer": the patched draft goes through the real step-12 code gate,
  services.orchestrator.write_step.WriteStep.code_problems (per-section check_submission, the tester's preview fill,
  the caveat check).
- stage "rendered": the clean draft is rendered by code (the preview fill), copied as the DOCX and PDF text, and one
  copy is mutated; the step-13 same-numbers check G6-2 (pg.render.crosscheck, Task G) must catch it, reading the
  copies against the render map the same fill recorded.
- tester cases (manifest "tester_cases"): replayed tester submissions under tests/fixtures/replay/write_test/,
  pending until the attended run AT-6.9 records them.

    python -m tests.render.playbook_defects     # from development-and-testing/; prints the table, writes the json

The gate runs against a seeded job in the test database (C12; it replaced the `_FixtureDb` stub): a synthetic
client, owner and job, the client facts of baseline.json's served_world, and one writer task per section posted by
the production code (WriteStep._section_spec, post_task), so "which slices was this writer task served" is answered by
the real tasks and slices rows and the real slice storage. Each job is seeded in one transaction that is rolled back,
so nothing stays in the database. Needs DATABASE_URL (the tests use TEST_DATABASE_URL when it is set). Still fixture
data, not read from the database: the locked model, findings and the rest of the step-12 world (baseline.json and
render_world.py).
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from pg.render.lints import CarriedRecommendation
from tests.render import render_world as rw

HERE = Path(__file__).resolve()
DEFECTS_DIR = HERE.parents[1] / "fixtures" / "playbook" / "defects"
RESULTS = HERE.parents[2] / "test-results" / "playbook_defects.json"
ATTENDED = HERE.parents[2] / "test-results" / "attended"
ORDER = [f"s{n}" for n in range(1, 12)]
CARRIED = {"R-1": CarriedRecommendation("R-1", "moderate", "Owner", ("days_receivable@FY2025",))}

CAUGHT = "caught"                       # caught with the pack identifier the manifest names
CAUGHT_OTHER = "caught_by_other_check"  # something else fired, not the named identifier
MISSED = "missed"

# Step-13 checkers by 04 §15 check id: fn(artefacts: dict[str, str], job, render_map) -> list[str] (failures).


def _g6_2(copies: dict[str, str], job, render_map: dict) -> list[str]:
    from pg.render.crosscheck.checks import g6_2

    return g6_2(copies, render_map)


CHECKERS: dict[str, Any] = {"G6-2": _g6_2}


@dataclass
class _World:
    job: Any
    caveats: list
    carried: dict = field(default_factory=lambda: dict(CARRIED))
    open_reading_cites: set = field(default_factory=set)
    section_2a: Any = None
    job_id: str = ""                      # the seeded job (`seeded_job`)
    version: int = 1
    storyline: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    recommendations: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    levers: list = field(default_factory=list)
    solutions: dict = field(default_factory=dict)
    withdrawn_finding_ids: frozenset = frozenset()
    active_fact_codes: frozenset | None = None
    not_received: frozenset | None = None
    record_schema: dict | None = None
    not_received_items: list | None = None
    quote_corpus: tuple = ()              # Task C: the fixture's quote corpus (baseline.json "quote_corpus")

    def finding_ids(self) -> set[str]:
        return {f["finding_id"] for f in self.findings}


@lru_cache(maxsize=1)
def _database() -> None:
    from pg.db.connect import ping
    from pg.db.migrate import migrate

    if not ping():
        raise RuntimeError("The planted-defect suite needs a database (DATABASE_URL). Start it with: python app.py db")
    migrate()


@contextmanager
def seeded_job(facts: list | None = None) -> Iterator[SimpleNamespace]:
    """A synthetic client, owner and running job in the test database, with the client facts given and slice storage
    in a temporary folder. Everything is written in one transaction and rolled back at the end."""
    _database()
    from pg.db.connect import connect
    from tests.analysis.conftest import US_LOCALE, _user

    tag = uuid.uuid4().hex[:8].upper()
    conn = connect()
    try:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"FILES_DIR": folder}):
            owner = _user(conn, "analyst")
            client = str(conn.execute(
                """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                        is_synthetic, created_by)
                   VALUES (%s, 'Planted-defect client (synthetic)', 'US', 'wholesale', 'USD', 1, %s::jsonb, true, %s)
                   RETURNING id""", (f"C-D{tag}", US_LOCALE, owner)).fetchone()[0])
            job = str(conn.execute(
                """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor,
                                     settings_snapshot, status, registry_sha)
                   VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running', %s) RETURNING id""",
                (client, f"J-D{tag}", owner, _user(conn, "reviewer"), b"synthetic problem",
                 "synthetic")).fetchone()[0])
            for f in facts or []:
                conn.execute(
                    """INSERT INTO client_facts (fact_code, client_id, kind, affects_numbers, subject, value_type,
                                                 body_enc, confidence, source, channel, job_id, recorded_by)
                       VALUES (%s, %s, %s, false, %s, 'text', %s, 'owner_stated', 'owner', 'web', %s, %s)""",
                    (f["fact_code"], client, f["kind"], f["subject"], b"synthetic fact", job, owner))
            yield SimpleNamespace(conn=conn, job_id=job, client_id=client, owner_id=owner)
    finally:
        conn.rollback()
        conn.close()


def load(name: str) -> dict:
    return json.loads((DEFECTS_DIR / name).read_text(encoding="utf-8"))


def manifest() -> dict:
    return load("manifest.json")


def tester_case(case_id: str) -> dict:
    entry = next(t for t in manifest()["tester_cases"] if t["id"] == case_id)
    return load(entry["file"])


def attended_evidence(at_id: str) -> bool:
    """CLAUDE.md §9.2 item 68: only <AT>.json counts (never *.local.json)."""
    return (ATTENDED / f"{at_id}.json").is_file()


def apply(baseline: dict, defect: dict) -> dict:
    """The baseline draft with the defect's writer patches applied (each `old` must occur exactly once)."""
    draft = copy.deepcopy(baseline)
    for p in defect.get("patches") or []:
        md = draft["sections"][p["section"]]["markdown_with_placeholders"]
        if md.count(p["old"]) != 1:
            raise ValueError(f"{defect['id']}: patch text must occur once in {p['section']}: {p['old']!r}")
        draft["sections"][p["section"]]["markdown_with_placeholders"] = md.replace(p["old"], p["new"])
    for sid, claims in (defect.get("claims_add") or {}).items():
        draft["sections"][sid]["claims"] = draft["sections"][sid]["claims"] + claims
    if defect.get("model_add"):                 # Task E2: figures and caveats the defect needs in the locked model
        draft.setdefault("served_world", {})["model_add"] = defect["model_add"]
    return draft


def _world(draft: dict) -> _World:
    sw = draft.get("served_world") or {}
    model = rw.us_model()
    for key, rows in (sw.get("model_add") or {}).items():                  # Task E2 (defect `model_add`)
        model[key] = list(model.get(key) or []) + [rw._m(*r) if isinstance(r, list) else r for r in rows]
    return _World(job=rw.job(model=model,
                             account_numbers=frozenset(sw.get("account_numbers") or ())),   # Task C2: known accounts
                  caveats=draft["caveats"], version=sw.get("version", 1),
                  storyline=sw.get("storyline") or [], findings=sw.get("findings") or [],
                  recommendations=sw.get("recommendations") or [], actions=sw.get("actions") or [],
                  levers=sw.get("levers") or [],
                  withdrawn_finding_ids=frozenset(f["finding_id"] for f in sw.get("withdrawn_findings") or []),
                  active_fact_codes=frozenset(f["fact_code"] for f in sw.get("client_facts") or []),
                  not_received=(frozenset(i["item_id"] for i in sw["not_received"]) if "not_received" in sw
                                else None),
                  not_received_items=sw.get("not_received"),
                  record_schema=sw.get("record_schema"), quote_corpus=tuple(draft.get("quote_corpus") or ()))


def _states(draft: dict) -> dict:
    states = {}
    for sid in ORDER:
        sec = draft["sections"][sid]
        rec = {"section_id": sid, "markdown_with_placeholders": sec["markdown_with_placeholders"],
               "claims": sec.get("claims") or [], "actions": sec.get("actions") or [], "basis": "synthetic",
               "model_self_report": "test", "canaries_seen": [], "finding_refs": sec.get("finding_refs") or []}
        states[sid] = {"record": rec, "task_id": None}
    return states


def _serve(job: SimpleNamespace, world: _World, states: dict) -> None:
    """One writer chain in the seeded job: the parent task, then each section's task with the inputs production serves
    it (`_section_spec`), in order, each after the sections before it are done."""
    from services.orchestrator.queue import post_task
    from services.orchestrator.write_step import SECTION, WriteStep

    world.job_id = job.job_id
    ctx = SimpleNamespace(conn=job.conn, job={"id": job.job_id, "client_id": job.client_id})
    parent = post_task(job.conn, job_id=job.job_id, step_no=12, input_slice_ids=[], efm_version=world.version,
                       independence_group=f"{job.job_id}:chain", chain_owner=job.owner_id, **SECTION)
    posted: list[dict] = []
    for sid in ORDER:
        spec = WriteStep()._section_spec(ctx, world, sid, {"owner": job.owner_id, "id": parent}, posted, ORDER, states)
        task = post_task(job.conn, job_id=job.job_id, step_no=12, **spec)
        posted.append({"id": task, "kind": spec["kind"]})
        states[sid].update(task_id=task, state="done")


@contextmanager
def _served(draft: dict) -> Iterator[tuple[SimpleNamespace, _World, dict]]:
    world, states = _world(draft), _states(draft)
    with seeded_job((draft.get("served_world") or {}).get("client_facts")) as job:
        _serve(job, world, states)
        yield job, world, states


def served_inputs(section_id: str, draft: dict | None = None) -> list[tuple[str, str]]:
    """(kind, text) of the slices the seeded job's writer task for this section was served."""
    from services.orchestrator.queue.slices import read_slice

    with _served(draft or load(manifest()["baseline"])) as (job, _w, states):
        ids = job.conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s",
                               (states[section_id]["task_id"],)).fetchone()[0]
        return [(meta["kind"], text) for meta, text in (read_slice(job.conn, i) for i in ids)]


def gate_with_preview(draft: dict) -> tuple[list[dict], Any]:
    """The step-12 code gate's failures for this draft ([] = the code passes it) and its rendered preview."""
    from services.orchestrator.write_step import WriteStep

    with _served(draft) as (job, world, states):
        return WriteStep.code_problems(job.conn, world, ORDER, states)


def gate(draft: dict) -> list[dict]:
    return gate_with_preview(draft)[0]


def _alter_last_digit(s: str) -> str:
    i = max(i for i, ch in enumerate(s) if ch.isdigit())
    return s[:i] + str((int(s[i]) + 1) % 10) + s[i + 1:]


def rendered_copies(baseline: dict) -> dict[str, str]:
    """The playbook text as code renders it (the step-12 preview fill), as the DOCX and PDF copies of 04 §15 G6-2.
    Stand-in for the real DOCX/PDF text until step 13 renders them (pandoc and WeasyPrint run in CI or Codespaces)."""
    _fails, preview = gate_with_preview(baseline)
    return {"docx": preview.markdown, "pdf": preview.markdown}


def mutate(copies: dict[str, str], defect: dict, job) -> dict[str, str]:
    import pg.render as R

    out = dict(copies)
    for p in defect["artefact_patches"]:
        text = out[p["artefact"]]
        if p["op"] == "alter_figure":
            shown = R.fill_section(p["figure"], R.RenderContext(job, p["section"], "ai"), wrap="plain").text.strip()
            if text.count(shown) < 1:
                raise ValueError(f"{defect['id']}: rendered figure {shown!r} not in the {p['artefact']} copy")
            text = text.replace(shown, _alter_last_digit(shown), 1)
        elif p["op"] == "append":
            if text.count(p["after"]) != 1:
                raise ValueError(f"{defect['id']}: anchor must occur once in the {p['artefact']} copy")
            idx = text.index(p["after"]) + len(p["after"])
            text = text[:idx] + p["text"] + text[idx:]
        else:
            raise ValueError(f"{defect['id']}: unknown op {p['op']}")
        out[p["artefact"]] = text
    return out


def planted_changes(entry: dict) -> bool:
    """The defect really changes its input (the draft, or a rendered copy)."""
    base = load(manifest()["baseline"])
    defect = load(entry["file"])
    if entry["stage"] == "rendered":
        copies = rendered_copies(base)
        return mutate(copies, defect, rw.job()) != copies
    return apply(base, defect) != base


def _reason(fail: dict) -> str:
    """The 02 §19.4 reason a gate failure carries (its note starts "REASON: …"), or "" (e.g. `lost_caveat`)."""
    head = (fail.get("note") or "").split(":", 1)[0]
    return head if re.fullmatch(r"[A-Z][A-Z_]+", head) else ""


def signoff(draft: dict) -> list[str]:
    """The check ids of the sign-off items step 12 would add for this draft (Task C3)."""
    from services.orchestrator.write_step import WriteStep

    return sorted({i["check_id"] for i in WriteStep.signoff_items(_world(draft), ORDER, _states(draft))})


def classify(entry: dict, fails: list[dict], baseline_ids: set[str], why_missed: str = "",
             signed: list[str] | None = None) -> dict:
    new = [f for f in fails if f["check_id"] not in baseline_ids]
    signed = signed or []
    reasons = sorted({_reason(f) for f in new if _reason(f)})
    kinds = sorted({f["check_id"].split(":", 1)[1] for f in new if ":" in f["check_id"]})
    checks = sorted({f["check_id"] for f in new if ":" not in f["check_id"]})
    pid = entry.get("pack_id") or {}
    fired = {"refusal_reason": reasons, "tester_finding_kind": kinds, "check_id": checks}.get(pid.get("type"), [])
    if entry.get("expect") == "signoff_item":     # Task C3: must NOT block, and must reach the sign-off list
        outcome = CAUGHT if not new and pid.get("value") in signed else (CAUGHT_OTHER if new else MISSED)
    elif not new:
        outcome = MISSED
    elif pid.get("value") in fired:
        outcome = CAUGHT
    else:
        outcome = CAUGHT_OTHER
    return {"id": entry["id"], "lesson": entry.get("lesson"), "stage": entry["stage"], "pack_id": entry.get("pack_id"),
            "no_pack_code": entry.get("no_pack_code", False), "outcome": outcome, "reasons": reasons,
            "kinds": kinds, "checks": checks, "notes": [f["note"] for f in new][:5],
            "expect": entry.get("expect", "refusal"), "signoff": signed,
            "why_missed": (why_missed or entry.get("note") or "") if outcome == MISSED else ""}


def _rendered(entry: dict, base_copies: dict[str, str], render_map: dict) -> dict:
    defect = load(entry["file"])
    copies = mutate(base_copies, defect, rw.job())
    check = CHECKERS.get(entry["pack_id"]["value"])
    if check is None:
        return classify(entry, [], set(), why_missed=f"no step-13 code: {entry['pack_id']['value']} is not built")
    return classify(entry, [{"check_id": entry["pack_id"]["value"], "note": n}
                            for n in check(copies, rw.job(), render_map)], set())


def run() -> dict:
    m = manifest()
    baseline = load(m["baseline"])
    base_fails, preview = gate_with_preview(baseline)
    result = {"suite": "playbook_defects", "baseline_clean": not base_fails,
              "baseline_failures": base_fails, "defects": [],
              "served_inputs": "seeded test-database job: the slices _section_spec serves (C12)"}
    if base_fails:                                   # M-00 (06 §6.5): a broken baseline makes every result meaningless
        return result
    base_copies = {"docx": preview.markdown, "pdf": preview.markdown}
    for entry in m["defects"]:
        if entry["stage"] == "rendered":
            result["defects"].append(_rendered(entry, base_copies, {"entries": preview.render_map}))
        else:
            draft = apply(baseline, load(entry["file"]))
            result["defects"].append(classify(entry, gate(draft), set(), signed=signoff(draft)))
    for key in (CAUGHT, CAUGHT_OTHER, MISSED):
        result[key] = sum(d["outcome"] == key for d in result["defects"])
    result["no_pack_code"] = [d["id"] for d in result["defects"] if d["no_pack_code"]]
    result["tester_cases"] = [
        {"id": t["id"], "pack_id": t["pack_id"], "waits_for": t["waits_for"],
         "state": "replayed" if attended_evidence(t["waits_for"]) and load(t["file"]).get("tester_submission")
         else "BLOCKED: attended run not done"} for t in m["tester_cases"]]
    return result


def write(result: dict) -> Path:
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return RESULTS


def table(result: dict) -> str:
    if not result["baseline_clean"]:
        return "BASELINE NOT CLEAN (M-00): " + json.dumps(result["baseline_failures"], ensure_ascii=False)[:2000]
    lines = [f"{'defect':36} {'stage':9} {'outcome':22} {'pack identifier':36} fired"]
    for d in result["defects"]:
        pid = d["pack_id"] or {"type": "no_pack_code", "value": "-"}
        fired = ", ".join(d["reasons"] + d["kinds"] + d["checks"]) or d["why_missed"] or "-"
        lines.append(f"{d['id']:36} {d['stage']:9} {d['outcome']:22} {pid['type'] + ' ' + pid['value']:36} {fired}")
    for t in result["tester_cases"]:
        lines.append(f"{t['id']:36} {'tester':9} {t['state']:22} tester_finding_kind {t['pack_id']['value']}")
    lines.append(f"\n{result[CAUGHT]} caught, {result[CAUGHT_OTHER]} caught only by another check, {result[MISSED]} "
                 f"missed, of {len(result['defects'])}. No pack identifier: "
                 f"{', '.join(result['no_pack_code']) or 'none'}")
    return "\n".join(lines)


if __name__ == "__main__":
    import tests.conftest  # noqa: F401  (loads .env and uses TEST_DATABASE_URL, as the tests do)

    res = run()
    write(res)
    print(table(res))
