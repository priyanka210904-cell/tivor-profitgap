"""Where accuracy is lost: the scoreboard every accuracy change must improve (accuracy work, 2026-11-27).

    python app.py accuracy [--days 30] [--job <code>] [--real-only] [--json <path>]

Read only. From what the engine already records (gate_results, job_steps, submissions, tasks):
  1. per step: rows that reached a gate, how many passed on the first try, average tries to pass, how many escalated;
  2. per step: the code checks that failed most often (one count per failed try);
  3. per AI task kind: submissions, how many were refused, and the most common refusal reasons;
  4. step 3 only: how many files skipped the AI (a saved template) and how many were offered a library draft.
Counts only: no client name, file name or figure is printed.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict


def _arg(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def scoreboard(conn, days: int = 30, job: str | None = None, real_only: bool = False) -> dict:
    where = ["g.decided_at > now() - make_interval(days => %s)"]
    args: list = [days]
    if job:
        where.append("(j.code = %s OR j.id::text = %s)")
        args += [job, job]
    if real_only:
        where.append("NOT c.is_synthetic")
    rows = conn.execute(
        f"""SELECT s.id::text, s.step_no::text || coalesce(s.sub_step, ''), g.attempt, g.passed, g.checks,
                   s.status::text
            FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id JOIN jobs j ON j.id = s.job_id
            JOIN clients c ON c.id = j.client_id
            WHERE {' AND '.join(where)} ORDER BY s.id, g.attempt""", args).fetchall()     # noqa: S608 (fixed parts)
    by_row: dict[str, dict] = {}
    fails: dict[str, Counter] = defaultdict(Counter)
    for sid, step, attempt, passed, checks, status in rows:
        r = by_row.setdefault(sid, {"step": step, "tries": 0, "passed_at": None, "status": status})
        r["tries"] = max(r["tries"], attempt)
        if passed and r["passed_at"] is None:
            r["passed_at"] = attempt
        if not passed:
            for c in checks or []:
                if not c.get("pass", False):
                    fails[step][str(c.get("check_id", "?"))] += 1
    steps: dict[str, dict] = {}
    for r in by_row.values():
        s = steps.setdefault(r["step"], {"rows": 0, "first_try": 0, "passed": 0, "tries_to_pass": 0, "escalated": 0})
        s["rows"] += 1
        s["first_try"] += r["passed_at"] == 1
        if r["passed_at"]:
            s["passed"] += 1
            s["tries_to_pass"] += r["passed_at"]
        s["escalated"] += r["status"] == "escalated"
    for step, s in steps.items():
        s["first_try_rate"] = f"{s['first_try'] * 100 // s['rows']}%" if s["rows"] else "-"
        s["avg_tries"] = f"{s['tries_to_pass'] / s['passed']:.1f}" if s["passed"] else "-"   # float-ok: a display ratio
        s["top_failures"] = fails[step].most_common(5)

    sub_where = ["x.received_at > now() - make_interval(days => %s)"]
    sub_args: list = [days]
    if job:
        sub_where.append("(j.code = %s OR j.id::text = %s)")
        sub_args += [job, job]
    if real_only:
        sub_where.append("NOT c.is_synthetic")
    subs = conn.execute(
        f"""SELECT t.kind, x.verdict, x.reasons FROM submissions x JOIN tasks t ON t.id = x.task_id
            JOIN jobs j ON j.id = t.job_id JOIN clients c ON c.id = j.client_id
            WHERE {' AND '.join(sub_where)}""", sub_args).fetchall()                    # noqa: S608 (fixed parts)
    kinds: dict[str, dict] = {}
    for kind, verdict, reasons in subs:
        k = kinds.setdefault(kind, {"submitted": 0, "refused": 0, "reasons": Counter()})
        k["submitted"] += 1
        if verdict == "rejected":
            k["refused"] += 1
            for r in reasons or []:
                label = (r.get("reason") or r.get("code") or r.get("flag") or r.get("check_id")) if isinstance(r, dict) \
                    else str(r)
                k["reasons"][str(label or "unknown")[:60]] += 1
    for k in kinds.values():
        k["reasons"] = k["reasons"].most_common(5)
    return {"days": days, "job": job, "steps": dict(sorted(steps.items(), key=lambda kv: _order(kv[0]))),
            "ai": dict(sorted(kinds.items()))}


def _order(step: str) -> tuple:
    num = "".join(ch for ch in step if ch.isdigit())
    return (int(num or 0), step)


def render(board: dict) -> str:
    out = [f"Accuracy scoreboard, last {board['days']} days" + (f", job {board['job']}" if board["job"] else ""), "",
           "Step   rows  first try  avg tries  escalated  most failed checks (failed tries)"]
    for step, s in board["steps"].items():
        top = ", ".join(f"{c} ({n})" for c, n in s["top_failures"]) or "-"
        out.append(f"{step:<6} {s['rows']:>4}  {s['first_try_rate']:>9}  {s['avg_tries']:>9}  {s['escalated']:>9}  {top}")
    out += ["", "AI task kind          submitted  refused  most common refusal reasons"]
    for kind, k in board["ai"].items():
        top = ", ".join(f"{r} ({n})" for r, n in k["reasons"]) or "-"
        out.append(f"{kind:<21} {k['submitted']:>9}  {k['refused']:>7}  {top}")
    if not board["steps"] and not board["ai"]:
        out.append("\nNothing recorded in this window yet: run some jobs first.")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    from pg.db.connect import connect

    days = int(_arg(argv, "--days") or 30)
    with connect() as conn:
        board = scoreboard(conn, days, _arg(argv, "--job"), "--real-only" in argv)
    print(render(board))
    if path := _arg(argv, "--json"):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(board, f, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
