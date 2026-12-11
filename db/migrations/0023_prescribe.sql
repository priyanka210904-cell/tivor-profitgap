-- Merge 2026-10-28 (README rule 5): this Integrate-I2 file was 0017_prescribe.sql; renumbered after Integrate-I1's 0022.
-- Its CHECK lists also keep Integrate-I1's values (match review, person vote, sub-step 8a), so it never drops a
-- value a database already uses.
-- 0017_prescribe.sql (Prescribe P0-A): the "What's coming" tables of sub-step 10c and the additive list changes
-- that go with them. Spec: build/02-ARCHITECTURE.md §5.5b (= 15 §14.1-§14.6, verbatim DDL), §5.3 (row-level
-- security), CLAUDE.md §9.2 items 129 and 132. Test: tests/prescribe/test_contracts.py.
--
-- The other Prescribe tables (recommendations, recommendation_evidence, radar_items, solutions, projections,
-- build_checks, followups, opportunities) already exist in 0002 with every column 02 §5.5 names (checked by the
-- test against the spec text), so nothing is added to them here.
-- Expand only: new tables, and closed lists that gain values (each keeps every old value).

-- ============ 1. Forecast tables (02 §5.5b; owner feature C3) ============

-- One row per series per job per EFM version (code). Mirrors the EFM forecasts[] object (hash-bound).
CREATE TABLE forecasts (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           uuid NOT NULL REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  efm_version      int  NOT NULL,
  registry_sha     text NOT NULL,                     -- hash of registry/forecast_rules.yaml used
  series_id        text NOT NULL,                     -- e.g. 'fc_cash_available_w', 'fc_party_days_to_pay_m'
  subject_key      text NOT NULL DEFAULT '',          -- 'party:PK-0031', 'kpi:prime_cost_pct', 'fact:F-0042'
  grain            text NOT NULL CHECK (grain IN ('week','month','quarter')),
  status           text NOT NULL CHECK (status IN ('forecast','cant_forecast')),
  method           text,                              -- forecast_rules.yaml methods[].id
  params           jsonb,                             -- decimal strings only
  basis_from       text NOT NULL, basis_to text NOT NULL,   -- period ids (CLAUDE.md §9.3) or week ids
  horizon          smallint,
  points_enc       bytea,                             -- [{period, low, middle, high, rough}] decimal strings
  track_h1_held    smallint, track_h1_tested smallint,       -- nested (whole procedure, 15 §5.6)
  track_far_held   smallint, track_far_tested smallint,
  track_by_h       jsonb,                             -- {"1": ["38","46"], ...} nested counts per horizon, as strings
  typical_miss     numeric(38,10), mase numeric(38,10), miss_share numeric(38,10), bias numeric(38,10),
  interval_score   numeric(38,10),                    -- nested mean Winkler score at horizon 1
  nested_methods   jsonb,                             -- {"ets_level": "10", "naive": "5", ...}
  test_origin_from text, test_origin_to text, test_origins smallint,
  change_at        text,                              -- period id of a detected change, or NULL
  cant_reason      text CHECK (cant_reason IN ('short_history','few_tests','assumption_input','missing_months',
                                               'stale','range_missed','misses_too_big','changed_recently','patchy')),
  fix_needed_enc   bytea,
  events_used      uuid[] NOT NULL DEFAULT '{}',      -- client_facts ids inside the main forecast
  events_scenario  uuid[] NOT NULL DEFAULT '{}',      -- stated events kept out (A)
  engine_a_sha     text NOT NULL, engine_b_sha text NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  CHECK (engine_a_sha = engine_b_sha),                                   -- G-F9
  CHECK (status <> 'forecast' OR (method IS NOT NULL AND points_enc IS NOT NULL
         AND track_h1_held IS NOT NULL AND track_h1_tested IS NOT NULL AND typical_miss IS NOT NULL)),   -- FP3
  CHECK (status <> 'cant_forecast' OR (cant_reason IS NOT NULL AND fix_needed_enc IS NOT NULL))          -- FP6
);
CREATE UNIQUE INDEX one_forecast ON forecasts (job_id, efm_version, series_id, subject_key);

