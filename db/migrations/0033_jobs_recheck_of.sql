-- 0033: jobs.recheck_of_job_id (11-PROACTIVE §7.8, §9.3; 15-FORECAST-TEAM §11.4): a re-check job names the earlier,
-- delivered job of the same client it re-checks. NULL for every other job. Set once, when the job is created
-- (jobs.create / pg_job_create_prepare; the check is pg.prescribe.lastcheck.check_recheck_of). Read by the 10c step,
-- which then writes forecast_checks ("How our last forecast did"). Additive only; no earlier file is edited.
ALTER TABLE jobs ADD COLUMN recheck_of_job_id uuid REFERENCES jobs(id);
ALTER TABLE jobs ADD CONSTRAINT recheck_of_another_job CHECK (recheck_of_job_id IS NULL OR recheck_of_job_id <> id);
CREATE INDEX jobs_recheck_of ON jobs (recheck_of_job_id) WHERE recheck_of_job_id IS NOT NULL;
