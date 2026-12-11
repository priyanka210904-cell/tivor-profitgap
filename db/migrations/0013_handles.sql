-- 0013_handles.sql (Phase 3 part C): handles for long work (03 §5.7; tool #82 pg_poll).
-- Any tool that might take longer than 60 s returns {handle, eta_s} at once; code finishes the work in the
-- background and stores the result here; pg_poll(handle) returns pending or the result.
--
-- A handle is a random 128-bit id bound to the person whose call made it (03 §4: "session handles are not auth").
-- Another person's handle reads as NOT_FOUND. Handles expire (expires_at); an expired handle is never served.
-- result_enc / error_enc hold JSON bytes, encrypted with the client key when client_id is set (as problem_tickets).

CREATE TABLE handles (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         uuid NOT NULL REFERENCES users(id),
  client_id       uuid REFERENCES clients(id),
  job_id          uuid REFERENCES jobs(id),
  kind            text NOT NULL,                          -- what the work is, e.g. page_render, recompute, oversize_output
  status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed')),
  eta_s           int NOT NULL DEFAULT 30 CHECK (eta_s >= 0),
  progress_done   int CHECK (progress_done >= 0),         -- structural counts (pages, files), never money
  progress_total  int CHECK (progress_total >= 0),
  result_enc      bytea,
  error_enc       bytea,
  poll_count      int NOT NULL DEFAULT 0,
  max_polls       int NOT NULL DEFAULT 60 CHECK (max_polls >= 1),
  last_polled_at  timestamptz,
  created_at      timestamptz NOT NULL DEFAULT now(),
  completed_at    timestamptz,
  expires_at      timestamptz NOT NULL
);
CREATE INDEX handles_user ON handles (user_id, created_at);

-- Row-level security (02 §5.3; tests/security/rls requires it for every table with a client_id).
ALTER TABLE handles ENABLE ROW LEVEL SECURITY;
ALTER TABLE handles FORCE ROW LEVEL SECURITY;
CREATE POLICY handles_client ON handles
  USING (user_id = app_user() AND (client_id IS NULL OR can_see_client(client_id)))
  WITH CHECK (client_id IS NULL OR can_see_client(client_id));
