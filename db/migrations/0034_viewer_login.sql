-- 0034: client viewer sign-in on the local dev login stub (02 §13.3 step 2, §19.5 `viewers.login`; CLAUDE.md §9.2
-- items 74 and 79; 08 AT-7.1). A client viewer (client_viewers) signs in with a password and a 6-digit code, the same
-- three steps as the team sign-in (0007), and gets a web_sessions row with viewer_id set. WorkOS keeps viewer
-- passwords and code secrets in staging and production; these tables are the local double and stay empty there
-- (pg.auth refuses to run the stub outside local development). Code: packages/py/pg/auth/viewers.py,
-- services/api/routes/viewers.py. Additive only; no earlier file is edited.

-- Viewer passwords (scrypt, as dev_users) and code secrets. Never the password itself.
CREATE TABLE IF NOT EXISTS dev_viewers (
  viewer_id       uuid PRIMARY KEY REFERENCES client_viewers(id),
  password_hash   text NOT NULL,
  totp_secret     text NOT NULL,
  totp_last_step  bigint,                              -- the same code never works twice
  enrolled_at     timestamptz NOT NULL
);

-- Pending viewer sign-ins: password checked, waiting for the code. Only the SHA-256 of the token is kept.
CREATE TABLE IF NOT EXISTS viewer_auth_challenges (
  id_hash     bytea PRIMARY KEY,
  viewer_id   uuid NOT NULL REFERENCES client_viewers(id),
  created_at  timestamptz NOT NULL,
  expires_at  timestamptz NOT NULL,
  used_at     timestamptz
);

-- Wrong passwords and codes of viewers (5 in 15 minutes lock the viewer for 15 minutes, as for the team).
CREATE TABLE IF NOT EXISTS viewer_auth_failures (
  id         bigserial PRIMARY KEY,
  viewer_id  uuid NOT NULL REFERENCES client_viewers(id),
  kind       text NOT NULL CHECK (kind IN ('password', 'totp')),
  at         timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS viewer_auth_failures_viewer_at ON viewer_auth_failures (viewer_id, at);

CREATE TABLE IF NOT EXISTS viewer_auth_lockouts (
  viewer_id     uuid PRIMARY KEY REFERENCES client_viewers(id),
  counted_from  timestamptz,
  locked_until  timestamptz
);
