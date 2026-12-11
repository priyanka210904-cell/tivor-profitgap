-- Single-use sign-off links (03 #49 pg_signoff_start: "secure sign-off link (app./signoff/<token>, 30 minutes,
-- single use)"). The token itself is never stored; approval still happens only on the web page with password +
-- one-time code (approvals, D-18). PROGRESS.md D41: 02 §5.4 names the link but no table for it.
CREATE TABLE signoff_links (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  user_id           uuid NOT NULL REFERENCES users(id),        -- the eligible approver the link was made for
  token_hash        bytea NOT NULL UNIQUE,
  look_list_sha256  bytea NOT NULL,                             -- the "things to look at" list shown with the link
  created_at        timestamptz NOT NULL DEFAULT now(),
  expires_at        timestamptz NOT NULL,                       -- created_at + 30 min
  used_at           timestamptz
);
CREATE INDEX ON signoff_links (job_id);