-- Every candidate method's back-test for a series (code). Large detail is stored encrypted as one blob.
CREATE TABLE forecast_backtests (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  forecast_id   uuid NOT NULL REFERENCES forecasts(id) ON DELETE CASCADE,
  client_id     uuid NOT NULL REFERENCES clients(id),
  method        text NOT NULL,
  eligible      boolean NOT NULL,
  chosen        boolean NOT NULL DEFAULT false,
  origins       smallint NOT NULL,
  mase          numeric(38,10), miss_share numeric(38,10), typical_miss numeric(38,10), interval_score numeric(38,10),
  in_band       boolean NOT NULL DEFAULT false,   -- inside the parsimony band after the range screen (15 §5.6)
  held_by_h     jsonb,                      -- {"1": ["15","18"], ...} counts as strings (same test origins for every method)
  detail_enc    bytea NOT NULL,             -- per origin, per horizon: forecast, actual, error, inside
  replays_enc   bytea,                      -- error paths of the replay origins (chosen method only)
  UNIQUE (forecast_id, method)
);
CREATE UNIQUE INDEX one_chosen_method ON forecast_backtests (forecast_id) WHERE chosen;

CREATE TABLE forecast_impacts (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- = impact_id in forecast_write.v1
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  efm_version       int  NOT NULL,
  forecast_id       uuid NOT NULL REFERENCES forecasts(id),
  rule_id           text NOT NULL, rule_version int NOT NULL,
  subject_key       text NOT NULL DEFAULT '',
  when_period       text NOT NULL, earliest_period text NOT NULL, latest_period text NOT NULL,
  hits              smallint NOT NULL, replays smallint NOT NULL,
  windows           smallint NOT NULL,         -- independent windows ceil(replays / W) (15 §5.4 step 7)
  held_at_when      smallint, tested_at_when smallint,   -- nested range-holding at the horizon of when_period
  rel_called        smallint, rel_happened smallint, brier numeric(38,10),   -- likelihood back-test (15 §5.8 step 7)
  likelihood_word   text NOT NULL CHECK (likelihood_word IN ('likely','possible','unlikely','not_given')),
  size_enc          bytea NOT NULL,           -- the rule's size measures, decimal strings
  severity          text NOT NULL CHECK (severity IN ('high','medium','low')),
  must_show         boolean NOT NULL DEFAULT false,
  code_rank         int NOT NULL,
  status            text NOT NULL CHECK (status IN ('candidate','proposed','shown','held_back','stale','withdrawn')),
  not_chosen_reason text CHECK (not_chosen_reason IN ('weaker','not_material','cannot_follow_proof')),
  display_order     smallint CHECK (display_order BETWEEN 1 AND 3),
  headline_tpl_enc  bytea, why_tpl_enc bytea,
  rec_id            uuid REFERENCES recommendations(id),   -- proof (subject_type 'forecast_impact')
  created_by_task   uuid REFERENCES tasks(id), tester_task uuid REFERENCES tasks(id),
  previous_impact_id uuid REFERENCES forecast_impacts(id),  -- same rule and subject in the job this one re-checks
  created_at        timestamptz NOT NULL DEFAULT now(),
  CHECK (hits <= replays), CHECK (windows >= 1 AND windows <= replays),
  CHECK (status <> 'held_back' OR not_chosen_reason IS NOT NULL),
  CHECK (status NOT IN ('proposed','shown') OR (display_order IS NOT NULL AND headline_tpl_enc IS NOT NULL
         AND why_tpl_enc IS NOT NULL AND rec_id IS NOT NULL AND created_by_task IS NOT NULL)),
  CHECK (status <> 'shown' OR tester_task IS NOT NULL)
);
CREATE UNIQUE INDEX one_impact ON forecast_impacts (job_id, efm_version, rule_id, subject_key);
CREATE UNIQUE INDEX one_impact_slot ON forecast_impacts (job_id, efm_version, display_order) WHERE status IN ('proposed','shown');
-- Spec note (02 §5.5b): "status may become 'shown' only when the G10c gate_results row for this job and efm_version
-- passed" is a trigger the G10c gate builds in phase P4 (it needs the gate key); not added here.

