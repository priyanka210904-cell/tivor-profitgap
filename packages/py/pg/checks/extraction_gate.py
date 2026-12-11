"""Step 5: the extraction gate (04 §3 step 5, §4). All four layers, the third method, diagnosis, tries and the
person's decision.

For each file it loads the two readings step 4 saved and runs:
  layer (a): code checks on reading A and on reading B (both must pass);
  layer (b): reading A must equal reading B;
  layer (c): reading A must equal reading A of the twin file (the same records in another format), if one was sent;
  layer (d): the independent tester's submission, confirmed by code (task.json = what the tester was served,
             tester.json = what the tester sent back).
Every A≠B and twin difference gets a third read of its spot (layer_b.third_method) and waits for a person's decision
(decisions.json). A failed layer (a) gets its delta signatures (layer_a.diagnose).
Tries: each new reading of a failing file is one try. After 3 failed tries, or the same failure twice in a row, the
file is escalated: a person chooses send back (one more try), exclude the file, or mark it unproven. There is no
"accept anyway". The file's confidence label is worked out by code from what passed (04 §7.2).
Saved next to the readings: gate.json (the report), history.json (one line per try).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from pg.checks import layer_a, layer_b, layer_d
from pg.parsers.reading import readings_dir

TRIES = 3
CHOICES = ("send_back", "exclude_file", "mark_unproven")


def _load(folder, name: str):
    path = folder / f"{name}.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else None


def _save(folder, name: str, obj) -> None:
    (folder / f"{name}.json").write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


def check_file(job: dict, f: dict) -> dict:
    folder = readings_dir(job["id"], f["id"], job.get("readings_root"))
    ext_a, ext_b = _load(folder, "extraction_a"), _load(folder, "extraction_b")
    inv_a, inv_b = _load(folder, "inventory_a"), _load(folder, "inventory_b")
    data = Path(f["path"]).read_bytes()
    a, b = layer_a.run(ext_a, inv_a), layer_a.run(ext_b, inv_b)
    a_result = "pass" if a["result"] == b["result"] == "pass" else "not_run" if "not_run" in (a["result"], b["result"]) \
        else "fail"
    b_layer = layer_b.run(ext_a, ext_b, inv_a, inv_b)
    c_layer = _twin(job, f, ext_a, inv_a)
    task = _load(folder, "task")
    if task is None and ext_a["status"] == "extracted":  # what the tester will be served for this reading
        task = layer_d.make_task(ext_a, ext_b, data, f["format"], seed=job["id"])
        _save(folder, "task", task)
    d_layer = layer_d.run(task, _load(folder, "tester"), ext_a, inv_a)
    decisions = _load(folder, "decisions") or {}
    for layer, fmt in ((b_layer, f["format"]), (c_layer, f["format"])):
        for diff in layer.get("differences", []):
            diff["diff_id"] = _diff_id(diff)
            if diff.get("source"):
                diff["third_method"] = layer_b.third_method(diff, data, fmt)
            diff["decision"] = decisions.get("differences", {}).get(diff["diff_id"])
    layers = {"a": a_result, "b": b_layer["result"], "c": c_layer["result"], "d": d_layer["result"]}
    passed = layers["a"] == layers["b"] == layers["d"] == "pass" and layers["c"] in ("pass", "n/a_single_format")
    report = {"file_id": f["id"], "name": f["name"], "result": "pass" if passed else "not_passed",
              "layers": {"a": {"result": a_result, "reader_a": a, "reader_b": b}, "b": b_layer, "c": c_layer, "d": d_layer},
              "diagnosis": {"reader_a": layer_a.diagnose(a, ext_a, inv_a), "reader_b": layer_a.diagnose(b, ext_b, inv_b)}
              if a_result == "fail" else None}
    report["tries"] = _tries(folder, report, ext_a, ext_b, decisions)
    report["decision"] = decisions.get("file")
    report["confidence"] = _confidence(report, ext_a)
    _save(folder, "gate", report)
    return report


def _twin(job: dict, f: dict, ext_a: dict, inv_a: dict | None) -> dict:
    """Layer (c): the twin's reading A, when step 1 linked this file to another version of the same records."""
    twin = next((x for x in job.get("files", []) if x["id"] == f.get("twin_of") or x.get("twin_of") == f["id"]), None)
    if twin is None:
        return layer_b.twins(ext_a, None, inv_a, None)
    folder = readings_dir(job["id"], twin["id"], job.get("readings_root"))
    ext_t, inv_t = _load(folder, "extraction_a"), _load(folder, "inventory_a")
    if ext_t is None:
        return {"result": "waiting", "reason": f"the twin {twin['name']} has not been read yet", "differences": []}
    return {**layer_b.twins(ext_a, ext_t, inv_a, inv_t), "twin": twin["name"]}


