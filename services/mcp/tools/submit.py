"""Submit tools (03 §8.7): #61 pg_submit_scope (scoping.v1), #62 pg_submit_recipe (recipe.v1),
#64 pg_submit_test_findings (test_findings.v1), #71 pg_submit_email_draft (correspondence.v1, step 0 and 15),
#91 pg_submit_intake_check (intake_check.v1, step 1).

Each one runs the shared pipeline in services/mcp/submit.py. Its input schema, as the model sees it, is the
contract of 04 §6.7 (schemas/ai/) plus task_id and session_id; 04 §6.7 wins over the catalogue's shorter
argument list (CLAUDE.md §9.2 item 96).
"""

from __future__ import annotations

from typing import Any, TypedDict

from pg.core.errors import TivorError
from pg.recipes import with_extensions
from pg.recipes.grammar import check_recipe
from pg.schemas import bundled
from services.mcp.server import mcp
from services.mcp.submit import SubmitSpec, submit

TASK_ARGS = {
    "task_id": {"type": "string", "description": "The task you hold (from pg_task_claim)."},
    "session_id": {"type": "string", "description": "Your work session (ws_…, from pg_session_start)."},
}


class Submitted(TypedDict):
    submission_id: str
    task_id: str
    attempt: int
    verdict: str
    flags: list[str]
    next: str


def _input_schema(schema_name: str) -> dict[str, Any]:
    contract = bundled(schema_name)
    schema = {"type": "object", "additionalProperties": False,
              "properties": TASK_ARGS | contract["properties"],
              "required": ["task_id", "session_id", *contract["required"]]}
    if "$defs" in contract:
        schema["$defs"] = contract["$defs"]
    return schema


def _payload(**fields: Any) -> dict[str, Any]:
    return {k: v for k, v in fields.items() if v is not None}


# --- #61 pg_submit_scope ----------------------------------------------------------------------------------

def _scope_checks(payload: dict, task: dict) -> list[str]:
    from pg.scope import leading_phrases

    ids = [a["area_id"] for a in payload["areas"]]
    out = [f"areas: area {i} is listed more than once" for i in sorted({i for i in ids if ids.count(i) > 1})]
    # the step 2 gate's two checks, asked here so the same session fixes them (one free re-ask), not a new try
    out += [f"areas: {a['area_id']} can_answer must be one non-empty line (it is the reason shown to the person)"
            for a in payload["areas"] if not a["can_answer"].strip() or "\n" in a["can_answer"] or "\r" in a["can_answer"]]
    hits = leading_phrases(payload["problem_sentence"]) if task.get("kind") == "scope" else []
    if hits:
        out.append(f"problem_sentence: carries a desired answer ({', '.join(hits)}); restate it neutrally")
    return out


SCOPE = SubmitSpec(tool="pg_submit_scope", schema="ai/scoping.v1", checks=_scope_checks, prose_fields=())


@mcp.catalog_tool
def pg_submit_scope(task_id: str, session_id: str, problem_sentence: Any = None, areas: Any = None,
                    documents_that_would_help: Any = None, basis: Any = None, model_self_report: Any = None,
                    canaries_seen: Any = None, notes: Any = None) -> Submitted:
    payload = _payload(problem_sentence=problem_sentence, areas=areas,
                       documents_that_would_help=documents_that_would_help, basis=basis,
                       model_self_report=model_self_report, canaries_seen=canaries_seen, notes=notes)
    return submit(task_id, session_id, payload, SCOPE)


# --- #62 pg_submit_recipe ---------------------------------------------------------------------------------

HANDIN_TIE_OUT_MAX_BYTES = 5_000_000   # larger files: the tie-out runs only in the step's end check, as before


def _reader_b_check(conn, file_id: str, recipe: dict) -> dict:
    """Step 4: reader B's plan run on engine B, then the layer-(a) checks on B's own reading (step 5 runs the same
    on B). Uses nothing of reader A, so B stays independent."""
    from pg.checks import layer_a
    from services.orchestrator.reading import reading_b, source

    try:
        inv, ext = reading_b(source(conn, file_id), recipe)
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        return {"passed": False, "checks": [{"check_id": "plan_runs", "pass": False, "note": f"the plan could not be run: {err!r}"}]}
    if ext["status"] != "extracted" or not (ext["records"] or ext["controls"]):
        why = "; ".join(f["detail"] for f in ext["flags"][:3] if f.get("detail")) or "no records read"
        return {"passed": False, "checks": [{"check_id": "extracted", "pass": False, "note": why}]}
    res = layer_a.run(ext, inv)
    failed = [c for c in res["checks"] if c["passed"] is False]
    from services.orchestrator.reading import _short
    # what failed, as reader A's tie-out gives it: a check's name alone ("Flags and controls") left reader B
    # rewriting blind and repeating the same mistake until its tries ran out (J-2026-844864)
    return {"passed": not failed, "checks": [{"check_id": c["check_id"], "pass": False,
                                              "note": f"{c['name']}: {_short(c['evidence'])}"} for c in failed],
            "diagnosis": layer_a.diagnose(res, ext, inv) if failed else []}


