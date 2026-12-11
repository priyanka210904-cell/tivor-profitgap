-- 0019_match_review_substep.sql: sub-step 8a "Match review" (owner decision 18; spec C7 #29 §3; approved 2026-10-22)
-- has a job-level job_steps row: step_no 8, sub_step 'a'. 0001 allowed sub-steps only on steps 10 (a, b) and 12 (b).
ALTER TABLE job_steps DROP CONSTRAINT job_steps_check;
ALTER TABLE job_steps ADD CONSTRAINT job_steps_check CHECK (sub_step IS NULL OR ((step_no = 8 AND sub_step = 'a')
  OR (step_no = 10 AND sub_step IN ('a','b')) OR (step_no = 12 AND sub_step = 'b')));
