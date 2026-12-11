-- 0026: put back the two match-review decision kinds that 0024 dropped (found 2026-11-03).
-- 0017_match_review added 'leave_unmatched' (sub-step 8a's escalation choice, §3.4) and 'reject_match' (a person
-- rejects an accepted match) to human_decisions_kind_check. 0024_merge_decision_kinds rebuilt the list from the other
-- branches' files and left both out, so a person choosing "leave unmatched" at 8a was refused by the database. This
-- restores the union of every list the earlier files set. Additive only; no earlier file is edited (README rule).
ALTER TABLE human_decisions DROP CONSTRAINT human_decisions_kind_check;
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_kind_check CHECK (kind IN (
  'confirm_scope','confirm_recipe','map_columns','confirm_intake',
  'exclude_file','mark_unproven','send_back','judge_issue',
  'decide_label','retry','label_by_hand','choose_areas',
  'edit_draft','skip_checklist','edit_wording','edit_text',
  'report_bug','refreeze','retry_publish','reassign_writer',
  'release_for_analysis','confirm_metric_ids',
  'skip_forecast','show_forecasts_only',
  'leave_unmatched','reject_match'));