def _diff_id(diff: dict) -> str:
    key = json.dumps([diff.get(k) for k in ("kind", "field", "record_a", "record_b")])
    return "D-" + hashlib.sha256(key.encode()).hexdigest()[:8]


def _tries(folder, report: dict, ext_a: dict, ext_b: dict, decisions: dict) -> dict:
    """One try per new reading of the file. Escalate after the tries run out or when nothing changed."""
    history = _load(folder, "history") or []
    reading = hashlib.sha256(json.dumps([ext_a, ext_b], sort_keys=True).encode()).hexdigest()[:16]
    failing = sorted(_failing(report))
    if not history or history[-1]["reading"] != reading:
        history.append({"try": len(history) + 1, "reading": reading, "failing": failing,
                        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    else:
        history[-1]["failing"] = failing  # the same reading checked again (a tester or decision came in)
    _save(folder, "history", history)
    limit = TRIES + decisions.get("extra_tries", 0)
    tries = len(history)
    stuck = len(history) >= 2 and history[-1]["failing"] and history[-1]["failing"] == history[-2]["failing"]
    blocked = ext_a["status"] != "extracted"  # nothing a new try can fix without a better file
    waiting = tries <= decisions.get("granted_at_try", 0)  # sent back by a person: wait for the new reading
    escalated = report["result"] != "pass" and bool(failing) and not waiting and (tries >= limit or stuck or blocked)
    out = {"used": tries, "limit": limit, "escalated": escalated, "history": history}
    if escalated:
        out["why"] = "the file cannot be read" if blocked else "the same checks failed twice in a row" if stuck \
            else f"{tries} tries used"
        out["choices"] = list(CHOICES)
        out["recommendation"] = _recommend(report, blocked)
    return out


def _failing(report: dict) -> list[str]:
    layers = report["layers"]
    out = [f"A:{c['check_id']}" for c in layers["a"]["reader_a"].get("checks", []) if c["passed"] is False]
    out += [f"B:{c['check_id']}" for c in layers["a"]["reader_b"].get("checks", []) if c["passed"] is False]
    out += [f"b:{d['diff_id']}" for d in layers["b"].get("differences", [])]
    out += [f"c:{d['diff_id']}" for d in layers["c"].get("differences", [])]
    if layers["d"]["result"] in ("fail", "needs_a_look"):
        out.append("d:" + layers["d"]["result"])
    if layers["a"]["result"] == "not_run":
        out.append("cannot_extract")
    return out


def _recommend(report: dict, blocked: bool) -> dict:
    """"Our recommendation" on the choice card (04 §3.18a): a named cause -> send back; unexplained -> unproven."""
    if blocked:
        return {"choice": "send_back", "strength": "strong",
                "proof": "the file has no readable text (a scan): ask the client for the digital file",
                "would_change_it": "nothing: a scan is never read by guessing"}
    named = list({json.dumps(s, sort_keys=True): s for side in (report.get("diagnosis") or {}).values() for d in side
                  for s in d["signatures"] if s["cause"] != "unexplained"}.values())
    if named:
        return {"choice": "send_back", "strength": "strong", "proof": named[:3],
                "would_change_it": "a recipe fix that makes the failing checks pass"}
    return {"choice": "mark_unproven", "strength": "moderate",
            "proof": "the difference matches no known cause", "would_change_it": "a second version of the same records"}


def _confidence(report: dict, ext_a: dict) -> dict:
    """The file's label (04 §7.2), worked out only from what passed."""
    decision = (report.get("decision") or {}).get("choice")
    if decision == "mark_unproven":
        return {"level": "COULDNT_VERIFY", "why": "a person marked this file unproven"}
    if decision == "exclude_file":
        return {"level": "EXCLUDED", "why": "a person left this file out of the job"}
    if ext_a["status"] != "extracted" and any(fl["code"] in ("cannot_extract_no_text_layer", "ocr_layer_only")
                                              for fl in ext_a["flags"]):
        return {"level": "NOT_SUPPORTED", "why": "a scan: ask the client for the digital file"}
    if report["result"] == "pass":
        totals = ext_a["controls"].get("printed_totals") or any(
            k in ext_a["controls"] for k in ("closing_balance", "new_balance", "accounts", "total_debit"))
        if report["layers"]["c"]["result"] == "pass" and totals:
            return {"level": "FULLY_CHECKED", "why": "read twice, both versions match, totals add up"}
        why = "only one version was sent, so we couldn't compare" if totals else "the file prints no totals to tie to"
        return {"level": "CHECKED_ONE_SOURCE", "why": why, "note": "Send a second version to make it fully checked"}
    return {"level": "NEEDS_A_LOOK", "why": ", ".join(_failing(report)[:6]) or "waiting for the tester"}


def decide(job: dict, f: dict, body: dict) -> dict:
    """A person's decision, logged with their name. Two kinds:
    {"diff_id", "choice": reading_1 | reading_2 | neither, "by", "note"} - what the page shows at a difference
    {"file_choice": send_back | exclude_file | mark_unproven, "by", "note"} - for an escalated file only."""
    folder = readings_dir(job["id"], f["id"], job.get("readings_root"))
    report = _load(folder, "gate") or check_file(job, f)
    decisions = _load(folder, "decisions") or {}
    stamp = {"by": body["by"], "note": body.get("note", ""), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if "diff_id" in body:
        if body["choice"] not in ("reading_1", "reading_2", "neither"):
            raise ValueError("choice must be reading_1, reading_2 or neither")
        known = {d["diff_id"] for layer in ("b", "c") for d in report["layers"][layer].get("differences", [])}
        if body["diff_id"] not in known:
            raise ValueError(f"no difference {body['diff_id']} in this file's gate report")
        decisions.setdefault("differences", {})[body["diff_id"]] = {"choice": body["choice"], **stamp,
                                                                     "next": "fix the recipe of the reading that was wrong, then read the file again"}
    else:
        if body["file_choice"] not in CHOICES:
            raise ValueError(f"file_choice must be one of {CHOICES}")
        if not report["tries"]["escalated"]:
            raise ValueError("the file is not escalated: it still has tries left")
        decisions["file"] = {"choice": body["file_choice"], **stamp}
        if body["file_choice"] == "send_back":
            decisions["extra_tries"] = decisions.get("extra_tries", 0) + 1
            decisions["granted_at_try"] = report["tries"]["used"]
            decisions.pop("file")
            decisions.setdefault("granted", []).append(stamp)  # listed on the sign-off list
    _save(folder, "decisions", decisions)
    return check_file(job, f)


def tester_task(job: dict, f: dict) -> dict | None:
    return _load(readings_dir(job["id"], f["id"], job.get("readings_root")), "task")


def submit_tester(job: dict, f: dict, submission: dict) -> dict:
    """Save what the tester sent back and re-run the gate. A submission the gate cannot read is not kept."""
    folder = readings_dir(job["id"], f["id"], job.get("readings_root"))
    _save(folder, "tester", submission)
    try:
        return check_file(job, f)
    except Exception:
        (folder / "tester.json").unlink(missing_ok=True)
        raise


def run(job: dict) -> str:
    files = [check_file(job, f) for f in job.get("files", [])]
    readings = {f["name"]: _load(readings_dir(job["id"], f["id"], job.get("readings_root")), "extraction_a") for f in job.get("files", [])}
    report = job.setdefault("reports", {})[5] = {"files": files, "job_checks": layer_a.links(readings)}
    done = lambda r: r["result"] == "pass" or (r.get("decision") or {}).get("choice") in ("exclude_file", "mark_unproven")
    return "passed" if all(done(r) for r in files) else "failed"
