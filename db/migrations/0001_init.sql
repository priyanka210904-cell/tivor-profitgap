-- 0001_init.sql: the data model, copied from build/02-ARCHITECTURE.md §5.4 (tables, triggers, row-level security).
-- Two fixes needed for it to run on Postgres (recorded in build/PROGRESS.md under "Deviations"):
--   1. role names pg_* -> tivor_* (Postgres reserves names starting with pg_).
--   2. plpgsql variable 'strict' -> 'is_strict' ('strict' is a reserved word in plpgsql).
-- Row-level security is shown for one table (files), as in the spec; Phase 2 repeats it for every table with client_id.

-- ============ 0. Setup ============
CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid(), digest()
CREATE EXTENSION IF NOT EXISTS citext;

CREATE TYPE role_t        AS ENUM ('admin','analyst','reviewer','builder');
  -- builder = Tivor engineering: answers build checks, moves Opportunities stages; sees least client detail (§5.3, §7.2).
  -- Owner decision 2026-10-02 (second request). An admin may also act as builder.
CREATE TYPE vendor_t      AS ENUM ('claude','chatgpt');
CREATE TYPE country_t     AS ENUM ('IN','US');
CREATE TYPE source_t      AS ENUM ('direct','bankfeed','export','document','scan');
CREATE TYPE format_t      AS ENUM ('csv','tsv','txt','xlsx','xlsm','xls','xlsb','docx','doc',
                                   'pdf','xml_tally','ofx','xbrl','ixbrl','connector_json','image');
  -- 'ofx' covers .ofx, .qfx and .qbo bank downloads (all OFX); files.original_ext keeps the real extension.
  -- 'txt' covers delimited and fixed-width text. 'image' = .jpg .jpeg .png .heic .tif .tiff (change A type 5).
CREATE TYPE trust_t       AS ENUM ('full','single','look','unverified','not_supported','not_started');
  -- not_supported = scan / image-only file (04 §7.2); never counted in the job's weakest label
CREATE TYPE job_status_t  AS ENUM ('draft','waiting_files','running','waiting_ai','waiting_human',
                                   'escalated','in_review','approved','shipping','delivered',
                                   'recalled','cancelled','archived','purged');
  -- recalled = a delivered job whose publication was withdrawn (07 RB-02/RB-08; action publications.withdraw)
CREATE TYPE step_status_t AS ENUM ('locked','ready','working','waiting_ai','waiting_person','testing',
                                   'gating','passed','passed_marked','failed','retrying','escalated',
                                   'excluded','excluded_unproven','skipped','stale');
  -- passed_marked = AREA rows only: shipped marked "Couldn't verify" by a person (D-40; CLAUDE.md §9.2 item 55).
  -- excluded_unproven = FILE rows only: a person chose mark_unproven for a file whose money never tied.
  -- skipped = not needed (step 0 with files attached, step 3 with a saved template, step 9 with no
  -- questions), always with a reason.
  -- stale = the row ran on inputs that have since changed (late file, send-back, new EFM version); it returns to
  -- ready with attempt = 0 and rerun_reason set (CLAUDE.md §9.2 item 93).
CREATE TYPE task_status_t AS ENUM ('queued','claimed','submitted','accepted','rejected','escalated',
                                   'expired','cancelled');
CREATE TYPE model_tier_t  AS ENUM ('judgment','standard','light');      -- 03 §10.3
CREATE TYPE route_t       AS ENUM ('text_layer','cells','twin_format','page_image','method',
                                   'checklist','cross_vendor','code',
                                   'code_engine_a','cells_engine_b','text_engine_b',      -- readers (CLAUDE.md §9.2 item 58)
                                   'blind','claims_package','verify_api','rendered_text',  -- non-file task inputs
                                   'screenshot','party_list','records_of','fact_sheet');
  -- slice kind → slices.kind + route_t: the one mapping table is 03 §6.4 (CLAUDE.md §9.2 item 87).
  -- Which pairs count as "different" for each step: 03 §6.5.
CREATE TYPE layer_t       AS ENUM ('a_code','b_readers','c_twins','d_tester');
CREATE TYPE outcome_t     AS ENUM ('ok','refused','error');
CREATE TYPE actor_t       AS ENUM ('person','ai_session','code','client_viewer','system');
CREATE TYPE channel_t     AS ENUM ('web','mcp','code','dashboard','connector','system','api');   -- 'api': Tivor Live API audit rows (17 §19)
CREATE TYPE plan_t        AS ENUM ('claude_team','claude_enterprise','chatgpt_business',
                                   'chatgpt_enterprise','personal_test_only');

-- ============ 1. People ============
CREATE TABLE users (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workos_user_id      text UNIQUE NOT NULL,
  email               citext UNIQUE NOT NULL,
  display_name        text NOT NULL,
  roles               role_t[] NOT NULL CHECK (cardinality(roles) >= 1),
  status              text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
  working_hours       jsonb NOT NULL,                  -- {"tz":"<IANA zone of this person>","start":"07:00","end":"21:00"}
                                                       -- tz set at invite; start/end default 07:00–21:00 local (03 §7.2)
  max_leases          int  NOT NULL DEFAULT 25 CHECK (max_leases BETWEEN 0 AND 100),
  monthly_ai_hours_budget numeric(6,1) NOT NULL DEFAULT 40 CHECK (monthly_ai_hours_budget >= 0), -- per-worker budget (D-48), sum of lease time
  created_at          timestamptz NOT NULL DEFAULT now(),
  last_web_seen_at    timestamptz
);

-- Presence: AI tasks may only be claimed while a person is actually working (D-15, R-067; 03 §7.2).
-- One row per person; a claim needs last_human_signal_at within settings.presence_window_minutes (15)
-- and now() inside users.working_hours. There is no shift table.
CREATE TABLE presence (
  user_id               uuid PRIMARY KEY REFERENCES users(id),
  last_human_signal_at  timestamptz NOT NULL,
  last_signal_kind      text NOT NULL CHECK (last_signal_kind IN ('web_heartbeat','human_commit','checkin','elicitation'))
);

CREATE TABLE web_sessions (                             -- browser sessions (web UI and dashboard viewers)
  id_hash            bytea PRIMARY KEY,                 -- SHA-256 of the random cookie value
  user_id            uuid REFERENCES users(id),         -- team member, or
  viewer_id          uuid,                              -- client viewer (FK added by ALTER after the triggers)
  workos_session_id  text NOT NULL,
  created_at         timestamptz NOT NULL DEFAULT now(),
  last_seen_at       timestamptz NOT NULL DEFAULT now(),
  expires_at         timestamptz NOT NULL,              -- 12 h absolute; idle 30 min checked in code
  step_up_at         timestamptz,                       -- last password + code re-check
  revoked_at         timestamptz,
  CHECK ((user_id IS NULL) <> (viewer_id IS NULL))
);

