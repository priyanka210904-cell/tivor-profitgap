"""Step 1's questions to a person (04 §3 step 1 gate; CLAUDE.md §9.2 items 28, 57, 92, 94, 106).

Two things code finds at intake but cannot settle by itself:

    twin   two or more files may be the same records in two versions, but code is not sure (twins.pair "unsure"):
           A  keep them apart: each counts as one version (conservative; also what a timeout applies)
           B..D  "this file and that one are the same records": pair them
    gap    months with no statement between the first and the last one of an account (twins.gaps), one question per
           run of consecutive months:
           A  wait for those months: ask the client to send them (conservative)
           B  go ahead without them: those months stay not measurable and are listed for sign-off

Questions are written by code in fixed words (no AI, no figure), stored like every question (`questions`,
`question_options`, encrypted), listed by pg_questions and the console, and answered with pg_answer / the web. A twin
question left unanswered for `questions_timeout_minutes` gets its option A, tagged as an assumption and listed for
sign-off (item 92). A gap holds the clock until a person answers B or the months arrive (item 28).
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

from pg.storage import get_bytes, put_bytes

TWIN = "1:twin@"
GAP = "1:gap@"
SCOPE = "1:scope@"
# The job's 3-year scope (04 step 1 gate; default, owner can change, build/reports/steps1-8-remaining-2026-11-27.md):
# the three fiscal years ending with the latest one any file covers. Record groups checked per year: every group the
# job has at least one file of, and the bank always (the backbone of every analysis).
SCOPE_GROUPS = {"bank": ("bank_statement", "bank_book"), "sales_register": ("sales_register",),
                "profit_and_loss": ("profit_and_loss",)}
ALWAYS = ("bank",)
GROUP_LABEL = {"bank": "bank statement or bank book", "sales_register": "sales register",
               "profit_and_loss": "profit and loss statement"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
GAP_OPTIONS = (("A", "Wait for these months: we ask the client to send them"),
               ("B", "Go ahead without them: these months stay not measurable and are listed for sign-off"))


def month_label(ym: str) -> str:
    y, m = ym.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def kind_label(kind: str | None) -> str:
    return (kind or "file").replace("_", " ")


def file_label(f: dict) -> str:
    """How a file is named to the person: its kind, format and period (never the client's file name)."""
    span = ""
    if f.get("period_from") and f.get("period_to"):
        span = f", {month_label(f['period_from'][:7])} to {month_label(f['period_to'][:7])}"
    acct = f", account ending {f['account_last4']}" if f.get("account_last4") else ""
    return f"the {kind_label(f.get('kind'))} ({str(f.get('format') or '').upper()}{acct}{span})"


def runs(missing: list[dict]) -> list[dict]:
    """Consecutive missing months of one account as one run: {kind, account_last4, first, last, months}."""
    out: list[dict] = []
    for g in missing:
        last = out[-1] if out else None
        if last and (last["kind"], last["account_last4"]) == (g["kind"], g["account_last4"]) and \
                _next(last["last"]) == g["month"]:
            last["last"] = g["month"]
            last["months"].append(g["month"])
        else:
            out.append({"kind": g["kind"], "account_last4": g["account_last4"], "first": g["month"],
                        "last": g["month"], "months": [g["month"]]})
    return out


def _next(ym: str) -> str:
    y, m = (int(x) for x in ym.split("-"))
    return f"{y + 1:04d}-01" if m == 12 else f"{y:04d}-{m + 1:02d}"


def twin_question(first: dict, candidates: list[dict]) -> dict:
    opts = [("A", "They are different records: keep them apart (each counts as one version)")]
    for key, c in zip("BCD", candidates[:3]):
        opts.append((key, f"{file_label(first)[0].upper()}{file_label(first)[1:]} and {file_label(c)} are the same "
                          "records in two versions: compare them"))
    return {"fork": TWIN + first["file_id"], "kind": "intake",
            "text": (f"{file_label(first)[0].upper()}{file_label(first)[1:]} may be the same records as another file "
                     "sent in a different format. Are they the same records?"),
            "options": opts, "pair_with": {k: c["file_id"] for k, c in zip("BCD", candidates[:3])}}


def gap_question(run: dict) -> dict:
    acct = f" for the account ending {run['account_last4']}" if run.get("account_last4") else ""
    when = month_label(run["first"]) if run["first"] == run["last"] else \
        f"{month_label(run['first'])} to {month_label(run['last'])}"
    return {"fork": f"{GAP}{run['kind']}@{run.get('account_last4') or '-'}@{run['first']}..{run['last']}", "kind": "gap",
            "text": f"No {kind_label(run['kind'])} was sent{acct} for {when}. What should we do?",
            "options": list(GAP_OPTIONS)}


def record(conn, job_id: str, q: dict, ordinal: int) -> bool:
    """Put one question on the job, open, once. True when it was new."""
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek

    if conn.execute("SELECT 1 FROM questions WHERE job_id = %s AND fork_key = %s", (job_id, q["fork"])).fetchone():
        return False
    client_id = str(conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])
    dek, _ = client_dek(conn, client_id)
    qid = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO questions (id, job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                  conservative_option, status)
           VALUES (%s, %s, %s, %s, %s, 1, %s, %s, 'A', 'open')""",
        (qid, job_id, client_id, q["fork"], q["kind"], ordinal,
         encrypt_value(dek, q["text"].encode("utf-8"), table="questions", column="text_enc", row_id=qid)))
    for key, label in q["options"]:
        conn.execute(
            """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                             effect_none_reason, recommended) VALUES (%s, %s, %s, %s, NULL, %s, false)""",
            (qid, client_id, key, encrypt_value(dek, label.encode("utf-8"), table="question_options",
                                                column="label_enc", row_id=f"{qid}:{key}"), "not_a_number"))
    _asked_at(job_id, {q["fork"]: _now().isoformat()})
    return True


def answers(conn, job_id: str, prefix: str) -> dict[str, str]:
    """fork -> the latest answer ('A'..'D' or 'assumption') for this job's step-1 questions with that prefix."""
    rows = conn.execute(
        """SELECT DISTINCT ON (q.id) q.fork_key, a.answer FROM questions q JOIN question_answers a ON a.question_id = q.id
           WHERE q.job_id = %s AND q.origin_step = 1 AND q.fork_key LIKE %s
           ORDER BY q.id, a.answered_at DESC, a.id DESC""", (job_id, prefix + "%")).fetchall()
    return {fork: str(ans).strip() for fork, ans in rows}


