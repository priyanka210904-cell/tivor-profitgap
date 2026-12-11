"""Step 1 Intake as a StepDef (04 §3 step 1, gate G1). Runs as files arrive, before the clock (CLAUDE.md §9.2 item 94).

Per file (one row each; a file that arrives later gets its own row, `open_new_files`):
    worker  code: pg.intake.identify through reader A's engine -> kind, period, currency, units, account (last 4);
            written to the file's row and to jobs/<job>/files/<file>/intake.json
    tester  `intake_test` (light), a fresh session, route page_image: the first and last page as images drawn by a
            different engine (pg.intake.pages), never the text code read. Skipped only for a repeat of a layout this
            client already passed with it, with every fact printed (`page_check_needed`, reshape R1-1)
    gate    code's facts and the tester's agree on kind, period, currency and units (pg.intake.compare); a file code
            cannot open is a failed try, then a person (04 §3.18: label it, ask the client, or leave it out)

Across the files (`job_gate`, once every file row is done):
    - waits until the job owner says all the files are in (`jobs.files_complete_at`, item 28);
    - twin pairing (pg.intake.twins.pair): pairs get one twin_group_id; every one-version file gets the
      "Send the same records as Excel too (or PDF)" item (item 106);
    - missing months between statements of one account (pg.intake.twins.gaps): listed, never a stop;
    - scans and photos: stored, not read, listed with "Can't read scans yet" (item 105).
Outputs: jobs/<job>/intake/manifest.json and gaps.json (04 step 1 "Outputs"), no file names and no client values
beyond an account's last 4 characters.

Questions (2026-11-27, pg.intake.questions): an unsure pair asks a person whether the files are the same records
(unanswered after `questions_timeout_minutes`: kept apart, as an assumption listed for sign-off), and each run of
missing months asks whether to wait for them or go ahead without them (the clock waits until a person says go ahead
or the months arrive, item 28). The 3-year scope: the three fiscal years ending with the latest one any file covers;
each record group (the bank always, every other group the job has a file of) with no file for a scope year asks the
same wait / go-ahead question (default, owner can change).
"""

from __future__ import annotations

import json
import uuid

from pg.crypto.files import read_file
from pg.intake import twins
from pg.intake.compare import compare
from pg.intake.identify import identify
from pg.intake.pages import first_last_images
from pg.storage import get_bytes, put_bytes
from services.orchestrator import intake_confirm
from services.orchestrator.engine import GateResult, StepCtx, default_files
from services.orchestrator.questions_step import timeout_minutes
from services.orchestrator.queue.results import accepted_payload
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.routes import tester_routes

TEST = dict(kind="intake_test", role_class="tester", prompt_id="intake_test", prompt_version="v1",
            schema_id="intake_check", schema_version="v1", priority=250)
# Reshape R1-1 (owner 2026-12-08: "cut AI where code covers", tightened the same day): the page-image check is
# skipped only for a repeat of a layout this client already passed with the check, and only when every fact is printed:
# an exact format, a printed period with four-digit years, a printed currency, a printed scale (bank and card
# statements carry none), no impossible date, and for a statement its account. The first file of every layout, and
# anything in doubt (PDF, Word, old formats, a worked-out period, a default currency, no scale note), keeps the check.
SURE_FORMATS = frozenset({"csv", "tsv", "xlsx", "xlsm", "ofx", "xml_tally", "xbrl", "ixbrl"})
SURE_PERIOD = frozenset({"printed_range", "as_at"})
SURE_CURRENCY = frozenset({"printed", "printed_code"})
STATEMENT_KINDS = frozenset({"bank_statement", "credit_card_statement", "loan_statement"})
NO_SCALE_KINDS = frozenset({"bank_statement", "credit_card_statement"})


