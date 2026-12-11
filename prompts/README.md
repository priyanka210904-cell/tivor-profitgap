# build/prompts — the task briefs (one AI, v3 workflow)

These files are the briefs the server hands to an AI session through `pg_task_brief` (03 §10). Phase 1 copies this folder to `prompts/` at the repo root. A task records `prompt_id` and `prompt_version`.

- `P-00-rules.md` — the shared rules every brief restates (NN-1 to NN-7, session and output rules; NN-10 to NN-13 added on 2026-10-02b, see below).
- `<kind>@v1.md` — one brief per AI task kind in 03 §10.4, in the envelope order [1]–[8].
- `label_vote@v1.md` covers the three variants `label_vote_1..3` (the variant adds its own context line).
- There is **no** `read_a` brief: reader A is code running the confirmed recipe (CLAUDE.md §9.2 item 10). Recipe A is written by the `recipe` task.
- Output schemas live in `schemas/ai/<schema_id>.json`. The contract for every schema (fields, enums, checklist keys, submit tool) is **04 §6.7**. Section [6] of each brief is a short summary; when `pg_task_brief` serves a brief it replaces `{{output_contract}}` with the exact schema and submit tool generated from `schemas/ai/` (CLAUDE.md §9.2 item 96), so the AI always sees the contract the server enforces. The brief lint (03 §10.5 check 1) fails if a brief's header schema, "Submit with" tool or the field names in [6] differ from 04 §6.7.
- Who edits what: `build/prompts/` is part of the owner's pack (changed only with the owner's OK); `prompts/` is the served copy made in Phase 1. If the lint finds drift, Claude Code fixes `prompts/` to match 04 §6.7 with a version bump, records it in `PROGRESS.md` under "Deviations", and lists the same change for the owner to apply to `build/prompts/`.
- Changing a brief: bump the version (`@v2`), keep the old file until no open task uses it, and run the five checks of 03 §10.5.
- Synthetic examples only (R-112). The brief lint fails on any name from the real-name deny list.

## Briefs added by the owner change of 2026-10-02b (`build/CHANGE-SPEC-2026-10-02b.md`)

Same envelope [1]–[8], same rules. The shared rules NN-10 to NN-13 are appended to `P-00-rules.md` ("2026-10-02b additions"). Until the integrator merges them into 04 §6.7, 04 §14.2 and 03 §10.4, the output contracts, checklist keys, finding kinds, placeholders and catalogue rows for these briefs are in **`SCHEMAS-2026-10-02b.md`**; the brief lint compares these briefs with that file.

