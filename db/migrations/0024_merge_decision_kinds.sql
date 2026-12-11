-- Merge 2026-10-28 (README rule 5): this Integrate-I2 file was 0018_merge_decision_kinds.sql; renumbered after Integrate-I1's 0022.
-- Its CHECK lists also keep Integrate-I1's values (match review, person vote, sub-step 8a), so it never drops a
-- value a database already uses.
-- Merge of two migrations numbered 0017 from parallel branches. Both rebuilt human_decisions_kind_check from the
-- list 0004 left: 0017_metric_ids_confirmation added 'confirm_metric_ids' (analysis/prepare), 0017_prescribe added
-- 'skip_forecast' and 'show_forecasts_only' (kamal/prescribe). The later file won, dropping 'confirm_metric_ids'.
-- This restores the union. Neither 0017 file is edited (the runner refuses changed files).
ALTER TABLE human_decisions DROP CONSTRAINT human_decisions_kind_check;
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_kind_check CHECK (kind IN (
  'confirm_scope','confirm_recipe','map_columns','confirm_intake',
  'exclude_file','mark_unproven','send_back','judge_issue',
  'decide_label','retry','label_by_hand','choose_areas',
  'edit_draft','skip_checklist','edit_wording','edit_text',
  'report_bug','refreeze','retry_publish','reassign_writer',
  'release_for_analysis','confirm_metric_ids',
  'skip_forecast','show_forecasts_only'));
