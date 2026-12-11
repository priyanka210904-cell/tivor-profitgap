-- 0008: the audit log is append-only in the database itself, and the activity log reads it through one
-- filtered function (CLAUDE.md S4; 02 §5.3 roles, §8; 07 §7.3: "Database role used by services has INSERT only on
-- it; no UPDATE/DELETE"). Runs after 0006_rls_grants.sql (part A) and keeps its tivor_api audit grants.
--
-- What this adds (0001 already has the row trigger audit_append_only, which refuses UPDATE and DELETE for
-- everyone, owner and superusers included):
--   1. Privileges: no service role may UPDATE, DELETE or TRUNCATE audit rows or anchors.
--      tivor_api: INSERT, and SELECT on (seq, row_hash) only, which pg.audit.append needs for the chain head
--      (exactly as 0006). The other service roles that append (mcp, worker, orch, conn): SELECT and INSERT.
--   2. tivor_audit_reader (02 §5.3 "pg_audit_reader"; renamed like the others in 0000): read-only on the log.
--   3. audit_activity(): the "admin audit view" of 02 §5.3 for Settings → Activity log (05 §6.7.5). SECURITY
--      DEFINER, so tivor_api never reads audit content directly; it returns every row to an active admin and only
--      the caller's own rows (app.user_id) to everyone else; client names only where can_see_client() allows.
--   4. TRUNCATE is refused by a statement trigger (a row trigger does not fire on TRUNCATE).
--   5. audit_anchors (the hourly chain-head anchors) are append-only as well.
-- Retention (07 §12.6) drops whole monthly partitions after re-anchoring; DROP fires no trigger. A new monthly
-- partition inherits the row trigger automatically but not the TRUNCATE trigger: the partition job adds it
-- (ops/audit/RUNBOOK.md).
-- Appends as the database owner (migrations, seed, tests, code jobs that connect as the owner) are unchanged.

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tivor_audit_reader') THEN
    CREATE ROLE tivor_audit_reader NOLOGIN;
  END IF;
END $$;

-- 1. Nobody but the owner holds rights on the log tables, then each service role gets exactly what it needs.
REVOKE ALL ON audit_events, audit_events_default, audit_anchors FROM PUBLIC;
REVOKE ALL ON audit_events, audit_events_default, audit_anchors
  FROM tivor_api, tivor_mcp, tivor_worker, tivor_orch, tivor_conn, tivor_retention, tivor_audit_reader;
REVOKE ALL ON SEQUENCE audit_anchors_id_seq FROM PUBLIC;

GRANT INSERT ON audit_events TO tivor_api;
GRANT SELECT (seq, row_hash) ON audit_events TO tivor_api;          -- the chain head only (as 0006)
GRANT SELECT, INSERT ON audit_events TO tivor_mcp, tivor_worker, tivor_orch, tivor_conn;
GRANT SELECT ON audit_events, audit_anchors TO tivor_audit_reader;
GRANT SELECT, INSERT ON audit_anchors TO tivor_worker;            -- audit.anchor / audit.verify code jobs (02 §11)
GRANT USAGE ON SEQUENCE audit_anchors_id_seq TO tivor_worker;

-- 3. The activity log (newest first, keyset by seq). p_before = the cursor (rows with a smaller seq).
CREATE OR REPLACE FUNCTION audit_activity(p_person uuid, p_job uuid, p_outcome text, p_before bigint, p_limit int)
RETURNS TABLE (seq bigint, at timestamptz, actor_kind text, user_id uuid, display_name text, vendor text,
               channel text, action text, client_id uuid, client_name text, job_id uuid, outcome text,
               reason text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  WITH viewer AS (
    SELECT EXISTS (SELECT 1 FROM users v WHERE v.id = app_user() AND v.status = 'active'
                     AND 'admin' = ANY(v.roles)) AS is_admin
  )
  SELECT e.seq, e.at, e.actor_kind::text, e.user_id, u.display_name, e.vendor::text, e.channel::text, e.action,
         e.client_id, CASE WHEN e.client_id IS NOT NULL AND can_see_client(e.client_id) THEN c.name END,
         e.job_id, e.outcome::text, e.reason
    FROM audit_events e
    CROSS JOIN viewer
    LEFT JOIN users u ON u.id = e.user_id
    LEFT JOIN clients c ON c.id = e.client_id
   WHERE (viewer.is_admin OR (app_user() IS NOT NULL AND e.user_id = app_user()))
     AND (p_person IS NULL OR e.user_id = p_person)
     AND (p_job IS NULL OR e.job_id = p_job)
     AND (p_outcome IS NULL OR e.outcome::text = p_outcome)
     AND (p_before IS NULL OR e.seq < p_before)
   ORDER BY e.seq DESC
   LIMIT least(greatest(coalesce(p_limit, 20), 1), 51)
$$;
REVOKE ALL ON FUNCTION audit_activity(uuid, uuid, text, bigint, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit_activity(uuid, uuid, text, bigint, int) TO tivor_api, tivor_audit_reader;

-- 4. TRUNCATE empties a table without firing row triggers: refuse it on the log and its default partition.
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_change();
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_events_default
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_change();

-- 5. Anchors are written once and never changed (a retention re-anchor is a new row).
CREATE TRIGGER anchors_append_only BEFORE UPDATE OR DELETE ON audit_anchors
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER anchors_no_truncate BEFORE TRUNCATE ON audit_anchors
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_change();