def why_check(facts: dict) -> str | None:
    """None when code is sure of every printed fact; otherwise the reason the page-image check runs. Whether the
    layout was checked before is `layout_checked_before`."""
    if facts.get("format") not in SURE_FORMATS:
        return f"{facts.get('format')} files are checked on the page"
    if not facts.get("kind"):
        return "code could not tell what the file is"
    if facts.get("period_basis") not in SURE_PERIOD or facts.get("year_inferred"):
        return "the period was worked out, not printed"
    if facts.get("currency_basis") not in SURE_CURRENCY:
        return "the currency was not printed"
    if facts.get("units_basis") != "printed" and facts.get("kind") not in NO_SCALE_KINDS:
        return "no scale note was found; the page may print one code missed"
    if facts.get("impossible_dates"):
        return "the file prints impossible dates"
    if facts.get("kind") in STATEMENT_KINDS and not facts.get("account_last4"):
        return "the account number was not found"
    if not facts.get("layout"):
        return "the file's layout could not be fingerprinted"
    return None


def layout_checked_before(conn, job_id: str, file_id: str, layout: str | None) -> bool:
    """True when another file of this client with the same layout passed step 1 with the page check accepted."""
    if not layout:
        return False
    rows = conn.execute(
        """SELECT DISTINCT f.id::text, f.job_id::text FROM files f JOIN jobs j ON j.id = f.job_id
           JOIN job_steps s ON s.file_id = f.id AND s.step_no = 1 AND s.status = 'passed'
           JOIN tasks t ON t.job_step_id = s.id AND t.kind = 'intake_test' AND t.status IN ('submitted', 'accepted')
           WHERE j.client_id = (SELECT client_id FROM jobs WHERE id = %s) AND f.id <> %s""",
        (job_id, file_id)).fetchall()
    for fid, jid in rows:
        try:
            if _facts(jid, fid).get("layout") == layout:
                return True
        except Exception:                                      # an older file with no stored facts
            continue
    return False


def page_check_needed(conn, job_id: str, file_id: str, facts: dict) -> str | None:
    why = why_check(facts)
    if why is not None:
        return why
    if not layout_checked_before(conn, job_id, file_id, facts.get("layout")):
        return "the first file of this layout for this client"
    return None


ONE_VERSION_ITEM = "Send the same records as Excel too (or PDF): it lets us double-check every line"
SCAN_ITEM = "Can't read scans yet: please also send a digital version"


def _key(job_id: str, file_id: str) -> str:
    return f"jobs/{job_id}/files/{file_id}/intake.json"


def client_locale(conn, job_id: str) -> dict:
    country, currency, fy_start_month, locale = conn.execute(
        """SELECT c.country::text, c.currency, c.fy_start_month, c.locale FROM jobs j JOIN clients c ON c.id = j.client_id
           WHERE j.id = %s""", (job_id,)).fetchone()
    return {"country": country, "currency": currency, "fy_start_month": fy_start_month, **(locale or {})}


def identify_file(conn, job_id: str, file_id: str) -> dict:
    """Code's facts about one file, stored on its row and in storage. Safe to run again (same bytes, same facts)."""
    fmt = conn.execute("SELECT format::text FROM files WHERE id = %s", (file_id,)).fetchone()[0]
    locale = client_locale(conn, job_id)
    try:
        data = read_file(conn, file_id)
    except Exception as err:                                   # the bytes cannot be read back: a person looks
        facts = {"format": fmt, "readable": False, "problem": f"the stored file cannot be read ({type(err).__name__})"}
    else:
        facts = identify(data, fmt or "unknown", locale)
        if facts.get("readable"):
            from pg.intake.fingerprint import format_fingerprint
            try:
                facts["layout"] = format_fingerprint(conn, file_id)    # R1-1: a repeat of a checked layout
            except Exception:
                facts["layout"] = None
        if facts.get("currency_basis") == "client_default":   # the client's own currency, not a guess by country
            facts["currency"] = locale.get("currency") or facts["currency"]
        facts = intake_confirm.with_label(facts, intake_confirm.confirmed(job_id, file_id))   # intake.confirm
    status = "fingerprinted" if facts.get("readable") and facts.get("kind") else (
        "unknown" if facts.get("readable") else "cannot_read")
    conn.execute(
        """UPDATE files SET kind_detected = %s, period_from = %s, period_to = %s, currency = %s, scale_note = %s,
                            status = %s WHERE id = %s""",
        (facts.get("kind"), facts.get("period_from"), facts.get("period_to"), facts.get("currency"),
         facts.get("units"), status, file_id))
    put_bytes(_key(job_id, file_id), json.dumps(facts, sort_keys=True, indent=1).encode())
    return facts


