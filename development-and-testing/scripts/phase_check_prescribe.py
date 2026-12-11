"""Phase acceptance check, Kamalam's version from Integrate-I2 (CLAUDE.md §4.3 item 1; 06 §19.1; §9.2 item 68).

Kept beside development-and-testing/scripts/phase_check.py (Harshan's, which `make phase-check` and
`python app.py phase-check` run) since the 2026-10-28 merge, until the owner picks one. Run this one directly:

    python development-and-testing/scripts/phase_check_prescribe.py 3
    python development-and-testing/scripts/phase_check_prescribe.py prescribe

Runs the AT-n.m acceptance tests of 08-BUILD-PLAN.md for phase n (each AT is mapped to the test nodes that prove
it), reads attended evidence files, prints PASS / FAIL / BLOCKED per AT with counts, and writes
build/reports/phase-<n>-check.md. Exit code 0 only when every AT passes.

Rules:
- an AT passes only when every mapped test ran and passed (xfail is not a failure; a mapped test that cannot be
  found, errors, fails or is skipped without any passing test fails the AT); skips are listed with their reasons;
- an attended AT (§9.2 item 68) passes only through development-and-testing/test-results/attended/<AT>.json with every required field and
  result "pass"; *.local.json files are recorded but never count; no file -> BLOCKED: attended run not done;
- a command check (for example the rule checks) passes on exit code 0; a missing tool -> BLOCKED.

Only the AT-n.m tests are mapped here. The other phase exit IDs of 06 §19 (S-*, L-*, W-* ...) are not mapped yet;
the report says so.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ATTENDED_DIR = REPO / "development-and-testing" / "test-results" / "attended"
ATTENDED_FIELDS = ("who", "ai_vendor", "model_self_report", "date", "job_code", "audit_export_sha256", "result",
                   "notes")


@dataclass
class AT:
    id: str
    title: str
    tests: list[str] = field(default_factory=list)            # pytest node ids, files or folders
    commands: list[list[str]] = field(default_factory=list)   # extra checks run as processes (exit 0 = pass)
    attended: bool = False


Q = "development-and-testing/tests/mcp/test_queue.py::"
S = "development-and-testing/tests/mcp/test_submit.py::"
G3 = "development-and-testing/tests/gates/test_phase3.py::"

PHASES: dict[int, list[AT]] = {
    # build/reports/phase-2.md (Acceptance tests table)
    2: [
        AT("AT-2.1", "row-level security: another client's rows do not exist; refusal logged", ["development-and-testing/tests/security/rls"]),
        AT("AT-2.2", "password + 6-digit code; 5 wrong codes lock 15 min; 30 min idle expiry", ["development-and-testing/tests/security/auth"]),
        AT("AT-2.3", "files encrypted at rest; key shred makes them unreadable", ["development-and-testing/tests/security/crypto"]),
        AT("AT-2.4", "the audit verify script names a tampered row", ["development-and-testing/tests/security/audit"]),
        AT("AT-2.5", "UI bar: no colour, no sideways scroll, no banned words, one main button", ["development-and-testing/tests/ui"],
           commands=[["pnpm", "--filter", "@tivor/web", "test"]]),
        AT("AT-2.6", "reviewer is not the owner; analysts never approve", ["development-and-testing/tests/api"]),
        AT("AT-2.7", "pre-flight refusals in plain words", ["development-and-testing/tests/api"]),
        AT("AT-2.8", "no real data (rule checks; the keyed content scan needs REAL_DATA_SCAN_KEY)",
           ["development-and-testing/tests/tools/test_check_rules.py"], commands=[["python", "development-and-testing/scripts/check_rules.py"]]),
        AT("AT-2.9", "actions registry, 422 on unknown fields, idempotency, files-complete audit row", ["development-and-testing/tests/api"]),
        AT("AT-2.10", "every data type offered; two-versions sentence; scans stored with 'Can't read scans yet'",
           ["development-and-testing/tests/api", "development-and-testing/tests/security/crypto", "development-and-testing/tests/ui"]),
    ],
    # 08 Phase 3 acceptance tests; existing tests from PROGRESS KM-03..KM-18 plus development-and-testing/tests/gates/test_phase3.py
    3: [
        AT("AT-3.1", "unregistered OAuth client -> 401; wrong audience -> 401 (RT-7, RT-8)",
           ["development-and-testing/tests/mcp/test_auth.py::test_ai02_no_token_is_401_with_resource_metadata",
            "development-and-testing/tests/mcp/test_auth.py::test_ai03_bad_tokens_are_refused_and_audited"]),
        AT("AT-3.2", "a non-member cannot list or claim the client's tasks (RT-5); slices outside the lease refused "
                     "and logged (RT-6)",
           [G3 + "test_at_3_2_a_non_member_cannot_list_or_claim_the_clients_tasks",
            "development-and-testing/tests/mcp/test_brief_inputs.py::test_slice_outside_the_lease_is_refused_and_logged",
            "development-and-testing/tests/mcp/test_brief_inputs.py::test_inputs_refused_without_the_lease",
            "development-and-testing/tests/mcp/test_pack_and_tools.py::test_job_get_for_a_client_you_cannot_see_is_refused"]),
        AT("AT-3.3", "recipe A's session cannot claim reader B; reader B's session cannot claim the tester (RT-2)",
           [G3 + "test_at_3_3_writer_reader_and_tester_sessions_stay_apart",
            Q + "test_same_session_is_refused_fresh_session_is_accepted"]),
        AT("AT-3.4", "no presence in 15 minutes, or outside working hours -> REFUSED_PRESENCE (RT-12)",
           [Q + "test_stale_presence_is_refused", Q + "test_outside_working_hours_is_refused"]),
        AT("AT-3.5", "lease expiry re-queues; a duplicate submit has no double effect (RT-13)",
           [Q + "test_expired_lease_requeues_and_heartbeat_says_expired", Q + "test_heartbeat_extends_and_release_requeues",
            S + "test_duplicate_submit_returns_the_first_result",
            S + "test_duplicate_of_a_rejected_submit_returns_the_same_refusal",
            S + "test_late_submit_is_refused_and_the_task_goes_back"]),
        AT("AT-3.6", "no approve / sign-off / ship / delete / send / fetch / connector tool (RT-4)",
           ["development-and-testing/tests/mcp/test_pack_and_tools.py::test_no_forbidden_tool_for_any_role",
            "development-and-testing/tests/mcp/test_intents.py::test_model_call_to_a_commit_tool_is_refused",
            "development-and-testing/tests/mcp/test_intents.py::test_commit_tools_are_marked_app_only"]),
        AT("AT-3.7", "mcp-contract fails a renamed tool; every tool < 60 s and <= 20k tokens on the largest "
                     "synthetic file",
           ["development-and-testing/tests/mcp/test_contract_lock.py",
            G3 + "test_at_3_7_every_tool_answers_in_time_and_size_on_the_largest_file"]),
        AT("AT-3.8", "attended: a real AI on staging claims, reads and submits a synthetic task; REFUSED_PLAN on a "
                     "real client", attended=True),
        AT("AT-3.9", "a subagent without pg_session_start or with the reader's session cannot claim the tester; a "
                     "reader canary refuses the submission",
           [G3 + "test_at_3_9_skipped_or_reused_sessions_and_seen_canaries_are_refused",
            Q + "test_unknown_session_is_refused",
            S + "test_reporting_a_related_sessions_canary_is_refused"]),
    ],
}


R, SO, BC = "development-and-testing/tests/prescribe/test_radar.py::", "development-and-testing/tests/prescribe/test_solutions.py::", "development-and-testing/tests/prescribe/test_build_check.py::"
FS, FE = "development-and-testing/tests/prescribe/test_forecast_step.py::", "development-and-testing/tests/prescribe/test_forecast_engine.py::"
RC, HO = "development-and-testing/tests/prescribe/test_recommend.py::", "development-and-testing/tests/prescribe/test_handoff.py::"
SIGNOFF_PRESCRIBE = "development-and-testing/tests/mcp/test_signoff.py::test_the_list_carries_the_prescribe_groups"

# Named maps for spec test IDs that 06 §19.1 / 08 do not yet place in a numbered phase (CLAUDE.md §9.2 item 76).
# "prescribe" = step 10's sub-steps 10a / 10b / 10c and the recommendation engine (04 step 10a-10c, 04 §6.8).
NAMED: dict[str, list[AT]] = {
    "prescribe": [
        AT("P10a-1", "a candidate the issue tree already covers is not served to radar",
           [R + "test_p10a_1_asked_about_candidate_is_suppressed_never_served",
            R + "test_p10a_1_candidates_exclude_what_the_issue_tree_covers"]),
        AT("P10a-2", "an item whose proof code cannot confirm is refused (EVIDENCE_UNCONFIRMED)",
           [R + "test_p10a_2_an_item_whose_proof_code_cannot_confirm_is_refused"]),
        AT("P10a-3", "a fourth item with max_items = 3 fails the cap", [R + "test_p10a_3_a_fourth_item_fails_the_cap"]),
        AT("P10a-4", "a forecast item without the word forecast fails",
           [R + "test_p10a_4_a_forecast_item_without_the_word_forecast_fails"]),
        AT("P10a-5", "Tivor or software in an item fails the selling scan",
           [R + "test_p10a_5_selling_words_fail_the_selling_scan"]),
        AT("P10a-6", "radar switched off: 10a skipped, block 6 left out",
           [R + "test_p10a_6_radar_switched_off_is_skipped"]),
        AT("P10b-1", "a typed digit or typed projected figure fails the numeral scan",
           [SO + "test_p10b_1_a_typed_digit_fails_the_numeral_scan", SO + "test_p10b_1_a_typed_projected_figure_fails"]),
        AT("P10b-2", "a lever range not registered for the pattern fails",
           [SO + "test_p10b_2_a_range_not_registered_for_the_lever_is_refused"]),
        AT("P10b-3", "AI text naming Tivor or a price fails", [SO + "test_p10b_3_text_naming_tivor_or_a_price_fails"]),
        AT("P10b-4", "a build_spec with the client's or a party's name is refused",
           [SO + "test_p10b_4_a_build_spec_with_the_client_or_a_party_name_is_refused"]),
        AT("P10b-5", "not now / no answer in time: never in block 7 or section 12, listed on the sign-off list",
           [SO + "test_p10b_5_not_now_is_never_shown_to_a_client",
            SO + "test_p10b_5_an_expired_check_is_not_open_and_never_shown",
            HO + "test_writer_data_holds_only_confirmed_solutions_in_the_client_view",
            HO + "test_after_the_wait_delivery_goes_ahead_without_it_and_lists_it",
            HO + "test_leaving_out_marks_no_answer_in_time_and_the_writer_never_shows_it", SIGNOFF_PRESCRIBE]),
        AT("P10b-6", "a builder answer against the recommendation without a reason is refused",
           [BC + "test_an_answer_against_the_recommendation_needs_a_reason"]),
        AT("P10b-7", "yes creates an Opportunities entry; the projection uses the builder's estimate",
           [SO + "test_p10b_7_a_yes_makes_it_client_visible_with_the_builders_estimate",
            BC + "test_yes_confirms_the_solution_and_adds_it_to_the_board"]),
        AT("P10b-8", "no matching pattern: manual only, no build check",
           [SO + "test_p10b_8_with_no_matching_pattern_manual_only_and_no_build_check"]),
        AT("P10c-1", "a one-byte engine difference stops the job and escalates as a bug (G-F9)",
           [FE + "test_p10c1_one_byte_difference_stops_and_writes_nothing",
            FS + "test_gf9_engines_differ_is_a_bug_that_escalates_at_once"]),
        AT("P10c-2", "an item naming an impact code did not serve is refused (C-F1)",
           [FS + "test_p10c_2_an_impact_code_did_not_serve_is_refused"]),
        AT("P10c-3", "a fourth impact with max_impacts = 3 is refused", [FS + "test_p10c_3_a_fourth_impact_is_refused"]),
        AT("P10c-4", "a must-show impact left out as weaker is refused; cannot_follow_proof is listed in group 16",
           [FS + "test_p10c_4_a_must_show_impact_left_out_as_weaker_is_refused", SIGNOFF_PRESCRIBE]),
        AT("P10c-5", "Tivor or software in an action fails the selling scan",
           [FS + "test_p10c_5_selling_words_in_an_action_fail_the_selling_scan"]),
        AT("P10c-6", "setting off: 10c skipped, block 5b left out with the data-notes line",
           [FS + "test_p10c_6_switched_off_is_skipped"]),
        AT("REC-T01", "a citation code cannot confirm blocks the recommendation",
           [RC + "test_rec_t01_locator_outside_this_jobs_files_is_not_confirmed",
            RC + "test_rec_t01_one_unconfirmable_citation_blocks_the_recommendation"]),
        AT("REC-T02", "a not-measurable citation is not confirmed and blocks",
           [RC + "test_rec_t02_not_measurable_metric_is_not_confirmed", RC + "test_rec_t02_not_measurable_citation_blocks"]),
        AT("REC-T03", "strength caps are code rules; over-strong strength is lowered and logged",
           [RC + "test_rec_t03_all_assumption_evidence_submitted_strong_is_stored_weak_and_logged",
            RC + "test_rec_t03_mixed_evidence_strong_is_lowered_to_moderate_and_logged",
            RC + "test_rec_t03_strength_caps_are_code_rules", RC + "test_rec_t03_over_strong_strength_is_lowered_and_logged"]),
        AT("REC-T04", "a different choice needs a reason and shows on the sign-off list (group 10)",
           [RC + "test_rec_t04_different_choice_without_reason_is_refused",
            RC + "test_rec_t04_different_choice_with_reason_is_stored_and_listed_for_sign_off", SIGNOFF_PRESCRIBE]),
        AT("REC-T05", "a tester finding of the four kinds blocks the recommendation",
           [RC + "test_rec_t05_tester_finding_blocks_the_recommendation"]),
    ],
}


# --- running the tests ------------------------------------------------------------------------------------------

class _Collector:
    """A pytest plugin that records every test's outcome by node id."""

    def __init__(self) -> None:
        self.results: dict[str, dict] = {}

    def pytest_runtest_logreport(self, report) -> None:
        r = self.results.setdefault(report.nodeid, {"outcome": "passed", "reason": ""})
        if hasattr(report, "wasxfail"):
            r["outcome"] = "xfailed" if report.skipped else "xpassed"
        elif report.failed:
            r["outcome"] = "failed" if report.when == "call" else "error"
            crash = getattr(report.longrepr, "reprcrash", None)
            text = (crash.message if crash else report.longreprtext or "").strip().splitlines()
            r["reason"] = text[0][:240] if text else ""
        elif report.skipped and r["outcome"] not in ("failed", "error"):
            r["outcome"] = "skipped"
            r["reason"] = str(report.longrepr[2]) if isinstance(report.longrepr, tuple) else ""

    def pytest_collectreport(self, report) -> None:
        if report.failed:
            self.results[report.nodeid or "<collection>"] = {"outcome": "error",
                                                             "reason": "could not be collected"}


