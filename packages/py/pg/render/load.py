"""Step 12's database side: what the pure pg.render core needs, read from one job (04 step 12, §14, §17).

    from pg.render.load import load_world
    w = load_world(conn, job_id)          # the job's CURRENT locked version (or a named one)
    w.job                                 # pg.render.JobData
    w.carried, w.open_reading_cites       # what check_submission needs besides the submission
    w.tested_solutions()                  # solution ids whose solution_test passed, in tab order
    w.section_2a                          # pg.prescribe.whats_coming_view.section_2a, shown impacts only, or None

pg.render itself stays pure (no database); this module is the one place that reads the job for it, used by the
submit handler (pg.render.submit) and the step (services/orchestrator/write_step.py), so both judge a section on
the same data. It writes nothing.

What it reads (never the writer's own drafts):
- the locked model of the version, re-verified against its fingerprint (pg.attack.pgjob.PgJob.locked_model);
- the ATTACKED findings and recommendations: the accepted step-10 analysis with the red team's fix revisions and
  withdrawals applied (pg.attack.package, the same view the step-11 claims package used);
- the analyst's actions and levers (owner roles feed the action lint; the recommendations are carried as
  CarriedRecommendation: strength, owner role, proof citations);
- the readings of open or skipped questions (their `blocking_metric_ids`) for the open-reading lint;
- the served solutions with their solution_test verdict and the projection results pg.prescribe computes for
  dashboard block 7 (pg.prescribe.solutions.get_solution, team view: the same compute);
- What's coming for section 2a (pg.prescribe.whats_coming_view.section_2a, shown impacts only).

Task C (2026-11-20) adds:
- the parties for `{{p:…}}`: step 7's party keys (step7/names.json) joined to the `pseudonyms` rows by their HMAC;
  `mode="ai"` (the default: step 12's gate and submit) reads the pseudonym only and never decrypts a name;
  `mode="client"` decrypts `real_name_enc` and applies D-63 (pg.render.parties.client_names, setting
  `named_individuals`). Read only (Task C2): step 12 never makes, changes or repairs an alias; a step-7 party with no
  row is refused when cited (`unknown_id`, Task C3) and logged;
- the job's known account numbers (`known_accounts`, Task C2), masked in every rendered output;
- provenance links and the Sources list (pg.render.sources.build) from the frozen records' locators and the files'
  names (file names are decrypted only in client mode; the links themselves hold no name);
- the quote corpus of 04 §14.3 step 1 (pg.render.sources.quote_corpus): the frozen records' printed strings, the
  locked model's display strings and the active owner_fact / goal statements of the fact file. No AI submission.
A job folder or a stored file that cannot be read is logged as an error and leaves that part empty, so a cite or a
quote that needs it is refused, never excused.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Mapping

import psycopg

from pg.core.errors import TivorError
from pg.core.log import get_logger

if TYPE_CHECKING:
    from pg.render.lints import CiteScope
from pg.render.lints import CarriedRecommendation
from pg.render.placeholders import JobData, SolutionData

log = get_logger(__name__)

FIXED_SECTIONS = tuple(f"s{n}" for n in range(1, 12))
TESTED_STATUSES = ("tested", "waiting_build_check", "confirmed", "not_now", "shown")   # solution_test passed (0002)
MODEL_PROBLEMS = ("INPUTS_NOT_READY", "MODEL_CHANGED", "STALE_EFM")


@dataclass
class WriterWorld:
    job_id: str
    client_id: str
    version: int
    current_version: int | None
    job: JobData
    findings: list[dict]
    recommendations: list[dict]
    actions: list[dict]
    levers: list[dict]
    storyline: list
    carried: dict[str, CarriedRecommendation]
    open_reading_cites: list[str]
    solutions: dict[str, dict]       # solution key -> {"verdict", "status", "ordinal", "solution_id", "manual_only",
    #                                                   "name", "story"}
    section_2a: dict | None
    client_name: str
    caveats: list[dict] = field(default_factory=list)   # {"claim_id", "text"}: judged "keep with a printed caveat"
    pgjob: Any = None
    withdrawn_finding_ids: frozenset = frozenset()      # findings withdrawn in step 11 (never served, never citable)
    active_fact_codes: frozenset | None = None          # 04 §8 status `active` facts of the client (citable)
    not_received: frozenset | None = None               # Task E1b: item ids on the job's Not received line
    record_schema: dict | None = None                   # Task E1b: {record_type: fields} of the job's records
    not_received_items: list | None = None              # Task E1c: [{"item_id", "what"}], served to the writer
    quote_corpus: tuple = ()                            # Task C: 04 §14.3 step 1
    proof_sources: Mapping[str, str | None] = field(default_factory=dict)   # gap 2: record_id -> {{src:…}} or None

    def tested_solutions(self) -> list[str]:
        return [sid for sid, s in self.solutions.items() if s["verdict"] == "pass"]

    def finding_ids(self) -> set[str]:
        return {f["finding_id"] for f in self.findings}


def cite_scope(world) -> "CiteScope":
    """What the writer of this world may cite besides the locked model (Task E1, pg.render.lints.CiteScope)."""
    from pg.render.lints import CiteScope

    return CiteScope(finding_ids=frozenset(world.finding_ids()),
                     withdrawn_ids=frozenset(getattr(world, "withdrawn_finding_ids", ()) or ()),
                     fact_codes=getattr(world, "active_fact_codes", None),
                     not_received=getattr(world, "not_received", None),
                     record_schema=getattr(world, "record_schema", None),
                     finding_cites={f["finding_id"]: tuple(f.get("cites") or []) for f in world.findings})


def active_fact_codes(conn, client_id: str) -> frozenset:
    """The client's citable facts: 04 §8 status `active` in the client_facts_current view (what the writer's fact
    sheet lists)."""
    rows = conn.execute("SELECT fact_code FROM client_facts_current WHERE client_id = %s AND status = 'active'",
                        (client_id,)).fetchall()
    return frozenset(r[0] for r in rows)


def _gate_error(err) -> TivorError:
    code = getattr(err, "code", "INPUTS_NOT_READY")
    problems = list(getattr(err, "problems", []) or [str(err)])
    return TivorError("changed" if code in ("STALE_EFM", "MODEL_CHANGED") else "invalid",
                      code if code in MODEL_PROBLEMS else "INPUTS_NOT_READY",
                      f"The writer's inputs are not ready: {problems[0]}.",
                      "Wait for steps 10 and 11 to pass on the current locked numbers.")


def _metric_ref(ref: str) -> str:
    return ref[2:] if ref.startswith("m:") else ref


def _carried(recs: list[dict], actions: list[dict]) -> dict[str, CarriedRecommendation]:
    owner = {a.get("action_id"): a.get("owner_role") for a in actions}
    out: dict[str, CarriedRecommendation] = {}
    for r in recs:
        body = r.get("recommendation") or {}
        subject = str(r.get("subject") or "")
        action_id = subject.split(":", 1)[1] if subject.startswith("action:") else None
        proof = tuple(_metric_ref(str(e.get("ref") or "")) for e in body.get("evidence") or []
                      if e.get("kind") == "metric")
        out[r["rec_id"]] = CarriedRecommendation(r["rec_id"], str(body.get("strength") or ""),
                                                 owner.get(action_id), proof)
    return out


def action_details(recs: list[dict]) -> dict[str, dict]:
    """Action id -> what {{block:action_detail:<id>}} prints: the analyst's recommendation for that action, as
    attacked in step 11 (strength, the Why / Against this / What would change this templates, the metric proof)."""
    out: dict[str, dict] = {}
    for r in recs:
        subject = str(r.get("subject") or "")
        if not subject.startswith("action:"):
            continue
        body = r.get("recommendation") or {}
        proof = [f"m:{_metric_ref(str(e.get('ref') or ''))}" for e in body.get("evidence") or []
                 if e.get("kind") == "metric" and e.get("ref")]
        out[subject.split(":", 1)[1]] = {"strength": body.get("strength"), "why_tpl": body.get("reasoning_tpl"),
                                         "against_tpl": body.get("counter_evidence_tpl"),
                                         "change_tpl": body.get("would_change_if_tpl"), "proof": proof}
    return out


def _open_readings(conn, job_id: str, client_id: str) -> list[str]:
    """Figures that depend on an open or skipped question (04 §11.3): `m:<metric_id>@<period_id>`."""
    from pg.questions.candidates import code_part

    out: list[str] = []
    try:
        with conn.transaction():
            for (qid,) in conn.execute("""SELECT id::text FROM questions WHERE job_id = %s
                                          AND status IN ('open', 'assumed') ORDER BY ordinal, id""",
                                       (job_id,)).fetchall():
                for ref in (code_part(conn, client_id, job_id, qid) or {}).get("blocking_metric_ids") or []:
                    ref = str(ref)
                    out.append(ref if ref.startswith("m:") else f"m:{ref}")
    except (psycopg.Error, OSError, KeyError, ValueError, TivorError) as exc:
        # never silently clean: an unreadable question list is logged; the lint then has nothing to hold
        log.error("step 12 could not read the open questions", extra={"job_id": job_id, "error": type(exc).__name__})
    return sorted(set(out))


def _rec_markdown(rec: dict | None) -> str | None:
    """The tested recommendation of a solution as code prints it (strength, Why, Proof, what would change it)."""
    if not rec or rec.get("status") != "shown":
        return None
    lines = [f"**Our recommendation:** {rec['recommendation']['strength']}. Why: {rec.get('why') or ''}"]
    proof = [f"{p.get('printed_value') or ''} ({p.get('source') or ''})" for p in rec.get("proof") or []]
    if proof:
        lines.append("Proof: " + "; ".join(proof) + ".")
    mind = rec.get("what_would_change_our_mind") or {}
    if mind.get("would_change_if"):
        lines.append(f"What would change our mind: {mind['would_change_if']}")
    return "\n\n".join(lines)


def _solution_data(conn, sid: str, verdict: str, visible: bool) -> SolutionData:
    """One served solution as code worked it out: the projection results are the ones dashboard block 7 shows
    (get_solution, team view, which runs pg.prescribe.projection.compute for the three scenarios)."""
    if verdict != "pass":
        return SolutionData(solution_id=sid, client_visible=False, test_verdict=verdict)
    from pg.prescribe import solutions as sol

    try:
        with conn.transaction():
            view = sol.get_solution(conn, sid, viewer_roles=("admin",))
    except (psycopg.Error, OSError, KeyError, ValueError, TivorError) as exc:
        log.error("step 12 could not read a solution", extra={"solution_id": sid, "error": type(exc).__name__})
        return SolutionData(solution_id=sid, client_visible=visible, test_verdict="pass",
                            projection_url=f"#block7-{solution_key(sid)}")
    proj = view.get("projection") or {}
    results = {sc: proj[sc] for sc in ("cautious", "expected", "ambitious") if sc in proj}
    bc = view.get("build_check") or {}
    est = bc.get("estimate") or {}
    built = next((p for p in view.get("story") or [] if p.get("key") == "build_confirmed"), {})
    period = None
    note = proj.get("note") or ""
    if "verified " in note:
        from pg.prescribe.forecast_impacts import period_label
        period = period_label(note.split("verified ", 1)[1].split(" ", 1)[0])
    return SolutionData(
        solution_id=sid, client_visible=bool(view.get("client_visible")), test_verdict="pass",
        recommendation_md=_rec_markdown(view.get("recommendation")),
        confirmed_on=(bc.get("answered_at") or "")[:10] or None if bc.get("answer") == "yes" else None,
        weeks_low=est.get("weeks_low"), weeks_high=est.get("weeks_high"),
        includes=tuple(x for x in built.get("whats_included") or [] if x), projection=results,
        period_label=period, projection_url=f"#block7-{solution_key(sid)}", tab=view.get("tab"))


def _solutions(conn, job_id: str) -> tuple[dict[str, dict], dict[str, SolutionData]]:
    rows = conn.execute(
        """SELECT id::text, status, pattern_id, tester_task IS NOT NULL, client_visible, ordinal, name_enc, story_enc
           FROM solutions WHERE job_id = %s AND status <> 'superseded'
             AND efm_version = (SELECT max(efm_version) FROM solutions WHERE job_id = %s)
           ORDER BY ordinal, id""", (job_id, job_id)).fetchall()
    info: dict[str, dict] = {}
    data: dict[str, SolutionData] = {}
    for sid, status, pattern, tested, visible, ordinal, name, story in rows:
        verdict = "pass" if (pattern and tested and status in TESTED_STATUSES) else "not_tested"
        key = solution_key(sid)
        text = bytes(story).decode("utf-8", "replace").replace(sid, key) if story is not None else None
        info[key] = {"verdict": verdict, "status": status, "ordinal": ordinal, "solution_id": sid,
                     # design_solution chose manual_only and solution_test passed it: no software for this problem
                     "manual_only": pattern is None and tested and status in TESTED_STATUSES,
                     "name": bytes(name).decode("utf-8", "replace") if name is not None else None,
                     "story": json.loads(text) if text is not None else None}
        data[key] = replace(_solution_data(conn, sid, verdict, bool(visible)), solution_id=key)
    return info, data


def solution_key(solution_id: str) -> str:
    """The id step 12 uses for a solution in section ids (`s12_<key>`) and placeholders: the solutions row's uuid
    without its hyphens. writer_playbook.v2's section_id (^[a-z][a-z0-9_]{0,59}$) and pg.render's section and `pj`
    grammar take no hyphen, while pg.prescribe names solutions by uuid (default, owner can change)."""
    return str(solution_id).replace("-", "").lower()


def _section_2a(conn, job_id: str) -> dict | None:
    from pg.prescribe import handoff, whats_coming_view as wcv

    try:
        with conn.transaction():
            return handoff._only_shown(wcv.section_2a(conn, job_id), handoff._shown_impacts(conn, job_id))
    except (psycopg.Error, OSError, KeyError, ValueError, TypeError, TivorError) as exc:
        # no tested forecasts: code prints the fixed line (section_2a_not_prepared)
        log.info("step 12: no What's coming data", extra={"job_id": job_id, "error": type(exc).__name__})
        return None


def pay_run_caveats(efm: dict) -> list[dict]:
    """X-21 (od-1203-6): a year with an extra or missing pay run must carry its note wherever its payroll figures
    are printed; `figures` are the placeholder starts of that year's payroll figures."""
    return [{"claim_id": f"pay_run_count@{c['period']}", "text": c["text"],
             "figures": [f"{{{{m:{mid}@{c['period']}" for mid in c.get("metrics") or []]}
            for c in efm.get("caveats") or [] if c.get("kind") == "pay_run_count"]


