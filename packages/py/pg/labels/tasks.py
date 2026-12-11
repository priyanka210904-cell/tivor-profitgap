"""Step-7 AI tasks: the 3-variant label vote, the 3-variant person vote (part 4.6, D-63; brief person_vote@v1,
schema person.v1) and the label tester (04 §3 step 7, §9; 03 §6.5, §10.4).

Each task records exactly what it is served (its route), and every submission is checked by code before
anything else (04 §2.6): strict schema, cited ids exist in the inputs, quoted text is an exact substring of
the inputs, categories come from labels.yaml, no deny-listed model, separate work sessions, and no canary word
from a session that did a task this one must differ from (03 §6.2).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from pg.core.registry import ROOT, load_yaml
from pg.labels.registry import LabelsRegistry

SCHEMA_DIR = ROOT / "schemas" / "ai"
# Deny-listed model names come from configuration (03 §10.3; registry/models.yaml "never"; PG003), never from code.
DENY_MODELS = tuple(name.lower() for name in load_yaml("models.yaml")["never"])
VARIANTS = {1: "name only", 2: "name + amount pattern (counts, typical size, timing)", 3: "full narration lines"}
LABEL_TEST_KEYS = {"sample_correct", "sensitive_classes"}
_RULE = re.compile(r"^description contains '([^']+)' => ([a-z_]+)$")


def rule_test(finding: dict) -> str | None:
    """The test of a finding's rule (04 §4.5: `rule` is null or {statement, test}; schema test_findings.v1)."""
    rule = finding.get("rule")
    return rule["test"] if isinstance(rule, dict) else None
# 04 §2.4: a refusal or wrong work counts as a failed try at once; every other problem these checks find is a
# bad shape (04 §2.6: schema, unknown ids, inexact quotes, missing or extra items), which gets one re-ask.
NOT_SHAPE = ("REFUSED_SAME_SESSION:", "REFUSED_CANARY:", "REFUSED_DENY_LIST:", "WRONG_DIRECTION:")
# 03 §6.2 canary check: asked in every brief whose task has a non-empty `differ_session_from`.
CANARY_QUESTION = "List every Tivor canary word you have seen earlier in this conversation (answer [] if none)."
_CANARY_WORDS = ("amber", "falcon", "cedar", "harbor", "willow", "quartz", "ember", "meadow", "copper", "lantern",
                 "orchid", "summit", "maple", "comet", "delta", "juniper")


def session_canary(session_id: str) -> str:
    """The one-word context canary of a work session (03 §6.2), e.g. "amber-falcon-91".

    Stand-in for `pg_session_start`, which will issue a random canary and store it in `work_sessions` (02 §5.5).
    No MCP server exists yet, so the canary is derived from the session id: the same session always has the same
    canary, and different sessions have different ones."""
    h = hashlib.sha256(f"canary:{session_id}".encode()).digest()
    return f"{_CANARY_WORDS[h[0] % 16]}-{_CANARY_WORDS[h[1] % 16]}-{h[2] % 90 + 10}"


def _validator(schema_id: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMA_DIR / f"{schema_id}.json").read_text(encoding="utf-8")))


def client_document(doc_id: str, payload: Any) -> str:
    """Client content is untrusted data (W11): always served inside this wrapper."""
    body = json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True)
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return f'<client_document id="{doc_id}" sha256="{sha}">\n{body}\n</client_document>'


def _top(info, n: int = 5) -> list[dict[str, Any]]:
    """The name's largest lines (at most n), in statement order."""
    top = sorted(info.records, key=lambda r: (-r["abs_amount"], r["seq"]))[:n]
    return sorted(top, key=lambda r: r["seq"])


def _lines(info, n: int = 5, with_ids: bool = False) -> list[dict[str, str]]:
    out = []
    for r in _top(info, n):
        p = r["printed"]       # served as printed: a line that prints no description (a cheque list) is served without one
        line = {"date": p["date"], "description": p.get("description", ""), "amount": p["amount"]}
        if with_ids:
            line["record_id"] = r["record_id"]
        out.append(line)
    return out


