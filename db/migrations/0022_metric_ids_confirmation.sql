-- Analysis input gate (Task 1), check S08: while registry/metrics.yaml does not exist, a person may confirm the
-- exact set of figure ids of one locked model version (the gate's REVIEW says "A person must confirm them").
-- The confirmation names its version; payload_enc holds the SHA-256 of the confirmed ids (canonical JSON list).
ALTER TABLE human_decisions DROP CONSTRAINT human_decisions_kind_check;
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_kind_check CHECK (kind IN (
  'confirm_scope','confirm_recipe','map_columns','confirm_intake',
  'exclude_file','mark_unproven','send_back','judge_issue',
  'decide_label','retry','label_by_hand','choose_areas',
  'edit_draft','skip_checklist','edit_wording','edit_text',
  'report_bug','refreeze','retry_publish','reassign_writer',
  'release_for_analysis','confirm_metric_ids'));
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_confirm_ids_names_version
  CHECK (kind <> 'confirm_metric_ids' OR efm_version_id IS NOT NULL);
