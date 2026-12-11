-- `python app.py rerun --job J --from N`: a person re-runs a job from step N (cleanly, no SQL by hand).
ALTER TABLE job_steps DROP CONSTRAINT job_steps_rerun_reason_check;
ALTER TABLE job_steps ADD CONSTRAINT job_steps_rerun_reason_check CHECK (rerun_reason IN (
  'late_file','send_back','efm_changed','refreeze','check_every_number',
  'known_event','finding_changed','answers_applied','person_rerun'));