def _caveats(pj, model) -> list[dict]:
    from pg.attack import ledger
    from pg.diagnose.placeholders import render

    out = []
    for i in ledger.issues(pj):
        if (i.get("decision") or {}).get("option") == "uphold_with_caveat":
            out.append({"claim_id": i.get("claim_id"),
                        "text": render(ledger.caveat_tpl(i), model, mode="ai")})
    out += pay_run_caveats(getattr(model, "efm", model) or {})
    return out


def caveat_templates(pj) -> dict[str, str]:
    """Finding id -> the caveat a person required for it, as a template ({{block:caveat:<id>}} fills it in the
    render's own mode: pseudonyms for an AI, names for the client). The same text step 13 looks for
    (ledger.caveat_tpl): the analyst's caveat reply, else the fixed caveat line when the person judged "keep with a
    caveat" and no reply wrote one. When several issues judged the same finding, an analyst's own text wins."""
    from pg.attack import ledger

    out: dict[str, str] = {}
    for i in ledger.issues(pj):
        cid = i.get("claim_id")
        if not cid or (i.get("decision") or {}).get("option") != "uphold_with_caveat":
            continue
        tpl = ledger.caveat_tpl(i)
        if tpl and (cid not in out or out[cid] == ledger.FIXED_CAVEAT):
            out[cid] = tpl
    return out