def time_out(conn, job_id: str, fork: str, minutes: int) -> bool:
    """A twin question unanswered for `minutes`: its option A applies as an assumption (status assumed, listed for
    sign-off). True when it timed out now or before."""
    asked = _asked_at(job_id).get(fork)
    if asked is None or _now() - dt.datetime.fromisoformat(asked) < dt.timedelta(minutes=minutes):
        return False
    row = conn.execute("""UPDATE questions SET answer = 'assumption', status = 'assumed', answered_at = now()
                          WHERE job_id = %s AND fork_key = %s AND status = 'open' RETURNING id::text, client_id::text""",
                       (job_id, fork)).fetchone()
    if row is not None:
        conn.execute("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                        VALUES (%s, %s, 'assumption', NULL, 'timeout')""", row)
    return True


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _asked_at(job_id: str, add: dict | None = None) -> dict:
    key = f"jobs/{job_id}/intake/questions_asked.json"
    try:
        seen = json.loads(get_bytes(key))
    except (FileNotFoundError, OSError):
        seen = {}
    if add:
        seen = {**add, **seen}                     # the first time asked stays
        put_bytes(key, json.dumps(seen, sort_keys=True).encode())
    return seen


# --- the 3-year scope ------------------------------------------------------------------------------------------------

def fy_of(day: dt.date, fy_start: int) -> int:
    """The fiscal year a day falls in, named by the calendar year it ends in (CLAUDE.md §9.3)."""
    return day.year + 1 if fy_start > 1 and day.month >= fy_start else day.year


def fy_range(end_year: int, fy_start: int) -> tuple[dt.date, dt.date]:
    start = dt.date(end_year - 1 if fy_start > 1 else end_year, fy_start, 1)
    nxt = dt.date(start.year + 1, start.month, 1)
    return start, nxt - dt.timedelta(days=1)


def fy_label(end_year: int, fy_start: int) -> str:
    return f"FY {end_year - 1}-{str(end_year)[2:]}" if fy_start > 1 else f"FY {end_year}"


def scope_years(files: list[dict], fy_start: int) -> list[int]:
    ends = [dt.date.fromisoformat(f["period_to"]) for f in files if f.get("period_to")]
    if not ends:
        return []
    last = max(fy_of(d, fy_start) for d in ends)
    return [last - 2, last - 1, last]


def scope_holes(files: list[dict], fy_start: int) -> list[dict]:
    """Each (record group, scope year) that no file covers: {group, year}. Groups: the bank always, and every other
    group the job has a file of."""
    years = scope_years(files, fy_start)
    holes = []
    for group, kinds in SCOPE_GROUPS.items():
        mine = [f for f in files if f.get("kind") in kinds and f.get("period_from") and f.get("period_to")]
        if not mine and group not in ALWAYS:
            continue
        for y in years:
            start, end = fy_range(y, fy_start)
            if not any(dt.date.fromisoformat(f["period_from"]) <= end and dt.date.fromisoformat(f["period_to"]) >= start
                       for f in mine):
                holes.append({"group": group, "year": y})
    return holes


def scope_question(hole: dict, fy_start: int, years: list[int]) -> dict:
    span = f"{fy_label(years[0], fy_start)} to {fy_label(years[-1], fy_start)}"
    return {"fork": f"{SCOPE}{hole['group']}@{hole['year']}", "kind": "scope",
            "text": (f"No {GROUP_LABEL[hole['group']]} was sent for {fy_label(hole['year'], fy_start)}. The review covers "
                     f"the three years {span}. What should we do?"),
            "options": [("A", "Wait for it: we ask the client to send it"),
                        ("B", "Go ahead without it: that year's figures from it stay not measurable and are listed "
                              "for sign-off")]}
