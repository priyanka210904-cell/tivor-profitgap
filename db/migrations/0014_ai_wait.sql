-- Phase 3 part D: AI-wait minutes on the job clock and the lane monitor (02 §9.3, §10.5; 07 §6.3 M4, M5).
--
-- jobs.ai_wait_minutes (0001) stays the job total in minutes that 02 names. The engine keeps the exact total in
-- seconds next to it, so many short waits add up without rounding, and remembers when the open wait began.
-- A wait opens when the job enters `waiting_ai` and closes when it leaves it, at the moment the first piece of
-- waiting AI work was claimed (or now, if it left for another reason).
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS ai_wait_seconds  int NOT NULL DEFAULT 0 CHECK (ai_wait_seconds >= 0);
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS waiting_ai_since timestamptz;

-- Alerts M4/M5 already sent, so a pass of the monitor never sends the same alert twice. The key names the rule,
-- the level and the wait it is about (e.g. 'M4:30:<job id>:<oldest waiting task id>', 'M5:claude:<task id>').
-- No client data and no client_id: written and read only by code (the orchestrator's connection).
CREATE TABLE IF NOT EXISTS monitor_alerts (
  alert_key  text PRIMARY KEY,
  rule       text NOT NULL CHECK (rule IN ('M4', 'M5')),
  fired_at   timestamptz NOT NULL DEFAULT now()
);

-- The admin lane view (GET /api/monitor/lanes) counts AI sessions online. The api may read who, which AI and
-- when a session was last used; never the canary word or the model's self-report.
GRANT SELECT (id, user_id, vendor, surface, started_at, last_used_at, expires_at) ON work_sessions TO tivor_api;