def _absences(conn, job_id: str) -> dict:
    """What the job served about absences (04 §12.3, Task E1b): the same Not received line and record schema step 10
    is checked against (pg.analysis.step10_data)."""
    from pg.analysis import step10_data as S10

    items = S10.not_received(conn, job_id)
    return {"not_received": frozenset(i["item_id"] for i in items), "not_received_items": items,
            "record_schema": S10.record_schema(conn, job_id)}


_READ_ERRORS = (psycopg.Error, OSError, KeyError, ValueError, TypeError, TivorError)


def known_accounts(manifest: dict) -> frozenset[str]:
    """Task C2: the job's own account numbers, as digits: every frozen file's `account` control (a bank or card
    statement's account, read by the file's reader). Intake keeps only the last four characters (`account_last4`)
    and the team edition has no bank_account objects (a Tivor Live business-map type), so neither adds a full
    number; a number seen nowhere else is left to the S-5 backstop."""
    from pg.render.redact import digits_of

    out = set()
    for f in manifest.get("files") or []:
        acct = (f.get("controls") or {}).get("account")
        if isinstance(acct, dict):
            acct = acct.get("printed") or acct.get("value")
        d = digits_of(acct) if acct else ""
        if len(d) >= 4:
            out.add(d)
    return frozenset(out)