-- AI connections: status only. NEVER tokens or vendor credentials (R-105).
CREATE TABLE ai_connections (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id            uuid NOT NULL REFERENCES users(id),
  vendor             vendor_t NOT NULL,
  oauth_client_id    text NOT NULL,                     -- which pre-registered app (Claude Code, claude.ai, Codex, ChatGPT)
  plan_declared      plan_t NOT NULL,
  plan_verified_by   uuid REFERENCES users(id),         -- an admin confirms the seat is a business seat
  plan_verified_at   timestamptz,
  attested_at        timestamptz,                       -- the worker's written attestation at connect time (03 §4.5)
  status             text NOT NULL DEFAULT 'connected' CHECK (status IN ('connected','disconnected','revoked')),
  first_seen_at      timestamptz NOT NULL DEFAULT now(),
  last_seen_at       timestamptz,
  UNIQUE (user_id, vendor, oauth_client_id)
);

-- ============ 2. Clients ============
CREATE TABLE clients (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code             text UNIQUE NOT NULL,                -- opaque, e.g. 'C-7F3K'; used in paths/logs
  name             text NOT NULL,                       -- shown in team UI (low sensitivity, by decision)
  country          country_t NOT NULL,
  industry_group   text NOT NULL,                       -- key in registry/industries.yaml (asked once, R-008)
  industry_note    text,
  currency         char(3) NOT NULL CHECK (currency IN ('INR','USD')),
  fy_start_month   smallint NOT NULL CHECK (fy_start_month BETWEEN 1 AND 12),   -- 4 for India
  locale           jsonb NOT NULL,                      -- {"decimal":".","grouping":"2-2-3"|"3-3","date_order":"DMY"|"MDY"}
  is_synthetic     boolean NOT NULL DEFAULT false,      -- personal AI plans may only touch synthetic clients
  legal_hold       boolean NOT NULL DEFAULT false,      -- blocks retention deletes
  status           text NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived','deleting','deleted')),
  created_by       uuid NOT NULL REFERENCES users(id),
  created_at       timestamptz NOT NULL DEFAULT now(),
  paperwork        jsonb NOT NULL DEFAULT '{}'          -- {"engagement_letter_version":..,"dpa_vendor":..,"consent_doc_sha":..}
);

CREATE TABLE client_keys (                              -- separate table so crypto-shred = DELETE one row
  client_id        uuid PRIMARY KEY REFERENCES clients(id),
  kms_key_arn      text NOT NULL,
  dek_wrapped      bytea NOT NULL,
  key_version      int NOT NULL DEFAULT 1,
  created_at       timestamptz NOT NULL DEFAULT now()
);

-- Systems and accounts the client uses (add-client form, 05 §6.3; step 0 checklist, 04 §3 step 0).
CREATE TABLE client_sources (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id    uuid NOT NULL REFERENCES clients(id),
  kind         text NOT NULL CHECK (kind IN ('accounting','bank','card','sales_register','payroll','annual_statements','other')),
  system       text NOT NULL,                         -- key in the system-to-exports table (04 step 0), e.g. 'tally', 'quickbooks', 'bank'
  label_enc    bytea,                                 -- e.g. "HDFC current account ending 4421" (encrypted)
  formats      text[] NOT NULL DEFAULT '{}',          -- formats the client can produce (format_t names)
  added_by     uuid NOT NULL REFERENCES users(id),
  added_at     timestamptz NOT NULL DEFAULT now(),
  retired_at   timestamptz
);

CREATE TABLE client_members (
  client_id   uuid NOT NULL REFERENCES clients(id),
  user_id     uuid NOT NULL REFERENCES users(id),
  can_review  boolean NOT NULL DEFAULT false,
  added_by    uuid NOT NULL REFERENCES users(id),
  added_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (client_id, user_id)
);

CREATE TABLE client_viewers (                           -- client people who may open their dashboard
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id        uuid NOT NULL REFERENCES clients(id),
  workos_user_id   text UNIQUE NOT NULL,
  email            citext NOT NULL,
  status           text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
  invited_by       uuid NOT NULL REFERENCES users(id),
  created_at       timestamptz NOT NULL DEFAULT now()
);

-- One permanent, append-only fact file per client (D-35).
-- The fact object is specified in 04 §8; this table stores it. Status is DERIVED (view below),
-- so the table stays append-only.
CREATE TABLE client_facts (
  id               bigserial PRIMARY KEY,
  fact_code        text NOT NULL,                       -- 'F-0042', stable across supersessions
  client_id        uuid NOT NULL REFERENCES clients(id),
  kind             text NOT NULL CHECK (kind IN ('owner_fact','question_answer','classification','alias',
                                                 'rate','unit','formula','routing','exclusion',
                                                 'related_party','goal')),
  affects_numbers  boolean NOT NULL,                    -- true for rate, unit, formula, routing, classification,
                                                        -- exclusion, related_party: only code reads them
  subject          text NOT NULL,                       -- e.g. 'export_proceeds_routing', 'barrel_cost'
  value_type       text NOT NULL CHECK (value_type IN ('text','enum','money','pct','ratio','count',
                                                       'date','ledger_ref','formula_ast')),
  body_enc         bytea NOT NULL,                      -- statement + typed value + scope (04 §8 JSON)
  confidence       text NOT NULL CHECK (confidence IN ('owner_stated','document_verified','worker_assumed')),
  source           text NOT NULL CHECK (source IN ('owner','client','worker','question_answer')),
  channel          text NOT NULL CHECK (channel IN ('call','email','web','chat','document')),
  job_id           uuid,
  supersedes_id    bigint REFERENCES client_facts(id),  -- a correction is a new row pointing at the old one
  disputes_id      bigint REFERENCES client_facts(id),  -- a contradicting new fact (raises a question)
  recorded_by      uuid NOT NULL REFERENCES users(id),
  recorded_at      timestamptz NOT NULL DEFAULT now()
);
-- status: superseded if any later row supersedes it; disputed if an open question links a disputing row;
-- otherwise active. Code reads number-changing facts only from this view.
CREATE VIEW client_facts_current AS
  SELECT f.*, CASE
           WHEN EXISTS (SELECT 1 FROM client_facts n WHERE n.supersedes_id = f.id) THEN 'superseded'
           WHEN EXISTS (SELECT 1 FROM client_facts d WHERE d.disputes_id = f.id)
                AND NOT EXISTS (SELECT 1 FROM client_facts n2 WHERE n2.supersedes_id = f.id) THEN 'disputed'
           ELSE 'active' END AS status
  FROM client_facts f;

