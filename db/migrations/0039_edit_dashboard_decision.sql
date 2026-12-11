-- 0039: the step-12b escalation choice `edit_dashboard` (04 §3.18 row "12b Dashboard": the person fixes it in the
-- dashboard editor; code re-checks every edit). 04 §3.18 says the kind must be added to human_decisions.kind; no
-- earlier file did, so a person could only choose "Try again" on the 12b card (J-2026-41D95A, 2026-12-05).
-- Code: services/orchestrator/engine.py (_escalate, apply_decision), services/orchestrator/dashboard_step.py
-- (taken_over, the gate), packages/py/pg/signoff/looklist.py (listed for sign-off). The list is 0026's plus the kind.
ALTER TABLE human_decisions DROP CONSTRAINT human_decisions_kind_check;
ALTER TABLE human_decisions ADD CONSTRAINT human_decisions_kind_check CHECK (kind IN (
  'confirm_scope','confirm_recipe','map_columns','confirm_intake',
  'exclude_file','mark_unproven','send_back','judge_issue',
  'decide_label','retry','label_by_hand','choose_areas',
  'edit_draft','skip_checklist','edit_wording','edit_text',
  'report_bug','refreeze','retry_publish','reassign_writer',
  'release_for_analysis','confirm_metric_ids',
  'skip_forecast','show_forecasts_only',
  'leave_unmatched','reject_match',
  'edit_dashboard'));