def _frozen(job_dir) -> tuple[list[dict], list[str], frozenset]:
    """Every frozen record's place ({file_id, locator}) and printed strings, and the job's known account numbers,
    from the latest fact store."""
    from pg.compute.inputs import latest_fact_store
    from pg.freeze.store import locator_of, printed_of, read_records

    from pg.core import canonical

    store = latest_fact_store(job_dir)
    manifest = canonical.read(store / "manifest.json")
    places, printed = [], []
    for f in manifest["files"]:
        for row in read_records(store / "records" / f"{f['file_id']}.parquet"):
            places.append({"file_id": f["file_id"], "record_id": row.get("record_id"), "locator": locator_of(row)})
            printed += [v for v in printed_of(row).values() if v]
    return places, printed, known_accounts(manifest)


def _label_rows(job_dir) -> dict[str, list[dict]]:
    import pyarrow.parquet as pq

    path = job_dir / "step7" / "labels.parquet"
    cols = [c for c in ("party_key", "category", "payee_kind") if c in pq.read_schema(path).names]
    out: dict[str, list[dict]] = {}
    for r in pq.read_table(path, columns=cols).to_pylist():
        if r.get("party_key"):
            out.setdefault(r["party_key"], []).append(r)
    return out


def alias_map(conn, job_id: str, client_id: str, job_dir) -> dict[str, str]:
    """party_key -> the alias step 7 stored for it (the `pseudonyms` table; D155): what steps 9 to 12 print for a
    party in AI work. Read only: a party with no row is left out (never given an alias here). Never decrypts a name."""
    from pg.core import canonical
    from pg.crypto.keys import client_dek
    from pg.labels.db import party_key_hash

    path = job_dir / "step7" / "names.json"
    if not path.exists():
        return {}
    dek, _ = client_dek(conn, client_id, create=False)
    rows = {bytes(h): p for h, p in conn.execute(
        "SELECT party_key_hash, pseudonym FROM pseudonyms WHERE job_id = %s", (job_id,)).fetchall()}
    out: dict[str, str] = {}
    for n in canonical.read(path):
        if n.get("normalised"):
            alias = rows.get(party_key_hash(dek, n["normalised"]))
            if alias is not None:
                out[n["party_key"]] = alias
    return out