-- ============ 3. Jobs and steps ============
CREATE TABLE jobs (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id           uuid NOT NULL REFERENCES clients(id),
  code                text UNIQUE NOT NULL,
  owner_id            uuid NOT NULL REFERENCES users(id),
  reviewer_id         uuid REFERENCES users(id),        -- reviewer picked at New job; asked first (approver_rule, §7.4);
                                                        -- NULL only while status = 'draft' (CHECK below; CLAUDE.md §9.2 item 85)
  problem_enc         bytea,                            -- 2–3 line problem statement; NULL only while 'draft'
  ai_mode             text NOT NULL DEFAULT 'single' CHECK (ai_mode IN ('single','cross_vendor')),
                                                        -- cross_vendor = the optional upgrade (CLAUDE.md §9.2 item 31)
  ai_vendor           vendor_t,                         -- the job's one AI (D-13); NULL only while 'draft'
  files_complete_at   timestamptz,                      -- owner said "all files are in" (CLAUDE.md §9.2 item 28)
  gaps_accepted_at    timestamptz,                      -- owner chose "Go ahead without them" for missing months
  status              job_status_t NOT NULL DEFAULT 'draft',
  stage               smallint NOT NULL DEFAULT 0 CHECK (stage BETWEEN 0 AND 4), -- Files..Delivered
  trust               trust_t NOT NULL DEFAULT 'not_started',
  clock_started_at    timestamptz,                      -- = files_complete_at once intake finds no missing required
                                                        -- month (or gaps accepted), or end of first full pull (R-058)
  clock_stopped_at    timestamptz,
  ai_wait_minutes     int NOT NULL DEFAULT 0,
  human_wait_minutes  int NOT NULL DEFAULT 0,
  eta_minutes         int,
  settings_snapshot   jsonb,                            -- the `snapshot` rows of §5.6, frozen at job start (jobs.create); NULL only while 'draft'
  check_every_number  boolean NOT NULL DEFAULT false,   -- change D: "Check every number" switch; default from settings
                                                        -- `check_every_number_default`; on = AI verification of 100% of values
                                                        -- in every file (slower); changed by jobs.checkEveryNumber
  draft_expires_at    timestamptz,                      -- set for 'draft' jobs: created_at + 24 h; the expiry job deletes the
                                                        -- draft and its files (inbox and sealed copies)
  registry_sha        text,
  current_efm_id      uuid,
  created_at          timestamptz NOT NULL DEFAULT now(),
  delivered_at        timestamptz,
  CHECK (owner_id <> reviewer_id),                      -- maker–checker, first wall (D-47); NULL reviewer passes only in draft
  CHECK (status = 'draft' OR (reviewer_id IS NOT NULL AND problem_enc IS NOT NULL
                              AND ai_vendor IS NOT NULL AND settings_snapshot IS NOT NULL))
);

CREATE TABLE job_areas (                                -- scope: analysis areas (R-006, D-09)
  job_id        uuid NOT NULL REFERENCES jobs(id),
  area_key      text NOT NULL,                          -- key in registry/areas.yaml
  proposed      boolean NOT NULL,                       -- in worker list
  tester_agreed boolean,                                -- in blind tester list
  confirmed_by  uuid REFERENCES users(id),
  confirmed_at  timestamptz,
  PRIMARY KEY (job_id, area_key)
);

CREATE TABLE job_steps (                                -- one row per step instance (job, file or area level)
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           uuid NOT NULL REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  step_no          smallint NOT NULL CHECK (step_no BETWEEN 0 AND 15),
  sub_step         char(1) CHECK (sub_step IN ('a','b')),  -- owner decision 2026-10-02 (second request): job-level rows of
                                                        -- sub-steps 10a (radar), 10b (solutions) and 12b (dashboard); the
                                                        -- 16 steps keep their numbers; gates G10a, G10b, G12b (§9.2)
  file_id          uuid,                                -- set for per-file steps 1,3,4,5 (step 6 is job-level only; the job-level row for
                                                        -- that step passes when every in-scope file row is passed,
                                                        -- excluded or excluded_unproven)
  area_key         text,                                -- set for the area rows of steps 10 and 11: always one row per confirmed
                                                        -- area plus the job row (CLAUDE.md §9.2 item 91)
  status           step_status_t NOT NULL DEFAULT 'locked',
  attempt          smallint NOT NULL DEFAULT 0,          -- reset to 0 when a stale row returns to ready (CLAUDE.md §9.2 item 93)
  efm_version      int,                                 -- EFM version the row last ran on (steps 9–13); tries count per version
  rerun_reason     text CHECK (rerun_reason IN ('late_file','send_back','efm_changed','refreeze','check_every_number')),  -- check_every_number: change D switch turned on mid-job (04 §4.5a)
  max_attempts     smallint NOT NULL,                   -- from the job's settings_snapshot: retry_limit.default (3);
                                                        -- steps 12–13 share ONE counter = retry_limit.write (2), held on the
                                                        -- step-12 row; steps 6 and 8 always 1 (04 §2.4)
  ai_wait_seconds     int NOT NULL DEFAULT 0,
  person_wait_seconds int NOT NULL DEFAULT 0,
  skip_reason      text,                                -- required when status = 'skipped'
  started_at       timestamptz,
  finished_at      timestamptz,
  escalation_note  text,
  UNIQUE NULLS NOT DISTINCT (job_id, step_no, sub_step, file_id, area_key),
  CHECK (sub_step IS NULL OR ((step_no = 10 AND sub_step IN ('a','b')) OR (step_no = 12 AND sub_step = 'b'))),
  CHECK (sub_step IS NULL OR (file_id IS NULL AND area_key IS NULL))
);
CREATE INDEX ON job_steps (job_id, status);

CREATE TABLE gate_results (                             -- written ONLY by tivor_orch (code). Never by AI or people.
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_step_id    uuid NOT NULL REFERENCES job_steps(id),
  attempt        smallint NOT NULL,
  passed         boolean NOT NULL,
  checks         jsonb NOT NULL,                        -- [{check_id, pass, evidence_key, note}]
  code_version   text NOT NULL,                         -- git SHA of the gate code
  decided_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_step_id, attempt)
);

CREATE TABLE human_decisions (                          -- the only overrides allowed (doc 64), all by people
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id        uuid NOT NULL REFERENCES jobs(id),
  job_step_id   uuid REFERENCES job_steps(id),
  kind          text NOT NULL CHECK (kind IN ('confirm_scope','confirm_recipe','map_columns','confirm_intake',
                                              'exclude_file','mark_unproven','send_back','judge_issue',
                                              'decide_label','retry','label_by_hand','choose_areas',
                                              'edit_draft','skip_checklist','edit_wording','edit_text',
                                              'report_bug','refreeze','retry_publish','reassign_writer')),
                                              -- the choices of 04 §3.18
  payload_enc   bytea NOT NULL,
  decided_by    uuid NOT NULL REFERENCES users(id),
  via           text NOT NULL CHECK (via IN ('web','panel','elicitation')),
  intent_id     uuid,
  decided_at    timestamptz NOT NULL DEFAULT now()
);

