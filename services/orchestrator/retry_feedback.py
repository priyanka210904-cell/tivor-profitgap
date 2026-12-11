"""What the previous try of a step found, for the next try's worker (owner, 2026-12-09).

Before this, a retry's worker started blind and could repeat the mistake that failed the last try. The feedback is
the last failed gate of this step row (tester checklist notes, blocking findings, refused submissions) and the
problems code listed when it refused the worker's last submission. Plain lines, no figures beyond what the checks
already said; served as a fact_sheet slice.
"""

from __future__ import annotations


def text(conn, step: dict, worker_kind: str) -> str | None:
    if (step.get("attempt") or 1) <= 1:
        return None
    lines: list[str] = []
    row = conn.execute("""SELECT checks FROM gate_results WHERE job_step_id = %s AND run = %s AND attempt = %s
                            AND NOT passed ORDER BY decided_at DESC LIMIT 1""",
                       (step["id"], step.get("run", 0), step["attempt"] - 1)).fetchone()
    lines += [f"- {c.get('check_id')}: {c.get('note') or ''}" for c in (row[0] if row else []) if not c.get("pass")]
    sub = conn.execute("""SELECT s.reasons FROM submissions s JOIN tasks t ON t.id = s.task_id
                          WHERE t.job_step_id = %s AND t.kind = %s AND s.verdict = 'rejected'
                          ORDER BY s.received_at DESC LIMIT 1""", (step["id"], worker_kind)).fetchone()
    for r in (sub[0] if sub else []):
        d = r.get("details") or {}
        for e in (d.get("field_errors") or d.get("problems") or []):
            lines.append(f"- {e.get('code') or e.get('kind') or ''}: {e.get('message') or e.get('text') or ''}")
        if not (d.get("field_errors") or d.get("problems")) and r.get("message"):
            lines.append(f"- {r.get('reason')}: {r['message']}")
    if not lines:
        return None
    return "\n".join(["The last try of this work did not pass. What the checks found:", *list(dict.fromkeys(lines))[:30],
                      "Do the whole work again with these fixed. The checks are the same."])