def parties(conn, job_id: str, client_id: str, job_dir, mode: str = "ai") -> dict[str, dict[str, str]]:
    """JobData.parties: every party key step 7 gave this job that has a `pseudonyms` row. In "ai" mode the real
    name is never decrypted ("" for every party)."""
    from pg.core import canonical
    from pg.core.registry import settings
    from pg.crypto.envelope import decrypt_value
    from pg.crypto.keys import client_dek
    from pg.labels.db import party_key_hash
    from pg.labels.registry import load_labels
    from pg.render import parties as PT

    names = canonical.read(job_dir / "step7" / "names.json")
    dek, _ = client_dek(conn, client_id, create=False)
    rows = {bytes(h): (p, enc) for h, p, enc in conn.execute(
        "SELECT party_key_hash, pseudonym, real_name_enc FROM pseudonyms WHERE job_id = %s", (job_id,)).fetchall()}
    from pg.labels.db import pseudonym_row_id

    aliases: dict[str, str] = {}
    missing: list[str] = []
    real: dict[str, str] | None = {} if mode == "client" else None
    for n in names:
        if not n.get("normalised"):
            continue
        h = party_key_hash(dek, n["normalised"])
        if h not in rows:                         # read only: step 12 never makes or repairs an alias (Task C2)
            missing.append(n["party_key"])
            continue
        aliases[n["party_key"]] = rows[h][0]
        if real is not None:
            real[n["party_key"]] = decrypt_value(dek, bytes(rows[h][1]), table="pseudonyms", column="real_name_enc",
                                                 row_id=pseudonym_row_id(str(job_id), h)).decode("utf-8")
    if missing:
        log.error("step 12: parties with no alias in the pseudonyms table (refused when cited)",
                  extra={"job_id": job_id, "count": len(missing)})
    return PT.entries(aliases, real=real, labels=_label_rows(job_dir) if real is not None else {},
                      category_label={k: c.label for k, c in load_labels().categories.items()},
                      show_names=settings()["named_individuals"] == "show_names", missing=missing)