-- ============ 4. Files, slices, recipes ============
CREATE TABLE files (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id             uuid NOT NULL REFERENCES jobs(id),
  client_id          uuid NOT NULL REFERENCES clients(id),
  source_type        source_t NOT NULL,
  format             format_t,
  original_name_enc  bytea NOT NULL,
  r2_key             text,                              -- set after seal
  sha256             bytea NOT NULL,
  size_bytes         bigint NOT NULL,
  pages              int,
  rows               bigint,
  kind_detected      text,                              -- bank_book, sales_register, gl, tb, bank_statement, pl, bs, 10k, ...
  period_from        date,
  period_to          date,
  currency           char(3),
  scale_note         text,                              -- 'units' | 'thousands' | 'millions' | 'lakhs' | 'crores'
  detected_extra_enc bytea,                             -- bank/entity names, account masks
  twin_group_id      uuid,                              -- files that are the same records in two formats (change B: NULL on a
                                                        -- readable file = "sent in one version only" → a What-we-need item)
  original_ext       text NOT NULL,                     -- '.qbo', '.qfx', '.doc', '.heic' … as uploaded
  status             text NOT NULL DEFAULT 'uploaded' CHECK (status IN
                       ('uploaded','sealed','fingerprinted','unknown','reading','checked','excluded','cannot_read',
                        'accepted_not_read')),
                       -- accepted_not_read = scan or photo (change A type 5): stored, encrypted, listed, never read,
                       --   trust 'not_supported'; the job shows "Can't read scans yet: please also send a digital version".
                       -- a legacy .doc is read directly from its original bytes (§6.1): no derived files, no extra status.
  trust              trust_t NOT NULL DEFAULT 'not_started',
  via                text NOT NULL CHECK (via IN ('web','upload_link','connector')),
  uploaded_by        uuid REFERENCES users(id),
  uploaded_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, sha256)
);

CREATE TABLE slices (                                   -- the only units an AI session can read: EVERY task input
                                                        -- (file slices and non-file inputs; CLAUDE.md §9.2 item 58)
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind             text NOT NULL CHECK (kind IN ('file','problem','file_list','area_list','party_list',
                                 'claims_package','fact_sheet','verify_api','rendered_text','screenshot',
                                 'question_candidates','checklist_rows','records_of','recipe','gate_evidence')),
  file_id          uuid REFERENCES files(id),           -- required when kind = 'file' (CHECK below)
  job_id           uuid REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  route            route_t NOT NULL,                    -- text_layer | cells | page_image | cells_engine_b | blind | ...
  locator_range    jsonb NOT NULL,                      -- {"pages":[3,4]} | {"sheet":"Sales","range":"A1:K60"} | {"xpath":...} | {} for non-file kinds
  r2_key           text NOT NULL,
  sha256           bytea NOT NULL,
  token_estimate   int NOT NULL CHECK (token_estimate <= 20000),
  CHECK (kind <> 'file' OR file_id IS NOT NULL)
);

CREATE TABLE inventories (                              -- layer-0 cell inventory per file per engine
  file_id          uuid NOT NULL REFERENCES files(id),
  engine           text NOT NULL,                       -- 'A:xlexact@1.0' | 'B:calamine@0.8.2' | 'A:docxexact@1.0' | 'B:docx2python@3.7.1' | 'A:poi_hwpf@5.x' | 'B:docexact@1.0' (legacy .doc, §6.1) ... (04 §5)
  r2_key           text NOT NULL,
  sha256           bytea NOT NULL,
  cells            bigint NOT NULL,
  flagged          bigint NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (file_id, engine)
);

CREATE TABLE recipes (                                  -- format learning (D-30). Body holds NO client values.
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id             uuid REFERENCES clients(id),    -- NULL = shared template
  format_fingerprint    text NOT NULL,                  -- hash of layout features
  version               int NOT NULL,
  body                  jsonb NOT NULL,                 -- recipe DSL (schema in schemas/recipe.v1.json)
  status                text NOT NULL CHECK (status IN ('proposed','tested','confirmed','template','retired')),
  proposed_task_id      uuid,
  confirmed_by          uuid REFERENCES users(id),
  confirmed_at          timestamptz,
  proven_on_file_id     uuid REFERENCES files(id),      -- template only after a full 4-layer pass (doc 64 step 15)
  UNIQUE (format_fingerprint, version)
);

-- ============ 5. AI tasks ============
CREATE TABLE tasks (
  id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id                   uuid NOT NULL REFERENCES jobs(id),
  client_id                uuid NOT NULL REFERENCES clients(id),
  job_step_id              uuid NOT NULL REFERENCES job_steps(id),
  step_no                  smallint NOT NULL,
  kind                     text NOT NULL CHECK (kind IN (   -- exactly the 03 §10.4 kinds (= prompt file names)
                             'checklist_email','checklist_test','intake_test','scope','scope_blind','recipe',
                             'recipe_test','read_b','extraction_test','resolve_third','diagnose','freeze_test',
                             'label_vote','label_test','compute_test','questions_write','questions_test',
                             'analyse','analyse_blind','attack_story','attack_claims','analyst_reply',
                             'write_playbook','write_panel','write_test','final_visual_test','ship_email','ship_test',
                             -- owner decision 2026-10-02 (second request): sub-steps 10a, 10b, 12b and step 15
                             'radar','radar_test','design_solution','solution_test','build_spec',
                             'compose_dashboard','dashboard_test','followup_plan')),
  parent_task_id           uuid REFERENCES tasks(id),   -- writer chain: section sub-tasks point to the write_playbook parent
  chain_owner              uuid REFERENCES users(id),   -- writer chain: only this person may claim sub-tasks (04 step 12)
  same_person              boolean NOT NULL DEFAULT false, -- set at claim when the claimer did a related task (03 §6.3)
  role_class               text NOT NULL CHECK (role_class IN ('worker','tester','voter','resolver')),
  vendor_required          vendor_t NOT NULL,           -- = jobs.ai_vendor, or the other AI for the cross-vendor tasks
  independence_group       text,                        -- e.g. 'J44/F3/read': tasks in one group need different work sessions
  route_required           route_t[] NOT NULL DEFAULT '{}',
  route_forbidden          route_t[] NOT NULL DEFAULT '{}',  -- filled from the worker's served routes (reader A = code_engine_a)
  differ_session_from      uuid[] NOT NULL DEFAULT '{}',     -- hard: must not reuse those tasks' sessions
  prefer_other_person_from uuid[] NOT NULL DEFAULT '{}',     -- soft: other people get first claim (D-49); 03 §5.4 rule 6
                                                              -- reads THIS column (person rule), rule 5 reads differ_session_from
  input_slice_ids          uuid[] NOT NULL,             -- every input, file or not, is a slice row
  prompt_id                text NOT NULL,
  prompt_version           text NOT NULL,
  schema_id                text NOT NULL,
  schema_version           text NOT NULL,
  model_tier               model_tier_t NOT NULL,       -- judgment | standard | light (R-070; 03 §10.3)
  priority                 int NOT NULL,
  attempt                  smallint NOT NULL DEFAULT 1,
  status                   task_status_t NOT NULL DEFAULT 'queued',
  person_exclusive_until   timestamptz,                 -- end of the "other person first" window
  created_at               timestamptz NOT NULL DEFAULT now(),
  deadline_at              timestamptz,
  efm_version              int                          -- set on write_playbook parents: the EFM version the chain writes from
);
-- One writer chain per job and EFM version (CLAUDE.md §9.2 item 95): parents only, sub-tasks are not counted.
CREATE UNIQUE INDEX one_writer_chain ON tasks (job_id, efm_version)
  WHERE kind = 'write_playbook' AND parent_task_id IS NULL AND status NOT IN ('cancelled','expired');
