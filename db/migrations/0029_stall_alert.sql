-- Stall alert M6: a job step that has made no progress for an hour (working, waiting for a person or retrying)
-- tells the job's owner and every admin once per try, so a job never sits for hours unnoticed.
ALTER TABLE monitor_alerts DROP CONSTRAINT IF EXISTS monitor_alerts_rule_check;
ALTER TABLE monitor_alerts ADD CONSTRAINT monitor_alerts_rule_check CHECK (rule IN ('M4', 'M5', 'M6'));