def sources_and_corpus(conn, job_id: str, client_id: str, job_dir, model: dict, mode: str = "ai"
                       ) -> tuple[dict[str, str], dict[str, str], tuple[str, ...], frozenset, dict]:
    """(source_links, source_entries, quote_corpus, known account numbers, proof sources) of the job. File names
    appear only in client mode. Proof sources: record_id -> the `{{src:<file_id>:<place>}}` served to the writer for
    a proof citing that record, or None when it has no usable place (gap 2)."""
    from pg import facts
    from pg.crypto.files import file_name
    from pg.render import sources as SR

    places, printed, accounts = _frozen(job_dir)
    names: dict[str, str] = {}
    for p in places:
        fid = p["file_id"]
        if fid not in names:
            names[fid] = file_name(conn, fid) if mode == "client" else fid
        p["file_name"] = names[fid]
    links, entries = SR.build(places)
    statements = [f["statement"] for f in facts.current(conn, client_id)
                  if f.get("status", "active") == "active" and f.get("kind") in ("owner_fact", "goal")]
    return (links, entries, tuple(SR.quote_corpus(printed=printed, model=model, statements=statements)), accounts,
            SR.proof_sources(places))


def _task_c(conn, job_id: str, client_id: str, model: dict, mode: str) -> dict:
    from pg.efm.verify import job_dir_of

    out: dict[str, Any] = {"parties": {}, "source_links": {}, "source_entries": {}, "quote_corpus": (),
                           "account_numbers": frozenset(), "proof_sources": {}}
    try:
        job_dir = job_dir_of(conn, job_id)
    except _READ_ERRORS as exc:
        log.error("step 12 could not find the job folder", extra={"job_id": job_id, "error": type(exc).__name__})
        return out
    try:
        with conn.transaction():
            out["parties"] = parties(conn, job_id, client_id, job_dir, mode)
    except _READ_ERRORS as exc:
        log.error("step 12 could not read the parties", extra={"job_id": job_id, "error": type(exc).__name__})
    try:
        with conn.transaction():
            (out["source_links"], out["source_entries"], out["quote_corpus"],
             out["account_numbers"], out["proof_sources"]) = sources_and_corpus(
                conn, job_id, client_id, job_dir, model, mode)
    except _READ_ERRORS as exc:
        log.error("step 12 could not read the frozen records", extra={"job_id": job_id, "error": type(exc).__name__})
    return out


def quote_corpus(conn, job_id: str) -> tuple[str, ...]:
    """The job's quote corpus alone, for the MCP submit hook (services/mcp/submit.py) on step-12 writer tasks."""
    from pg.attack.pgjob import PgJob
    from pg.diagnose.scope import GateError

    pj = PgJob(conn, job_id, None)
    try:
        model = dict(pj.locked_model().efm)
    except (*_READ_ERRORS, GateError) as exc:    # no model: an empty corpus (a quote is then refused, never excused)
        log.error("submit hook could not read the locked model", extra={"job_id": job_id, "error": type(exc).__name__})
        return ()
    return _task_c(conn, job_id, pj.client_id, model, "ai")["quote_corpus"]


