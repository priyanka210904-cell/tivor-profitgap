> **MERGED 2026-10-02 (final pass):** the contracts in this file are now `SCHEMAS-2026-10-02b.md` §12. This copy is kept as the source record only (C7 #32: nothing is deleted); edit §12 there, not this file.

# SCHEMAS-forecast — output contracts for the "What's coming" briefs, team edition (for the integrator to merge)

Written 2026-10-02 with `build/15-FORECAST-TEAM.md` and the briefs `forecast_write@v1.md` and `forecast_test@v1.md`. Owner feature: Addendum C3 of `build/CHANGE-SPEC-2026-10-02b.md`. Style: 04 §6.7 and `SCHEMAS-2026-10-02b.md`.

**Merge targets** (the integrator moves each part into its owner file, then this file becomes a pointer):

| Part of this file | Merge into |
|---|---|
| §2 contract table, §3 field detail, §4 checklist keys, §5 finding kinds | 04 §6.7 / §6.7a (and the generated `schemas/ai/forecast_write.v1.json`) |
| §5 finding kinds | 02 §5.4 `findings.category` CHECK |
| §6 recommendation-block use | 03 §6.9, 04 §6.8, 02 §5.4 (`recommendations.subject_type` += `forecast_impact`, `forecast_action`) |
| §7 placeholders and blocks | 04 §14.2 and the numeral-scan note of 04 §14.3 |
| §8 catalogue rows | 03 §10.4 |

Until merged, the brief lint (03 §10.5 check 1) compares the two briefs' header schema, "Submit with" tool and [6] field names with this file.

---

## 1. Rules carried over (unchanged)

- JSON Schema draft 2020-12, `additionalProperties: false`, every field required, nullable by union.
- **Common fields:** `model_self_report`, `canaries_seen[]`, `basis` (one line naming the cited ids), optional `notes{injection_suspect: yes|no, text}`.
- **No number types.** No `"type": "number"`; this file adds **no** integer key (array order is display order).
- `*_tpl` fields are prose: placeholders only; the numeral and number-word scans of 04 §14.3 (P-00 NN-22: "two largest", "half", "single", "twice" fail), the banned-word scan of 05 §3.2, the selling scan and the alarm-word list of `registry/radar_rules.yaml` `copy_rules` apply to every `*_tpl`. English only (Addendum C1, P-00 NN-23).
- `metric_ref` = `<metric_id>@<period_id>`, resolving in the current EFM version, not `not_measurable`.
- `tag` ∈ `VERIFIED|DERIVED|ASSUMPTION` (P-00 NN-3). Any item that rests on a forecast is `ASSUMPTION`.
- Every id cited must exist in the task's inputs; quoted text must be an exact substring of the inputs.
- Proof items reuse the evidence shape `{kind, ref}`; code fills `printed_value` and `confirmed`; one unconfirmable item rejects the submission with `EVIDENCE_UNCONFIRMED` (counts as a try).

---

## 2. The contract table (rows to add to 04 §6.7)

| Schema id | Used by task kinds | Submit tool | Required top-level fields |
|---|---|---|---|
| `forecast_write.v1` (*new*) | `forecast_write` | `pg_submit_forecast_write` (#132) | `impacts[{impact_id, rule_id, headline_tpl, why_tpl, tag, proof[{kind: file_locator\|metric, ref}], actions[{action_key, text_tpl, owner_role_tpl, recommendation}], also_helps[{action_key, from_impact_id}]}]` (0 to `max_impacts`), `not_chosen_impacts[{impact_id, reason: weaker\|not_material\|cannot_follow_proof, note_tpl}]`, `not_chosen_actions[{action_key, reason: weaker\|not_doable_now\|conflicts_with_plan\|cannot_follow_proof, note_tpl}]`, `claims[{claim_id, sentence_ref, cites[], tag}]`, `basis` |
| `test_findings.v1` (existing; one more kind) | adds `forecast_test` | `pg_submit_test_findings` (#64) | unchanged; `checklist` keys per §4; `verifications[]` is `[]` |

Schema file: `schemas/ai/forecast_write.v1.json`.

---

## 3. Field detail: `forecast_write.v1` (`forecast_write`, sub-step 10c)

| Field | Shape and constraints |
|---|---|
| `impacts` | 0 to `max_impacts` (served; default 3, owner can change). **Array order is free but code re-sorts by its own order** (severity, likelihood share, first date, rule id); the submission is refused if a chosen impact is ranked below a not-chosen impact of higher code rank with reason `weaker` (C-F3) |
| `impact_id`, `rule_id` | a served impact candidate and its `registry/forecast_rules.yaml` rule |
| `headline_tpl` | one sentence; contains at least one `{{fi:<impact_id>.…}}` placeholder of this impact; contains the word "forecast" unless `why_tpl` does (C-F9); never "will" about the future |
| `why_tpl` | 1–2 sentences; placeholders only of this impact, its series (`{{fc:<forecast_id>.…}}`) and its proof metrics (`{{m:…}}`) |
| `tag` | `ASSUMPTION` (forecast-based) |
| `proof` | 1–4 items, kinds `file_locator`\|`metric`; usually the candidate's served proof references |
| `actions` | 0 to `max_actions_per_impact`; each `action_key` is a served action candidate **of this impact**; **array order must equal code's served order** with not-chosen actions removed (C-F4) |
| `text_tpl` | starts with a verb from `copy_rules.verbs_allowed_first`; one concrete step the client can take without buying anything; may use `{{p:…}}` for a party; no date (code prints "By ‹date›" from the served candidate) |
| `owner_role_tpl` | who would do it, in plain words ("the owner", "the accounts team") |
| `recommendation` | the block of 03 §6.9 with `recommended_option_key` = `act_now`; strength at most `moderate`, and never above the matching plan action's strength (§6) |
| `also_helps` | references to an action already written under an earlier impact (§7.7 of chapter 15); code prints the one-line reference with that impact's effect |
| `not_chosen_impacts` | one item per served impact candidate not in `impacts`; a must-show candidate may appear here only with reason `cannot_follow_proof` |
| `not_chosen_actions` | one item per served action candidate of a chosen impact that is not written |
| `claims` | every asserting sentence: `{claim_id, sentence_ref, cites[], tag}`; `sentence_ref` = `<field path>:<sentence number>` (P-00 NN-21), e.g. `impacts[0].why_tpl:1` |

There is deliberately **no** field for a figure, a date, a likelihood, a range, a method, a lever value or an effect: code renders them from the served candidates.

**Code checks after submit (chapter 15 §10.5):** C-F1 ids served; C-F2 caps; C-F3 every candidate accounted for, must-show rule, no stronger candidate dropped as `weaker`; C-F4 action order; C-F5 numeral, number-word, banned-word, selling and alarm-word scans; C-F6 placeholders only of the item's own ids; C-F7 proof confirmed; C-F8 strength caps; C-F9 the word "forecast"; C-F10 no item on a `cant_forecast` series.

---

## 4. Checklist keys for `forecast_test` (add to 04 §6.7 "Checklist keys per tester kind")

`labelled_forecast, range_not_point, track_record_shown, when_likely_big, proof_supports, strongest_impacts, actions_doable_now, actions_order, consistent_with_plan, effects_from_code, no_headline_leak, no_selling, plain_words, rec_follows_evidence, rec_strongest, rec_counter_evidence, rec_options_neutral`

| Key | Passes when |
|---|---|
| `labelled_forecast` | every forward figure carries "Forecast" and its assumptions are shown; the note "Forecast, not a promise" is present |
| `range_not_point` | no forward figure appears without its range |
| `track_record_shown` | every shown series has its track record line next to it as a measured count; no fixed level is claimed; "rough" periods are labelled |
| `when_likely_big` | every impact shows when, how likely (word with "N of M tests", and the rough note where code printed it) and how big |
| `proof_supports` | the confirmed proof values support the headline and why line; nothing beyond them |
| `strongest_impacts` | no clearly stronger served impact was left out for a weaker one; must-show impacts are shown or explained |
| `actions_doable_now` | each action is one concrete step, says who, can be done without buying anything |
| `actions_order` | actions appear in code's order |
| `consistent_with_plan` | no action contradicts a playbook action; matching ones are linked |
| `effects_from_code` | every effect statement is a code figure with the Cautious result beside the Expected one; nothing promises an outcome ("will"); actions in the same money pool are not added |
| `no_headline_leak` | no forecast in the header, solutions panel, question band, key numbers, money basics or section 1 |
| `no_selling` | nothing sells; at most the code's quiet solution line |
| `plain_words` | no banned word; short sentences; English |
| `rec_*` | the four recommendation checks of 03 §6.9 on every action |

Each value is `{verdict: ok|problem|not_applicable, note}`; a blank item is refused (tool #64).

---

## 5. New finding kinds (additive; all blocking)

| Kind | Meaning | Raised by |
|---|---|---|
| `forecast_label` | A forward figure without "Forecast", its range, its track record or its assumptions; a forecast in a forbidden place (header, blocks 1–4, section 1) | `forecast_test`, `dashboard_test`, `final_visual_test` |
| `action_rule` | An action that needs buying something, is not concrete, has no owner, is out of code's order, contradicts the plan, or states an effect not from code | `forecast_test` |

The tester also uses existing kinds: `proactive_rule` (an impact without when, how likely, how big, proof or a next step; over the cap; a stronger impact dropped), `unsupported_claim`, `overclaim` ("will", promises, a forecast stated as fact), `selling_out_of_place`, `wording`, and the four recommendation kinds.

---

## 6. Recommendation-block use

- Subjects: `forecast_impact` (the impact's proof block, as `radar_item` in chapter 11: strength and proof, no options) and `forecast_action` (options neutral: "act now" vs "wait for the next records"; `recommended_option_key` = `act_now`).
- Evidence kinds: `file_locator` | `metric` only.
- **Strength cap:** at most `moderate` (forecast figures count as A, `radar_rules.yaml` `defaults.strength.forecast_figure_counts_as`); for an action matching a step-10 plan action, never above that action's strength. Code lowers an over-strong submission and logs it.

---

## 7. Placeholders and blocks (proposed for 04 §14.2; same list as chapter 15 §7.9)

```
{{fc:<forecast_id>.<field>}}           forecast field (low@<period> | middle@<period> | high@<period> | total_low | total_middle
                                       | total_high | basis_from | basis_to | horizon | horizon_label | horizon_far_label
                                       | method_plain | held | tested | held_far | tested_far | typical_miss | change_at | needed
                                       | have | fix_needed | history_period | best_period | driver_label | covenant_label | kpi_label)
{{fc:$block.<field>}}                  block fields, registry copy only (basis_from | basis_to | lastcheck_inside | lastcheck_total)
{{fi:<impact_id>.<field>}}             impact field (when | when_distance | earliest | latest | likelihood_word | hits | replays
                                       | windows | held_at_when | tested_at_when | rel_called | rel_happened | floor | floor_basis
                                       | floor_period | lowest_low | lowest_mid | lowest_high | short_mid | short_high | size_low
                                       | size_mid | size_high | size_days | limit | window_end | window_label | depth_high
                                       | step_points | value_per_step | event_label | title)
{{fa:<action_key>.<field>}}            action effect, Expected unless |sc=cautious|expected|ambitious
                                       (by | from_word | to_word | from_hits | to_hits | replays | gain | title | cost_line_label
                                       | lever_<id> | lever_source_<id>)
{{fa:all@<impact_id>.<field>}}         all shown actions together (Expected unless |sc=cautious; money pools applied)
{{rp:<rule_or_action_id>.<param>}}     a registry parameter rendered by code
{{block:fc_note}}  {{block:fc_track_record:<forecast_id>}}  {{block:fc_assumptions:<impact_id>}}  {{block:fc_chart:<forecast_id>}}
{{block:fc_cant:<forecast_id>}}  {{block:fc_action_rec:<action_key>}}  {{block:fc_lastcheck}}  {{block:fc_solution_link:<impact_id>}}
```

- **Registry-only ids.** `$self`, `$impact`, `$event`, `$action`, `$block`, `$party`, `$pack`, `$latest`, `$fy`, `$prev_fy`, `$next_q`, `$latest_q`, `$first` appear only in `registry/forecast_rules.yaml`; code substitutes the real id before rendering. In a `forecast_write.v1` submission C-F6 refuses any `$` id, any field not listed above and any id that is not the item's own.
- **Where allowed.** In `forecast_write.v1` text, dashboard block 5b, playbook section 2a and the registry copy; the heads-up line may use `{{fi:…}}` `when` and `likelihood_word`. Anywhere else code refuses (chapter 15 FC-01, FC-02). `{{fc:…}}` here never mixes with `{{pj:…}}` (chapter 10 projections).
- **Resolution.** From the job's `forecasts`, `forecast_impacts` and `forecast_actions` rows of the current EFM version, formatted by `pg.core.format` (new format ids `points`, `tests`, `week`; 11's `months`, `period`).
- **Numeral scan.** Removes these placeholders first (04 §14.3 step 1).

---

## 8. Brief catalogue rows (add to 03 §10.4)

| Task kind | Step | Base prompt file(s) | Class | Route / inputs served | Output schema | What code checks after |
|---|---|---|---|---|---|---|
| `forecast_write` | 10c | new (`forecast_write@v1.md`) | judgment | problem sentence, issue-tree labels, rendered series summaries (ranges, track records, method sentences, can't-forecast reasons), impact candidates with rendered when / how likely / how big, severity, must-show flag, proof refs, assumptions, counter-evidence; per impact its action candidates with rendered effects at the three presets, lever sources, matching plan action and its strength; fact-file excerpt; caps. Never raw series, back-test tables or replays; `pg_forecast_action_preview` refused | `forecast_write.v1` | C-F1 to C-F10 (§3); stores `forecast_impacts` and `forecast_actions` as proposed |
| `forecast_test` | 10c | new (`forecast_test@v1.md`) | standard | `rendered_text`: block 5b and section 2a as the client will read them, every impact and action candidate with code figures, problem sentence and issue-tree labels; never the writer's basis or not-chosen reasons | `test_findings.v1` (§4 keys) | no blank item; blocking findings stop G10c; a pass sets items to shown |

---

## 9. Open points for the integrator

1. Block id "5b" and section id "2a" are new frame and section ids; 09, SPEC §1, 04 §17.1 and §19.2b must adopt them (chapter 15 §18).
2. `recommended_option_key` value `act_now` is new; 03 §6.9's shape lists other values. Confirm or rename.
3. The verbs list for `text_tpl` reuses `radar_rules.yaml` `copy_rules.verbs_allowed_first`; the owner may extend it.
4. `also_helps` assumes an action can serve two impacts; code prints the second as a one-line reference with that impact's own effect.
