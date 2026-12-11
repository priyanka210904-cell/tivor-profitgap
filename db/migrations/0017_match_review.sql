-- 0017_match_review.sql: sub-step 8a "Match review" (owner decision 18; spec C7 #29 §8.1; every proposed item approved
-- 2026-10-22, build/DECISIONS.md). 02 §5.4 owns the DDL; this is the spec's sketch, in 02's style.
--
-- * match_proposals: one row per item of a match_propose submission, refused ones included (the refusal and its
--   reason code are kept, §5.3); the AI's prose is encrypted with the client's key (S3); no amount is stored.
-- * match_lists: the accepted match list each model version was built with (§7.1), encrypted, with its fingerprint.
-- * tasks.kind gains match_propose and match_test; slices.kind gains match_candidates (served on route fact_sheet).
-- * human_decisions.kind gains leave_unmatched (the escalation choice, §3.4) and reject_match (a person rejects an
--   accepted match, Q11 / D11; tool #138).
-- * job_steps.rerun_reason gains answers_applied (02 §9.2 and item 93, the pack fix of 2026-10-16 that 0001 lacked).

CREATE TABLE IF NOT EXISTS match_proposals (
  id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id               uuid NOT NULL REFERENCES jobs(id),
  client_id            uuid NOT NULL REFERENCES clients(id),
  task_id              uuid NOT NULL REFERENCES tasks(id),
  proposal_key         text NOT NULL,                      -- MP-nnnn within the submission
  efm_version          int  NOT NULL,                      -- the model version 8a read
  receipt_record_id    text NOT NULL,
  outcome              text NOT NULL CHECK (outcome IN ('match','unclear','not_invoice_payment')),
  invoice_record_ids   text[] NOT NULL DEFAULT '{}',
  allocation           text CHECK (allocation IN ('all_full','last_partial')),
  deduction_record_ids text[] NOT NULL DEFAULT '{}',
  deduction_kinds      text[] NOT NULL DEFAULT '{}',
  party_link_fact_id   text,
  reasoning_enc        bytea NOT NULL,
  status               text NOT NULL DEFAULT 'submitted'
                       CHECK (status IN ('submitted','refused','tested','accepted','superseded')),
  refusal_reason       text,                               -- a 02 §19.4 reason code (MATCH_*, LOCATOR_MISMATCH, SCHEMA)
  check_sha256         bytea,                              -- hash of code's tie-check record for this item
  created_at           timestamptz NOT NULL DEFAULT now(),
  UNIQUE (task_id, proposal_key),
  CHECK ((status = 'refused') = (refusal_reason IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS match_proposals_job ON match_proposals (job_id, receipt_record_id);

CREATE TABLE IF NOT EXISTS match_lists (
  job_id       uuid NOT NULL REFERENCES jobs(id),
  client_id    uuid NOT NULL REFERENCES clients(id),
  efm_version  int  NOT NULL,
  list_sha256  bytea NOT NULL,
  list_enc     bytea NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job_id, efm_version)
);

-- Row-level security (S3): later tables add their own policy (0006 covered the tables that existed then).
ALTER TABLE match_proposals ENABLE ROW LEVEL SECURITY;
ALTER TABLE match_proposals FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS match_proposals_client ON match_proposals;
CREATE POLICY match_proposals_client ON match_proposals
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
ALTER TABLE match_lists ENABLE ROW LEVEL SECURITY;
ALTER TABLE match_lists FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS match_lists_client ON match_lists;
CREATE POLICY match_lists_client ON match_lists
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));

-- Code writes both (the MCP submit handler and the orchestrator); the api only reads (pg_matching_get's web twin).
GRANT SELECT ON match_proposals, match_lists TO tivor_api;
GRANT SELECT, INSERT, UPDATE ON match_proposals TO tivor_mcp, tivor_orch;
GRANT SELECT, INSERT ON match_lists TO tivor_orch;

ALTER TABLE tasks DROP CONSTRAINT tasks_kind_check;
ALTER TABLE tasks ADD CONSTRAINT tasks_kind_check CHECK (kind IN (
  'checklist_email','checklist_test','intake_test','scope','scope_blind','recipe',
  'recipe_test','read_b','extraction_test','resolve_third','diagnose','freeze_test',
  'label_vote','label_test','compute_test','questions_write','questions_test',
  'analyse','analyse_blind','attack_story','attack_claims','analyst_reply',
  'write_playbook','write_panel','write_test','final_visual_test','ship_email','ship_test',
  'radar','radar_test','design_solution','solution_test','build_spec',
  'compose_dashboard','dashboard_test','followup_plan',
  'match_propose','match_test'));

ALTER TABLE slices DROP CONSTRAINT slices_kind_check;
ALTER TABLE slices ADD CONSTRAINT slices_kind_check CHECK (kind IN (
  'file','problem','file_list','area_list','party_list',
  'claims_package','fact_sheet','verify_api','rendered_text','screenshot',
  'question_candidates','checklist_rows','records_of','recipe','gate_evidence',
  'match_candidates'));

ALTER TABLE human_decisions DROP CONSTRAINT human_decisions_kind_check;
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_kind_check CHECK (kind IN (
  'confirm_scope','confirm_recipe','map_columns','confirm_intake',
  'exclude_file','mark_unproven','send_back','judge_issue',
  'decide_label','retry','label_by_hand','choose_areas',
  'edit_draft','skip_checklist','edit_wording','edit_text',
  'report_bug','refreeze','retry_publish','reassign_writer',
  'release_for_analysis',
  'leave_unmatched','reject_match'));

ALTER TABLE job_steps DROP CONSTRAINT job_steps_rerun_reason_check;
ALTER TABLE job_steps ADD CONSTRAINT job_steps_rerun_reason_check CHECK (rerun_reason IN (
  'late_file','send_back','efm_changed','refreeze','check_every_number','answers_applied'));