| Brief | Sub-step | Tier | Output schema | Submit with |
|---|---|---|---|---|
| `radar@v1.md` | 10a | judgment | `radar.v1` | `pg_submit_radar` |
| `radar_test@v1.md` | 10a | standard | `test_findings.v1` | `pg_submit_test_findings` |
| `design_solution@v1.md` (superseded by `design_solution@v2.md`, `solution.v2`, after the end-to-end test; v2 is current in the catalogue below, pending the owner's approval of the nine E2E briefs) | 10b | judgment | `solution.v1` | `pg_submit_solution` |
| `solution_test@v1.md` | 10b | standard | `test_findings.v1` | `pg_submit_test_findings` |
| `build_spec@v1.md` | 10b (then the human `build_check` by a `builder`) | standard | `build_spec.v1` | `pg_submit_build_spec` |
| `compose_dashboard@v1.md` | 12b | judgment | `dashboard_spec.v1` | `pg_submit_dashboard_spec` |
| `dashboard_test@v1.md` | 12b | standard | `test_findings.v1` | `pg_submit_test_findings` |
| `followup_plan@v1.md` | 15 | standard | `followup_plan.v1` | `pg_submit_followup_plan` |
| `write_playbook@v2.md` | 12 | judgment | `writer_playbook.v1` | `pg_submit_draft` |
| `write_panel@v2.md` | 12 | judgment | `writer_panel.v1` | `pg_submit_draft` |

- `write_playbook@v2` adds playbook section 12, "Making the fixes stick: software, AI and hardware" (one sub-task `s12_intro`, then one `s12_<solution_id>` per tested solution, before the panel). `write_panel@v2` places the panel at the top of the dashboard and forbids selling in it. **The v1 files stay untouched** until no open task uses them (versioning rule above).
- `build_check` is a human task (role `builder`), not an AI brief; there is no `build_check` brief.
- Synthetic examples only; the new briefs use made-up restaurant and wholesaler samples with made-up metric ids.

## Brief fixes from the first end-to-end test (2026-10-02c, `docs/88-e2e-analysis-test.md`)

The end-to-end test found 25 brief defects (PD-01 to PD-25). The critical and high ones (PD-01 to PD-10), and the medium and low ones that fall in the same briefs, are fixed in **new versions**; the older versions stay untouched until no open task uses them. The output-contract changes, new checklist keys, finding kinds, placeholders and catalogue rows are in **`SCHEMAS-2026-10-02b.md` §11**. Defects that need code, and the brief defects in briefs not versioned here, are listed as required changes in **`build/E2E-REQUIRED-CHANGES.md`**. The owner must approve these files before they are copied to `prompts/` (rule above); then run the five brief checks of 03 §10.5.

| New brief | Replaces | Output schema | Defects fixed |
|---|---|---|---|
| `write_playbook@v3.md` | `write_playbook@v2.md` | `writer_playbook.v2` | PD-01, PD-03, PD-04, PD-05, PD-06, PD-08, PD-11, PD-12, PD-13, PD-21, PD-25 (sentence counting) |
| `write_panel@v3.md` | `write_panel@v2.md` | `writer_panel.v2` | PD-01, PD-03, PD-04, PD-05, PD-06, PD-12, PD-13, PD-25 (sentence counting) |
| `analyse@v2.md` | `analyse@v1.md` | `analyst_tree.v2` | PD-02, PD-06, PD-07, PD-18 |
| `questions_write@v2.md` | `questions_write@v1.md` | `fork_writer.v2` | PD-01, PD-14 |
| `attack_story@v2.md` | `attack_story@v1.md` | `redteam.v2` | PD-02, PD-24 |
| `attack_claims@v2.md` | `attack_claims@v1.md` | `redteam_claims.v2` | PD-02, PD-24 |
| `analyst_reply@v2.md` | `analyst_reply@v1.md` | `analyst_respond.v2` | PD-10 (and replies to PD-02's `absence_claim_false`) |
| `write_test@v2.md` | `write_test@v1.md` | `test_findings.v1` (new `write_test` keys) | PD-02, PD-20, checks for PD-01/03/04/05/06/08/11/12, section 12 checks (§10 point 2) |
| `design_solution@v2.md` | `design_solution@v1.md` | `solution.v2` | PD-09, PD-17 |

## Briefs added by owner feature C3, "What's coming" (Addendum C3, 2026-10-02; chapter `15-FORECAST-TEAM.md`)

Same envelope [1]–[8], same rules (P-00 NN-1 to NN-23; NN-12 now points to chapter 15 for the track record and range rule). Sub-step **10c** runs after 10a and 10b; gate **G10c**. Output contracts, checklist keys, finding kinds, placeholders (`{{fc:…}}`, `{{fi:…}}`, `{{fa:…}}` and the blocks of 15 §7.9) and catalogue rows: **`SCHEMAS-2026-10-02b.md` §12** (merged from `SCHEMAS-forecast.md`, which stays as the source record). The owner approves both briefs before they are copied to `prompts/`; then run the five brief checks of 03 §10.5.

| Brief | Sub-step | Tier | Output schema | Submit with |
|---|---|---|---|---|
| `forecast_write@v1.md` | 10c | judgment | `forecast_write.v1` | `pg_submit_forecast_write` (#132) |
| `forecast_test@v1.md` | 10c | standard | `test_findings.v1` (route `rendered_text`; never `forecast_write`'s basis) | `pg_submit_test_findings` (#64) |

Live's forecast words come from the helper `forecast_watch` (`build/mcp/live/agents/forecast_watch.md`, chapter 16), not from a team brief.

## Owner decisions C1, C4, C6 and C7 applied to these briefs (final pass, 2026-10-02)

Applied **in place** to the current versions, with no version bump, because nothing has been served yet and the owner's decisions are the approval (record the change in `PROGRESS.md` under "Deviations" when Phase 1 copies the folder): names people see say "Tivor" (C7 #5; the canary wording and "Tivor works in English" in P-00 NN-23 included); the build-check answers are `yes` and `not_now` only, with no `partner` answer and no `partner_likely` field (C7 #7: `P-00-rules.md` NN-13, `build_spec@v1.md`, `design_solution@v2.md`, `write_playbook@v3.md`, `SCHEMAS-2026-10-02b.md` §3.2, §3.3, §6, §7); payback and the 24-month curve are internal only (C7 #2: P-00 NN-11, `solution_test@v1.md`); part 8 is the one-click "Request a quote" button behind the unchanged token `{{block:talk_to_us}}` (C7 #2/#4). Superseded files (`write_playbook@v1.md`, `@v2.md`, `design_solution@v1.md`, and the other older versions listed below) were left as they are (C7 #32) and must not be served.

## Current versions (the catalogue)

The version a new task is served. Older files stay in this folder until no open task uses them.

| Task kind | Current brief | Output schema | Submit with |
|---|---|---|---|
| shared rules | `P-00-rules.md` (NN-1 to NN-7, NN-10 to NN-23) | — | — |
| `checklist_email` | `checklist_email@v1.md` | `correspondence.v1` | `pg_submit_email_draft` |
| `checklist_test` | `checklist_test@v2.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `intake_test` | `intake_test@v1.md` | `intake_check.v1` | `pg_submit_intake_check` |
| `scope` | `scope@v1.md` | `scoping.v1` | `pg_submit_scope` |
| `scope_blind` | `scope_blind@v2.md` | `scoping.v1` | `pg_submit_scope` |
| `recipe` | `recipe@v2.md` | `recipe.v1` | `pg_submit_recipe` |
| `recipe_test` | `recipe_test@v2.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `read_b` | `read_b@v2.md` | `recipe.v1` / `reading.v1` | `pg_submit_recipe` / `pg_submit_reading` |
| `extraction_test` | `extraction_test@v1.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `resolve_third` | `resolve_third@v1.md` | `resolution.v1` | `pg_submit_resolution` |
| `diagnose` | `diagnose@v1.md` | `recon_diagnosis.v1` | `pg_submit_diagnosis` |
| `freeze_test` | `freeze_test@v2.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `label_vote_1..3` | `label_vote@v1.md` | `classify.v1` | `pg_submit_labels` |
| `label_test` | `label_test@v2.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `compute_test` | `compute_test@v1.md` | `recompute.v1` | `pg_submit_recompute` |
| `match_propose` | **`match_propose@v2.md`** | `match_proposals.v1` | `pg_submit_match_proposals` |
| `match_test` | `match_test@v1.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `questions_write` | **`questions_write@v2.md`** | `fork_writer.v2` | `pg_submit_questions` |
| `questions_test` | `questions_test@v1.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `analyse` | **`analyse@v2.md`** | `analyst_tree.v2` | `pg_submit_analysis` |
| `analyse_blind` | `analyse_blind@v1.md` | `breadth.v1` | `pg_submit_analysis` |
| `radar` | `radar@v1.md` | `radar.v1` | `pg_submit_radar` |
| `radar_test` | `radar_test@v1.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `design_solution` | **`design_solution@v3.md`** (v1 plus `tab_tpl`, owner 2026-11-25; `design_solution@v2.md`, `solution.v2`, waits for the owner) | `solution.v1` | `pg_submit_solution` |
| `solution_test` | `solution_test@v1.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `build_spec` | `build_spec@v1.md` | `build_spec.v1` | `pg_submit_build_spec` |
| `attack_story` | **`attack_story@v2.md`** | `redteam.v2` | `pg_submit_attack` |
| `attack_claims` | **`attack_claims@v2.md`** | `redteam_claims.v2` | `pg_submit_attack` |
| `analyst_reply` | **`analyst_reply@v2.md`** | `analyst_respond.v2` | `pg_submit_reply` |
| `write_playbook` | **`write_playbook@v5.md`** | `writer_playbook.v2` | `pg_submit_draft` |
| `write_panel` | **`write_panel@v4.md`** | `writer_panel.v2` | `pg_submit_draft` |
| `write_test` | **`write_test@v2.md`** | `test_findings.v1` | `pg_submit_test_findings` |
| `compose_dashboard` | **`compose_dashboard@v2.md`** (owner item J2, PD-16, approved 2026-12-03; `compose_dashboard@v1.md` kept for open tasks) | `dashboard_spec.v2` | `pg_submit_dashboard_spec` |
| `dashboard_test` | **`dashboard_test@v2.md`** (panel_at_top accepts the step-12 "Target and date set by <owner> at review" line when code found no measurable target; deviation D165, owner to confirm; `dashboard_test@v1.md` kept for open tasks) | `test_findings.v1` | `pg_submit_test_findings` |
| `final_visual_test` | `final_visual_test@v2.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `ship_email` | `ship_email@v2.md` | `correspondence.v1` | `pg_submit_email_draft` |
| `ship_test` | `ship_test@v2.md` | `test_findings.v1` | `pg_submit_test_findings` |
| `followup_plan` | `followup_plan@v1.md` | `followup_plan.v1` | `pg_submit_followup_plan` |
| `forecast_write` | `forecast_write@v1.md` | `forecast_write.v1` (`SCHEMAS-2026-10-02b.md` §12) | `pg_submit_forecast_write` |
| `forecast_test` | `forecast_test@v1.md` | `test_findings.v1` | `pg_submit_test_findings` |

Owner approval of 2026-12-02: `write_playbook@v5` (quarterly re-check jobs: the flag `is_recheck`, the earlier job's code and section 1a as code prints it are served in [3]; "what changed, never why"; change request 2026-11-22 A-4, A-9, H-9) is current. Superseded and kept for open tasks: `write_playbook@v4.md`.

Owner approval of 2026-11-23 (PROGRESS 6.5): `write_playbook@v4` and `write_panel@v4` (Task C writer changes, PROGRESS D127; `{{src:<file_id>:<place>}}`, D129; part 8 `{{block:request_quote}}`, D125) and the ten D131 briefs at v2 (the [6] summary names every required field of its schema) are current. Superseded and kept for open tasks: `write_playbook@v3.md`, `write_panel@v3.md` and the v1 of each D131 brief. `ship_email` and `ship_test` are not posted by any step yet. The drafts stay in `build/notes/brief-drafts/`.

Bold = changed by the 2026-10-02c fixes. Superseded files kept for open tasks: `write_playbook@v1.md`, `write_playbook@v2.md`, `write_panel@v1.md`, `write_panel@v2.md`, `analyse@v1.md`, `questions_write@v1.md`, `attack_story@v1.md`, `attack_claims@v1.md`, `analyst_reply@v1.md`, `write_test@v1.md`, `design_solution@v1.md`.
