-- Database roles used by the services (02 §5.4 GRANTs).
-- DEVIATION from the spec: the spec names these pg_api, pg_mcp, pg_worker, pg_orch, pg_conn,
-- pg_retention. Postgres reserves every role name starting with "pg_", so they cannot be created.
-- They are renamed tivor_*; recorded in build/PROGRESS.md under "Deviations".
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['tivor_api','tivor_mcp','tivor_worker','tivor_orch','tivor_conn','tivor_retention'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN', r);
    END IF;
  END LOOP;
END $$;
