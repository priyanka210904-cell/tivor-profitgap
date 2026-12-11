"""Step 10 Analyse, as the job engine runs it (02 §9.3; 04 §3 step 10, §12). Owner: Priyanka (Diagnose).

Each tick asks the analysis input gate (pg.analysis.input_gate) about the job's current locked model version,
inside the tick's own transaction:

    no locked model yet  -> blocked, waiting for step 8
    REVIEW               -> waiting for a person (the gate's next step, in plain words)
    FAIL                 -> blocked, with the gate's reason
    PASS                 -> the analysis work of that exact version, in order:
                            1. `analyse_blind` (breadth.v1, route blind: problem, area list, metric and question
                               catalogues only; a fresh session; never the first analysis);
                            2. once the blind analysis is accepted, `analyse` (analyst_tree.v2, normal route: scope,
                               areas, metric catalogue with the not-measurable list, question catalogue, files list
                               with its Not received line, record schema, fact file and the blind's must-answer
                               list), in a session other than the blind analyst's, another person preferred.
                            The step passes when an `analyse` submission of that version is accepted (its code
                            checks are pg.analysis.submit.handle_analysis); until then it waits and says why.

On a cross-vendor job the blind analyst's task requires the other AI (03 §6.6); the analyst stays on the job's AI.
Both tasks carry the admitted `efm_version`; posting and claiming run the gate again for that exact version. Work of
an older version never counts, and queued work of an older version is cancelled by the analysis input gate
(pg.analysis.superseded): a new locked version starts again from the blind analysis (an accepted blind analysis
of the same version is reused by a later try). Idempotent across ticks: the engine posts follow-up work only when
none of this try is open, and nothing is posted twice for one version. Refusals are failed tries: 3, then the
person (04 §2.4, W5; the engine's rule). A decision is recorded only when it changes (`current_decision`). A gate
that cannot decide is rolled back to a savepoint and the step waits; the tick goes on.
"""

from __future__ import annotations

import json

import psycopg

from pg.analysis import step10_data as D
from pg.analysis.input_gate import GateRequest, current_decision
from pg.core.errors import TivorError
from pg.core.log import get_logger
from pg.storage import get_bytes
from services.orchestrator.areas import AREAS
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.slices import MAX_SLICE_TOKENS, add_slice, token_estimate
from services.orchestrator.routes import tester_routes
from services.orchestrator.scope_step import file_list_text, problem_text

log = get_logger(__name__)

NO_MODEL = "No locked model yet: step 8 has not built one, so analysis cannot start."
COULD_NOT_RUN = "The checks before analysis could not run. They will run again on the next pass."
BLIND = dict(kind="analyse_blind", role_class="tester", prompt_id="analyse_blind", prompt_version="v1",
             schema_id="breadth", schema_version="v1", model_tier="judgment", priority=200)
ANALYSE = dict(kind="analyse", role_class="worker", prompt_id="analyse", prompt_version="v2",
               schema_id="analyst_tree", schema_version="v2", model_tier="judgment", priority=200)
CLIENT_DATA = ('<client_document kind="{kind}">', "</client_document>")     # W11: client text is data
OTHER_AI = {"claude": "chatgpt", "chatgpt": "claude"}
PERSON_CHECKS = frozenset({"S08", "S09", "A01", "A02", "A03", "A04", "A05"})   # failing checks a person settles


