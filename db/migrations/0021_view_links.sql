-- 0021_view_links.sql: links that open an original file on Tivor's site (02 §13 "Raw downloads" and "Proof links";
-- actions files.viewLink and evidence.open, tools #26 pg_file_view_link and #103 pg_evidence_open; S7-3, owner
-- 2026-10-27: a table like upload_links, opened at GET /api/view/{token}). Single use, valid 5 minutes, bound to the
-- person who asked; only the token's SHA-256 is stored. `file_ref` is a files row id, or the id of a locked file in
-- the job's folder (steps 6-8 stand-in); `place` is where in the file the proof is (page and line, sheet and cell).
CREATE TABLE IF NOT EXISTS view_links (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  created_by        uuid NOT NULL REFERENCES users(id),
  token_hash        bytea NOT NULL UNIQUE,
  file_ref          text NOT NULL,
  place             jsonb,
  rec_id            uuid REFERENCES recommendations(id),
  evidence_ordinal  int,
  created_at        timestamptz NOT NULL DEFAULT now(),
  expires_at        timestamptz NOT NULL,                  -- 5 minutes after creation
  used_at           timestamptz,                           -- single use
  CHECK (expires_at <= created_at + interval '5 minutes'),
  CHECK ((rec_id IS NULL) = (evidence_ordinal IS NULL))
);
CREATE INDEX IF NOT EXISTS view_links_job ON view_links (job_id);

-- Row-level security (S3): later tables add their own policy (0006 covered the tables that existed then).
ALTER TABLE view_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE view_links FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS view_links_client ON view_links;
CREATE POLICY view_links_client ON view_links
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));

-- The web routes and the MCP tools make links; only opening a link marks it used. Never DELETE.
GRANT SELECT, INSERT ON view_links TO tivor_api, tivor_mcp;
GRANT UPDATE (used_at) ON view_links TO tivor_api;