CREATE TABLE forecast_actions (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),  -- action_key = '<impact_id>:<action id>'
  impact_id          uuid NOT NULL REFERENCES forecast_impacts(id) ON DELETE CASCADE,
  client_id          uuid NOT NULL REFERENCES clients(id),
  action_id          text NOT NULL,                       -- forecast_rules.yaml actions[].id
  effect_kind        text NOT NULL CHECK (effect_kind IN ('one_off_inflow','receipts_sooner','shift_outflow',
                                          'reduce_outflow_recurring','margin_points','days_reduction')),
  formula_sha        text NOT NULL,
  levers_enc         bytea NOT NULL,                      -- ranges, presets, sources (kind, text, period)
  effects_enc        bytea NOT NULL,                      -- per preset: hits, word, when, size change (decimal strings)
  code_rank          smallint NOT NULL,                   -- by effect (15 §7.4)
  plan_action_id     text,                                -- matching step-10 analyst action, or NULL
  status             text NOT NULL CHECK (status IN ('candidate','shown','held_back','stale')),
  text_tpl_enc       bytea, owner_role_tpl_enc bytea, by_tpl_enc bytea,
  rec_id             uuid REFERENCES recommendations(id), -- subject_type 'forecast_action'
  CHECK (status <> 'shown' OR (text_tpl_enc IS NOT NULL AND rec_id IS NOT NULL))
);
CREATE UNIQUE INDEX one_action_per_impact ON forecast_actions (impact_id, action_id);