def _missing(spec: str) -> str | None:
    """Why a mapped test node cannot be run (a renamed test must fail its AT, never stop the whole check)."""
    path, _, name = spec.partition("::")
    target = REPO / path
    if not target.exists():
        return f"{path} does not exist"
    if name and not re.search(rf"^\s*(async\s+)?def {re.escape(name.split('[')[0])}\b",
                              target.read_text(encoding="utf-8"), re.M):
        return f"{spec} not found"
    return None


def _covers(spec: str, nodeid: str) -> bool:
    if "::" in spec:
        return nodeid == spec or nodeid.startswith(spec + "[") or nodeid.startswith(spec + "::")
    spec = spec.rstrip("/")
    return nodeid == spec or nodeid.startswith(spec + "::") or nodeid.startswith(spec + "/")


def run_tests(specs: list[str]) -> dict[str, dict]:
    import pytest

    unique = sorted({s for s in specs})
    unique = [s for s in unique if not any(o != s and _covers(o, s) for o in unique)]
    if not unique:
        return {}
    collector = _Collector()
    os.chdir(REPO)
    pytest.main(["-q", "-p", "no:cacheprovider", "--rootdir", str(REPO), *unique], plugins=[collector])
    return collector.results


def run_command(cmd: list[str]) -> tuple[str, str]:
    exe = sys.executable if cmd[0] == "python" else _find(cmd[0])
    if exe is None:
        return "blocked", f"'{cmd[0]}' is not installed here, so `{' '.join(cmd)}` did not run"
    try:
        p = subprocess.run([exe, *cmd[1:]], cwd=REPO, capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        return "failed", f"`{' '.join(cmd)}` took longer than 30 minutes"
    tail = (p.stdout + p.stderr).strip().splitlines()[-1:] or [""]
    return ("passed" if p.returncode == 0 else "failed"), f"`{' '.join(cmd)}` exit {p.returncode}: {tail[0][:200]}"


def _find(name: str) -> str | None:
    from app import find_tool             # same lookup as app.py (Windows .cmd shims, standard install folders)
    return find_tool(name)


# --- attended evidence ----------------------------------------------------------------------------------------

def attended_verdict(at_id: str) -> tuple[str, str]:
    path = ATTENDED_DIR / f"{at_id}.json"
    local = sorted(p.name for p in ATTENDED_DIR.glob(f"{at_id}*.local.json")) if ATTENDED_DIR.exists() else []
    note = f" Local evidence on file (never counts): {', '.join(local)}." if local else ""
    if not path.exists():
        return "BLOCKED", f"attended run not done (no development-and-testing/test-results/attended/{at_id}.json).{note}"
    try:
        ev = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        return "FAIL", f"{path.name} is not valid JSON ({err})"
    missing = [k for k in ATTENDED_FIELDS if ev.get(k) in (None, "", [])]
    if missing:
        return "FAIL", f"{path.name} lacks {', '.join(missing)} (CLAUDE.md §9.2 item 68)"
    if ev.get("env", "staging") != "staging":
        return "BLOCKED", f"{path.name} is from env {ev.get('env')!r}; only a staging run counts.{note}"
    result = str(ev["result"]).strip().lower()
    who = f"{ev['who']}, {ev['date']}, job {ev['job_code']}"
    if result == "pass":
        return "PASS", f"attended pass ({who})"
    if result == "blocked":
        return "BLOCKED", f"attended run recorded as blocked ({who}): {ev['notes']}"
    return "FAIL", f"attended result {ev['result']!r} ({who})"


# --- verdicts and the report ------------------------------------------------------------------------------------

def verdict(at: AT, results: dict[str, dict], commands: dict[str, tuple[str, str]]) -> dict:
    if at.attended:
        status, why = attended_verdict(at.id)
        return {"id": at.id, "title": at.title, "status": status, "counts": {}, "notes": [why]}
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0, "xfailed": 0, "xpassed": 0}
    notes, status = [], "PASS"
    for spec in at.tests:
        if why := _missing(spec):
            counts["error"] += 1
            notes.append(f"missing: {why}")
            continue
        hits = {n: r for n, r in results.items() if _covers(spec, n)}
        if not hits:
            counts["error"] += 1
            notes.append(f"nothing ran for {spec}")
        for node, r in hits.items():
            counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
            if r["outcome"] in ("failed", "error"):
                notes.append(f"{r['outcome']}: {node}" + (f" ({r['reason']})" if r["reason"] else ""))
            elif r["outcome"] == "skipped":
                notes.append(f"skipped: {node} ({r['reason']})")
    for cmd in at.commands:
        outcome, why = commands[" ".join(cmd)]
        notes.append(why)
        if outcome == "blocked":
            status = "BLOCKED"
        elif outcome == "failed":
            counts["failed"] += 1
    if counts["failed"] or counts["error"] or (at.tests and counts["passed"] == 0):
        status = "FAIL"
    return {"id": at.id, "title": at.title, "status": status, "counts": counts, "notes": notes}