def _recipe_tie_out(conn, ctx) -> dict:
    """The plan run on the file at hand-in, the same run the step's end check makes (step 3: reader A's tie-out;
    step 4: reader B on engine B), so a plan that does not read the file gets one free re-ask in the same session
    with what failed, instead of a whole new try. The end checks still run."""
    from pg.db.questions import is_uuid
    from services.orchestrator.reading import tie_out

    if ctx.task.get("kind") not in ("recipe", "read_b") or not is_uuid(ctx.task.get("file_id") or ""):
        return {}
    size = conn.execute("SELECT size_bytes FROM files WHERE id = %s::uuid", (ctx.task["file_id"],)).fetchone()
    if size is None or size[0] > HANDIN_TIE_OUT_MAX_BYTES:
        return {}                                          # a part-file tie-out would fail its totals falsely
    # the plan as the step's end check runs it (queue.results.accepted_payload): with its recipe_extensions (date
    # formats, derived columns, wide tables). Without them a plan that needs them was refused at hand-in although it
    # reads the file (J-2026-844864: "Mon YYYY" dates, statement from basis, wide explode).
    recipe = ctx.payload["recipe"]
    if isinstance(recipe, dict) and ctx.payload.get("recipe_extensions"):
        recipe = with_extensions(recipe, ctx.payload["recipe_extensions"])
    try:
        run = tie_out if ctx.task["kind"] == "recipe" else _reader_b_check
        tie = run(conn, ctx.task["file_id"], recipe)
    except FileNotFoundError:
        return {}                                          # the end check reports the missing file
    if tie["passed"]:
        return {}
    details = {"reaskable": True,
               "failed": [{"check_id": c["check_id"], "note": c.get("note")} for c in tie["checks"] if not c.get("pass")]}
    for k in ("diagnosis", "problem_rows", "first_rows"):
        if tie.get(k):
            details[k] = tie[k]
    raise TivorError("invalid", "SCHEMA", "The plan was run on the file and did not tie out.",
                     "Fix the plan using what failed (details), then submit once more.", details=details)


RECIPE = SubmitSpec(tool="pg_submit_recipe", schema="ai/recipe.v1",
                    checks=lambda payload, task: check_recipe(with_extensions(payload["recipe"], payload.get("recipe_extensions"))),
                    prose_fields=(), handler=_recipe_tie_out)


@mcp.catalog_tool
def pg_submit_recipe(task_id: str, session_id: str, recipe: Any = None, basis: Any = None,
                     model_self_report: Any = None, canaries_seen: Any = None, notes: Any = None,
                     recipe_extensions: Any = None) -> Submitted:
    payload = _payload(recipe=recipe, recipe_extensions=recipe_extensions, basis=basis, model_self_report=model_self_report,
                       canaries_seen=canaries_seen, notes=notes)
    return submit(task_id, session_id, payload, RECIPE)


# --- #64 pg_submit_test_findings --------------------------------------------------------------------------

