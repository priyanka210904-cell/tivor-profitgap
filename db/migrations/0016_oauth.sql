-- Phase 3 part A: the thin Tivor authorization server (02 §7.5, 03 §4.4-4.5).
-- oauth_clients and refresh_tokens come from 0002; this adds what the code+PKCE flow, rotation and CIMD need.
-- Nothing here stores a Claude/ChatGPT credential (S5): only hashes of Tivor's own codes, refresh tokens and
-- client secrets.

-- Confidential pre-registered clients (org connectors) prove themselves with a secret; only its SHA-256 is kept.
ALTER TABLE oauth_clients
  ADD COLUMN client_secret_hash   bytea,
  ADD COLUMN metadata             jsonb,          -- DCR request / CIMD document as received (no secrets)
  ADD COLUMN metadata_fetched_at  timestamptz,    -- CIMD: cached 24 h (02 §7.5)
  ADD COLUMN blocked_by           uuid REFERENCES users(id),
  ADD COLUMN blocked_at           timestamptz;

-- Authorization codes: single use, short-lived, bound to client, redirect URI, PKCE challenge and resource.
CREATE TABLE oauth_auth_codes (
  code_hash       bytea PRIMARY KEY,                          -- SHA-256 of the code; the code itself is never stored
  client_id       text NOT NULL REFERENCES oauth_clients(client_id),
  user_id         uuid NOT NULL REFERENCES users(id),
  redirect_uri    text NOT NULL,
  code_challenge  text NOT NULL,                              -- S256 only
  scope           text NOT NULL,
  resource        text NOT NULL,                              -- RFC 8707 audience
  created_at      timestamptz NOT NULL,
  expires_at      timestamptz NOT NULL,
  used_at         timestamptz,
  family_id       uuid                                        -- refresh family issued from it (revoked on code reuse)
);

-- Refresh-token rotation: every token belongs to a family (one sign-in); reuse of a rotated token revokes the family.
ALTER TABLE refresh_tokens
  ADD COLUMN family_id          uuid,
  ADD COLUMN family_started_at  timestamptz,                  -- 90 days absolute from here (03 §4.4)
  ADD COLUMN scope              text,
  ADD COLUMN resource           text,
  ADD COLUMN rotated_at         timestamptz;                  -- set when exchanged for its successor
CREATE INDEX refresh_tokens_family ON refresh_tokens (family_id);
CREATE INDEX refresh_tokens_client ON refresh_tokens (client_id) WHERE revoked_at IS NULL;