def blind_vendor(conn, job_id: str) -> str | None:
    """03 §6.6: on a cross-vendor job ("Also check with the other AI") the step-10 blind analyst runs on the other
    AI; otherwise None (the job's AI). The server never switches back by itself (the owner's 30-minute switch is a
    person's decision)."""
    row = conn.execute("SELECT ai_mode, ai_vendor::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None or row[0] != "cross_vendor":
        return None
    return OTHER_AI.get(row[1])


def _current_version(conn, job_id: str) -> int | None:
    row = conn.execute("""SELECT m.version FROM jobs j JOIN efm_versions m ON m.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return row[0] if row else None


# --- the slices (03 §6.4; 04 §12.2) -----------------------------------------------------------------------------

def _scope(job_id: str) -> dict:
    try:
        return json.loads(get_bytes(f"jobs/{job_id}/scope.json"))
    except (OSError, KeyError, ValueError):
        return {}


def problem_slice_text(conn, job_id: str) -> str:
    scope = _scope(job_id)
    sentence = scope.get("problem_sentence") or problem_text(conn, job_id)
    return "\n".join(['The problem, confirmed for this job (fixed; do not re-submit it):',
                      CLIENT_DATA[0].format(kind="problem"), sentence or "(no problem sentence recorded)",
                      CLIENT_DATA[1]])


def area_slice_text(conn, job_id: str, *, detail: bool) -> str:
    areas = D.confirmed_areas(conn, job_id)
    names = {a: (n, t) for a, n, t in AREAS}
    per_area = {a.get("area_id"): a for a in _scope(job_id).get("areas") or []}
    lines = ["Areas confirmed for this job (id | area | typical trigger):"]
    for a in areas or []:
        name, trigger = names.get(a, (a, ""))
        lines.append(f"{a} | {name} | {trigger}")
        if detail and a in per_area:
            lines.append(f"   can answer: {per_area[a].get('can_answer') or '-'}; "
                         f"cannot answer: {per_area[a].get('cannot_answer') or '-'}")
    if not areas:
        lines.append("(no area confirmed yet)")
    return "\n".join(lines)


def metric_catalogue_text(doc: dict, efm_version: int, *, with_not_measurable: bool,
                         names: dict[str, str] | None = None) -> str:
    """Figure ids of the admitted model that have a value, by period (never the values: figures come only through
    pg_verify). The analyst also gets the not-measurable list. With `names` (metric id -> registry display_name), each
    line also gives the name, the only label allowed beside the figure in the playbook (04 §14.4); the writer gets
    them (write_playbook@v4: "the registry display names for every metric")."""
    measurable: dict[str, list[str]] = {}
    missing: list[str] = []
    types: dict[str, str] = {}
    # only the model's own periods can be cited (pg.diagnose.locked_view.resolve refuses any other, e.g. a summary
    # period "ALL" a metric may carry); each figure shows its trust tag, which decides a finding's tag
    # (pg.analysis.submit._want_tag). 2026-11-19, J-2026-F221E9: the catalogue offered @ALL and no tags, and three
    # analyses were refused for CITE_UNRESOLVED and TAG_MISMATCH.
    periods = set(doc.get("periods") or [])
    for m in doc.get("metrics") or []:
        types[m["id"]] = m.get("type") or "-"
        if m["period"] not in periods:
            continue
        if m.get("status") == "not_measurable" or m.get("value") is None:
            missing.append(f"{m['id']}@{m['period']}")
        else:
            measurable.setdefault(m["id"], []).append(f"{m['period']} [{m.get('tag') or '?'}]")
    lines = [f"Metric catalogue of locked model version {efm_version} (metric id | type | "
             + ("name to print beside it | " if names is not None else "")
             + "periods with a figure [trust tag: V verified, D derived, A assumption]).",
             "Cite a figure as m:<metric_id>@<period_id> with one of the periods below (no other period, e.g. ALL); "
             "leaves as m:<metric_id>. Ask pg_verify for every value.",
             "A finding's tag follows its cited figures: ASSUMPTION if any is A, VERIFIED only if all are V, "
             "otherwise DERIVED; a finding resting only on what is missing (nr:, schema:) is VERIFIED.",
             f"Periods: {', '.join(doc.get('periods') or [])}"]
    lines += [f"{mid} | {types[mid]} | " + (f"{names.get(mid) or '-'} | " if names is not None else "")
              + ', '.join(ps) for mid, ps in sorted(measurable.items())]
    # 2026-11-30 (0-10 job run): step 10 requires a cash job with loan money moving to cite t:sources_uses@<period>
    # (AN-T01), but no input named the model's tables, so an analyst could learn the id only from a refusal
    tables = table_catalogue_lines(doc, periods)
    if tables:
        lines += ["", "Tables of the locked model (table id | periods with rows [trust tag of the rows, - when they "
                      "carry none]). Cite a table as t:<table_id>@<period_id> with one of its periods.",
                  "Start from two of them: t:sources_uses is the cash bridge (opening cash, money in by kind, money out "
                  "by kind, closing cash; pg_verify sources_uses {period_id}); t:change_breakdown is what moved each "
                  "headline figure, spending kind and money-in kind since the year before, biggest change first "
                  "(pg_verify change_breakdown {period_id}). Code checks that the biggest moves of the latest year "
                  "(up to 3 in spending, 3 in money in) are each named in your tree or a finding, or rejected in "
                  "notes.text as 'rejected: spend:<key>: <reason>' / 'rejected: money_in:<key>: <reason>'."] + tables
    if with_not_measurable:
        lines += ["", "Not measurable from these files (no figure; never a finding's only support). Each figure of "
                      "the confirmed areas missing for want of a file must be cited in 'what the data cannot show' "
                      "or rejected in notes.text as 'rejected: m:<metric_id>: <reason>'. A recommendation is strong "
                      "only with at least two confirmed proof items:"]
        lines += sorted(missing) or ["(none)"]
    return "\n".join(lines)


def main_period_line(conn, job_id: str, doc: dict) -> str:
    """The main period the step-10 checks measure levers in (locked_view.main_period: the latest full fiscal year),
    stated to the analyst. Before 2026-12-02 no input named it, so an analyst could learn it only from a refusal
    (J-2026-41D95A: records Aug 2024 to Jul 2026, FY26-27 only four months)."""
    from pg.analysis import step10_data as D
    from pg.diagnose.locked_view import LockedView

    info = D.client_info(conn, job_id)
    mp = LockedView(doc, country=info.country, fy_start_month=info.fy_start_month,
                    fy_week_end=info.fy_week_end).main_period()
    if mp is None:
        return ""
    return (f"Main period: {mp} (the latest full fiscal year in these records). Every lever's metric_ref is "
            f"<target_metric>@{mp}; a past_period target_ref names another fiscal year (not a quarter or month) of the "
            f"same metric.")


# Rules pg.analysis.submit checks that no other input stated; J-2026-41D95A (2026-12-02) lost one try to each.
SERVER_RULES = (
    "Rules the server checks on submit (each breach loses the try): "
    "(1) an option's effect_ref is m:<metric_id>@<period_id> or scenario:<id>, never a table (t:) or a finding; "
    "(2) no number words or digits in any text: never zero, one, two, three ... ninety, hundred, thousand, lakh, "
    "crore, half, halved, double, doubled, twice, thrice, triple, dozen, percent (write both, a pair, repeated, "
    "more than once, several); "
    "(3) when one finding compares a metric across periods, compare year with year and quarter with quarter, and "
    "every period you name has a partner of its own kind.")


def reading_questions_line(conn, job_id: str) -> str:
    """The step-9 questions a `reading:<question_id>` recommendation may name (submit.check_recommendations accepts
    only those). Before 2026-12-02 no input listed them, so analysts guessed ids ("Q-RP", "Q_RELATED_PURPOSE") and
    lost tries (J-2026-41D95A). Ids only: the question text can carry real names, which steps 9-13 never see."""
    forks = [r[0] for r in conn.execute("SELECT fork_key FROM questions WHERE job_id = %s AND kind = 'fork' "
                                        "ORDER BY ordinal", (job_id,)).fetchall()]
    if not forks:
        return ("Step-9 questions of this job: none. Every recommendation's subject is action:<action_id>; never "
                "reading:<id>. If two readings of the data remain, say so in the finding and lower its strength.")
    return ("Step-9 questions of this job (the only ids reading:<question_id> may name): " + ", ".join(forks))


def table_catalogue_lines(doc: dict, periods: set[str]) -> list[str]:
    """One line per model table with rows in at least one of the model's periods: `t:<id> | <period> [<tag>], …`.
    The tag is the one a finding citing those rows gets from them (pg.analysis.submit._want_tag): A if any row is an
    assumption, V if every row is verified, D otherwise, `-` when the rows carry no tag. Never the rows' values."""
    out = []
    for tid, by_period in sorted((doc.get("tables") or {}).items()):
        if not isinstance(by_period, dict):
            continue
        cells = []
        for pid in doc.get("periods") or []:
            rows = by_period.get(pid)
            if pid not in periods or not isinstance(rows, list) or not rows:
                continue
            tags = {r.get("tag") for r in rows if isinstance(r, dict) and r.get("tag") in ("V", "D", "A")}
            tag = "-" if not tags else "A" if "A" in tags else "V" if tags == {"V"} else "D"
            cells.append(f"{pid} [{tag}]")
        if cells:
            out.append(f"t:{tid} | {', '.join(cells)}")
    return out


def question_catalogue_text() -> str:
    lines = ["Analysis-question catalogue (registry/analysis_questions.yaml): leaf_ref aq:<id> | area | mandatory | "
             "question"]
    for q in D.analysis_questions().values():
        lines.append(f"aq:{q['id']} | {q['area']} | {'mandatory' if q.get('mandatory') else '-'} | {q['question']}")
    return "\n".join(lines)


def not_received_lines(nr: list[dict]) -> list[str]:
    """The files list's "Not received" line (also served to the step-12 writer, Task E1c)."""
    return (["Not received (cite as nr:<item_id> when the files cannot show something):"]
            + [f"nr:{i['item_id']} | {i['what']}" for i in nr] + (["(none)"] if not nr else []))


def files_slice_text(conn, job_id: str) -> str:
    return "\n".join([file_list_text(conn, job_id), ""] + not_received_lines(D.not_received(conn, job_id)))


def schema_text(schema: dict) -> str:
    """The record schema (record type: fields); also served to the step-12 writer (Task E1c)."""
    lines = ["Record schema of this job's records (record type: the fields at least one of its locked records fills; "
             "a field every record leaves empty is not listed). A field missing here is cited as "
             "schema:<record_type>.<field>; a field listed here is never 'missing'."]
    lines += [f"{t}: {', '.join(fields)}" for t, fields in schema.items()] or ["(no record type identified yet)"]
    return "\n".join(lines)


def record_schema_text(conn, job_id: str) -> str:
    return schema_text(D.record_schema(conn, job_id))


def fact_file_text(conn, client_id: str) -> str:
    rows = conn.execute("""SELECT fact_code, kind, subject FROM client_facts_current
                           WHERE client_id = %s AND status = 'active' ORDER BY fact_code""", (client_id,)).fetchall()
    lines = [CLIENT_DATA[0].format(kind="fact_file"), "Client facts on file (code | kind | subject):"]
    lines += [f"{code} | {kind} | {subject}" for code, kind, subject in rows] or ["none recorded"]
    return "\n".join(lines + [CLIENT_DATA[1]])


def must_answer_text(blind: dict) -> str:
    items = D.must_answer_items(blind)
    lines = ["Must-answer items from the blind analysis (04 §12.2 item 4). For each: make it a leaf of your tree, "
             "cite it in a finding, or reject it with a reason as a line in notes.text: "
             "'rejected: <leaf_ref>: <reason>'."]
    lines += [f"{i['leaf_ref']} | {i['why']}" for i in items] or ["(none)"]
    return "\n".join(lines)


SERVE_OVERHEAD_TOKENS = 400      # pg_task_inputs' JSON envelope and the <client_document …> fence around a slice


def served_tokens(text: str) -> int:
    """What a slice costs when pg_task_inputs sends it: the content travels as a JSON string, so every quote, line
    break and non-ASCII character is escaped (an indented JSON package grows by about a tenth), inside the fence.
    The raw length under-counted it: a claims package of 'under 20k' was served as about 22k tokens and refused as
    too long, with no page 2 (J-2026-F221E9 step 11 analyst reply, 2026-11-20)."""
    return token_estimate(json.dumps(text)) + SERVE_OVERHEAD_TOKENS


def _slices(conn, job_id: str, kind: str, route: str, text: str) -> list[str]:
    """One slice, or several when the text as served is over the slice limit (split on lines)."""
    if served_tokens(text) <= MAX_SLICE_TOKENS:
        return [add_slice(conn, job_id=job_id, kind=kind, route=route, content=text)]
    budget = (MAX_SLICE_TOKENS - SERVE_OVERHEAD_TOKENS) * 4          # escaped characters per slice
    out, chunk, size = [], [], 2
    for line in text.splitlines():
        cost = len(json.dumps(line)) - 2 + 2                        # the escaped line plus its escaped line break
        if chunk and size + cost > budget:
            out.append(add_slice(conn, job_id=job_id, kind=kind, route=route, content="\n".join(chunk)))
            chunk, size = [], 2
        chunk.append(line)
        size += cost
    if chunk:
        out.append(add_slice(conn, job_id=job_id, kind=kind, route=route, content="\n".join(chunk)))
    return out


def _admitted_doc(conn, job_id: str, efm_version: int) -> dict:
    """The model file of the version the gate just admitted in this tick (the same bytes, re-verified)."""
    from pg.analysis.input_gate import contract
    from pg.db.queries import analysis_input_gate as q

    rows = q.model_versions(conn, job_id, efm_version)
    if len(rows) != 1:
        raise TivorError("not_found", "VERSION_NOT_FOUND", f"Version {efm_version} does not exist for this job.",
                         "Wait for step 8.")
    from pg.analysis.input_gate.evidence import _read as read_model   # step 8's model is stored encrypted (S3)

    raw, error = read_model(rows[0]["r2_key"], conn, rows[0]["client_id"])
    if raw is None:
        raise TivorError("not_found", "MODEL_NOT_FOUND", f"The stored model file could not be read ({error}).",
                         "Step 8 must build a new version.")
    doc = contract.parse_strict(raw)
    if contract.model_sha256(doc) != bytes(rows[0]["sha256"]).hex():
        raise TivorError("changed", "MODEL_CHANGED", "The stored model no longer matches its locked fingerprint.",
                         "Step 8 must build a new version.")
    return doc


def retry_feedback(conn, job_id: str, efm_version: int) -> str | None:
    """What the last refused analysis of this version broke (code's own problem lines), for the next analyst. Before
    2026-12-09 a new try started blind and could repeat the same mistake."""
    row = conn.execute(
        """SELECT s.reasons FROM submissions s JOIN tasks t ON t.id = s.task_id
           WHERE t.job_id = %s AND t.kind = 'analyse' AND t.efm_version = %s AND s.verdict = 'rejected'
           ORDER BY s.received_at DESC LIMIT 1""", (job_id, efm_version)).fetchone()
    problems = [p for r in (row[0] if row else []) for p in ((r.get("details") or {}).get("problems") or [])]
    if not problems:
        return None
    return "\n".join(["The last analysis of this version was refused by code's checks. What it broke:",
                      *[f"- {p.get('code')}: {p.get('text')}" for p in problems[:30]],
                      "Write the whole analysis again with these fixed. The checks are the same."])


# --- the step ---------------------------------------------------------------------------------------------------

class AnalyseStep:
    key = "10"

    def blind_task(self, ctx: StepCtx, efm_version: int) -> dict:
        conn, job_id = ctx.conn, ctx.job["id"]
        doc = _admitted_doc(conn, job_id, efm_version)
        inputs = (_slices(conn, job_id, "problem", "blind", problem_slice_text(conn, job_id))
                  + _slices(conn, job_id, "area_list", "blind", area_slice_text(conn, job_id, detail=False))
                  + _slices(conn, job_id, "area_list", "blind",
                            metric_catalogue_text(doc, efm_version, with_not_measurable=False))
                  + _slices(conn, job_id, "area_list", "blind", question_catalogue_text()))
        return dict(BLIND, input_slice_ids=inputs, independence_group=f"{job_id}/analyse/v{efm_version}",
                    efm_version=efm_version, vendor_required=blind_vendor(conn, job_id), **tester_routes("10"))

    def analyse_task(self, ctx: StepCtx, efm_version: int, blind_task_id: str, blind: dict) -> dict:
        conn, job_id = ctx.conn, ctx.job["id"]
        doc = _admitted_doc(conn, job_id, efm_version)
        catalogue = metric_catalogue_text(doc, efm_version, with_not_measurable=True)
        main = main_period_line(conn, job_id, doc)
        main = "\n".join(x for x in (main, reading_questions_line(conn, job_id), SERVER_RULES) if x)
        inputs = (_slices(conn, job_id, "problem", "blind", problem_slice_text(conn, job_id))
                  + _slices(conn, job_id, "area_list", "blind", area_slice_text(conn, job_id, detail=True))
                  + _slices(conn, job_id, "verify_api", "verify_api", catalogue + ("\n" + main if main else ""))
                  + _slices(conn, job_id, "fact_sheet", "fact_sheet", question_catalogue_text())
                  + _slices(conn, job_id, "file_list", "blind", files_slice_text(conn, job_id))
                  + _slices(conn, job_id, "fact_sheet", "fact_sheet", record_schema_text(conn, job_id))
                  + _slices(conn, job_id, "fact_sheet", "fact_sheet", fact_file_text(conn, ctx.job["client_id"]))
                  + _slices(conn, job_id, "fact_sheet", "fact_sheet", must_answer_text(blind)))
        feedback = retry_feedback(conn, job_id, efm_version)
        if feedback:                                  # a retry is told what the last analysis was refused for
            inputs += _slices(conn, job_id, "fact_sheet", "fact_sheet", feedback)
        return dict(ANALYSE, input_slice_ids=inputs, independence_group=f"{job_id}/analyse/v{efm_version}",
                    differ_session_from=[blind_task_id], prefer_other_person_from=[blind_task_id],
                    efm_version=efm_version)

    def analysis_tasks(self, ctx: StepCtx, efm_version: int) -> list[dict]:
        """The next analysis work for the admitted version, or [] while some is open or none is due: the blind
        analysis first; the analyst once the blind analysis of the same version is accepted."""
        conn, job_id = ctx.conn, ctx.job["id"]
        tasks = D.step10_tasks(conn, job_id, efm_version)
        if any(t.status in ("queued", "claimed") for t in tasks):
            return []
        if any(t.kind == "analyse" and t.accepted for t in tasks):
            return []
        blind = D.accepted_blind(conn, job_id, efm_version)
        if blind is None:
            return [self.blind_task(ctx, efm_version)]
        this_try = {t["id"] for t in ctx.tasks}
        if any(t.kind == "analyse" and t.id in this_try for t in tasks):
            return []
        return [self.analyse_task(ctx, efm_version, *blind)]

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        """Work is offered only when the gate passes now, on the current version; post_task then decides again for
        that exact version and records it. The look here takes no gate lock: post_task may decide on a connection
        of its own (when this tick has not written the audit log yet), which must not wait for this one."""
        version = self._admitted_version(ctx)
        if version is None:
            return []
        try:
            with ctx.conn.transaction():             # a savepoint: half-built inputs never stay behind
                return self.analysis_tasks(ctx, version)
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 10 could not prepare the analysis work",
                      extra={"job_id": ctx.job["id"], "efm_version": version, "error": type(exc).__name__})
            return []

    def followups(self, ctx: StepCtx) -> list[dict]:
        """Called by the engine when none of this try's work is open: the analyst after the blind analysis, or the
        blind analysis again when a new locked version replaced the one the earlier work used."""
        return self.make_tasks(ctx)

    def gate(self, ctx: StepCtx) -> GateResult:
        version, decision, problem = self._decide(ctx)
        if decision is None:
            return GateResult.blocked(problem)
        if decision.status == "REVIEW":
            return GateResult.waiting_person(decision.next_step)
        if decision.status != "PASS":
            return self._person_can_settle(ctx, version, decision) or GateResult.blocked(decision.next_step)
        tasks = D.step10_tasks(ctx.conn, ctx.job["id"], version)
        done = [t for t in tasks if t.kind == "analyse" and t.accepted]
        blind = [t for t in tasks if t.kind == "analyse_blind" and t.accepted]
        if done:
            recheck = self._recheck_gate(ctx)          # quarterly re-check jobs only (change request 2026-11-22 A-6)
            if recheck is not None and recheck.status != "passed":
                if recheck.status == "waiting_person":
                    return GateResult.waiting_person(recheck.note)
                return GateResult.bug(recheck.checks)  # N8: the exact problem goes to a person, never retried
            return GateResult.passed((recheck.checks if recheck else []) + [
                {"check_id": "analysis_input_gate", "pass": True, "note": f"version {version} admitted"},
                {"check_id": "blind_analysis_accepted", "pass": True, "evidence_key": f"tasks/{blind[-1].id}",
                 "note": "the blind breadth pass of the same version passed its code checks"} if blind else
                {"check_id": "blind_analysis_accepted", "pass": True, "note": "not needed by this analysis"},
                {"check_id": "analysis_accepted", "pass": True, "evidence_key": f"tasks/{done[-1].id}",
                 "note": "every step-10 code check passed (pg.analysis.submit)"},
            ])
        if not blind:
            return GateResult.blocked(f"Waiting for the blind analysis of version {version}.")
        return GateResult.blocked(f"Waiting for the analysis of version {version}.")

    @staticmethod
    def _recheck_gate(ctx: StepCtx):
        """Gate G10's quarterly checks XF-6, H-2, H-3, H-4, H-5 (pg.rediagnosis.run), in a savepoint so a failed
        comparison leaves no half-written rows. None for a job that re-checks nothing."""
        from pg.rediagnosis.run import compare_jobs

        with ctx.conn.transaction():
            return compare_jobs(ctx.conn, ctx.job["id"])

    @staticmethod
    def _person_can_settle(ctx: StepCtx, version: int, decision) -> GateResult | None:
        """A FAIL whose failing critical checks are all a person's to settle waits for that person, not for code:
        the release (A01-A05, and S08's figure names with no approved registry: a Reviewer who is not the job owner,
        on the job page's release card) and required figures with no
        value (S09: step 10 asks the step-8 questions, hold / send back / go ahead, for a model recorded before step 8
        asked them; 2026-11-20). Anything else stays blocked. A person's "send back" fails the try (04 §2.4)."""
        failing = {c.check_id: c for c in decision.checks if c.severity == "critical" and c.status != "pass"
                   and c.status != "not_applicable"}
        if not failing or not set(failing) <= PERSON_CHECKS:
            return None
        notes = []
        s09 = failing.get("S09")
        if s09 is not None:
            if s09.reason_code != "REQUIRED_FIGURE_MISSING":
                return None
            from pg.analysis.input_gate.evidence import load_evidence
            from services.orchestrator.steps78 import list_gone_ahead, required_decision
            with ctx.conn.transaction():
                ev = load_evidence(ctx.conn, GateRequest(ctx.job["id"], version))
            if ev.model_raw is None:
                return None
            doc = json.loads(ev.model_raw)
            state, note, items = required_decision(ctx.conn, ctx.job["id"], ctx.job["client_id"], doc)
            if state == "send_back":
                return GateResult.failed([{"check_id": "required_figures", "pass": False, "note": note}])
            if state == "pass" and items:
                from pg.efm.verify import job_dir_of
                list_gone_ahead(job_dir_of(ctx.conn, ctx.job["id"]), items)
            notes.append(note if state == "waiting" else "the required figures are settled; checking again")
        if "S08" in failing and failing["S08"].reason_code != "METRIC_REGISTRY_UNAVAILABLE":
            return None
        if "A01" in failing or "S08" in failing:
            notes.append("a Reviewer or Admin who is not the job owner releases the checked numbers on the job page"
                         + (" (which also confirms the figure names)" if "S08" in failing else ""))
        return GateResult.waiting_person("; ".join(notes) or decision.next_step)

    @staticmethod
    def _admitted_version(ctx: StepCtx) -> int | None:
        """The current locked version when the analysis input gate would pass it now (read only, nothing recorded,
        no lock), else None."""
        from pg.analysis.input_gate import evaluate
        from pg.analysis.input_gate.evidence import load_evidence

        version = _current_version(ctx.conn, ctx.job["id"])
        if version is None:
            return None
        try:
            with ctx.conn.transaction():
                decision = evaluate(load_evidence(ctx.conn, GateRequest(ctx.job["id"], version)))
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 10 could not ask the analysis input gate",
                      extra={"job_id": ctx.job["id"], "efm_version": version, "error": type(exc).__name__})
            return None
        return version if decision.admitted else None

    @staticmethod
    def _decide(ctx: StepCtx):
        """(version, decision, problem): the gate's current decision on the job's current locked model version."""
        job_id = ctx.job["id"]
        version = _current_version(ctx.conn, job_id)
        if version is None:
            return None, None, NO_MODEL
        try:
            with ctx.conn.transaction():             # a savepoint: a failure here leaves the tick usable
                return version, current_decision(ctx.conn, GateRequest(job_id, version)), None
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 10 could not ask the analysis input gate",
                      extra={"job_id": job_id, "efm_version": version, "error": type(exc).__name__})
            return version, None, COULD_NOT_RUN
