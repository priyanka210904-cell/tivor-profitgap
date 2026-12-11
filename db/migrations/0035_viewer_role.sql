-- 0035: the client viewer's database role (D160, owner 2026-12-01; AT-7.1; 02 §13.3, §5.3).
-- Owner: "pg_viewer calls one function that returns only the published dashboard for the viewer's own client; it
-- gets no direct read access to jobs, approvals or key tables."
-- DEVIATION (as 0000): Postgres reserves role names starting with "pg_", so the role is tivor_viewer.
--
-- tivor_viewer may do exactly two things:
--   1. call viewer_dashboard(job_code), which answers only for app_client() (set from the viewer's session);
--   2. append its own audit rows (INSERT, plus SELECT on (seq, row_hash) for the chain head, as tivor_api in 0008).
-- It reads no table directly. The file bytes of a live publication are decrypted by the API with a service
-- connection, for the client id this function returned (the client key never reaches the viewer's role).
-- The function runs as its owner (SECURITY DEFINER) so it can tell "another client's job" (403, audited) from "no such
-- job". The owner must bypass row-level security: locally the owner login `tivor` is a superuser; in staging and
-- production the migration owner needs BYPASSRLS (the same caveat as 0006, recorded in the part-A report).

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tivor_viewer') THEN
    CREATE ROLE tivor_viewer NOLOGIN;
  END IF;
  -- The API connects as the owner and switches with SET ROLE, as for tivor_api.
  EXECUTE format('GRANT tivor_viewer TO %I', current_user);
END $$;

GRANT USAGE ON SCHEMA public TO tivor_viewer;
GRANT INSERT ON audit_events TO tivor_viewer;
GRANT SELECT (seq, row_hash) ON audit_events TO tivor_viewer;

-- One row per question asked:
--   no such job                       -> no row;
--   the job is another client's       -> ('other', job_id, nulls), so the API can refuse with 403 and audit it;
--   the viewer's own client           -> ('own', job_id, client_id, the live publication or nulls if none is live).
-- is_current = the publication's approval is the job's latest approval (a later send-back makes it stale).
CREATE OR REPLACE FUNCTION viewer_dashboard(p_job_code text)
RETURNS TABLE (belongs text, job_id uuid, client_id uuid, publication_id uuid, efm_sha256 bytea, files jsonb,
               published_at timestamptz, is_current boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT CASE WHEN j.client_id = app_client() THEN 'own' ELSE 'other' END,
         j.id,
         CASE WHEN j.client_id = app_client() THEN j.client_id END,
         p.id, p.efm_sha256, p.probe_results -> 'files', p.published_at,
         CASE WHEN p.id IS NULL THEN NULL
              ELSE p.approval_id = (SELECT a.id FROM approvals a WHERE a.job_id = j.id
                                    ORDER BY a.created_at DESC, a.id DESC LIMIT 1) END
  FROM jobs j
  LEFT JOIN LATERAL (SELECT * FROM publications x
                      WHERE x.job_id = j.id AND x.status = 'live' AND j.client_id = app_client()
                      ORDER BY x.published_at DESC LIMIT 1) p ON true
  WHERE j.code = p_job_code AND app_client() IS NOT NULL
$$;

REVOKE ALL ON FUNCTION viewer_dashboard(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION viewer_dashboard(text) TO tivor_viewer;
