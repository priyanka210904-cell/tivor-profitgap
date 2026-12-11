-- 0040_rediag_restart.sql (0036 on its branch; renumbered at the merge into dev, 2026-12-02): restarting a lapsed quarterly plan (owner decision 2026-12-02, "ask a person"; add-on
-- F-11 §13; change request 2026-11-22 A-3). Code: packages/py/pg/rediagnosis/plans.py (the offer) and actions.py
-- (the restart), services/api/routes/rediagnosis.py, services/mcp/tools/rediagnosis.py.
--
-- A lapsed plan never restarts by itself. When new records for that client arrive after it lapsed, the daily pass
-- records restart_offered_at once and tells the job owner and the admins ("New records arrived for <client>. Restart
-- quarterly tracking?"). A person restarts it (action rediagnosis.restart): the plan goes back to 'scheduled', its
-- dates count from the restart, and who restarted it and when are kept.
--
-- Branch note: numbered on branch quaterly-comparison after 0033-0035; if the integration branch has moved past
-- them by the merge, it moves again (README rule 5).

ALTER TABLE rediag_plans ADD COLUMN restart_offered_at timestamptz;
ALTER TABLE rediag_plans ADD COLUMN restarted_at timestamptz;
ALTER TABLE rediag_plans ADD COLUMN restarted_by uuid REFERENCES users(id);
ALTER TABLE rediag_plans ADD CONSTRAINT rediag_plans_restart_pair CHECK ((restarted_at IS NULL) = (restarted_by IS NULL));

-- The web and chat roles change only what a restart changes, under the plan's row-level security; the action code
-- refuses anyone but the job owner or an admin, and only a lapsed plan.
GRANT UPDATE (state, lapsed_at, due_notified_at, nudges_sent, restart_offered_at, restarted_at, restarted_by)
  ON rediag_plans TO tivor_api, tivor_mcp;