# 04 §6.7 "Checklist keys per tester kind": the fixed checklist of each kind, every item answered.
CHECKLIST_KEYS: dict[str, tuple[str, ...]] = {
    "extraction_test": ("dates", "scale", "direction", "fake_records", "missing_records", "swaps", "text",
                        "values_verified"),
    "recipe_test": ("date_format", "sign", "scale", "totals", "informational_tables", "not_records", "coverage"),
    "checklist_test": ("covered", "two_formats", "no_figures", "not_misleading"),
    "freeze_test": ("all_20_found", "values_match"),
    "label_test": ("sample_correct", "sensitive_classes"),
    "questions_test": ("neutral", "both_effects", "real_choices", "plain_words", "rec_follows_evidence",
                       "rec_strongest", "rec_counter_evidence", "rec_options_neutral"),
    "write_test": ("every_sentence_backed", "caveats_kept", "assumptions_labelled", "actions_complete",
                   "rec_follows_evidence", "rec_strongest", "rec_counter_evidence", "rec_options_neutral"),
    # brief write_test@v2 (prompts/SCHEMAS-2026-10-02b.md §11.3): a checklist is chosen per brief version
    "write_test@v2": ("every_sentence_backed", "caveats_kept", "assumptions_labelled", "actions_complete",
                      "rec_follows_evidence", "rec_strongest", "rec_counter_evidence", "rec_options_neutral",
                      "absence_claims_checked", "open_readings_contained", "no_assumption_in_headline",
                      "periods_comparable", "against_and_change_shown", "never_break_rules_strong", "no_internal_ids",
                      "only_passed_solutions", "no_selling_outside_s12", "s12_story_order"),
    "final_visual_test": ("same_values", "wording"),
    # sub-step 8a (spec C7 #29 §3.2; approved 2026-10-22)
    "match_test": ("records_say_so", "deductions_real", "not_customer_money", "no_simpler_reading",
                   "rec_follows_evidence", "rec_strongest", "rec_counter_evidence", "rec_options_neutral"),
    "ship_test": ("matches_approved", "logged_out_blocked"),
    "radar_test": ("not_already_asked", "has_number", "proof_supports", "why_it_matters", "next_step_clear",
                   "forecast_labelled", "cap_and_strongest", "plain_words", "no_selling"),
    "solution_test": ("story_order", "not_abrupt", "proof_per_claim", "registered_formulas", "sourced_assumptions",
                      "fair_note", "no_hype", "staff_wording", "honest_without_software", "rec_follows_evidence",
                      "rec_strongest", "rec_counter_evidence", "rec_options_neutral"),
    "dashboard_test": ("answers_question", "panel_at_top", "hero_first", "order_follows_tree", "chips_backed",
                       "findings_match_charts", "plain_words", "no_selling_outside_block7", "tags_and_projections",
                       "phone_readable"),
}


def _findings_checks(payload: dict, task: dict) -> list[str]:
    keys = CHECKLIST_KEYS.get(f"{task['kind']}@{task.get('prompt_version')}") or CHECKLIST_KEYS.get(task["kind"])
    if keys is None:
        return [f"(top level): {task['kind']} work is not submitted with pg_submit_test_findings"]
    problems = []
    missing = [k for k in keys if k not in payload["checklist"]]
    extra = [k for k in payload["checklist"] if k not in keys]
    if missing:
        problems.append(f"checklist: answer every item; missing {', '.join(missing)}")
    if extra:
        problems.append(f"checklist: not items of this checklist: {', '.join(extra)}")
    if task["kind"] == "extraction_test" and not payload["verifications"]:
        problems.append("verifications: one entry per value served in the batch is required")
    if task["kind"] != "extraction_test" and payload["verifications"]:
        problems.append("verifications: must be [] for this kind of check")
    ids = [f["finding_id"] for f in payload["findings"]]
    if len(ids) != len(set(ids)):
        problems.append("findings: each finding_id once")
    if task["kind"] == "label_test":                 # a rule's form is its shape: one free re-ask (04 §2.6)
        from pg.labels.tasks import _RULE, rule_test
        problems += [f"{f['finding_id']}: rule must read: description contains '<text>' => <category key>"
                     for f in payload["findings"] if f.get("rule") and not _RULE.match(rule_test(f) or "")]
    return problems


# The step owners' checks per tester kind (harshan, 2026-10-21): a kind listed here runs its owner's handler after
# the shared checks; every other kind is unchanged (no owner handler).
FINDINGS_OWNERS: dict[str, tuple[str, str]] = {
    "label_test": ("pg.labels.submit", "handle_label_test"),     # step 7: records in the sample, rule form (04 §9)
}


def _findings_owner(conn, ctx):
    owner = FINDINGS_OWNERS.get(ctx.task["kind"])
    if owner is None:
        return None
    import importlib

    from services.orchestrator import hooks

    override = hooks.OVERRIDES.get(f"handler:pg_submit_test_findings:{ctx.task['kind']}")   # tests only
    handler = override or getattr(importlib.import_module(owner[0]), owner[1])
    return handler(conn, ctx)


# Findings quote printed values and page refs on purpose: not client prose, so no numeral scan (04 §14.3).
FINDINGS = SubmitSpec(tool="pg_submit_test_findings", schema="ai/test_findings.v1", checks=_findings_checks,
                      prose_fields=(), handler=_findings_owner)


@mcp.catalog_tool
def pg_submit_test_findings(task_id: str, session_id: str, checklist: Any = None, findings: Any = None,
                            verifications: Any = None, verdict: Any = None, basis: Any = None,
                            model_self_report: Any = None, canaries_seen: Any = None, notes: Any = None) -> Submitted:
    payload = _payload(checklist=checklist, findings=findings, verifications=verifications, verdict=verdict,
                       basis=basis, model_self_report=model_self_report, canaries_seen=canaries_seen, notes=notes)
    return submit(task_id, session_id, payload, FINDINGS)


