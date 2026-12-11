"""`make phase-check N=<n>` (alias `make accept PHASE=<n>`; Windows: `python app.py phase-check <n>`).

Runs exactly the acceptance tests of Phase n: the AT-n.m bullets of build/08-BUILD-PLAN.md and the exit-test IDs of
build/06-TESTING.md §19 for that phase (CLAUDE.md §9.2 item 76). Which pytest tests prove which ID is written down in
development-and-testing/tests/phase_map.yaml; nothing is guessed.

Every ID ends in exactly one state:
  PASS         mapped as `full`, and every mapped test passed
  FAIL         a mapped test failed
  PARTIAL      mapped tests pass, but they cover only part of the ID (`partial` in the map): not done
  BLOCKED      an attended test without its evidence file development-and-testing/test-results/attended/<id>.json (item 68), or a test
               the map marks blocked (e.g. consent, accounts) with its reason
  NOT BUILT    no test is mapped to it yet
The phase is done only when every ID is PASS (CLAUDE.md §4.3). Writes build/reports/phase-<n>.md and
development-and-testing/test-results/phase-<n>.json; the exit code is 0 only when the phase is done.

Owner decision 20 (2026-10-15): this command must exist before any phase is called done.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
AT_LINE = re.compile(r"^- (AT-(\d+)\.(\d+[a-z]?))\b\s*(.*)$")


def acceptance_ids(phase: int) -> list[dict]:
    """The AT-n.m bullets of 08 for this phase, in order, with whether they are attended."""
    out = []
    for line in (ROOT / "build" / "08-BUILD-PLAN.md").read_text(encoding="utf-8").splitlines():
        m = AT_LINE.match(line.strip())
        if m and int(m.group(2)) == phase:
            out.append({"id": m.group(1), "text": m.group(4)[:160], "attended": "**attended**" in line,
                        "source": "08"})
    return out


def exit_ids(phase: int) -> list[dict]:
    """The 06 §19 exit-test cell for this phase, split on commas (ranges such as W-01..W-15 stay one ID)."""
    text = (ROOT / "build" / "06-TESTING.md").read_text(encoding="utf-8")
    for line in text.splitlines():
        m = re.match(r"^\| \*\*(\d+) [^|]*\*\*[^|]*\|[^|]*\| (.*) \|\s*$", line)
        if m and int(m.group(1)) == phase:
            ids = []
            for part in re.split(r"[,;]\s*(?![^()]*\))", m.group(2)):
                part = part.strip()
                attended = "attended" in part.lower()
                part = re.sub(r"^(?:attended:\s*|the\s+)", "", part, flags=re.I)
                if not part:
                    continue
                code = re.match(r"([A-Z][A-Z0-9]*(?:-[A-Z0-9]+[a-z]?)*(?:\.\d+[a-z]?)?(?:\*|\.\.[A-Z0-9-]+|[–-][A-Z0-9-]+)?)", part)
                ids.append({"id": code.group(1) if code else part[:40], "text": part[:160],
                            "attended": attended, "source": "06 §19"})
            return ids
    return []


def load_map() -> dict:
    path = ROOT / "development-and-testing" / "tests" / "phase_map.yaml"
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("ids", {}) if path.exists() else {}


def run_tests(nodes: list[str]) -> tuple[bool, str]:
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *nodes]
    env_path = f"{ROOT / 'packages' / 'py'}{';' if sys.platform == 'win32' else ':'}{ROOT}"
    import os
    env = dict(os.environ, PYTHONPATH=env_path, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env)
    last = (r.stdout.strip().splitlines() or ["no output"])[-1]
    return r.returncode == 0, last


def check(phase: int) -> dict:
    mapping = load_map()
    items: list[dict] = []
    for item in acceptance_ids(phase) + exit_ids(phase):      # an ID named in both 08 and 06 §19 is checked once
        same = next((i for i in items if i["id"] == item["id"]), None)
        if same is None:
            items.append(item)
        else:
            same["attended"] = same["attended"] or item["attended"]
    results = []
    for item in items:
        entry = mapping.get(item["id"])
        if item["attended"] or (entry or {}).get("attended"):
            evidence = ROOT / "development-and-testing" / "test-results" / "attended" / f"{item['id']}.json"
            if not evidence.exists():
                results.append({**item, "state": "BLOCKED", "detail": "attended run not done (no evidence file)"})
                continue
            ok = json.loads(evidence.read_text(encoding="utf-8")).get("result") == "pass"
            results.append({**item, "state": "PASS" if ok else "FAIL", "detail": f"evidence {evidence.name}"})
            continue
        if entry is None:
            results.append({**item, "state": "NOT BUILT", "detail": "no test mapped in development-and-testing/tests/phase_map.yaml"})
            continue
        if entry.get("blocked"):
            results.append({**item, "state": "BLOCKED", "detail": entry["blocked"]})
            continue
        ok, last = run_tests(entry["tests"])
        if not ok:
            state = "FAIL"
        elif entry.get("coverage") == "full":
            state = "PASS"
        else:
            state = "PARTIAL"
        detail = last + ("" if state != "PARTIAL" else f" | missing: {entry.get('missing', 'not stated')}")
        results.append({**item, "state": state, "detail": detail})
    done = bool(results) and all(r["state"] == "PASS" for r in results)
    counts = {s: sum(r["state"] == s for r in results) for s in ("PASS", "FAIL", "PARTIAL", "BLOCKED", "NOT BUILT")}
    return {"suite": f"phase-{phase}", "phase": phase, "done": done, "counts": counts, "results": results,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def write_report(rep: dict) -> Path:
    n = rep["phase"]
    lines = [f"# Phase {n}: acceptance check", "",
             f"Generated by `make phase-check N={n}` at {rep['at']}. Source of the IDs: 08-BUILD-PLAN.md (AT-{n}.m) "
             f"and 06-TESTING.md §19; test map: development-and-testing/tests/phase_map.yaml.", "",
             f"**Phase {n} done: {'yes' if rep['done'] else 'no'}.** " +
             ", ".join(f"{k}: {v}" for k, v in rep["counts"].items()), "",
             "| ID | From | State | Detail |", "|---|---|---|---|"]
    for r in rep["results"]:
        lines.append(f"| {r['id']} | {r['source']} | {r['state']} | {r['detail'].replace('|', '/')} |")
    path = ROOT / "build" / "reports" / f"phase-{n}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = ROOT / "development-and-testing" / "test-results" / f"phase-{n}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return path


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not argv[0].isdigit():
        print("usage: python development-and-testing/scripts/phase_check.py <phase number 0-13>")
        return 2
    rep = check(int(argv[0]))
    if not rep["results"]:
        print(f"Phase {argv[0]}: no acceptance IDs found in 08 or 06 §19")
        return 2
    for r in rep["results"]:
        print(f"{r['state']:<10} {r['id']:<22} {r['detail'][:110]}")
    path = write_report(rep)
    print(f"\nPhase {rep['phase']} done: {'yes' if rep['done'] else 'no'}  " +
          ", ".join(f"{k} {v}" for k, v in rep["counts"].items()) + f"  (report: {path.relative_to(ROOT).as_posix()})")
    return 0 if rep["done"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
