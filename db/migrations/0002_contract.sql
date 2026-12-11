-- 0002_contract.sql: tables added by build/02-ARCHITECTURE.md §5.5, copied as written.

-- ============ 0002_contract.sql ============

-- AI apps that hold Tivor tokens (03 §4.5). Never a vendor credential.
CREATE TABLE oauth_clients (
  client_id        text PRIMARY KEY,                    -- OAuth client_id (URL for CIMD clients)
  display_name     text NOT NULL,                       -- 'Claude Team connector', 'Claude Code', 'Codex', ...
  vendor           vendor_t,                            -- NULL until approved
  registration     text NOT NULL CHECK (registration IN ('pre_registered','cimd','dcr')),
  org_connector    boolean NOT NULL DEFAULT false,      -- true = Tivor's Team/Business org connector (plan tag business_verified)
  redirect_uris    text[] NOT NULL,
  status           text NOT NULL CHECK (status IN ('pending','approved','blocked')),
  approved_by      uuid REFERENCES users(id),
  approved_at      timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE ai_connections ADD FOREIGN KEY (oauth_client_id) REFERENCES oauth_clients(client_id);
CREATE TABLE refresh_tokens (                           -- hashes only, for revocation (03 §4.4)
  token_hash   bytea PRIMARY KEY,
  user_id      uuid NOT NULL REFERENCES users(id),
  client_id    text NOT NULL REFERENCES oauth_clients(client_id),
  issued_at    timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz,
  expires_at   timestamptz NOT NULL,
  revoked_at   timestamptz
);

-- Work sessions: how the server tells fresh AI conversations apart (03 §6.2).
CREATE TABLE work_sessions (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- shown to the AI as ws_<base32>
  user_id            uuid NOT NULL REFERENCES users(id),
  oauth_client_id    text NOT NULL REFERENCES oauth_clients(client_id),
  vendor             vendor_t NOT NULL,
  surface            text NOT NULL CHECK (surface IN ('claude_web','claude_desktop','claude_mobile',
                                                      'claude_code','chatgpt_web','codex')),
  canary             text NOT NULL,                     -- e.g. 'amber-falcon-91'
  model_self_report  text,
  started_at         timestamptz NOT NULL DEFAULT now(),
  last_used_at       timestamptz NOT NULL DEFAULT now(),
  expires_at         timestamptz NOT NULL               -- idle 2 h (default)
);
ALTER TABLE leases ADD FOREIGN KEY (work_session_id) REFERENCES work_sessions(id);
-- slice_serves (§5.4) is the "task fetches" log: every slice served under a lease, i.e. the route evidence.

-- Saved format templates: a recipe PAIR proved by a full 4-layer pass (04 §6.5, D-30).
CREATE TABLE recipe_templates (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  format_fingerprint  text NOT NULL,
  recipe_a_id         uuid NOT NULL REFERENCES recipes(id),
  recipe_b_id         uuid NOT NULL REFERENCES recipes(id),
  proof               text NOT NULL CHECK (proof IN ('full','single_source')),
  proven_on_file_id   uuid NOT NULL REFERENCES files(id),
  client_id           uuid REFERENCES clients(id),      -- NULL = shared (no client values inside)
  status              text NOT NULL CHECK (status IN ('active','retired')),
  created_at          timestamptz NOT NULL DEFAULT now(),
  CHECK (recipe_a_id <> recipe_b_id)
);

-- Escalations: one card per escalated step, with the choices allowed (04 §2.4, §3).
CREATE TABLE escalations (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id        uuid NOT NULL REFERENCES jobs(id),
  client_id     uuid NOT NULL REFERENCES clients(id),
  job_step_id   uuid NOT NULL REFERENCES job_steps(id),
  reason        text NOT NULL CHECK (reason IN ('retry_limit','stagnation','stop_failure','bad_shape_twice')),
  evidence_key  text NOT NULL,
  choices       text[] NOT NULL,                        -- subset of human_decisions.kind allowed here
  decision_id   uuid REFERENCES human_decisions(id),
  opened_at     timestamptz NOT NULL DEFAULT now(),
  closed_at     timestamptz
);

-- Pseudonym map for tasks of steps 9–13 (§14.2). Real names never leave this table in those tasks.
CREATE TABLE pseudonyms (
  job_id          uuid NOT NULL REFERENCES jobs(id),
  client_id       uuid NOT NULL REFERENCES clients(id),
  party_key_hash  bytea NOT NULL,                       -- same HMAC as label_memory
  pseudonym       text NOT NULL,                        -- 'Supplier AF', 'Customer BC' (letters only, no digits; CLAUDE.md §9.2 item 77)
  real_name_enc   bytea NOT NULL,
  PRIMARY KEY (job_id, party_key_hash),
  UNIQUE (job_id, pseudonym)
);

-- Question answer history: every change of an answer is a new row (05 §6.5).
CREATE TABLE question_answers (
  id            bigserial PRIMARY KEY,
  question_id   uuid NOT NULL REFERENCES questions(id),
  client_id     uuid NOT NULL REFERENCES clients(id),
  answer        text NOT NULL CHECK (answer IN ('A','B','C','D','assumption')),
  note_enc      bytea,
  answered_by   uuid REFERENCES users(id),             -- NULL = timeout turned it into an assumption
  via           text NOT NULL CHECK (via IN ('web','panel','elicitation','timeout')),
  intent_id     uuid REFERENCES intents(id),
  answered_at   timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE questions ADD COLUMN finished_at timestamptz;   -- "questions.finish": the person is done with this sitting

-- Production deny-list: hashes of files that must never appear in staging or tests (07 §2.4).
CREATE TABLE prod_file_hashes (
  sha256      bytea PRIMARY KEY,
  added_at    timestamptz NOT NULL DEFAULT now()
);

-- Paperwork records checked by the per-client pre-flight (07 §2.4, §12).
CREATE TABLE vendor_terms (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  vendor         vendor_t NOT NULL,
  kind           text NOT NULL CHECK (kind IN ('dpa','commercial_terms','zero_retention')),
  doc_sha256     bytea NOT NULL,
  effective_from date NOT NULL,
  checked_by     uuid NOT NULL REFERENCES users(id),
  checked_at     timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE engagement_letters (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id       uuid NOT NULL REFERENCES clients(id),
  version         text NOT NULL,
  subprocessors   text[] NOT NULL,                      -- must include the AI vendor of every job
  doc_sha256      bytea NOT NULL,
  signed_on       date NOT NULL,
  recorded_by     uuid NOT NULL REFERENCES users(id),
  recorded_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (client_id, version)
);

-- Support tickets from "Report a problem" (07 §16.2; tool pg_report_problem).
CREATE TABLE problem_tickets (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  reported_by   uuid NOT NULL REFERENCES users(id),
  job_id        uuid REFERENCES jobs(id),
  client_id     uuid REFERENCES clients(id),
  via           text NOT NULL CHECK (via IN ('web','mcp')),
  kind          text NOT NULL CHECK (kind IN ('wrong_number','wrong_words','stuck','access','other')),
  text_enc      bytea NOT NULL,                         -- encrypted with the client DEK when client_id is set
  severity      text CHECK (severity IN ('sev1','sev2','sev3','sev4')),
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open','triaged','fixed','wont_fix')),
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Notification preferences (05 §12). In-app always on; email optional per kind.
CREATE TABLE notification_prefs (
  user_id   uuid NOT NULL REFERENCES users(id),
  kind      text NOT NULL,                              -- questions_ready, signoff_needed, files_missing, waiting_ai, escalated
  email     boolean NOT NULL DEFAULT true,
  PRIMARY KEY (user_id, kind)
);

-- pg_verify queries and results (04 §13.3); submissions cite query_ids and code re-runs them.
CREATE TABLE verify_queries (
  id            text PRIMARY KEY,                       -- 'VQ-…'
  job_id        uuid NOT NULL REFERENCES jobs(id),
  client_id     uuid NOT NULL REFERENCES clients(id),
  task_id       uuid REFERENCES tasks(id),
  mode          text NOT NULL CHECK (mode IN ('blind','normal')),
  fn            text NOT NULL CHECK (fn IN ('recompute','explain','records','controls','open_locator','sources_uses')),
  args          jsonb NOT NULL,
  result_r2_key text NOT NULL,
  result_sha256 bytea NOT NULL,
  efm_sha256    bytea,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- ============ Change C: recommendations with proof (owner decision 2026-10-02, R-163) ============
-- One row per judgement shown to a person. Shown only after code confirmed EVERY evidence row (status 'shown').
CREATE TABLE recommendations (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id             uuid NOT NULL REFERENCES jobs(id),
  client_id          uuid NOT NULL REFERENCES clients(id),
  subject_type       text NOT NULL CHECK (subject_type IN (
                       'question',          -- step 9 (and gate questions, CLAUDE.md §9.2 item 92); option_id = option_key
                       'escalation',        -- steps 5 and 7 (and any escalated step); option_id = one of escalations.choices
                       'issue',             -- step 11 judgement issues; option_id = the judge decision
                       'signoff_item',      -- step 14 "Things to look at"; option_id = 'ok' | 'send_back' | 'note'
                       'disagreement',      -- step 5 third-method outcome; option_id = 'source_value' | 'cannot_settle'
                       'playbook_action',   -- step 12 playbook actions; option_id NULL (the action itself is the suggestion)
                       'solution_action',   -- dashboard Solution panel actions; option_id NULL
                       -- owner decision 2026-10-02 (second request); 'solution_action' above means a Solution-panel action,
                       -- 'solution' below means a Tivor solution (block 7 / playbook section 12):
                       'solution',          -- step 10b; option_id = the chosen option key (A–D: candidate patterns, then manual_only)
                       'build_check')),     -- step 10b build check; option_id = 'yes' | 'not_now'; the builder decides
  subject_id         uuid NOT NULL,                     -- questions.id | escalations.id | issues.id | disagreements.id | action id
                                                        -- | solutions.id | build_checks.id
  option_id          text,                              -- NULL only for playbook_action / solution_action
  strength           text NOT NULL CHECK (strength IN ('strong','moderate','weak')),
  rank               int,                               -- actions only: 1 = strongest; actions are ordered strongest-first
  reasoning_enc      bytea NOT NULL,                    -- "Why, in plain words": 1–3 sentences; numeral scan applies (figures
                                                        -- appear only as evidence rows or {{placeholders}})
  counter_evidence_enc bytea NOT NULL,                  -- the counter-evidence considered
  flip_condition_enc bytea NOT NULL,                    -- "What would change our mind": the extra data that would flip it
  created_by_task    uuid REFERENCES tasks(id),         -- the AI task that proposed it (questions_write, analyse, analyst_reply,
                                                        -- write_playbook, write_panel, resolve_third, diagnose; design_solution,
                                                        -- build_spec), or
  created_by_rule    text,                              -- a code rule id from registry/escalation_rules.yaml (04 §3.18a; e.g. 'label_escalation@v1',
                                                        -- 'signoff_footing_rounded@v1') for deterministic cases
  efm_version        int,                               -- EFM version its metric evidence was confirmed against
  status             text NOT NULL DEFAULT 'pending_confirm' CHECK (status IN
                       ('pending_confirm','shown','blocked','superseded')),
                       -- blocked = at least one evidence row failed confirmation: never shown, the task is rejected
                       --   (EVIDENCE_UNCONFIRMED) and re-queued within its retry limit
  tester_task        uuid REFERENCES tasks(id),         -- the step's tester that checked the four points (03 §6.9)
  tester_passed      boolean,
  decided_option_id  text,                              -- what the person chose
  followed           boolean,                           -- decided_option_id = option_id
  override_reason_enc bytea,                            -- required when followed = false; shown on the sign-off list
  decided_by         uuid REFERENCES users(id),
  decided_at         timestamptz,
  created_at         timestamptz NOT NULL DEFAULT now(),
  CHECK ((created_by_task IS NULL) <> (created_by_rule IS NULL)),
  CHECK ((option_id IS NULL) = (subject_type IN ('playbook_action','solution_action'))),
  CHECK (followed IS DISTINCT FROM false OR override_reason_enc IS NOT NULL),
  CHECK (status <> 'shown' OR tester_passed IS NOT FALSE)
);
CREATE UNIQUE INDEX one_live_recommendation ON recommendations (subject_type, subject_id)
  WHERE status IN ('pending_confirm','shown');

-- Proof items: every one is an exact figure with its source, clickable to the original. Code confirms each one
-- (recommend.confirm, §11.2) BEFORE the recommendation can become 'shown'.
CREATE TABLE recommendation_evidence (
  rec_id             uuid NOT NULL REFERENCES recommendations(id),
  client_id          uuid NOT NULL REFERENCES clients(id),
  ordinal            smallint NOT NULL,                 -- display order
  kind               text NOT NULL CHECK (kind IN ('file_locator','metric',
                                                   'pattern','component','past_build')),  -- owner decision 2026-10-02 (second
                                                        -- request): pattern only for subject 'solution' and 'build_check';
                                                        -- component and past_build only for 'build_check' (04 §6.7, §6.7a)
  ref                jsonb NOT NULL,                    -- file_locator: {"file_id","page","line_box"} | {"file_id","sheet","cell"} |
                                                        --   {"file_id","xpath"}; metric: {"metric_id","period_id"} in the EFM;
                                                        --   pattern: {"pattern_id"} (printed value = its cited sources);
                                                        --   component: {"component_id"}; past_build: {"build_check_id"} | {"opportunity_id"}
  printed_value_enc  bytea NOT NULL,                    -- file_locator: the characters as printed, read BY CODE at ref (the AI cites the locator only, 04 §6.7);
                                                        -- metric: the EFM display string, filled BY CODE (the AI cites the id only)
  confirmed          boolean NOT NULL DEFAULT false,    -- true only when code re-read the exact printed value at ref
  confirm_note       text,                              -- e.g. 'LOCATOR_MISMATCH', 'METRIC_UNKNOWN', 'EFM_VALUE_CHANGED'
  confirmed_at       timestamptz,
  PRIMARY KEY (rec_id, ordinal)
);
-- Trigger: recommendations.status may become 'shown' only when it has >= 1 evidence row and every row is confirmed.
-- A new EFM version re-runs confirmation for every 'shown' recommendation with metric evidence; a changed value
-- marks it 'superseded' and the owning step stale (CLAUDE.md §9.2 item 93).

-- ============ Change D: AI verification coverage per file (owner decision 2026-10-02, R-164) ============
-- One row per file per step-5 attempt. Written only by code (verify.plan + verify.coverage, §11.2). The single source
-- for "AI checked X of Y numbers" on the Job page, "How we checked this", panels C2/C7/C9 and the sign-off list.
CREATE TABLE file_verification (
  file_id              uuid NOT NULL REFERENCES files(id),
  client_id            uuid NOT NULL REFERENCES clients(id),
  job_id               uuid NOT NULL REFERENCES jobs(id),
  job_step_id          uuid NOT NULL REFERENCES job_steps(id),
  attempt              smallint NOT NULL,
  total_values         bigint NOT NULL,                 -- numeric values extracted from the file (amounts, balances, totals,
                                                        -- quantities, rates); dates and directions are checked the same ways
                                                        -- and counted in other_fields
  other_fields         bigint NOT NULL,
  records              bigint NOT NULL,                 -- records in the file (the 1,000-record rule reads this)
  code_reread          bigint NOT NULL,                 -- way 1: values re-read by code at their locator (must = total_values)
  reader_b_compared    bigint NOT NULL,                 -- way 2: values compared A vs B (must = total_values)
  ai_checked           bigint NOT NULL,                 -- way 3: values the step-5 AI verification pass checked against the original
  ai_route             route_t[] NOT NULL,              -- routes served to that pass (page_image, twin_format, cells_engine_b …)
  coverage_reason      text NOT NULL CHECK (coverage_reason IN (
                         'all_values_small_file',       -- ≤ full_check_max_records records (default 1,000): 100%
                         'check_every_number',          -- the job switch was on: 100%
                         'risk_based',                  -- larger file: totals + flagged + 95% of the money + boundaries + sample
                         'expanded_after_mismatch')),   -- a failure expanded one or more rules/columns to a full check
  check_every_number   boolean NOT NULL,                -- copy of jobs.check_every_number at plan time
  n_controls           bigint NOT NULL,                 -- printed totals, subtotals, opening/closing balances, control figures (100%)
  n_flagged            bigint NOT NULL,                 -- values flagged by any layer (100%)
  n_money_top          bigint NOT NULL,                 -- largest amounts covering money_share (default 95%) of the money
  money_share_covered  numeric(38,10),                  -- actual share covered (≥ the setting)
  n_boundary           bigint NOT NULL,                 -- records at a page or date-block boundary
  n_sample             bigint NOT NULL,                 -- random sample (default 919: 99% confidence that the error rate ≤ 0.5%)
  sample_seed          bytea NOT NULL,                  -- recorded so the sample can be re-drawn exactly
  mismatches           int NOT NULL DEFAULT 0,          -- AI-pass differences confirmed by code at the cited location
  expanded_rules       text[] NOT NULL DEFAULT '{}',    -- rule / column ids expanded to a full check after a failure
  plan_r2_key          text NOT NULL,                   -- the exact value list (ids + locators) the AI pass had to check
  summary_text         text NOT NULL,                   -- the plain sentence, built by code, no client names, e.g.
                                                        -- "AI checked 2,410 of 48,000 numbers (all totals, 95% of the money,
                                                        --  boundaries and a 919-row random sample). No differences."
  created_at           timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (file_id, job_step_id, attempt),
  CHECK (ai_checked <= total_values),
  CHECK (coverage_reason NOT IN ('all_values_small_file','check_every_number') OR ai_checked = total_values)
);
-- Step 5's gate (G5) requires: code_reread = total_values, reader_b_compared = total_values, ai_checked = the
-- plan's size, every mismatch settled (disagreements kind 'ai_verify_mismatch'), and no open sample failure.

-- ============ Change A: legacy .doc read directly, one row per engine (§6.1) ============
CREATE TABLE doc_engine_runs (
  file_id            uuid NOT NULL REFERENCES files(id),   -- the original .doc (the only file; source of record)
  client_id          uuid NOT NULL REFERENCES clients(id),
  engine             text NOT NULL CHECK (engine IN ('poi_hwpf','docexact','aspose_words')),
                                                           -- aspose_words only with the owner's approval (§6.1)
  engine_version     text NOT NULL,                        -- pinned version
  role               text NOT NULL CHECK (role IN ('primary','second')),
  sandbox_run_id     text NOT NULL,
  input_sha256       bytea NOT NULL,                       -- must equal files.sha256 (the original bytes)
  output_sha256      bytea NOT NULL,                       -- the engine's cell inventory JSON
  stories_found      text[] NOT NULL,                      -- main, footnotes, headers_footers, comments, textboxes, endnotes
  chars_total        bigint NOT NULL,                      -- characters in the piece table (CLX)
  chars_accounted    bigint NOT NULL,                      -- printed + deleted revision + field code + hidden + structure marks
  char_check_passed  boolean NOT NULL,                     -- every character accounted for exactly once
  created_at         timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (file_id, engine),
  CHECK (char_check_passed = (chars_accounted = chars_total))
);
-- Both engines must agree on every value (04 §5.6); a difference flags parser_disagreement and is settled by the third method.

-- ============ Owner decision 2026-10-02 (second request): dashboard templates, Tivor solutions, build checks, proactive ============
-- Names from build/CHANGE-SPEC-2026-10-02b.md (NAMES appendix); rules owned by chapters 09–11. Prose columns (*_enc) hold
-- AI or person text encrypted with the client DEK, like recommendations; AI text carries placeholders only, never a typed
-- figure (numeral scan), and code fills every number. Proof items reuse the evidence shape and the confirmation code of
-- recommendation_evidence (recommend.confirm, §11.2): a recommendation (solution, build check) stores them as
-- recommendation_evidence rows; a radar item or a solution story keeps them in proof_enc with proof_confirmed. For the kinds
-- pattern / component / past_build, "confirmed" means the id exists in an approved registry file or the row is in the
-- required state (04 §6.7, §6.7a). Every table has client_id, RLS enabled and forced with can_see_client (§5.4).

-- Dashboard spec versions (step 12b). Version 1 = the composer's submission after code validation; every person's edit
-- (dashboard.edit, C15) makes the next version. The client-facing schemas/api/dashboard.spec.v1.json instance is BUILT BY
-- CODE from the submission + registries + locked figures + tested panel + tested radar + client-visible solutions + edits.
CREATE TABLE dashboard_specs (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id             uuid NOT NULL REFERENCES jobs(id),
  client_id          uuid NOT NULL REFERENCES clients(id),
  version            int  NOT NULL CHECK (version >= 1),
  efm_version        int  NOT NULL,                     -- locked model version its metric refs resolved against
  industry_pack_id   text NOT NULL,                     -- registry/industries/<id>.yaml
  registry_sha       text NOT NULL,                     -- git SHA of modules.yaml, industries/, projections.yaml as used
  source             text NOT NULL CHECK (source IN ('composer','person_edit')),
  created_by_task    uuid REFERENCES tasks(id),         -- compose_dashboard (source = composer)
  created_by         uuid REFERENCES users(id),         -- the person (source = person_edit)
  ai_spec_r2_key     text,                              -- the dashboard_spec.v1 submission (composer only; encrypted)
  spec_r2_key        text NOT NULL,                     -- the built dashboard.spec.v1 instance (encrypted)
  spec_sha256        bytea NOT NULL,
  validation         jsonb NOT NULL,                    -- code checks [{check_id, pass, note}]: modules registered and allowed, metrics
                                                        -- proved, hero first, cap, at most one table, branches covered, scans, proof confirmed
  valid              boolean NOT NULL,
  self_test_passed   boolean,                           -- dashboard selfTest in headless Chromium (§12.2)
  tester_task        uuid REFERENCES tasks(id),         -- dashboard_test (G12b); later person edits are re-validated by code only
  status             text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','current','superseded','rejected')),
  created_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, version),
  CHECK ((source = 'composer') = (created_by_task IS NOT NULL)),
  CHECK ((source = 'person_edit') = (created_by IS NOT NULL)),
  CHECK (status <> 'current' OR valid)
);
CREATE UNIQUE INDEX one_current_dashboard_spec ON dashboard_specs (job_id) WHERE status = 'current';

-- Each person's dashboard edit: add / remove / reorder / retitle a module, pin the hero. An edit that fails code
-- validation is refused and never stored. The sign-off list shows the final version and every row here.
CREATE TABLE dashboard_spec_edits (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           uuid NOT NULL REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  from_spec_id     uuid NOT NULL REFERENCES dashboard_specs(id),
  to_spec_id       uuid NOT NULL REFERENCES dashboard_specs(id),
  op               text NOT NULL CHECK (op IN ('add','remove','reorder','retitle','pin_hero')),
  module_id        text NOT NULL,                       -- registry/modules.yaml id
  position         smallint,                            -- add / reorder: new display position (0 = hero)
  title_enc        bytea,                               -- retitle: the new title (plain words; banned-word and numeral scans)
  edited_by        uuid NOT NULL REFERENCES users(id),  -- the job owner or an analyst on the job (action dashboard.edit)
  via              text NOT NULL CHECK (via IN ('web','panel','elicitation')),
  intent_id        uuid REFERENCES intents(id),
  edited_at        timestamptz NOT NULL DEFAULT now(),
  CHECK ((op = 'retitle') = (title_enc IS NOT NULL)),
  CHECK (op NOT IN ('add','reorder') OR position IS NOT NULL)
);

-- Opportunity radar (step 10a): up to max_items (default 3, owner can change) issues the client did not ask about,
-- chosen from candidates code found with registry/radar_rules.yaml. Shown (dashboard block 6, playbook) only after
-- radar_test passes (G10a).
CREATE TABLE radar_items (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           uuid NOT NULL REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  efm_version      int NOT NULL,
  candidate_id     text NOT NULL,                       -- served by code
  rule_id          text NOT NULL,                       -- registry/radar_rules.yaml
  rank             smallint NOT NULL CHECK (rank >= 1), -- 1 = strongest (array order of radar.v1)
  figure_ref       text NOT NULL,                       -- <metric_id>@<period_id>, or the served forecast reference; code renders it
  tag              char(1) NOT NULL CHECK (tag IN ('V','D','A')),
  is_forecast      boolean NOT NULL,                    -- true: always labelled "forecast", with its assumptions
  headline_enc     bytea NOT NULL,                      -- headline_tpl, why_tpl, next_step_tpl, owner_role_tpl (placeholders only)
  why_enc          bytea NOT NULL,
  next_step_enc    bytea NOT NULL,
  owner_role_enc   bytea NOT NULL,
  proof_enc        bytea NOT NULL,                      -- 1–4 proof items (file_locator | metric), recommendation_evidence shape
  proof_confirmed  boolean NOT NULL DEFAULT false,      -- code confirmed every proof item
  created_by_task  uuid NOT NULL REFERENCES tasks(id),  -- radar
  tester_task      uuid REFERENCES tasks(id),           -- radar_test
  status           text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','tested','shown','rejected','superseded')),
  created_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, efm_version, candidate_id),
  CHECK (status NOT IN ('tested','shown') OR proof_confirmed)
);

-- Tivor solutions (step 10b; "Making the fixes stick": dashboard block 7 and playbook section 12). One row per main
-- problem, created by code before design_solution runs. Its recommendation (options = candidate patterns, then
-- manual_only) is a recommendations row with subject_type 'solution'. Statuses = the NAMES appendix words (tool #111).
CREATE TABLE solutions (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  efm_version       int NOT NULL,
  problem_id        text NOT NULL,                      -- the finding id of the main problem
  ordinal           smallint NOT NULL,                  -- default tab order in block 7 (the spec's solution_order may reorder)
  options           jsonb NOT NULL,                     -- [{option_key A–D, pattern_id}] as served (ids only)
  pattern_id        text,                               -- the recommended pattern (registry/solution_patterns.yaml); NULL = manual_only
  kinds             text[] NOT NULL DEFAULT '{}'
                      CHECK (kinds <@ ARRAY['software','ai_assistant','automation','hardware','connection']::text[]),
  hardware_needed   boolean NOT NULL DEFAULT false,
  name_enc          bytea,                              -- name_tpl; NULL when manual_only
  story_enc         bytea,                              -- story parts 1–5 (*_tpl, placeholders only; parts 6–8 are code's fixed
                                                        -- text, shown only after a builder confirmed); NULL when manual_only
  claims_enc        bytea,                              -- claims[] {claim_id, sentence_ref, cites, tag}; set by the design_solution
                                                        -- submission (the row exists before the task runs)
  proof_enc         bytea,                              -- story part 1 proof items (recommendation_evidence shape)
  proof_confirmed   boolean NOT NULL DEFAULT false,
  rec_id            uuid REFERENCES recommendations(id),  -- subject_type 'solution'
  created_by_task   uuid REFERENCES tasks(id),          -- design_solution
  tester_task       uuid REFERENCES tasks(id),          -- solution_test (G10b)
  status            text NOT NULL DEFAULT 'draft' CHECK (status IN (
                      'draft','tested','waiting_build_check','confirmed','not_now','shown','superseded')),
                      -- draft → tested (solution_test passed) → waiting_build_check (build_spec accepted) → confirmed |
                      -- not_now (the builder's answer; no partner answer, C7 #7) → shown (delivered). A manual_only solution stops at tested.
  client_visible    boolean NOT NULL DEFAULT false,     -- set by code only: true exactly when a builder answered yes
  left_out_reason   text CHECK (left_out_reason IN ('manual_only','not_tested','not_now','no_answer_in_time')),
                                                        -- why it is not shown; 'no_answer_in_time' is listed on the sign-off list
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, efm_version, problem_id),
  CHECK ((pattern_id IS NULL) = (story_enc IS NULL)),
  CHECK (client_visible = (status IN ('confirmed','shown'))),
  CHECK (status <> 'shown' OR proof_confirmed)
);

-- Projection definition per solution (change E). Code works out every output from the verified baseline (V/D), the
-- registered lever ranges (A, with cited sources) and, for build.* terms, the builder's confirmed estimate. The same
-- inputs go to the browser evaluator (§12.2); nothing here is an AI number.
CREATE TABLE projections (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  solution_id       uuid NOT NULL REFERENCES solutions(id),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  formula_set_id    text NOT NULL,                      -- registry/projections.yaml, named by the pattern
  registry_sha      text NOT NULL,
  efm_version       int NOT NULL,
  baseline          jsonb NOT NULL,                     -- [{input_id, metric_ref}] (ids only; values come from the EFM)
  levers            jsonb NOT NULL,                     -- [{lever_id, range_id}] (min, max, step, scenarios and sources from the registry)
  why_ranges_enc    bytea NOT NULL,                     -- why_this_range_tpl per lever
  build_check_id    uuid,                               -- FK below; set once a builder answered
  outputs_enc       bytea,                              -- code-computed outputs per scenario (cautious | expected | ambitious) as
                                                        -- decimal strings + display strings: the playbook's static table, the
                                                        -- {{pj:…}} placeholders and the cross-artefact check read these
  computed_at       timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (solution_id, efm_version)
);

-- Build check (change F): the platform asks Tivor engineering "Can we build this?". One row per tested solution that
-- recommends a pattern. Carries the least client detail needed: never the client's name, party or person names or account
-- numbers (build_spec passed the name scans); industry pack, country, and scale figures rendered by code.
CREATE TABLE build_checks (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  solution_id       uuid NOT NULL REFERENCES solutions(id),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  client_code       text NOT NULL,                      -- the opaque clients.code (never the name)
  industry_pack_id  text NOT NULL,
  country           country_t NOT NULL,
  spec_enc          bytea NOT NULL,                     -- the accepted build_spec.v1: problem summary, what it does, users, data in and
                                                        -- out, integrations, hardware, AI parts, out of scope, builder questions, reuse
  scale_enc         bytea NOT NULL,                     -- scale_refs rendered by code as display strings
  rec_id            uuid REFERENCES recommendations(id),  -- subject_type 'build_check' (yes | not_now, with proof)
  created_by_task   uuid NOT NULL REFERENCES tasks(id), -- build_spec
  status            text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','answered','expired','cancelled')),
                                                        -- expired = no answer by wait_until; delivery went ahead without it
  opened_at         timestamptz NOT NULL DEFAULT now(),
  wait_until        timestamptz,                        -- opened_at + build_check_wait_hours (job snapshot); NULL = "wait" (§5.6)
  answer            text CHECK (answer IN ('yes','not_now')),
  weeks_low         smallint CHECK (weeks_low >= 0),
  weeks_high        smallint,
  currency          char(3) CHECK (currency IN ('INR','USD')),  -- filled by code from clients.currency (default, owner can change)
  cost_low          numeric(38,6),
  cost_high         numeric(38,6),
  running_monthly   numeric(38,6),
  team_enc          bytea,
  risks_enc         bytea,
  reuse_enc         bytea,
  reason_enc        bytea,                              -- required when the answer differs from the recommendation (tool #118)
  answered_by       uuid REFERENCES users(id),          -- a builder, or an admin acting as builder (CHECK trigger on users.roles)
  answered_via      text CHECK (answered_via IN ('web','panel','elicitation')),
  intent_id         uuid REFERENCES intents(id),
  answered_at       timestamptz,
  last_reminded_at  timestamptz,                        -- buildCheck.remind: at most once per 4 h per check
  UNIQUE (solution_id),
  CHECK ((status = 'answered') = (answer IS NOT NULL)),
  CHECK (answer IS NULL OR (answered_by IS NOT NULL AND answered_at IS NOT NULL)),
  CHECK (answer IS NULL OR answer = 'not_now' OR (                    -- estimate required for yes
           weeks_low IS NOT NULL AND weeks_high IS NOT NULL AND weeks_high >= weeks_low AND currency IS NOT NULL
           AND cost_low IS NOT NULL AND cost_high IS NOT NULL AND cost_high >= cost_low AND running_monthly IS NOT NULL
           AND team_enc IS NOT NULL AND risks_enc IS NOT NULL AND reuse_enc IS NOT NULL))
);
ALTER TABLE projections ADD FOREIGN KEY (build_check_id) REFERENCES build_checks(id);
-- On an answer (action buildCheck.answer, under the builder's own RLS): one transaction writes the answer fields, the
-- recommendation's decided_option_id / followed / override_reason_enc and the audit row. Then the code job
-- `buildcheck.apply` (tivor_worker, app.client_id set; the builder never sees solutions) sets solutions.status and
-- client_visible, projections.build_check_id and outputs_enc, and creates the opportunities row for yes.

-- Follow-ups (step 15 followup_plan, then daily; change G): 30/60/90-day check-ins, a playbook action's date passed, a
-- forecast threshold near, "re-check with new data", radar re-checks. Code computes every due date from the rule's anchor
-- and offset; an AI never types a date.
CREATE TABLE followups (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  followup_key      text NOT NULL,
  kind              text NOT NULL CHECK (kind IN ('checkin','action_due','forecast_near','recheck_data','radar_recheck')),
  rule_id           text NOT NULL,                      -- registry/followup_rules.yaml
  source_ref        text NOT NULL,                      -- action:<id> | radar:<id> | forecast:<candidate_id> | job
  metric_refs       text[] NOT NULL CHECK (cardinality(metric_refs) >= 1),
  title_enc         bytea NOT NULL,                     -- title_tpl; body = what_to_check, data_needed, next_step (placeholders only)
  body_enc          bytea NOT NULL,
  owner_role        text NOT NULL CHECK (owner_role IN ('owner','admin')),
  due_on            date NOT NULL,                      -- computed by code
  status            text NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','snoozed','cancelled')),
  snoozed_until     date,
  note_enc          bytea,                              -- the note given with done / snooze (required)
  done_by           uuid REFERENCES users(id),
  done_via          text CHECK (done_via IN ('web','panel','elicitation')),
  done_at           timestamptz,
  created_by_task   uuid REFERENCES tasks(id),          -- followup_plan
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, followup_key),
  CHECK ((status = 'snoozed') = (snoozed_until IS NOT NULL)),
  CHECK (status NOT IN ('done','snoozed') OR (done_by IS NOT NULL AND note_enc IS NOT NULL))
);
CREATE INDEX ON followups (due_on) WHERE status IN ('open','snoozed');

-- Opportunities board (C19, opportunities.html): one row per confirmed solution (builder answered yes).
CREATE TABLE opportunities (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  build_check_id    uuid NOT NULL UNIQUE REFERENCES build_checks(id),
  solution_id       uuid NOT NULL REFERENCES solutions(id),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  stage             text NOT NULL DEFAULT 'proposed'
                      CHECK (stage IN ('proposed','client_interested','building','live','closed')),
  projected_enc     bytea,                              -- Expected-scenario projected value (code display strings), labelled as a projection
  note_enc          bytea,                              -- the latest note; every change is also an audit row (opportunity.update)
  history_enc       bytea,                              -- earlier {stage, note, by, at} entries, append-only in code
  updated_by        uuid REFERENCES users(id),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  created_at        timestamptz NOT NULL DEFAULT now()
);

-- Builder policies (least client detail; §5.3). Permissive policies OR with the can_see_client policy of §5.4.
CREATE FUNCTION app_is_builder() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER AS $$
  SELECT EXISTS (SELECT 1 FROM users u WHERE u.id = app_user() AND u.status = 'active'
                   AND u.roles && ARRAY['builder','admin']::role_t[])
$$;
CREATE POLICY build_checks_builder_read   ON build_checks  FOR SELECT USING (app_is_builder());
CREATE POLICY build_checks_builder_answer ON build_checks  FOR UPDATE USING (app_is_builder()) WITH CHECK (app_is_builder());
CREATE POLICY opportunities_builder_read  ON opportunities FOR SELECT USING (app_is_builder());
CREATE POLICY opportunities_builder_stage ON opportunities FOR UPDATE USING (app_is_builder()) WITH CHECK (app_is_builder());
CREATE POLICY recs_builder_read   ON recommendations FOR SELECT USING (subject_type = 'build_check' AND app_is_builder());
CREATE POLICY recs_builder_decide ON recommendations FOR UPDATE USING (subject_type = 'build_check' AND app_is_builder())
                                                     WITH CHECK (subject_type = 'build_check' AND app_is_builder());
CREATE POLICY rec_evidence_builder_read ON recommendation_evidence FOR SELECT
  USING (app_is_builder() AND EXISTS (SELECT 1 FROM recommendations r WHERE r.id = rec_id AND r.subject_type = 'build_check'));
-- Rows are inserted by code (build_spec acceptance, buildcheck.apply), never through a builder policy.
-- The api returns builder views only through column lists that leave out client names (C16, C19); the client's name on
-- the Opportunities board is added for admins only.

-- API idempotency (§19.3).
CREATE TABLE idempotency_keys (
  key_hash      bytea NOT NULL,
  user_id       uuid NOT NULL REFERENCES users(id),
  action_id     text NOT NULL,
  request_sha   bytea NOT NULL,
  response_enc  bytea NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),     -- kept 24 h
  PRIMARY KEY (user_id, key_hash)
);