CREATE INDEX tasks_claimable ON tasks (vendor_required, priority DESC, created_at) WHERE status = 'queued';
-- One writer chain per job and EFM version is enforced by the orchestrator (04 step 12; refusal REFUSED_SECOND_WRITER).

CREATE TABLE leases (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id              uuid NOT NULL REFERENCES tasks(id),
  user_id              uuid NOT NULL REFERENCES users(id),
  vendor               vendor_t NOT NULL,               -- from the OAuth client, never from the model
  oauth_client_id      text NOT NULL,
  work_session_id      uuid NOT NULL,                   -- from pg_session_start (03 §6.2); FK added in 0002
  mcp_session_id       text,                            -- Mcp-Session-Id header when present (recorded, never relied on)
  work_token_hash      bytea NOT NULL,                  -- per-lease token the session must send back
  claimed_at           timestamptz NOT NULL DEFAULT now(),
  heartbeat_at         timestamptz NOT NULL DEFAULT now(),
  expires_at           timestamptz NOT NULL,            -- claimed_at + 15 min, extended by heartbeat
  ended_at             timestamptz,
  end_reason           text CHECK (end_reason IN ('submitted','released_limit','released_stuck',
                                                  'released_other','expired','reassigned'))
);
CREATE UNIQUE INDEX one_live_lease_per_task ON leases (task_id) WHERE ended_at IS NULL;

CREATE TABLE slice_serves (                             -- route evidence: what the server actually served
  lease_id    uuid NOT NULL REFERENCES leases(id),
  slice_id    uuid NOT NULL REFERENCES slices(id),
  served_at   timestamptz NOT NULL DEFAULT now(),
  page        int,
  PRIMARY KEY (lease_id, slice_id, served_at)
);

CREATE TABLE submissions (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id              uuid NOT NULL REFERENCES tasks(id),
  lease_id             uuid NOT NULL REFERENCES leases(id),
  attempt              smallint NOT NULL,
  user_id              uuid NOT NULL REFERENCES users(id),
  vendor               vendor_t NOT NULL,
  self_reported_model  text,                            -- compared with vendor tag; mismatch = flag
  payload_r2_key       text NOT NULL,
  payload_sha256       bytea NOT NULL,
  received_at          timestamptz NOT NULL DEFAULT now(),
  verdict              text CHECK (verdict IN ('accepted','rejected')),
  reasons              jsonb NOT NULL DEFAULT '[]',     -- machine-readable refusal reasons
  UNIQUE (task_id, attempt)                             -- idempotent submits
);

-- Pending "prepare → human commit" intents (chat tools; doc 74 §2.1).
CREATE TABLE intents (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         uuid NOT NULL REFERENCES users(id),
  client_id       uuid REFERENCES clients(id),
  tool            text NOT NULL,
  args_enc        bytea NOT NULL,
  args_sha256     bytea NOT NULL,
  nonce_hash      bytea NOT NULL,                       -- one-time panel nonce
  created_at      timestamptz NOT NULL DEFAULT now(),
  expires_at      timestamptz NOT NULL,                 -- created_at + 10 min
  committed_at    timestamptz,
  committed_via   text CHECK (committed_via IN ('panel','web','elicitation'))
);

-- ============ 6. Extraction gate evidence ============
CREATE TABLE layer_results (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  file_id        uuid NOT NULL REFERENCES files(id),
  client_id      uuid NOT NULL REFERENCES clients(id),
  job_step_id    uuid NOT NULL REFERENCES job_steps(id),
  attempt        smallint NOT NULL,
  layer          layer_t NOT NULL,
  pass           boolean,                               -- NULL = not applicable (e.g. no twin)
  summary        jsonb NOT NULL,                        -- counts only, no client text
  evidence_key   text NOT NULL,                         -- R2 object with full evidence (encrypted)
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (file_id, job_step_id, attempt, layer)
);

CREATE TABLE findings (                                 -- tester findings
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id             uuid NOT NULL REFERENCES jobs(id),
  client_id          uuid NOT NULL REFERENCES clients(id),
  file_id            uuid REFERENCES files(id),
  task_id            uuid NOT NULL REFERENCES tasks(id),
  severity           text NOT NULL CHECK (severity IN ('blocking','cosmetic')),
  category           text NOT NULL,                     -- the closed finding-kind list of 04 §6.7 (CHECK generated from it); the
                                                        -- 2026-10-02 (second request) kinds (question_not_answered, module_order,
                                                        -- selling_out_of_place, story_rule, unregistered_projection,
                                                        -- unsourced_assumption, overclaim, staff_wording, proactive_rule) are in
                                                        -- 04 §6.7 (merged from SCHEMAS-2026-10-02b.md)
  locator            jsonb,                             -- required when blocking (enforced in code + CHECK)
  printed_value_enc  bytea,
  rule_enc           bytea,                             -- group rule; code expands it to all records
  expanded_count     int,
  status             text NOT NULL DEFAULT 'open' CHECK (status IN
                       ('open','confirmed','not_confirmed','sent_to_third_method','fixed')),
  created_at         timestamptz NOT NULL DEFAULT now(),
  CHECK (severity <> 'blocking' OR locator IS NOT NULL)
);

CREATE TABLE disagreements (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id              uuid NOT NULL REFERENCES jobs(id),
  client_id           uuid NOT NULL REFERENCES clients(id),
  file_id             uuid NOT NULL REFERENCES files(id),
  kind                text NOT NULL CHECK (kind IN ('a_vs_b','twin_vs_twin','finding_unreadable','ai_verify_mismatch')),
                                                        -- ai_verify_mismatch = the step-5 AI verification pass saw a different
                                                        -- printed value than the extraction (change D; settled like the others)
  record_key          text NOT NULL,
  field               text NOT NULL CHECK (field IN ('amount','date','direction','description','scale','presence')),
  value_a_enc         bytea,
  value_b_enc         bytea,
  locator             jsonb NOT NULL,
  status              text NOT NULL DEFAULT 'open' CHECK (status IN
                        ('open','third_method_queued','resolved','escalated')),
  resolved_value_enc  bytea,
  resolution_method   text,                             -- 'parser_b' | 'page_image_task' | 'structured_twin' | 'person'
  resolved_by_task    uuid REFERENCES tasks(id),
  resolved_by_user    uuid REFERENCES users(id),
  resolved_at         timestamptz
  -- There is deliberately no 'picked_a' / 'picked_b' option (R-027, X-28).
);

-- ============ 7. Frozen data, labels, model ============
CREATE TABLE fact_store_versions (                      -- step 6 freeze
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id               uuid NOT NULL REFERENCES jobs(id),
  client_id            uuid NOT NULL REFERENCES clients(id),
  version              int NOT NULL,
  merkle_root          bytea NOT NULL,
  record_count         bigint NOT NULL,
  totals_enc           bytea NOT NULL,                  -- totals proved at step 5, per file
  r2_prefix            text NOT NULL,
  trace_sample_passed  boolean,                         -- 20-row trace tester (R-035)
  frozen_at            timestamptz NOT NULL DEFAULT now(),
  code_version         text NOT NULL,
  UNIQUE (job_id, version)
);