mcp.advertise_input("pg_submit_scope", _input_schema("ai/scoping.v1"))
mcp.advertise_input("pg_submit_test_findings", _input_schema("ai/test_findings.v1"))
mcp.advertise_input("pg_submit_recipe", _input_schema("ai/recipe.v1"))


# --- #91 pg_submit_intake_check (step 1 tester; intake_check.v1) ------------------------------------------------

def _intake_checks(payload: dict, task: dict) -> list[str]:
    if task.get("file_id") and payload["file_id"] != task["file_id"]:
        return ["file_id: this task is about another file"]
    return []


def _account_text(value: Any) -> Any:
    """The last characters of an account are text, even when all digits: a chat app may send them as a number."""
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


INTAKE_CHECK = SubmitSpec(tool="pg_submit_intake_check", schema="ai/intake_check.v1", checks=_intake_checks,
                          prose_fields=())


def account_text(value: Any) -> Any:
    """The account's last 4 characters as text. A chat client may send "4417" as the JSON number 4417 (or keep the
    quote marks it was told to add); both are the same 4 characters, so they are put back. Anything else is left
    as sent, for the schema to refuse."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 9999:
        return f"{value:04d}"                          # the last 4 are always 4 characters: 417 was "0417"
    if isinstance(value, str) and len(value) == 6 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


@mcp.catalog_tool
def pg_submit_intake_check(task_id: str, session_id: str, file_id: Any = None, kind_seen: Any = None,
                           entity_seen: Any = None, account_seen: Any = None, period_seen: Any = None,
                           currency_seen: Any = None, units_seen: Any = None, locator: Any = None, basis: Any = None,
                           model_self_report: Any = None, canaries_seen: Any = None, notes: Any = None) -> Submitted:
    payload = _payload(file_id=file_id, kind_seen=kind_seen, entity_seen=entity_seen,
                       account_seen=account_text(account_seen),
                       period_seen=period_seen, currency_seen=currency_seen, units_seen=units_seen, locator=locator,
                       basis=basis, model_self_report=model_self_report, canaries_seen=canaries_seen, notes=notes)
    return submit(task_id, session_id, payload, INTAKE_CHECK)


# Publish the real field types (every field is text, CLAUDE.md N3 / item 97). Without this the tool showed loose
# fields, and Claude Code sent a digit-only account ending such as 4417 as a JSON number, which the contract refuses.
mcp.advertise_input("pg_submit_intake_check", _input_schema("ai/intake_check.v1"))


# --- #71 pg_submit_email_draft (checklist_email at step 0, ship_email at step 15; correspondence.v1) --------------
# 04 §6.7 names the fields (subject, body, per_system_lines); it wins over the catalogue's shorter "text"
# (CLAUDE.md §9.2 item 96). The email is stored as a draft; nothing is ever sent by the server.

def _email_checks(payload: dict, task: dict) -> list[str]:
    from pg.checklist.build import BEST, RECORDS

    problems = []
    if task.get("kind") == "checklist_email":
        for block in (BEST, RECORDS):
            if payload["body"].count(block) != 1:
                problems.append(f"body: put {block} in the email exactly once, unchanged")
        ids = [x["system_id"] for x in payload["per_system_lines"]]
        problems += [f"per_system_lines: source {i} is listed more than once" for i in sorted({i for i in ids
                                                                                               if ids.count(i) > 1})]
    elif task.get("kind") == "ship_email":
        # step 15's own checks at hand-in (2026-12-09), so the same session fixes them: a failing draft at the gate
        # rolls the publication back and goes to a person. Client figures are still checked at the gate.
        from services.orchestrator.ship_step import email_problems
        problems += email_problems(payload, set())
    elif payload["per_system_lines"]:
        problems.append("per_system_lines: leave this empty for a delivery email")
    return problems


EMAIL_DRAFT = SubmitSpec(tool="pg_submit_email_draft", schema="ai/correspondence.v1", checks=_email_checks)


@mcp.catalog_tool
def pg_submit_email_draft(task_id: str, session_id: str, subject: Any = None, body: Any = None,
                          per_system_lines: Any = None, basis: Any = None, model_self_report: Any = None,
                          canaries_seen: Any = None, notes: Any = None) -> Submitted:
    payload = _payload(subject=subject, body=body, per_system_lines=per_system_lines, basis=basis,
                       model_self_report=model_self_report, canaries_seen=canaries_seen, notes=notes)
    return submit(task_id, session_id, payload, EMAIL_DRAFT)


mcp.advertise_input("pg_submit_email_draft", _input_schema("ai/correspondence.v1"))   # same reason as intake_check
