-- 0036: panel tokens for the in-chat panels' detail path (B-5, panel C20; 03 §9.4; 02 §19.2 Auth row).
-- "Tables and drill-downs load directly from api.<domain>/api/panel/* into the panel, using a panel token (5 minutes,
-- read-only, with one scope)." A C20 tool result carries the raw token in its _meta (the panel's channel, as the
-- confirm nonce, 03 §9.5); only its SHA-256 is kept here, as for web sessions. Each read is audited with the token id
-- ("Panel direct-fetch reads are logged per panel token", 03 §9.4).
-- scope: 'job:<uuid>' (job panels; job_id and client_id set) or 'team' (an admin's panels, e.g. the C20 track record).
-- The MCP server writes rows as the owner login; the API checks them as the owner and then reads the data as the
-- token's person under row-level security (rls_connection), so the token never widens what that person may see.
-- A token never holds its job, client or person in place: it goes with them (ON DELETE CASCADE).

CREATE TABLE panel_tokens (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  token_hash       bytea NOT NULL UNIQUE,
  user_id          uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  scope            text NOT NULL CHECK (scope = 'team' OR scope ~ '^job:[0-9a-f-]{36}$'),
  job_id           uuid REFERENCES jobs(id) ON DELETE CASCADE,
  client_id        uuid REFERENCES clients(id) ON DELETE CASCADE,
  panel            text NOT NULL,                       -- the ui:// resource it was issued for
  oauth_client_id  text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  expires_at       timestamptz NOT NULL,
  CHECK (expires_at <= created_at + interval '5 minutes'),
  CHECK ((scope = 'team') = (job_id IS NULL))
);
CREATE INDEX panel_tokens_expires ON panel_tokens (expires_at);

REVOKE ALL ON panel_tokens FROM PUBLIC;
GRANT SELECT, INSERT ON panel_tokens TO tivor_mcp;
GRANT SELECT ON panel_tokens TO tivor_api;