CREATE TABLE label_memory (                             -- label rules (CLAUDE.md §9.2 item 61; 04 §8)
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id       uuid REFERENCES clients(id),          -- set = per-client row; NULL = cross-client row
  party_key_hash  bytea NOT NULL,                       -- per-client: HMAC(client DEK, normalised name);
                                                        -- cross-client: HMAC(platform label key in KMS, normalised name)
  pattern_enc     bytea,                                -- per-client rows only; cross-client rows store NO name or pattern text
  confirmations   int NOT NULL DEFAULT 1,
  contributing_clients uuid[] NOT NULL DEFAULT '{}',    -- cross-client rows: applies only when cardinality >= 2;
                                                        -- client deletion removes its id; empty → row deleted
  category        text NOT NULL,                        -- key in registry/labels.yaml
  source          text NOT NULL CHECK (source IN ('unanimous_vote','person','rule')),
  confirmed_by    uuid REFERENCES users(id),
  job_id          uuid,
  created_at      timestamptz NOT NULL DEFAULT now(),
  retired_at      timestamptz
);

CREATE TABLE label_votes (
  job_id          uuid NOT NULL REFERENCES jobs(id),
  client_id       uuid NOT NULL REFERENCES clients(id),
  party_key_hash  bytea NOT NULL,
  task_id         uuid NOT NULL REFERENCES tasks(id),
  category        text NOT NULL,
  PRIMARY KEY (job_id, party_key_hash, task_id)
);

CREATE TABLE efm_versions (                             -- the locked financial model (D-34)
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           uuid NOT NULL REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  version          int NOT NULL,
  fact_store_id    uuid NOT NULL REFERENCES fact_store_versions(id),
  sha256           bytea NOT NULL,
  r2_key           text NOT NULL,
  engine_py_sha    bytea NOT NULL,                      -- hash of engine 1 output
  engine_sql_sha   bytea NOT NULL,                      -- hash of engine 2 output
  engines_equal    boolean NOT NULL,
  xtests_passed    boolean NOT NULL,
  registry_sha     text NOT NULL,
  built_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, version),
  CHECK (NOT engines_equal OR engine_py_sha = engine_sql_sha)
);

-- ============ 8. Questions, issues, drafts, renders ============
CREATE TABLE questions (                                -- step 9
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id         uuid NOT NULL REFERENCES jobs(id),
  client_id      uuid NOT NULL REFERENCES clients(id),
  fork_key       text NOT NULL,
  kind           text NOT NULL CHECK (kind IN ('fork','intake','sorting','label','scope','gap')),   -- 04 §11.3
  origin_step    smallint NOT NULL CHECK (origin_step BETWEEN 0 AND 15),
  ordinal        int NOT NULL,
  text_enc       bytea NOT NULL,
  conservative_option char(1) NOT NULL CHECK (conservative_option IN ('A','B','C','D')),
  status         text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','neutral_ok','open','answered','assumed')),
  answer         text CHECK (answer IN ('A','B','C','D','assumption')),   -- latest answer; history in question_answers
  note_enc       bytea,
  answered_by    uuid REFERENCES users(id),
  answered_via   text CHECK (answered_via IN ('web','panel','elicitation')),
  answered_at    timestamptz,
  UNIQUE (job_id, fork_key)
);

CREATE TABLE question_options (                         -- 2–4 per question (CLAUDE.md §9.2 item 57)
  question_id    uuid NOT NULL REFERENCES questions(id),
  client_id      uuid NOT NULL REFERENCES clients(id),
  option_key     char(1) NOT NULL CHECK (option_key IN ('A','B','C','D')),
  label_enc      bytea NOT NULL,
  effect_ref     text,                                  -- EFM scenario id (numbers come from code); NULL when no figure exists yet
  effect_none_reason text CHECK (effect_none_reason IN ('no_figure_yet','not_a_number')),
  recommended    boolean NOT NULL DEFAULT false,        -- change C: the option "Our recommendation" points to; set only by
                                                        -- code from a confirmed `recommendations` row (§5.5), never by the UI
  PRIMARY KEY (question_id, option_key),
  CHECK ((effect_ref IS NULL) = (effect_none_reason IS NOT NULL))
);
CREATE UNIQUE INDEX one_recommended_option ON question_options (question_id) WHERE recommended;
-- A CHECK trigger requires 2–4 option rows per question before status leaves 'draft', and (change C) exactly one
-- recommended option backed by a recommendations row with status 'shown' before status becomes 'open'.

CREATE TABLE issues (                                   -- step 11 red-team ledger
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           uuid NOT NULL REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  raised_by_task   uuid NOT NULL REFERENCES tasks(id),
  severity         text NOT NULL CHECK (severity IN ('blocker','major','minor')),
  kind             text NOT NULL CHECK (kind IN ('evidence','judgment')),
  finding_kind     text CHECK (finding_kind IN ('unsupported_claim','lost_caveat','direction','label','wording',
                     'recommendation_unsupported','recommendation_not_strongest','counter_evidence_missing','options_not_neutral',
                     'absence_claim_false','option_missing','assumption_in_headline','period_mismatch','open_reading_as_fact',
                     'alternative_cause_missing')),                 -- E2E I1 (redteam.v2; SCHEMAS-2026-10-02b §11.4): classifies the issue so the reply can be checked
  text_enc         bytea NOT NULL,
  figure_refs      text[] NOT NULL DEFAULT '{}',
  round            smallint NOT NULL DEFAULT 1 CHECK (round BETWEEN 1 AND 3),
  status           text NOT NULL DEFAULT 'open' CHECK (status IN ('open','replied','fixed_verified','caveat_printed','judged')),
  closed_by_code   boolean NOT NULL DEFAULT false,      -- evidence re-verified by code, or caveat found by code in the render
  closed_by_user   uuid REFERENCES users(id),           -- judgment issue decided by a person
  closed_at        timestamptz,
  -- No AI can close an issue (D-43): closure needs code verification or a named person (04 §13.4).
  CHECK (status NOT IN ('fixed_verified','caveat_printed','judged')
         OR (status IN ('fixed_verified','caveat_printed') AND closed_by_code)
         OR (status = 'judged' AND closed_by_user IS NOT NULL))
);

