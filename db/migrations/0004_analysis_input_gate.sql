-- 0004: the analysis input gate (Task 1). The check in front of step 10 (Analyse): from Tivor's own records
-- only, it decides whether one exact locked financial model version (efm_versions, 04 §10) may enter
-- analysis. Code: packages/py/pg/analysis/input_gate/. Design and open points: build/PROGRESS.md.

-- 1. A locked model and a frozen fact store never change once written (04 §10.4 rule 4; 04 step 6). The same
--    function as audit_events and approvals, on UPDATE only: DELETE stays allowed for retention (07 §12).
--    gate_results is append-only too (04 §2.1: "Gate results are rows in gate_results (append-only)").
CREATE TRIGGER efm_versions_no_update        BEFORE UPDATE ON efm_versions        FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER fact_store_versions_no_update BEFORE UPDATE ON fact_store_versions FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER gate_results_no_update        BEFORE UPDATE ON gate_results        FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- 2. More than one gate can decide on the same step row: the step's own exit gate (gate_key NULL) and the
--    analysis input gate on the step-10 job row (gate_key 'G10-input'). Each keeps its own attempt count.
ALTER TABLE gate_results
  ADD COLUMN gate_key        text,                      -- NULL = the step's own gate; 'G10-input' = analysis input gate
  ADD COLUMN outcome         text CHECK (outcome IN ('pass','review','fail')),
  ADD COLUMN efm_version_id  uuid REFERENCES efm_versions(id),   -- the exact model version decided on
  ADD COLUMN evidence_sha256 bytea,                     -- canonical evidence bundle (storage gate_evidence/<sha>.json)
  ADD CONSTRAINT gate_results_outcome_matches_passed CHECK (outcome IS NULL OR passed = (outcome = 'pass')),
  ADD CONSTRAINT gate_results_keyed_gate_complete CHECK (gate_key IS NULL OR (outcome IS NOT NULL AND evidence_sha256 IS NOT NULL));
ALTER TABLE gate_results DROP CONSTRAINT gate_results_job_step_id_attempt_key;
ALTER TABLE gate_results ADD CONSTRAINT gate_results_step_gate_attempt_key
  UNIQUE NULLS NOT DISTINCT (job_step_id, gate_key, attempt);

-- 3. A person releases one exact model version for analysis. Recorded in the existing table of human
--    decisions (no second approval system); the step-14 sign-off (approvals) is unchanged. The action that
--    writes these rows (web or panel commit, audit action 'model.release') is not built yet (PROGRESS.md).
ALTER TABLE human_decisions ADD COLUMN efm_version_id uuid REFERENCES efm_versions(id);
ALTER TABLE human_decisions DROP CONSTRAINT human_decisions_kind_check;
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_kind_check CHECK (kind IN (
  'confirm_scope','confirm_recipe','map_columns','confirm_intake',
  'exclude_file','mark_unproven','send_back','judge_issue',
  'decide_label','retry','label_by_hand','choose_areas',
  'edit_draft','skip_checklist','edit_wording','edit_text',
  'report_bug','refreeze','retry_publish','reassign_writer',
  'release_for_analysis'));
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_release_names_version
  CHECK (kind <> 'release_for_analysis' OR efm_version_id IS NOT NULL);