-- Re-check jobs.
CREATE TABLE forecast_checks (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id             uuid NOT NULL REFERENCES jobs(id),        -- the re-check job
  client_id          uuid NOT NULL REFERENCES clients(id),
  previous_job_id    uuid NOT NULL REFERENCES jobs(id),
  kind               text NOT NULL CHECK (kind IN ('forecast','impact')),
  previous_ref       uuid NOT NULL,                            -- forecasts.id or forecast_impacts.id of the previous job
  period             text NOT NULL,
  result             text NOT NULL CHECK (result IN ('inside','above','below','happened','avoided_actions_done','did_not_happen')),
  actions_done       smallint, actions_total smallint,
  detail_enc         bytea NOT NULL,                           -- range, actual, display strings
  created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX one_check ON forecast_checks (job_id, kind, previous_ref, period);

-- ============ 2. Row-level security (02 §5.3; same rule as 0006: ENABLE + FORCE + <table>_client) ============
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['forecasts','forecast_backtests','forecast_impacts','forecast_actions','forecast_checks'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_client', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id))',
                   t || '_client', t);
  END LOOP;
END $$;

-- ============ 3. Grants (as 0006: rows code writes are read-only for the API) ============
GRANT SELECT ON forecasts, forecast_backtests, forecast_impacts, forecast_actions, forecast_checks TO tivor_api;

-- ============ 4. Closed lists gain the forecast values (02 §5.5b "Additive changes", 15 §14.6) ============
-- recommendations.subject_type += forecast_impact, forecast_action.
ALTER TABLE recommendations DROP CONSTRAINT recommendations_subject_type_check;
ALTER TABLE recommendations ADD CONSTRAINT recommendations_subject_type_check CHECK (subject_type IN (
  'question','escalation','issue','signoff_item','disagreement','playbook_action','solution_action',
  'solution','build_check',
  'forecast_impact',     -- 10c: the impact's proof block (strength and proof, no options: option_id NULL; 15 §12.6)
  'forecast_action'));   -- 10c: an action now; option_id = 'act_now'
-- A forecast_impact block has no options (SCHEMAS-2026-10-02b §12.6), so it joins the subjects whose option_id is NULL.
ALTER TABLE recommendations DROP CONSTRAINT recommendations_check1;
ALTER TABLE recommendations ADD CONSTRAINT recommendations_check1
  CHECK ((option_id IS NULL) = (subject_type IN ('playbook_action','solution_action','forecast_impact')));

-- tasks.kind += forecast_write, forecast_test.
ALTER TABLE tasks DROP CONSTRAINT tasks_kind_check;
ALTER TABLE tasks ADD CONSTRAINT tasks_kind_check CHECK (kind IN (
  'checklist_email','checklist_test','intake_test','scope','scope_blind','recipe',
  'recipe_test','read_b','extraction_test','resolve_third','diagnose','freeze_test',
  'label_vote','label_test','compute_test','questions_write','questions_test',
  'analyse','analyse_blind','attack_story','attack_claims','analyst_reply',
  'write_playbook','write_panel','write_test','final_visual_test','ship_email','ship_test',
  'radar','radar_test','design_solution','solution_test','build_spec',
  'compose_dashboard','dashboard_test','followup_plan',
  'forecast_write','forecast_test',
  'match_propose','match_test','person_vote'));   -- + Integrate-I1's values (merge 2026-10-28)

-- slices.kind += forecast_candidates (route fact_sheet), forecast_rendered (route rendered_text).
ALTER TABLE slices DROP CONSTRAINT slices_kind_check;
ALTER TABLE slices ADD CONSTRAINT slices_kind_check CHECK (kind IN (
  'file','problem','file_list','area_list','party_list','claims_package','fact_sheet','verify_api',
  'rendered_text','screenshot','question_candidates','checklist_rows','records_of','recipe','gate_evidence',
  'forecast_candidates','forecast_rendered',
  'match_candidates'));   -- + Integrate-I1's values (merge 2026-10-28)

-- job_steps.sub_step += 10c (10a, 10b and 12b unchanged).
ALTER TABLE job_steps DROP CONSTRAINT job_steps_sub_step_check;
ALTER TABLE job_steps ADD CONSTRAINT job_steps_sub_step_check CHECK (sub_step IN ('a','b','c'));
ALTER TABLE job_steps DROP CONSTRAINT job_steps_check;
ALTER TABLE job_steps ADD CONSTRAINT job_steps_check CHECK (sub_step IS NULL OR ((step_no = 8 AND sub_step = 'a')
  OR (step_no = 10 AND sub_step IN ('a','b','c')) OR (step_no = 12 AND sub_step = 'b')));

-- human_decisions.kind += skip_forecast, show_forecasts_only (list as 0004 left it).
ALTER TABLE human_decisions DROP CONSTRAINT human_decisions_kind_check;
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_kind_check CHECK (kind IN (
  'confirm_scope','confirm_recipe','map_columns','confirm_intake',
  'exclude_file','mark_unproven','send_back','judge_issue',
  'decide_label','retry','label_by_hand','choose_areas',
  'edit_draft','skip_checklist','edit_wording','edit_text',
  'report_bug','refreeze','retry_publish','reassign_writer',
  'release_for_analysis',
  'skip_forecast','show_forecasts_only',
  'confirm_metric_ids'));   -- + Integrate-I1's values (merge 2026-10-28)

-- client_facts.kind += the forecast event kinds (fields {direction, amount, date, label, one_off, source} live in
-- the fact's value, 15 §14.6).
ALTER TABLE client_facts DROP CONSTRAINT client_facts_kind_check;
ALTER TABLE client_facts ADD CONSTRAINT client_facts_kind_check CHECK (kind IN (
  'owner_fact','question_answer','classification','alias','rate','unit','formula','routing','exclusion',
  'related_party','goal',
  'known_event','planned_change','business_change','safety_floor','credit_terms','facility'));

-- Not changed here (recorded in the P0-A report): findings.category has no CHECK in 0001 (the closed list is
-- enforced in code); radar_items has no suppress_reason column in 02 §5.5, so "suppress_reason += in_whats_coming"
-- has nothing to extend; notifications.kind is unchanged by the spec.