def identify_missing(conn, job_id: str | None = None) -> list[tuple[str, dict]]:
    """Code's facts for every readable file that has none yet (uploaded before intake ran, or the engine has not
    reached its job): the job's Files table fills in at once. Step 1 still runs and adds the tester's check."""
    rows = conn.execute(
        """SELECT f.job_id::text, f.id::text FROM files f JOIN jobs j ON j.id = f.job_id
           WHERE f.kind_detected IS NULL AND f.status IN ('fingerprinted', 'unknown')
             AND j.status NOT IN ('cancelled', 'purged', 'archived', 'delivered')
             AND (%s::uuid IS NULL OR f.job_id = %s::uuid)
           ORDER BY f.uploaded_at, f.id""", (job_id, job_id)).fetchall()
    return [(fid, identify_file(conn, jid, fid)) for jid, fid in rows]

def _facts(job_id: str, file_id: str) -> dict:
    return json.loads(get_bytes(_key(job_id, file_id)))


def keep_confirmed_twins(conn, job_id: str, pairing: dict) -> dict:
    """The job owner's own pairing (intake.confirm, `twin_of`) wins over code's guess: a person said these are the
    same records. A file the person paired leaves code's pairs and the one-version list."""
    confirmed = []
    for (fid,) in conn.execute("SELECT id::text FROM files WHERE job_id = %s AND status <> 'excluded'",
                               (job_id,)).fetchall():
        twin = intake_confirm.confirmed(job_id, fid).get("twin_of")
        if twin and twin != fid and conn.execute("SELECT 1 FROM files WHERE id = %s AND job_id = %s AND status <> "
                                                 "'excluded'", (twin, job_id)).fetchone():
            if not any({fid, twin} == set(p) for p in confirmed):
                confirmed.append((fid, twin))
    if not confirmed:
        return pairing
    taken = {f for pair in confirmed for f in pair}
    pairs = [p for p in pairing["pairs"] if not set(p) & taken] + confirmed
    return {**pairing, "pairs": pairs, "one_version": [f for f in pairing["one_version"] if f not in taken]}


def settle_unsure(conn, job_id: str, pairing: dict, identified: list[dict], minutes: int) -> tuple[dict, list]:
    """Each group code is unsure about becomes a question (pg.intake.questions). Answered "the same records": paired;
    answered "keep apart" or timed out: each file counts as one version. Unanswered: still open (returned)."""
    from pg.intake import questions as iq

    facts = {f["file_id"]: f for f in identified}
    answers = iq.answers(conn, job_id, iq.TWIN)
    pairs, one, settled, still = list(pairing["pairs"]), list(pairing["one_version"]), [], []
    for n, (first, cands) in enumerate(pairing["unsure"], start=1):
        group = [c for c in cands if c in facts]
        if first not in facts or not group:
            one += [first, *cands]
            continue
        q = iq.twin_question(facts[first], [facts[c] for c in group])
        iq.record(conn, job_id, q, n)
        got = answers.get(q["fork"])
        if got in q["pair_with"]:
            mate = q["pair_with"][got]
            pairs.append((first, mate))
            one += [f for f in [first, *group] if f not in (first, mate)]
            settled.append(q["fork"])
        elif got in ("A", "assumption") or iq.time_out(conn, job_id, q["fork"], minutes):
            one += [first, *group]
            settled.append(q["fork"])
        else:
            still.append(q["fork"])
    return {**pairing, "pairs": pairs, "one_version": sorted(set(one)), "settled": settled}, still


def ask_about_gaps(conn, job_id: str, missing: list[dict]) -> list[str]:
    """Each run of missing months is a question; returns the ones no named person has answered "go ahead" (B)."""
    from pg.intake import questions as iq

    answers = iq.answers(conn, job_id, iq.GAP)
    still = []
    for n, run in enumerate(iq.runs(missing), start=1):
        q = iq.gap_question(run)
        iq.record(conn, job_id, q, 100 + n)
        if answers.get(q["fork"]) != "B":
            still.append(q["fork"])
    return still


