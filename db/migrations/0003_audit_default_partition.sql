-- 0003: a default partition for audit_events, so rows can be written before the monthly
-- partition job exists (02 §15 plans one partition per month; that job is built in Phase 9).
-- Rows in the default partition move into monthly partitions when that job is added.
CREATE TABLE IF NOT EXISTS audit_events_default PARTITION OF audit_events DEFAULT;