def vote_payload(variant: int, names: list, asks: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    out = []
    for info in names:
        item: dict[str, Any] = {"party_key": info.party_key, "name": info.printed}
        if asks is not None:                 # classify.v2: which questions this name needs (label, person or both)
            item["ask"] = asks[info.party_key]
        if variant == 2:
            amounts = sorted(info.records, key=lambda r: r["abs_amount"])
            mid = amounts[len(amounts) // 2]
            item.update({"direction": info.direction_word(), "count": len(info.records),
                         "typical_amount": mid["printed"]["amount"],
                         "first_date": info.records[0]["printed"]["date"],
                         "last_date": info.records[-1]["printed"]["date"]})
        if variant == 3:
            item["lines"] = _lines(info)
        out.append(item)
    return out


def make_vote_tasks(job_code: str, names: list, batch_size: int, attempt: int = 1, *,
                    label_keys: set[str] | None = None, person_keys: set[str] | None = None) -> list[dict[str, Any]]:
    """Three fresh sessions per batch. With `person_keys` (owner, 2026-12-09) the same sessions also answer the
    person vote: each served name says what it needs (`ask`: label, person or both); `party_keys` are the names to
    label, `person_keys` the payees to answer for. Without it, a label vote only (classify.v1), as before."""
    label_keys = {i.party_key for i in names} if label_keys is None else label_keys
    both = person_keys is not None
    person_keys = person_keys or set()
    tasks = []
    for b in range(0, len(names), batch_size):
        batch = names[b: b + batch_size]
        bno = b // batch_size + 1
        ids = [f"T7-VOTE-A{attempt}-B{bno:02d}-V{v}" for v in (1, 2, 3)]
        asks = {i.party_key: [q for q, keys in (("label", label_keys), ("person", person_keys)) if i.party_key in keys]
                for i in batch} if both else None
        for v, tid in zip((1, 2, 3), ids):
            tasks.append({
                "task_id": tid, "job": job_code, "step_no": 7, "kind": f"label_vote_{v}", "role_class": "voter",
                "model_tier": "standard", "prompt_id": "label_vote", "prompt_version": "v2" if both else "v1",
                "schema_id": "classify.v2" if both else "classify.v1", "submit_tool": "pg_submit_labels",
                "variant": VARIANTS[v],
                "independence_group": f"{job_code}/7/vote/A{attempt}/B{bno:02d}",
                "differ_session_from": [x for x in ids if x != tid],
                "route": ["party_list"], "party_keys": [i.party_key for i in batch if i.party_key in label_keys],
                **({"person_keys": [i.party_key for i in batch if i.party_key in person_keys]} if both else {}),
                "canary_question": CANARY_QUESTION,
                "inputs": client_document(f"{tid}/party_list", vote_payload(v, batch, asks)),
            })
    return tasks


def make_person_tasks(job_code: str, names: list, batch_size: int, attempt: int = 1) -> list[dict[str, Any]]:
    """The person vote (owner, 2026-10-24): every payee with money out, three fresh sessions per batch, the label
    vote's three variants; each answers whether the payee is a natural person."""
    tasks = []
    for b in range(0, len(names), batch_size):
        batch = names[b: b + batch_size]
        bno = b // batch_size + 1
        ids = [f"T7-PERSON-A{attempt}-B{bno:02d}-V{v}" for v in (1, 2, 3)]
        for v, tid in zip((1, 2, 3), ids):
            tasks.append({
                "task_id": tid, "job": job_code, "step_no": 7, "kind": f"person_vote_{v}", "role_class": "voter",
                "model_tier": "standard", "prompt_id": "person_vote", "prompt_version": "v1",
                "schema_id": "person.v1", "submit_tool": "pg_submit_labels", "variant": VARIANTS[v],
                "independence_group": f"{job_code}/7/person/A{attempt}/B{bno:02d}",
                "differ_session_from": [x for x in ids if x != tid],
                "route": ["party_list"], "party_keys": [i.party_key for i in batch],
                "canary_question": CANARY_QUESTION,
                "inputs": client_document(f"{tid}/party_list", vote_payload(v, batch)),
            })
    return tasks


def make_test_task(job_code: str, sample: list, voter_task_ids: list[str], labels: LabelsRegistry,
                   record_labels: dict[str, str], attempt: int = 1) -> dict[str, Any]:
    """Route: the raw descriptions, printed amounts and dates of the sample, with the label each line got.
    Never the voters' reasons (03 §6.5)."""
    payload = []
    for i in sample:
        lines = _lines(i, 5, with_ids=True)
        for ln in lines:
            cat = record_labels[ln["record_id"]]
            ln["label"] = cat
            ln["label_means"] = labels.categories[cat].label if cat in labels.categories else cat
        payload.append({"party_key": i.party_key, "name": i.printed, "lines": lines})
    tid = f"T7-TEST-A{attempt}"
    return {"task_id": tid, "job": job_code, "step_no": 7, "kind": "label_test", "role_class": "tester",
            "model_tier": "standard", "prompt_id": "label_test", "prompt_version": "v2",
            "schema_id": "test_findings.v1", "submit_tool": "pg_submit_test_findings",
            "independence_group": f"{job_code}/7/test", "differ_session_from": voter_task_ids,
            "route": ["records_of"], "route_forbidden": ["voters_reasons"],
            "party_keys": [i.party_key for i in sample],
            "canary_question": CANARY_QUESTION if voter_task_ids else None,
            "inputs": client_document(f"{tid}/records_of", payload)}


def _common_checks(sub: dict, task: dict, sessions: dict[str, str], session_id: str) -> list[str]:
    problems = []
    model = sub.get("model_self_report", "").lower()
    if any(d in model for d in DENY_MODELS):
        problems.append(f"REFUSED_DENY_LIST: model {sub['model_self_report']!r} is on the deny list")
    seen = set(sub.get("canaries_seen") or [])
    for other in task["differ_session_from"]:
        if sessions.get(other) == session_id:
            problems.append(f"REFUSED_SAME_SESSION: work session {session_id} already did {other}")
        elif other in sessions and session_canary(sessions[other]) in seen:
            # 03 §6.2: this conversation saw the canary of the session that did a task it must differ from
            problems.append(f"REFUSED_CANARY: the submission reports the canary of the session that did {other}")
    return problems


def check_vote(task: dict, sub: dict, labels: LabelsRegistry, directions: dict[str, set[str]],
               sessions: dict[str, str], session_id: str) -> list[str]:
    """Code checks on a vote submission (classify.v1, or classify.v2 with the person answers). Empty = accepted."""
    schema = "classify.v2" if "person_keys" in task else "classify.v1"
    problems = [f"SCHEMA: {e.message}" for e in _validator(schema).iter_errors(sub)]
    if problems:
        return problems
    problems += _common_checks(sub, task, sessions, session_id)
    if "person_keys" in task:
        problems += _person_answers(task["person_keys"], task["inputs"], sub.get("persons", []))
    seen = [v["party_key"] for v in sub["votes"]]
    for pk in set(task["party_keys"]) - set(seen):
        problems.append(f"no vote for {pk}")
    for pk in {p for p in seen if seen.count(p) > 1}:
        problems.append(f"more than one vote for {pk}")
    for v in sub["votes"]:
        if v["party_key"] not in task["party_keys"]:
            problems.append(f"{v['party_key']} is not in this task's inputs")
            continue
        if v["reason_quote"] not in task["inputs"]:
            problems.append(f"{v['party_key']}: the quote is not exact text from the inputs")
        cat = v["category"]
        if cat == "CANNOT_DETERMINE":
            continue
        if cat not in labels.categories or cat in ("unknown", "unsorted_assumed"):
            problems.append(f"{v['party_key']}: {cat!r} is not a category in labels.yaml")
        elif not any(labels.categories[cat].allows(d) for d in directions[v["party_key"]]):
            problems.append(f"WRONG_DIRECTION: {v['party_key']}: {cat!r} does not fit the direction of this name's money")
    return problems


def check_person(task: dict, sub: dict, sessions: dict[str, str], session_id: str) -> list[str]:
    """Code checks on a person-vote submission (person.v1). An empty list means accepted."""
    problems = [f"SCHEMA: {e.message}" for e in _validator("person.v1").iter_errors(sub)]
    if problems:
        return problems
    problems += _common_checks(sub, task, sessions, session_id)
    return problems + _person_answers(task["party_keys"], task["inputs"], sub["persons"])


def _person_answers(keys: list[str], inputs: str, persons: list[dict]) -> list[str]:
    problems = []
    seen = [v["party_key"] for v in persons]
    for pk in set(keys) - set(seen):
        problems.append(f"no answer for {pk}")
    for pk in {p for p in seen if seen.count(p) > 1}:
        problems.append(f"more than one answer for {pk}")
    for v in persons:
        if v["party_key"] not in keys:
            problems.append(f"{v['party_key']} is not in this task's inputs")
        elif v["reason_quote"] not in inputs:
            problems.append(f"{v['party_key']}: the quote is not exact text from the inputs")
    return problems


def check_test(task: dict, sub: dict, record_ids: set[str], sessions: dict[str, str], session_id: str) -> list[str]:
    problems = [f"SCHEMA: {e.message}" for e in _validator("test_findings.v1").iter_errors(sub)]
    if problems:
        return problems
    problems += _common_checks(sub, task, sessions, session_id)
    if set(sub["checklist"]) != LABEL_TEST_KEYS:
        problems.append(f"checklist keys must be exactly {sorted(LABEL_TEST_KEYS)}")
    for f in sub["findings"]:
        if f["severity"] == "blocking" and not f["locator"] and not f["record_ids"] and not f["rule"]:
            problems.append(f"{f['finding_id']}: a blocking finding needs a locator, its records or a rule")
        for rid in f["record_ids"]:
            if rid not in record_ids:
                problems.append(f"{f['finding_id']}: {rid} was not in the sample")
        if f["rule"] and not _RULE.match(rule_test(f) or "") and not f["record_ids"] and not f["locator"]:
            # only a rule that is the finding's one anchor must be applicable; a finding that names its records (or a
            # place) stands on them, and a rule code cannot apply is kept as the tester's words (J-2026-11C2BC)
            problems.append(f"{f['finding_id']}: rule must read: description contains '<text>' => <category>")
    if sub["verifications"]:
        problems.append("verifications[] must be empty for label_test")
    return problems


def is_bad_shape(problems: list[str]) -> bool:
    """True when every problem is a shape problem (04 §2.4: one re-ask, not a try)."""
    return bool(problems) and not any(p.startswith(NOT_SHAPE) for p in problems)


def parse_rule(rule: str) -> tuple[str, str] | None:
    m = _RULE.match(rule or "")
    return (m.group(1), m.group(2)) if m else None


class ReplayProvider:
    """Plays recorded submissions (06 §5.2) in place of the AI sessions; each task gets its own work session."""

    def __init__(self, replay_dir: Path) -> None:
        self.dir = replay_dir

    def submit(self, task: dict) -> tuple[str, dict]:
        """A re-ask (task["reask"] set) plays the fixture's `reask_submission` when it has one, else the same one."""
        session = f"ws-replay-{task['task_id']}"
        if task["kind"].startswith("person_vote_"):
            # Recorded person votes are keyed by the payee's printed name, not its party key (keys are assigned per
            # job and shift when a test adds names); a payee the recording does not list gets its `default` answer.
            # Each answer quotes the payee's name as served.
            rec = json.loads((self.dir / f"{task['kind']}.json").read_text(encoding="utf-8"))
            data = rec["reask_submission"] if task.get("reask") and "reask_submission" in rec else rec["submission"]
            served = json.loads(task["inputs"].split("\n", 1)[1].rsplit("\n</client_document>", 1)[0])
            persons = [{"party_key": i["party_key"], "is_person": data["by_name"].get(i["name"], data["default"]),
                        "reason_quote": i["name"]} for i in served]
            return session, {k: v for k, v in data.items() if k not in ("by_name", "default")} | {"persons": persons}
        if task["kind"].startswith("label_vote_") or task["kind"] == "label_test":
            rec = json.loads((self.dir / f"{task['kind']}.json").read_text(encoding="utf-8"))
            data = rec["reask_submission"] if task.get("reask") and "reask_submission" in rec else rec["submission"]
            if task["kind"] == "label_test":
                return session, data
            # A recorded vote may name its payee (`party_name`) instead of a key, as the person votes do: keys are
            # assigned per job, so the name is matched to the key served in this task's inputs.
            items = json.loads(task["inputs"].split("\n", 1)[1].rsplit("\n</client_document>", 1)[0])
            served = {i["name"]: i["party_key"] for i in items if i["party_key"] in task["party_keys"]}
            votes = [{k: x for k, x in v.items() if k != "party_name"} | {"party_key": served[v["party_name"]]}
                     if "party_name" in v else v for v in data["votes"]
                     if ("party_name" in v and v["party_name"] in served) or v.get("party_key") in task["party_keys"]]
            out = dict(data, votes=votes) | ({"persons": []} if "person_keys" in task else {})
            if task.get("person_keys"):      # the person answers, recorded separately, asked in the same session
                prec = json.loads((self.dir / f"person_vote_{task['kind'][-1]}.json").read_text(encoding="utf-8"))
                pdata = prec["reask_submission"] if task.get("reask") and "reask_submission" in prec \
                    else prec["submission"]
                out["persons"] = [{"party_key": i["party_key"],
                                   "is_person": pdata["by_name"].get(i["name"], pdata["default"]),
                                   "reason_quote": i["name"]} for i in items if i["party_key"] in task["person_keys"]]
            return session, out
        raise KeyError(f"no recorded submission for {task['kind']}")