def forecast_assumptions(section_2a: dict | None) -> list[str]:
    """The assumptions of the section 2a impacts shown (only shown impacts reach section_2a), for section 11."""
    if not section_2a or not section_2a.get("include"):
        return []
    out = []
    for imp in section_2a.get("impacts") or []:
        for a in imp.get("assumptions") or []:
            out.append(str(a.get("text") if isinstance(a, dict) else a))
    return out


def task_f(conn, job_id: str, job: JobData, action_ids: list, section_2a: dict | None, mode: str) -> dict:
    """Task F: the JobData fields code prints from records (pg.render.content_db): the confirmed playbook-action
    rows, and the radar part / section 11 parts."""
    from pg.render import content_db

    return {"playbook_actions": content_db.load_playbook_actions(conn, job_id, [a for a in action_ids if a]),
            "content": content_db.content(conn, job_id, job.copy, mode=mode,
                                          forecast_assumptions=forecast_assumptions(section_2a))}


def _targets(submission: dict, efm: dict, info) -> list[dict]:
    """D183 (04 §12.2 "Targets from actions and levers"): each analyst action's target, worked out by code
    (pg.analysis.targets.build_targets) against this locked model, so {{block:target_and_date:<id>}} prints the
    target and date where the lever gives one, and "set at review" only where it does not. The locked model's own
    `targets` list is always empty (pg.efm.build), so without this every action printed "set at review"
    (J-2026-41D95A 2026-12-08, write_test missing_target_or_date). `by` counts from today: the render date, which
    is the delivery date for the delivered render."""
    from datetime import date

    from pg.analysis.targets import build_targets
    from pg.diagnose.locked_view import LockedView

    try:
        view = LockedView(efm, country=info.country, fy_start_month=info.fy_start_month,
                          fy_week_end=info.fy_week_end)
        built = build_targets(submission, view, date.today(), fy_start_month=info.fy_start_month,
                              industry_group=info.industry_group, fy_week_end=info.fy_week_end)
    except _READ_ERRORS as exc:       # open lines then, never an invented target
        log.error("step 12 could not work out the targets", extra={"error": type(exc).__name__})
        return []
    out = []
    for t in built:                                  # the renderer's shape: plain values, the target's own tag
        if t.get("status") == "projection":
            t = t | {"from": t["from"]["value"], "to": t["to"]["value"], "tag": t["to"]["tag"]}
        out.append(t)
    return out


