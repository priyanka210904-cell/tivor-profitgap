-- 0020_person_vote.sql: step 7's person vote (part 4.6; owner-approved 2026-10-24, D-63): task kind person_vote
-- (brief person_vote@v1, schema person.v1, submitted with pg_submit_labels). The kinds are those of 0017 plus person_vote.
ALTER TABLE tasks DROP CONSTRAINT tasks_kind_check;
ALTER TABLE tasks ADD CONSTRAINT tasks_kind_check CHECK (kind IN (
  'checklist_email','checklist_test','intake_test','scope','scope_blind','recipe',
  'recipe_test','read_b','extraction_test','resolve_third','diagnose','freeze_test',
  'label_vote','label_test','compute_test','questions_write','questions_test',
  'analyse','analyse_blind','attack_story','attack_claims','analyst_reply',
  'write_playbook','write_panel','write_test','final_visual_test','ship_email','ship_test',
  'radar','radar_test','design_solution','solution_test','build_spec',
  'compose_dashboard','dashboard_test','followup_plan',
  'match_propose','match_test',
  'person_vote'));
