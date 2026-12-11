"""Brief lint, contract part (03 §10.5 check 1; CLAUDE.md §9.2 item 96; Task E2): a brief's header schema, "Submit
with" tool and [6] field names must equal what the server enforces. Each check refuses a planted mismatch; the
served briefs in prompts/ pass; a drafts folder is reported, never failed. No database needed."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import brief_lint as lint

ROOT = Path(__file__).resolve().parents[3]

GOOD_6 = ("In short: `checklist{sample_correct, sensitive_classes}`, `findings[]`, `verifications[]` (always `[]` for "
          "this task), `verdict`, `basis`. Every submission also carries `model_self_report`, `canaries_seen[]` and, "
          "optionally, `notes{injection_suspect: yes|no, text}`.")


def brief(kind: str, v: int, *, schema="test_findings.v1", tool="pg_submit_test_findings", six=GOOD_6) -> str:
    return (f"# {kind}@v{v} — test brief\n\n| Field | Value |\n|---|---|\n| Task kind | `{kind}` |\n"
            f"| Output schema | `{schema}` |\n| Submit with | `{tool}` |\n\n## [1] Who you are\nx\n\n"
            f"## [6] Output\n{six}\n\n## [7] Self-check before submitting\nx\n")


@pytest.fixture(scope="module")
def tools():
    return lint.server_tools()


def one(tmp_path: Path, tools, text: str, *, served=True):
    p = tmp_path / "label_test@v9.md"
    p.write_text(text, encoding="utf-8")
    return lint.lint_brief(p, tools, served=served)


def test_the_server_tools_are_read_from_the_server_code(tools):
    assert "pg_submit_test_findings" in tools["test_findings.v1"]
    assert "pg_submit_draft" in tools["writer_playbook.v2"]


def test_tools_registered_with_make_are_read_too(tools):
    assert tools["dashboard_spec.v1"] == {"pg_submit_dashboard_spec"}
    assert tools["followup_plan.v1"] == {"pg_submit_followup_plan"}


def test_make_reads_only_what_the_code_says(tmp_path, monkeypatch):
    src = ['S = ("a.v1",)', '_make("pg_submit_a", S, H)', '_make("pg_submit_b", ("b.v1", "c.v1"), H)',
           '_make("pg_submit_d", UNKNOWN, H)', 'for n in X:', '    _make(n, S, H)']
    (tmp_path / "t.py").write_text(chr(10).join(src), encoding="utf-8")
    monkeypatch.setattr(lint, "SERVER", [tmp_path])
    assert lint.server_tools() == {"a.v1": {"pg_submit_a"}, "b.v1": {"pg_submit_b"}, "c.v1": {"pg_submit_b"}}


def test_a_correct_brief_passes(tmp_path, tools):
    assert one(tmp_path, tools, brief("label_test", 9)).problems == []


def test_planted_wrong_submit_tool_is_refused(tmp_path, tools):
    r = one(tmp_path, tools, brief("label_test", 9, tool="pg_submit_draft"))
    assert any("pg_submit_test_findings" in p and "submit with" in p for p in r.problems), r.problems


def test_planted_unknown_schema_is_refused(tmp_path, tools):
    r = one(tmp_path, tools, brief("label_test", 9, schema="test_findings.v7"))
    assert any("no file schemas/ai/test_findings.v7.json" in p for p in r.problems), r.problems


def test_planted_missing_required_field_is_refused(tmp_path, tools):
    six = GOOD_6.replace("`verifications[]` (always `[]` for this task), ", "")
    r = one(tmp_path, tools, brief("label_test", 9, six=six))
    assert any("does not name required" in p and "verifications" in p for p in r.problems), r.problems


def test_planted_field_not_in_the_schema_is_refused(tmp_path, tools):
    six = GOOD_6.replace("`verdict`", "`verdict`, `confidence_score{level}`")
    r = one(tmp_path, tools, brief("label_test", 9, six=six))
    assert any("not in test_findings.v1" in p and "confidence_score" in p for p in r.problems), r.problems


def test_values_remarks_and_checklist_keys_are_not_field_names():
    mentioned, syntax = lint._field_names(
        "`findings[{kind, severity: blocking|cosmetic, revised_finding (or null)}]` `checklist{<key>: {verdict}}` "
        "`match{a_id} | unclear{b_id} with recommendation{option}`")
    assert {"findings", "kind", "severity", "revised_finding", "checklist", "match", "unclear",
            "recommendation"} <= mentioned
    assert not {"blocking", "cosmetic", "or", "null", "key", "with", "verdict"} & syntax


def test_a_kind_the_server_does_not_post_yet_notes_a_missing_tool_but_still_checks_fields(tmp_path, tools):
    tools = {s: v for s, v in tools.items() if s != "followup_plan.v1"}      # as if its submit tool were not built
    r = one(tmp_path, tools, brief("label_test", 9, schema="followup_plan.v1", tool="pg_submit_followup_plan",
                                   six="In short: `nothing`."), served=False)
    assert any("no submit tool" in n for n in r.notes)
    assert not any("no submit tool" in p for p in r.problems)
    assert any("does not name required" in p for p in r.problems)


def test_the_served_briefs_pass():
    retired = ("freeze_test@", "recipe_test@")             # no longer posted (2026-12-09); their briefs stay on disk
    failing = [(r.brief, r.problems) for r in lint.lint_folder(ROOT / "prompts")
               if r.current and r.problems and not r.brief.startswith(retired)]
    assert failing == []


D131 = {"checklist_test", "label_test", "ship_test", "final_visual_test", "read_b",
        "recipe", "scope_blind", "ship_email"}
# 2026-12-09: recipe_test (step 3's plan check; part 3's one page check covers it) and freeze_test (step 6; code
# compares every locked record with the proved reading) are no longer posted; their briefs stay on disk


def test_the_server_posts_the_approved_d131_briefs():
    """Owner approval of 2026-11-23 (PROGRESS 6.5): the ten D131 briefs are served at v2, in prompts/ and
    build/prompts/; the drafts stay (never delete); scope_blind's version is visible to the lint."""
    served = lint.served_versions()
    for kind in D131:                         # step 15 posts ship_email and ship_test too (2026-12-02)
        assert served.get(kind) == "v2", kind
    for kind in D131:
        assert (ROOT / "prompts" / f"{kind}@v2.md").exists() and (ROOT / "build" / "prompts" / f"{kind}@v2.md").exists()
        assert (ROOT / "prompts" / f"{kind}@v2.md").read_bytes() == (ROOT / "build" / "prompts" / f"{kind}@v2.md").read_bytes()
        assert (ROOT / "build" / "notes" / "brief-drafts" / f"{kind}@v2.md").exists(), kind


