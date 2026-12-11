-- 0015_ai_connections.sql (Phase 3 part E): what the web API needs for Settings → My AI helper and Team
-- (02 §19.5 ai.disconnect, aiWork.release, aiWork.releaseFor, team.change approve_ai_app; 05 §6.7.1–6.7.2).
--
-- No new table: ai_connections, presence, refresh_tokens, work_sessions and leases exist since 0001/0002.
-- The api role (tivor_api) gets only the columns each action changes:
--   * ai.disconnect revokes the person's refresh tokens (hashes only; the api never reads token_hash) and ends
--     their open work sessions for that AI; their live leases go back to the queue.
--   * aiWork.release / aiWork.releaseFor end a live lease (row-level security on leases still applies: only
--     leases on clients the person can see).
--   * team.change approve_ai_app approves a pending AI app registration (02 §7.3).

GRANT SELECT (user_id, client_id, issued_at, last_used_at, expires_at, revoked_at) ON refresh_tokens TO tivor_api;
GRANT UPDATE (revoked_at) ON refresh_tokens TO tivor_api;

GRANT UPDATE (expires_at) ON work_sessions TO tivor_api;

GRANT UPDATE (ended_at, end_reason) ON leases TO tivor_api;

GRANT UPDATE (vendor, status, approved_by, approved_at) ON oauth_clients TO tivor_api;