def load_world(conn, job_id: str, version: int | None = None, mode: str = "ai") -> WriterWorld:
    """Everything step 12 judges a section on, for one locked version. Raises TivorError when the model or the
    accepted, attacked analysis is not there. `mode="client"` (the delivered render) also decrypts party and file
    names; step 12's gate and submit use "ai"."""
    if mode not in ("ai", "client"):
        raise ValueError("mode must be 'ai' or 'client'")
    from pg.analysis import step10_data as D
    from pg.attack import package
    from pg.attack.pgjob import PgJob
    from pg.core import periods
    from pg.diagnose.scope import GateError

    pj = PgJob(conn, job_id, version)
    if pj.version is None:
        raise TivorError("invalid", "INPUTS_NOT_READY", "No locked numbers yet.", "Wait for step 8.")
    try:
        model = pj.locked_model()
        acc = package.accepted_analysis(pj)
        findings = package._findings(pj, acc)
        rev = package.revisions(pj)["findings"]
        withdrawn = frozenset(f["finding_id"] for f in acc["submission"]["findings"]
                              if rev.get(f["finding_id"], f).get("withdrawn"))
        recs = package._recommendations(pj, acc)
        caveats = _caveats(pj, model)
        caveat_tpls = caveat_templates(pj)
    except GateError as err:
        raise _gate_error(err) from err
    sub = acc["submission"]
    actions = list(sub.get("actions") or [])
    info = D.client_info(conn, job_id)
    sol_info, sol_data = _solutions(conn, job_id)
    owner_roles = {a["action_id"]: a["owner_role"] for a in actions if a.get("action_id") and a.get("owner_role")}
    from pg.rediagnosis.view import since_last_time
    extra = _task_c(conn, job_id, pj.client_id, dict(model.efm), mode)
    section_2a = _section_2a(conn, job_id)
    efm = dict(model.efm)
    efm["targets"] = _targets(sub, efm, info)
    job = JobData(model=efm, calendar=periods.Calendar(info.country, info.fy_start_month, info.fy_week_end),
                  solutions=sol_data, action_owner_roles=owner_roles, action_details=action_details(recs),
                  caveats=caveat_tpls,
                  parties=extra["parties"],
                  source_links=extra["source_links"], source_entries=extra["source_entries"],
                  account_numbers=extra["account_numbers"], since_last=since_last_time(conn, job_id))
    job = replace(job, **task_f(conn, job_id, job, [a.get("action_id") for a in actions], section_2a, mode))
    name = conn.execute("SELECT c.name FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s",
                        (job_id,)).fetchone()
    return WriterWorld(
        job_id=str(job_id), client_id=pj.client_id, version=pj.version, current_version=pj.current_version, job=job,
        findings=findings, recommendations=recs, actions=actions, levers=list(sub.get("levers") or []),
        storyline=list(sub.get("storyline") or []), carried=_carried(recs, actions),
        open_reading_cites=_open_readings(conn, job_id, pj.client_id), solutions=sol_info,
        section_2a=section_2a, client_name=name[0] if name else "", caveats=caveats, pgjob=pj,
        withdrawn_finding_ids=withdrawn, active_fact_codes=active_fact_codes(conn, pj.client_id),
        quote_corpus=extra["quote_corpus"], proof_sources=extra["proof_sources"], **_absences(conn, job_id))


# --- which findings a section relies on ("sections citing a changed finding", 04 step 12) ---------------------

def _cite_ctx(world):
    from pg.render.placeholders import RenderContext

    return RenderContext(world.job, "s1", "ai")


def finding_refs(world: WriterWorld, claims: list[dict]) -> list[str]:
    """The attacked findings a section relies on: findings its claims cite by id, and findings that cite a figure
    its claims cite."""
    from pg.render.lints import _reason, cite_problem

    cites = {str(c) for cl in claims or [] for c in cl.get("cites") or []}
    ids = world.finding_ids()
    scope = cite_scope(world)
    for c in sorted(cites):                     # Task E1: an unknown or withdrawn id is refused, never dropped
        if ":" in c or "@" in c:
            continue
        bad = cite_problem(c, _cite_ctx(world), scope)
        if bad:
            raise TivorError("invalid", _reason("claim_cite"), bad[1], "Cite only findings you were served, metrics "
                             "of the locked model and active facts.", details={"cite": c, "kind": bad[0]})
    out = {c for c in cites if c in ids}
    figures = {c for c in cites if ":" in c}
    for f in world.findings:
        if figures & set(f.get("cites") or []):
            out.add(f["finding_id"])
    return sorted(out)


def _all_findings(world: WriterWorld) -> dict[str, dict]:
    """Every finding of the accepted analysis, withdrawn ones included (a withdrawal is a change)."""
    from pg.attack import package

    acc = package.accepted_analysis(world.pgjob)
    rev = package.revisions(world.pgjob)["findings"]
    out = {f["finding_id"]: rev.get(f["finding_id"], f) for f in acc["submission"]["findings"]}
    out.update({f["finding_id"]: f for f in world.findings})
    return out


def findings_fingerprint(world: WriterWorld, refs: list[str]) -> str:
    """sha256 of the findings a section relies on, as they stand now (text, cites, tag, withdrawn)."""
    every = _all_findings(world)
    body = [{"id": r, "text": (every.get(r) or {}).get("claim_template_with_placeholders"),
             "cites": (every.get(r) or {}).get("cites"), "tag": (every.get(r) or {}).get("tag"),
             "withdrawn": bool((every.get(r) or {}).get("withdrawn")) or r not in world.finding_ids()}
            for r in refs]
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