CREATE TABLE drafts (                                   -- AI-written prose with placeholders
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id             uuid NOT NULL REFERENCES jobs(id),
  client_id          uuid NOT NULL REFERENCES clients(id),
  kind               text NOT NULL CHECK (kind IN ('playbook','solution_panel','client_email','checklist_email')),
  task_id            uuid NOT NULL REFERENCES tasks(id),
  body_r2_key        text NOT NULL,
  sha256             bytea NOT NULL,
  numeral_scan_pass  boolean NOT NULL,
  placeholders       int NOT NULL,
  unresolved         int NOT NULL,
  created_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE renders (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id          uuid NOT NULL REFERENCES jobs(id),
  client_id       uuid NOT NULL REFERENCES clients(id),
  efm_id          uuid NOT NULL REFERENCES efm_versions(id),
  kind            text NOT NULL CHECK (kind IN ('dashboard_json','provenance_json','playbook_docx',
                                                'playbook_pdf','screenshots',
                                                'dashboard_spec')),   -- spec.json: the approved dashboard.spec.v1 version,
                                                                      -- incl. projection inputs (owner decision 2026-10-02 (second request); §12.2)
  r2_key          text NOT NULL,
  sha256          bytea NOT NULL,
  checks          jsonb NOT NULL,                       -- numeral scan, cross-artefact match, selfTest
  created_at      timestamptz NOT NULL DEFAULT now()
);

-- ============ 9. Sign-off and delivery ============
CREATE TABLE approvals (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id              uuid NOT NULL REFERENCES jobs(id),
  client_id           uuid NOT NULL REFERENCES clients(id),
  reviewer_id         uuid NOT NULL REFERENCES users(id),
  efm_sha256          bytea NOT NULL,
  look_list_sha256    bytea NOT NULL,                   -- the "things to look at" list shown
  decision            text NOT NULL CHECK (decision IN ('approved','sent_back')),
  back_to_step        smallint,
  note_enc            bytea,
  via                 text NOT NULL CHECK (via IN ('web','panel','elicitation')),  -- approved is always 'web'
  step_up_at          timestamptz,                      -- password + code verified at (required for approved)
  signature           bytea,                            -- KMS ECDSA over canonical JSON of this row (required for approved)
  kms_sign_key_id     text,
  created_at          timestamptz NOT NULL DEFAULT now(),
  CHECK (decision <> 'approved' OR (step_up_at IS NOT NULL AND signature IS NOT NULL
                                    AND kms_sign_key_id IS NOT NULL AND via = 'web')),
  CHECK (decision <> 'sent_back' OR (back_to_step IS NOT NULL AND note_enc IS NOT NULL))
);

CREATE TABLE publications (                             -- what the dashboard site may show
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id          uuid NOT NULL REFERENCES jobs(id),
  client_id       uuid NOT NULL REFERENCES clients(id),
  approval_id     uuid NOT NULL REFERENCES approvals(id),
  render_id       uuid NOT NULL REFERENCES renders(id),
  efm_sha256      bytea NOT NULL,
  status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','live','withdrawn','failed_probe')),
  probe_results   jsonb,
  published_at    timestamptz,
  withdrawn_at    timestamptz
);

-- ============ 10. Uploads and connectors ============
CREATE TABLE upload_links (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id        uuid NOT NULL REFERENCES jobs(id),
  client_id     uuid NOT NULL REFERENCES clients(id),
  created_by    uuid NOT NULL REFERENCES users(id),
  token_hash    bytea NOT NULL UNIQUE,
  expires_at    timestamptz NOT NULL,                   -- ≤ 30 min after creation
  max_files     int NOT NULL DEFAULT 200,
  used_files    int NOT NULL DEFAULT 0,
  revoked_at    timestamptz
);

CREATE TABLE connect_requests (                         -- client connect-link page (D-59)
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id     uuid NOT NULL REFERENCES clients(id),
  connector     text NOT NULL,                          -- a key in registry/connectors.yaml (§6.2): 'invite_readonly' | 'qbo' |
                                                        -- 'xero' | 'zoho_books' | 'netsuite' | 'sage_intacct' | 'freshbooks' |
                                                        -- 'tally_agent' | 'plaid' | 'mx' | 'aa_partner'; a CHECK trigger refuses
                                                        -- a key whose catalogue status is not 'live'
  token_hash    bytea NOT NULL UNIQUE,
  created_by    uuid NOT NULL REFERENCES users(id),
  expires_at    timestamptz NOT NULL,                   -- 7 days
  used_at       timestamptz
);

CREATE TABLE connector_grants (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id     uuid NOT NULL REFERENCES clients(id),
  connector     text NOT NULL,                          -- key in registry/connectors.yaml ('invite_readonly' never has a grant)
  scopes        text[] NOT NULL,
  token_enc     bytea NOT NULL,                         -- readable only by tivor_conn
  status        text NOT NULL CHECK (status IN ('active','revoked','expired')),
  granted_at    timestamptz NOT NULL DEFAULT now(),
  revoked_at    timestamptz,
  delete_data_after timestamptz                          -- revoked_at + 30 days (D-57)
);

CREATE TABLE pulls (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  grant_id          uuid NOT NULL REFERENCES connector_grants(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  period_from       date NOT NULL,
  period_to         date NOT NULL,
  manifest_sha256   bytea NOT NULL,                     -- endpoints, params, row counts, hashes
  file_id           uuid REFERENCES files(id),          -- pulled data enters step 1 as a file
  pulled_at         timestamptz NOT NULL DEFAULT now()
);

-- ============ 11. Settings, usage, notifications ============
CREATE TABLE settings (
  key         text PRIMARY KEY,
  value       jsonb NOT NULL,
  updated_by  uuid REFERENCES users(id),
  updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE usage_daily (                              -- per-worker budget and seat tracking (R-119)
  user_id          uuid NOT NULL REFERENCES users(id),
  day              date NOT NULL,
  vendor           vendor_t NOT NULL,
  tasks_claimed    int NOT NULL DEFAULT 0,
  tasks_accepted   int NOT NULL DEFAULT 0,
  tasks_rejected   int NOT NULL DEFAULT 0,
  limit_releases   int NOT NULL DEFAULT 0,              -- "my AI hit its usage limit"
  lease_minutes    int NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day, vendor)
);

CREATE TABLE notifications (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid NOT NULL REFERENCES users(id),
  job_id      uuid REFERENCES jobs(id),
  kind        text NOT NULL,                            -- questions_ready, signoff_needed, files_missing, waiting_ai, escalated;
                                                        -- owner decision 2026-10-02 (second request): build_check_waiting,
                                                        -- build_check_answered, followup_due, heads_up
  text        text NOT NULL,                            -- plain words, no client figures
  created_at  timestamptz NOT NULL DEFAULT now(),
  read_at     timestamptz
);

-- ============ 12. Audit (hash chain) and deletions ============
CREATE TABLE audit_events (                             -- PARTITION BY RANGE (at), one partition per month (retention, §15)
  seq              bigint NOT NULL,                     -- gap-free, assigned under an advisory lock
  at               timestamptz NOT NULL DEFAULT now(),
  actor_kind       actor_t NOT NULL,
  user_id          uuid,
  role             text,
  vendor           vendor_t,
  oauth_client_id  text,
  mcp_session_id   text,
  channel          channel_t NOT NULL,
  action           text NOT NULL,                       -- 'task.claim', 'gate.decide', 'signoff.approve', ...
  client_id        uuid,
  job_id           uuid,
  task_id          uuid,
  attempt          smallint,
  input_sha256     bytea,
  output_sha256    bytea,
  outcome          outcome_t NOT NULL,
  reason           text,                                -- plain words, e.g. 'same route as reader A'
  ip_hash          bytea,
  prev_hash        bytea NOT NULL,
  row_hash         bytea NOT NULL,
  PRIMARY KEY (seq, at),
  UNIQUE (row_hash, at)
) PARTITION BY RANGE (at);
CREATE INDEX ON audit_events (job_id, seq);
CREATE INDEX ON audit_events (user_id, seq);
CREATE INDEX ON audit_events (outcome) WHERE outcome = 'refused';

CREATE TABLE audit_anchors (
  id            bigserial PRIMARY KEY,
  up_to_seq     bigint NOT NULL,                        -- no foreign key: audit_events is partitioned (PK (seq, at)) and
                                                        -- partitions must stay droppable at 7 years (§15); audit.verify checks it
  head_hash     bytea NOT NULL,
  r2_key        text NOT NULL,                          -- object in pg-audit (write-once)
  anchored_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE deletions (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  scope            text NOT NULL CHECK (scope IN ('file','job_raw','job','client','connector_data')),
  target_id        uuid NOT NULL,
  client_id        uuid,
  reason           text NOT NULL CHECK (reason IN ('retention','client_request','disconnect','admin')),
  requested_by     uuid REFERENCES users(id),
  objects_deleted  int NOT NULL DEFAULT 0,
  rows_deleted     int NOT NULL DEFAULT 0,
  key_shredded     boolean NOT NULL DEFAULT false,
  executed_at      timestamptz,
  complete_after   timestamptz,                         -- when backups holding copies expire
  verified_at      timestamptz                          -- a read of a sample object fails as expected
);

-- ============ Append-only and maker-checker triggers ============
-- Append-only tables: no UPDATE/DELETE for anyone except the retention role (facts) and nobody (audit).
CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_TABLE_NAME = 'client_facts' AND current_user = 'tivor_retention' AND TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  -- Retention (07 §12.6): audit rows are never edited; at 7 years whole monthly partitions are detached
  -- and dropped by tivor_retention (partition DROP does not fire row triggers), after the partition's last
  -- row_hash is written to audit_anchors as a re-anchor so the remaining chain still verifies. Personal
  -- fields in audit rows are stored only as user ids; "pseudonymisation" = deleting the users row's
  -- personal columns (users.display_name, email) on the person's deletion, so audit rows keep only the id.
  -- Approvals survive client deletion: approvals hold no client content (hashes, ids, signature);
  -- note_enc becomes unreadable when the client key is shredded (crypto-shred), the row stays.
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;
CREATE TRIGGER audit_append_only  BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER facts_append_only  BEFORE UPDATE OR DELETE ON client_facts FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER approvals_append_only BEFORE UPDATE OR DELETE ON approvals FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Maker–checker, second wall (the api checks first; this catches bugs).
CREATE FUNCTION check_maker_checker() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE j jobs%ROWTYPE; is_strict boolean;
BEGIN
  SELECT * INTO j FROM jobs WHERE id = NEW.job_id;
  IF NEW.reviewer_id = j.owner_id THEN
    RAISE EXCEPTION 'maker-checker: the job owner cannot approve';
  END IF;
  -- Who may decide (CLAUDE.md §9.2 item 22): Reviewer or Admin role, never Analyst-only.
  IF NOT EXISTS (SELECT 1 FROM users u WHERE u.id = NEW.reviewer_id AND u.status = 'active'
                   AND u.roles && ARRAY['reviewer','admin']::role_t[]) THEN
    RAISE EXCEPTION 'maker-checker: only a Reviewer or Admin can decide';
  END IF;
  IF (SELECT value #>> '{}' FROM settings WHERE key = 'approver_rule') = 'assigned_only'
     AND NEW.reviewer_id <> j.reviewer_id THEN
    RAISE EXCEPTION 'maker-checker: only the assigned reviewer can decide';
  END IF;
  IF (SELECT value #>> '{}' FROM settings WHERE key = 'approver_rule') = 'admins_only'
     AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id = NEW.reviewer_id AND 'admin' = ANY(u.roles)) THEN
    RAISE EXCEPTION 'maker-checker: only an Admin can decide';
  END IF;
  SELECT COALESCE((value->>'enabled')::boolean, true) INTO is_strict
    FROM settings WHERE key = 'strict_reviewer_independence';
  IF COALESCE(is_strict, true) AND EXISTS (
       SELECT 1 FROM submissions s JOIN tasks t ON t.id = s.task_id
        WHERE t.job_id = NEW.job_id AND s.user_id = NEW.reviewer_id
          AND t.role_class IN ('worker','voter','resolver') AND s.verdict = 'accepted') THEN
    RAISE EXCEPTION 'maker-checker: the reviewer did worker, voter or resolver tasks on this job';
    -- tester tasks do not disqualify; they are listed on the sign-off list (CLAUDE.md §9.2 item 22)
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER approvals_maker_checker BEFORE INSERT ON approvals FOR EACH ROW EXECUTE FUNCTION check_maker_checker();

ALTER TABLE web_sessions ADD FOREIGN KEY (viewer_id) REFERENCES client_viewers(id);

-- Only code (tivor_orch) writes gate results.
REVOKE ALL ON gate_results FROM PUBLIC;
GRANT SELECT ON gate_results TO tivor_api, tivor_mcp, tivor_worker;
GRANT SELECT, INSERT ON gate_results TO tivor_orch;

-- ============ Row-level security ============
CREATE FUNCTION app_user() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;
CREATE FUNCTION app_client() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.client_id', true), '')::uuid $$;
CREATE FUNCTION can_see_client(cid uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER AS $$
  SELECT cid = app_client()
      OR EXISTS (SELECT 1 FROM users u WHERE u.id = app_user() AND u.status = 'active'
                   AND ( 'admin' = ANY(u.roles)
                         OR ( (SELECT value #>> '{}' FROM settings WHERE key = 'client_visibility') = 'all_team'
                              AND u.roles && ARRAY['analyst','reviewer']::role_t[] ) ))
      OR EXISTS (SELECT 1 FROM client_members m JOIN users u ON u.id = m.user_id
                  WHERE m.client_id = cid AND m.user_id = app_user() AND u.status = 'active')
$$;

ALTER TABLE files ENABLE ROW LEVEL SECURITY;
ALTER TABLE files FORCE ROW LEVEL SECURITY;
CREATE POLICY files_member ON files USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
-- Repeat ENABLE + FORCE + policy for: clients(id), client_keys, client_members, client_viewers, client_facts,
-- jobs, job_areas (via jobs), job_steps, human_decisions (via jobs), slices, inventories (via files), recipes
-- (client_id IS NULL OR can_see_client), tasks, leases (via tasks), slice_serves (via leases), submissions
-- (via tasks), intents, layer_results, findings, disagreements, fact_store_versions, label_memory
-- (client_id IS NULL OR can_see_client), label_votes, efm_versions, questions, issues, drafts, renders,
-- approvals, publications, upload_links, connect_requests, connector_grants, pulls, deletions,
-- and the 0002 tables with client_id (§5.5: incl. recommendations, recommendation_evidence, file_verification,
-- doc_engine_runs, and the owner-decision 2026-10-02 (second request) tables dashboard_specs, dashboard_spec_edits,
-- radar_items, solutions, projections, build_checks, followups, opportunities; build_checks, opportunities and the
-- build-check recommendations also get the builder policies of §5.5). NOT audit_events (see §5.3).