def test_the_approved_writer_briefs_are_served_without_the_draft_banner():
    served = lint.served_versions()
    for kind, version in (("write_playbook", "v6"), ("write_panel", "v4")):    # v6: code prints the action detail

        assert served.get(kind) == version, kind
        text = (ROOT / "prompts" / f"{kind}@{version}.md").read_text(encoding="utf-8")
        assert text == (ROOT / "build" / "prompts" / f"{kind}@{version}.md").read_text(encoding="utf-8")
        assert "DRAFT" not in text and "Not served" not in text
        assert "{{src:<file_id>:<place>}}" in text
    for version in ("v4", "v5", "v6"):
        text = (ROOT / "prompts" / f"write_playbook@{version}.md").read_text(encoding="utf-8")
        assert "{{block:request_quote}}" in text and "{{block:talk_to_us}}`." not in text
    assert "is_recheck" in (ROOT / "prompts" / "write_playbook@v6.md").read_text(encoding="utf-8")
    assert "{{block:action_detail:<action_id>}}" in (ROOT / "prompts" / "write_playbook@v6.md").read_text(encoding="utf-8")


def test_no_d131_entry_is_pending_and_the_served_briefs_lint_clean():
    assert [e for e in lint.load_pending() if e["ref"] == "D131"] == []
    reps = lint.lint_folder(ROOT / "prompts")
    assert [r.brief for r in reps if r.pending] == []
    assert lint.stale_pending(reps, lint.load_pending()) == []
    current = {r.brief for r in reps if r.current}
    assert {f"{k}@v2.md" for k in D131} <= current and not ({f"{k}@v1.md" for k in D131} & current)


def test_new_drift_in_a_pending_brief_still_fails(tmp_path, tools):
    """Only the exact pending problem is held: a new mismatch in the same brief fails."""
    six = GOOD_6.replace("`verifications[]` (always `[]` for this task), ", "").replace("`verdict`",
                                                                                      "`verdict`, `score{x}`")
    (tmp_path / "label_test@v1.md").write_text(brief("label_test", 1, six=six), encoding="utf-8")
    held = [{"brief": "label_test@v1.md", "ref": "test", "draft": "a draft",
             "problem": "[6] does not name required field(s) of test_findings.v1: verifications"}]
    [r] = lint.lint_folder(tmp_path, served={"label_test": "v1"}, pending=held)
    assert r.pending and any("verifications" in x for x in r.pending)
    assert r.problems and all("score" in x for x in r.problems)


def test_the_d131_drafts_lint_clean():
    reps = {r.brief: r for r in lint.lint_folder(ROOT / "build" / "notes" / "brief-drafts", all_current=True)}
    for kind in D131:
        assert reps[f"{kind}@v2.md"].problems == [], kind


def test_older_versions_are_reported_not_current(tmp_path):
    reps = {r.brief: r for r in lint.lint_folder(ROOT / "prompts")}
    assert reps["write_test@v1.md"].current is False
    assert reps["write_test@v2.md"].current is True


def test_a_drafts_folder_is_reported_and_never_fails(tmp_path):
    (tmp_path / "label_test@v9.md").write_text(brief("label_test", 9, tool="pg_submit_draft"), encoding="utf-8")
    assert lint.main([str(tmp_path)]) == 0
    reps = lint.lint_folder(tmp_path, all_current=True)
    assert reps[0].problems


def test_the_v4_drafts_are_linted():
    reps = lint.lint_folder(ROOT / "build" / "notes" / "brief-drafts", all_current=True)
    assert {r.brief for r in reps} >= {"write_panel@v4.md", "write_playbook@v4.md"}
