-- 0006_rls_grants.sql (Phase 2 part A): row-level security on every client table and the grants of the API role.
-- Spec: build/02-ARCHITECTURE.md §5.3 (roles, can_see_client, client_visibility), §5.4 (the files example and the
-- "Repeat ENABLE + FORCE + policy for ..." list), CLAUDE.md S3 and §9.2 item 26. Test: tests/security/rls/ (AT-2.1).
--
-- Who is affected:
--   * tivor_api (the API, through services/api/db.py rls_connection: SET ROLE tivor_api + app.user_id) is not the
--     table owner and has no BYPASSRLS, so every policy below applies to it.
--   * FORCE ROW LEVEL SECURITY (as the spec and the existing files table) also applies the policies to the table
--     OWNER when it is not a superuser and has no BYPASSRLS. The local login `tivor` (owner of every table; used by
--     the orchestrator, the MCP server, scripts and tests through pg.db.connect) is a superuser, and superusers
--     always bypass row-level security, so those code paths are unchanged. In staging and production the services
--     must connect as their own roles (tivor_orch with BYPASSRLS, tivor_mcp, tivor_worker with app.client_id, ...)
--     or as a BYPASSRLS login; a plain non-superuser owner login would see no client rows. Recorded in the part-A
--     report.
--   * audit_events is exempt BY NAME (02 §5.3): no client policy; tivor_api may INSERT rows and read only the two
--     columns the hash chain needs (seq, row_hash), never the content.
--
-- Safe to re-run: CREATE OR REPLACE FUNCTION, DROP POLICY IF EXISTS before CREATE POLICY, GRANT/REVOKE and
-- ALTER TABLE ... ENABLE/FORCE are idempotent.

-- ============ 1. Visibility functions (02 §5.3) ============
-- Same rule as 0001; adds a fixed search_path (a SECURITY DEFINER function must not resolve names through the
-- caller's path). SECURITY DEFINER: the inner reads of users, settings and client_members run as the owner, so
-- they are not filtered by row-level security themselves (no recursion through client_members' own policy).
CREATE OR REPLACE FUNCTION app_user() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;
CREATE OR REPLACE FUNCTION app_client() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT nullif(current_setting('app.client_id', true), '')::uuid $$;

CREATE OR REPLACE FUNCTION can_see_client(cid uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT cid = app_client()                                            -- (d) worker code job for that client
      OR EXISTS (SELECT 1 FROM users u WHERE u.id = app_user() AND u.status = 'active'
                   AND ( 'admin' = ANY(u.roles)                        -- (a) active admin: every client
                         OR ( (SELECT value #>> '{}' FROM settings WHERE key = 'client_visibility') = 'all_team'
                              AND u.roles && ARRAY['analyst','reviewer']::role_t[] ) ))   -- (b) all_team
      OR EXISTS (SELECT 1 FROM client_members m JOIN users u ON u.id = m.user_id          -- (c) member
                  WHERE m.client_id = cid AND m.user_id = app_user() AND u.status = 'active')
$$;

-- The person who creates a client may add the first membership rows before they can see it under members_only.
CREATE OR REPLACE FUNCTION app_created_client(cid uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM clients c WHERE c.id = cid AND c.created_by = app_user())
$$;

CREATE OR REPLACE FUNCTION app_is_builder() RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM users u WHERE u.id = app_user() AND u.status = 'active'
                   AND u.roles && ARRAY['builder','admin']::role_t[])
$$;

-- ============ 2. Row-level security on every table with a client_id ============
-- Every table in the public schema with a uuid client_id column, except audit_events (by name). Tables added by
-- later migrations must add their own policy; tests/security/rls fails for any table that does not.
-- NOT NULL client_id:  USING / WITH CHECK can_see_client(client_id)
-- nullable client_id (recipes, label_memory, recipe_templates: shared rows; intents, problem_tickets, deletions:
--   rows with no client): client_id IS NULL OR can_see_client(client_id)
DO $$
DECLARE
  t record;
  rule text;
BEGIN
  FOR t IN
    SELECT c.relname, a.attnotnull
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'client_id' AND NOT a.attisdropped
     WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
       AND a.atttypid = 'uuid'::regtype
       AND c.relname <> 'audit_events'
  LOOP
    rule := CASE WHEN t.attnotnull THEN 'can_see_client(client_id)'
                 ELSE '(client_id IS NULL OR can_see_client(client_id))' END;
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t.relname);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t.relname);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t.relname || '_client', t.relname);
    EXECUTE format('CREATE POLICY %I ON %I USING (%s) WITH CHECK (%s)', t.relname || '_client', t.relname,
                   rule, rule);
  END LOOP;