def _count_text(c: dict) -> str:
    return ", ".join(f"{v} {k}" for k, v in c.items() if v) or "-"


def write_report(n: int | str, rows: list[dict], totals: dict, started: dt.datetime, seconds: float) -> Path:
    out = REPO / "build" / "reports" / f"phase-{n}-check.md"
    tally = {s: sum(r["status"] == s for r in rows) for s in ("PASS", "FAIL", "BLOCKED")}
    lines = [f"# Phase {n} check", "",
             f"Generated by `python app.py phase-check {n}` on {started:%Y-%m-%d %H:%M} UTC ({seconds:.0f} s). "
             "Do not edit by hand; re-run the command.", "",
             f"**{tally['PASS']} PASS, {tally['FAIL']} FAIL, {tally['BLOCKED']} BLOCKED** of {len(rows)} acceptance "
             f"tests. Tests run: {_count_text(totals)}.", "",
             "| AT | Result | Tests | What it proves | Notes |", "|---|---|---|---|---|"]
    for r in rows:
        notes = "<br>".join(x.replace("|", "\\|") for x in r["notes"][:12]) or ""
        if len(r["notes"]) > 12:
            notes += f"<br>... and {len(r['notes']) - 12} more"
        lines.append(f"| {r['id']} | {r['status']} | {_count_text(r['counts'])} | {r['title']} | {notes} |")
    lines += ["", "## Rules", "",
              "- An AT passes only when every mapped test ran and passed (expected failures, xfail, are counted, not "
              "failed). Skips are listed with their reason.",
              "- Attended tests pass only through `development-and-testing/test-results/attended/<AT>.json` from a staging run (CLAUDE.md §9.2 "
              "item 68). `*.local.json` evidence is recorded and never counts. With no file: "
              "`BLOCKED: attended run not done`.",
              "- Not mapped yet: the other phase exit IDs of 06 §19 (S-*, L-*, W-*, ...). This check covers the "
              "AT-n.m tests of 08 only.", ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or not (args[0].isdigit() or args[0] in NAMED):
        print(f"usage: python app.py phase-check <phase number | {' | '.join(sorted(NAMED))}>")
        return 2
    n = int(args[0]) if args[0].isdigit() else args[0]
    if n not in PHASES and n not in NAMED:
        print(f"Phase {n} has no acceptance-test map yet (known: {', '.join(map(str, sorted(PHASES)))}).")
        return 2
    ats = PHASES[n] if isinstance(n, int) else NAMED[n]
    started = dt.datetime.now(dt.timezone.utc)
    specs = [s for at in ats for s in at.tests if _missing(s) is None]
    results = run_tests(specs)
    commands = {" ".join(c): run_command(c) for at in ats for c in at.commands}
    rows = [verdict(at, results, commands) for at in ats]
    totals: dict[str, int] = {}
    for r in results.values():
        totals[r["outcome"]] = totals.get(r["outcome"], 0) + 1
    report = write_report(n, rows, totals, started, (dt.datetime.now(dt.timezone.utc) - started).total_seconds())

    print(f"\nPhase {n} check")
    for r in rows:
        print(f"  {r['status']:<8} {r['id']:<8} {_count_text(r['counts'])}")
        for note in r["notes"][:6]:
            print(f"           {note}")
    tally = {s: sum(r["status"] == s for r in rows) for s in ("PASS", "FAIL", "BLOCKED")}
    print(f"\n{tally['PASS']} PASS, {tally['FAIL']} FAIL, {tally['BLOCKED']} BLOCKED of {len(rows)}. "
          f"Tests run: {_count_text(totals)}.\nReport: {report.relative_to(REPO)}")
    return 0 if tally["PASS"] == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
