-- Merge 2026-10-28 (README rule 5): this Integrate-I2 file was 0018_rerun.sql; renumbered after Integrate-I1's 0022.
-- Its CHECK lists also keep Integrate-I1's values (match review, person vote, sub-step 8a), so it never drops a
-- value a database already uses.
-- 0018: re-running after changes (stale steps; CLAUDE.md §9.2 items 35, 39, 93, 110; 02 §9.2; 04 §10.4 rule 4).
-- Additive only. Code: services/orchestrator/rerun.py and engine.py.

-- 1. rerun_reason += known_event (04 step 10c: a known-event change re-runs 10c), finding_changed (04 step 10b: a
--    solution goes stale when step 11 changes a finding it cites) and answers_applied (02 §9.2 names it for the EFM
--    version built from step-9 answers). The five values of 0001 are unchanged.
ALTER TABLE job_steps DROP CONSTRAINT job_steps_rerun_reason_check;
ALTER TABLE job_steps ADD CONSTRAINT job_steps_rerun_reason_check CHECK (rerun_reason IN (
  'late_file','send_back','efm_changed','refreeze','check_every_number',
  'known_event','finding_changed','answers_applied'));

-- 2. A stale row returns to ready with attempt = 0, and tries count per EFM version, so the same row gates
--    attempt 1 more than once. `run` numbers each fresh start (0 = the first; +1 each time a stale row returns to
--    ready or a new EFM version resets the tries); gate results stay append-only and unique per run and attempt.
ALTER TABLE job_steps ADD COLUMN run smallint NOT NULL DEFAULT 0;
ALTER TABLE gate_results ADD COLUMN run smallint NOT NULL DEFAULT 0;
ALTER TABLE gate_results DROP CONSTRAINT gate_results_step_gate_attempt_key;
ALTER TABLE gate_results ADD CONSTRAINT gate_results_step_gate_run_attempt_key
  UNIQUE NULLS NOT DISTINCT (job_step_id, gate_key, run, attempt);
