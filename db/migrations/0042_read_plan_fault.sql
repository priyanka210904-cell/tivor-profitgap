-- 0042_read_plan_fault.sql: "Read the file" (steps 3, 4, 5 as its three parts; owner decision 2026-12-08). When part 3
-- (step 5) fails and the cause is a reading plan, it sends that plan back instead of spending its own tries:
--   plan_a_fault  reader A's plan is rewritten (part 1); part 2 re-runs reader B's accepted plan in code, no new AI
--   plan_fault    the plan(s) at fault are rewritten from that part on (reader B's, or both)
-- Code: services/orchestrator/gate_step.py (causes, send-back), recipe_step.py / read_step.py (feedback, reuse).

ALTER TABLE job_steps DROP CONSTRAINT job_steps_rerun_reason_check;
ALTER TABLE job_steps ADD CONSTRAINT job_steps_rerun_reason_check CHECK (rerun_reason IN (
  'late_file','send_back','efm_changed','refreeze','check_every_number',
  'known_event','finding_changed','answers_applied','person_rerun','plan_a_fault','plan_fault'));