def ask_about_scope(conn, job_id: str, identified: list[dict], fy_start: int) -> tuple[list[int], list[dict], list[str]]:
    """The 3-year scope (pg.intake.questions.scope_holes): each year a record group misses is a question; returns
    (scope years, holes, the holes no named person has answered "go ahead" (B))."""
    from pg.intake import questions as iq

    years = iq.scope_years(identified, fy_start)
    holes = iq.scope_holes(identified, fy_start)
    answers = iq.answers(conn, job_id, iq.SCOPE)
    still = []
    for n, hole in enumerate(holes, start=1):
        q = iq.scope_question(hole, fy_start, years)
        iq.record(conn, job_id, q, 200 + n)
        if answers.get(q["fork"]) != "B":
            still.append(q["fork"])
    return years, holes, still


class IntakeStep:
    key = "1"
    per_file = True
    open_new_files = True

    def files(self, ctx: StepCtx) -> list[str]:
        return default_files(ctx.conn, ctx.job["id"])         # scans are stored, not read: listed by job_gate

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        facts = identify_file(conn, job_id, file_id)
        if not facts.get("readable") or facts.get("not_transactions"):
            return []        # nothing to look at, or a file only a person can settle (monthly totals): the gate says why
        if page_check_needed(conn, job_id, file_id, facts) is None:
            return []        # R1-1: a checked layout again, every fact printed; no AI check
        try:
            images = first_last_images(read_file(conn, file_id), facts["format"])
        except Exception:                                     # e.g. the second engine is not installed
            images = None
        if not images:
            return []
        slices = [add_slice(conn, job_id=job_id, kind="file", route="page_image", file_id=file_id, content=png,
                            locator_range=locator) for locator, png in images]
        return [dict(input_slice_ids=slices, independence_group=f"{job_id}/{file_id}/intake",
                     **tester_routes("1"), **TEST)]

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id, file_id = ctx.conn, ctx.job["id"], ctx.step["file_id"]
        facts = _facts(job_id, file_id)
        if not facts.get("readable"):
            return GateResult.failed([{"check_id": "readable", "pass": False,
                                       "note": f"{facts.get('problem')}: ask the client for a copy that opens, "
                                               "or leave the file out"}])
        if facts.get("not_transactions"):      # whatever a tester would say, the file must change: a person now, with
            return GateResult.needs_person([{"check_id": "one_transaction_per_row", "pass": False,   # no AI wait
                                             "note": f"Monthly totals, not transactions: {facts['not_transactions']}"}])
        test = next((t for t in ctx.tasks if t["kind"] == "intake_test"), None)
        if (test is None and intake_confirm.confirmed(job_id, file_id) is None
                and page_check_needed(conn, job_id, file_id, facts) is None):
            return GateResult.passed([{"check_id": "intake_check", "pass": True,
                                       "note": "a layout this client already passed with the page check; every fact "
                                               "printed in the file; no page check needed (R1-1)"}])
        if test is None:
            return GateResult.blocked(f"the page images of {facts['format']} files are not available here yet, so "
                                      "the intake check cannot be done")
        seen = accepted_payload(conn, test["id"])
        if seen is None or seen.get("file_id") != file_id:
            return GateResult.failed([{"check_id": "intake_check", "pass": False,
                                       "note": "the check named another file or was not accepted"}])
        label = intake_confirm.confirmed(job_id, file_id)     # what a person confirmed; nothing else passes unchecked
        checks = intake_confirm.honour(compare(intake_confirm.with_label(facts, label), seen,
                                               client_locale(conn, job_id).get("date_order") or "YMD"), label)
        if facts.get("impossible_dates"):
            checks.append({"check_id": "impossible_dates", "pass": True,
                           "note": f"{len(facts['impossible_dates'])} impossible date(s) printed in the file; "
                                   "left out of the period and flagged for the reading"})
        return GateResult.passed(checks) if all(c["pass"] for c in checks) else GateResult.failed(checks)

    def job_gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        complete = conn.execute("SELECT files_complete_at FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        if complete is None:
            return GateResult.waiting_person("waiting for the job owner to say all the files are in")
        rows = conn.execute(
            """SELECT f.id::text, s.status::text FROM files f
               JOIN job_steps s ON s.file_id = f.id AND s.step_no = 1 WHERE f.job_id = %s""", (job_id,)).fetchall()
        identified = [dict(_facts(job_id, fid), file_id=fid) for fid, status in rows if status == "passed"]
        pairing = keep_confirmed_twins(conn, job_id, twins.pair(identified))
        pairing, open_twins = settle_unsure(conn, job_id, pairing, identified, timeout_minutes(ctx))
        conn.execute("UPDATE files SET twin_group_id = NULL WHERE job_id = %s", (job_id,))
        for a, b in pairing["pairs"]:
            conn.execute("UPDATE files SET twin_group_id = %s WHERE id = ANY(%s::uuid[])", (str(uuid.uuid4()), [a, b]))
        missing = twins.gaps(identified)
        open_gaps = ask_about_gaps(conn, job_id, missing)
        fy_start = int(conn.execute("""SELECT c.fy_start_month FROM jobs j JOIN clients c ON c.id = j.client_id
                                       WHERE j.id = %s""", (job_id,)).fetchone()[0] or 1)
        scope, holes, open_scope = ask_about_scope(conn, job_id, identified, fy_start)
        scans = [r[0] for r in conn.execute(
            "SELECT id::text FROM files WHERE job_id = %s AND status = 'accepted_not_read'", (job_id,)).fetchall()]
        manifest = {"job_id": job_id, "files": [
            {k: f.get(k) for k in ("file_id", "format", "kind", "period_from", "period_to", "currency", "units",
                                   "account_last4", "period_basis", "currency_basis")}
            | {"twin": next((b if a == f["file_id"] else a for a, b in pairing["pairs"] if f["file_id"] in (a, b)),
                            None),
               "single_version": f["file_id"] in pairing["one_version"]} for f in identified],
            "scans_stored_not_read": scans,
            "needs": [{"file_id": fid, "item": ONE_VERSION_ITEM} for fid in pairing["one_version"]]
                     + [{"file_id": fid, "item": SCAN_ITEM} for fid in scans]}
        put_bytes(f"jobs/{job_id}/intake/manifest.json", json.dumps(manifest, sort_keys=True, indent=1).encode())
        put_bytes(f"jobs/{job_id}/intake/gaps.json", json.dumps(missing, sort_keys=True, indent=1).encode())
        put_bytes(f"jobs/{job_id}/intake/scope.json", json.dumps({"fiscal_years": scope, "fy_start_month": fy_start,
                                                                  "not_covered": holes}, sort_keys=True,
                                                                 indent=1).encode())
        if open_twins or open_gaps or open_scope:
            return GateResult.waiting_person(
                "a person answers the intake questions: "
                + "; ".join(filter(None, [f"{len(open_twins)} possible pair(s) of files" if open_twins else "",
                                          f"{len(open_gaps)} run(s) of missing months" if open_gaps else "",
                                          f"{len(open_scope)} year(s) of the 3-year scope with no record"
                                          if open_scope else ""])))
        return GateResult.passed([
            {"check_id": "twins", "pass": True, "evidence_key": f"jobs/{job_id}/intake/manifest.json",
             "note": f"{len(pairing['pairs'])} twin pair(s); {len(pairing['one_version'])} file(s) in one version "
                     "only (each has its 'What we need from you' item)"
                     + (f"; {len(pairing['settled'])} possible pair(s) settled by a person or kept apart as an "
                        "assumption" if pairing.get("settled") else "")},
            {"check_id": "gaps", "pass": True, "evidence_key": f"jobs/{job_id}/intake/gaps.json",
             "note": (f"{len(missing)} missing month(s) between statements: a named person chose to go ahead "
                      "without them (listed for sign-off)" if missing else "no missing month between statements")
                     },
            {"check_id": "scope", "pass": True, "evidence_key": f"jobs/{job_id}/intake/scope.json",
             "note": (f"{len(holes)} year(s) of the 3-year scope with no record: a named person chose to go ahead "
                      "without them (listed for sign-off)" if holes else
                      "every record group covers each year of the 3-year scope") if scope else
                     "no file states a period, so the 3-year scope cannot be set"},
            {"check_id": "scans", "pass": True,
             "note": f"{len(scans)} scan(s) or photo(s) stored, not read" if scans else "no scans"},
        ])