END $$;

-- files already had files_member (0001); files_client above is the same rule, so drop the duplicate.
DROP POLICY IF EXISTS files_member ON files;

-- clients: the row itself is the client.
ALTER TABLE clients ENABLE ROW LEVEL SECURITY;
ALTER TABLE clients FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS clients_client ON clients;
CREATE POLICY clients_client ON clients USING (can_see_client(id)) WITH CHECK (can_see_client(id));
-- A new client is inserted by the person creating it (created_by = them); under members_only they see it once
-- they are in client_members (insert the client, then the membership, then read it back).
DROP POLICY IF EXISTS clients_create ON clients;
CREATE POLICY clients_create ON clients FOR INSERT WITH CHECK (created_by = app_user());

DROP POLICY IF EXISTS client_members_creator ON client_members;
CREATE POLICY client_members_creator ON client_members FOR INSERT WITH CHECK (app_created_client(client_id));

-- Tables with no client_id of their own follow their parent row (02 §5.4 list: "via jobs", "via files",
-- "via tasks", "via leases"). The parent check repeats can_see_client so it holds even if the parent's own policy
-- changes.
ALTER TABLE job_areas ENABLE ROW LEVEL SECURITY;
ALTER TABLE job_areas FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS job_areas_client ON job_areas;
CREATE POLICY job_areas_client ON job_areas
  USING (EXISTS (SELECT 1 FROM jobs j WHERE j.id = job_id AND can_see_client(j.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM jobs j WHERE j.id = job_id AND can_see_client(j.client_id)));

ALTER TABLE human_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE human_decisions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS human_decisions_client ON human_decisions;
CREATE POLICY human_decisions_client ON human_decisions
  USING (EXISTS (SELECT 1 FROM jobs j WHERE j.id = job_id AND can_see_client(j.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM jobs j WHERE j.id = job_id AND can_see_client(j.client_id)));

ALTER TABLE inventories ENABLE ROW LEVEL SECURITY;
ALTER TABLE inventories FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS inventories_client ON inventories;
CREATE POLICY inventories_client ON inventories
  USING (EXISTS (SELECT 1 FROM files f WHERE f.id = file_id AND can_see_client(f.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM files f WHERE f.id = file_id AND can_see_client(f.client_id)));

ALTER TABLE leases ENABLE ROW LEVEL SECURITY;
ALTER TABLE leases FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS leases_client ON leases;
CREATE POLICY leases_client ON leases
  USING (EXISTS (SELECT 1 FROM tasks t WHERE t.id = task_id AND can_see_client(t.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM tasks t WHERE t.id = task_id AND can_see_client(t.client_id)));

ALTER TABLE submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE submissions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS submissions_client ON submissions;
CREATE POLICY submissions_client ON submissions
  USING (EXISTS (SELECT 1 FROM tasks t WHERE t.id = task_id AND can_see_client(t.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM tasks t WHERE t.id = task_id AND can_see_client(t.client_id)));

ALTER TABLE slice_serves ENABLE ROW LEVEL SECURITY;
ALTER TABLE slice_serves FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS slice_serves_client ON slice_serves;
CREATE POLICY slice_serves_client ON slice_serves
  USING (EXISTS (SELECT 1 FROM leases l JOIN tasks t ON t.id = l.task_id
                  WHERE l.id = lease_id AND can_see_client(t.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM leases l JOIN tasks t ON t.id = l.task_id
                       WHERE l.id = lease_id AND can_see_client(t.client_id)));

ALTER TABLE metric_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE metric_results FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS metric_results_client ON metric_results;
CREATE POLICY metric_results_client ON metric_results
  USING (EXISTS (SELECT 1 FROM metric_runs r WHERE r.id = run_id AND can_see_client(r.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM metric_runs r WHERE r.id = run_id AND can_see_client(r.client_id)));

-- gate_results follows its job step (read-only for the API; tivor_orch writes it).
ALTER TABLE gate_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE gate_results FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS gate_results_client ON gate_results;
CREATE POLICY gate_results_client ON gate_results
  USING (EXISTS (SELECT 1 FROM job_steps s WHERE s.id = job_step_id AND can_see_client(s.client_id)))
  WITH CHECK (EXISTS (SELECT 1 FROM job_steps s WHERE s.id = job_step_id AND can_see_client(s.client_id)));

-- The builder policies of 0002 (build_checks, opportunities, build-check recommendations and their evidence) are
-- permissive, so they OR with the client policy now that row-level security is on for those tables.

-- ============ 3. Grants for tivor_api ============
-- The login role must be able to SET ROLE tivor_api (a superuser always can; this covers a non-superuser owner).
DO $$
BEGIN
  IF NOT pg_has_role(current_user, 'tivor_api', 'MEMBER') THEN
    EXECUTE format('GRANT tivor_api TO %I', current_user);
  END IF;
END $$;

GRANT USAGE ON SCHEMA public TO tivor_api;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO tivor_api;     -- bigserial ids (client_facts, ...)

-- Read, add and change (people's actions on the 7 screens and their plumbing). Never DELETE on these.
GRANT SELECT, INSERT, UPDATE ON
  clients, client_sources, client_viewers, jobs, files, job_areas, human_decisions,
  questions, question_options, question_answers, escalations, issues, recipes,
  upload_links, connect_requests, intents, problem_tickets, engagement_letters, signoff_links,
  publications, recommendations, dashboard_specs, dashboard_spec_edits, solutions, build_checks,
  followups, opportunities, tasks,
  users, presence, web_sessions, settings, notifications, ai_connections
TO tivor_api;

-- Read, add, change and remove: membership lists, per-person preferences, 24-hour idempotency keys.
GRANT SELECT, INSERT, UPDATE, DELETE ON client_members, notification_prefs, idempotency_keys TO tivor_api;

-- Append-only (no UPDATE, no DELETE; triggers refuse them too): sign-off decisions and the fact file.
GRANT SELECT, INSERT ON approvals, client_facts TO tivor_api;

-- Wrapped client keys (02 §5.2): the api may unwrap through KMS and create the key with the client. Deleting a
-- key row is crypto-shredding, which only tivor_retention does.
GRANT SELECT, INSERT ON client_keys TO tivor_api;

-- Read only: rows that code (orchestrator, worker, MCP) writes. job_steps.status and gate_results are written only
-- by tivor_orch (02 §5.3).
GRANT SELECT ON
  job_steps, gate_results, slices, slice_serves, inventories, leases, submissions, layer_results, findings,
  disagreements, fact_store_versions, efm_versions, label_memory, label_votes, drafts, renders, pulls,
  deletions, file_verification, doc_engine_runs, verify_queries, pseudonyms, metric_runs, metric_results,
  radar_items, projections, recommendation_evidence, recipe_templates, usage_daily, vendor_terms,
  oauth_clients, prod_file_hashes
TO tivor_api;

-- Connector grants: every column except the token (only tivor_conn reads token_enc, 02 §5.3); the api may change
-- the status (disconnect) but never the token.
REVOKE ALL ON connector_grants FROM tivor_api;
GRANT SELECT (id, client_id, connector, scopes, status, granted_at, revoked_at, delete_data_after)
  ON connector_grants TO tivor_api;
GRANT UPDATE (status, revoked_at, delete_data_after) ON connector_grants TO tivor_api;

-- Audit (append-only hash chain, 02 §8): INSERT a row, and read only seq and row_hash to link it to the head
-- (pg.audit.append). Never UPDATE or DELETE; content is read through the audit reader role (part D).
REVOKE ALL ON audit_events FROM tivor_api;
GRANT INSERT ON audit_events TO tivor_api;
GRANT SELECT (seq, row_hash) ON audit_events TO tivor_api;
