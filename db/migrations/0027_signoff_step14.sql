-- 0027_signoff_step14.sql: step 14 "Sign-off" (04 step 14 and §16; 02 §7.4; 05 §6.6, §8). Code:
-- packages/py/pg/signoff/ (the list, the recommendation, the approval checks), services/orchestrator/signoff_step.py
-- (the step), services/api/routes/jobs.py (signoff.view / signoff.approve / signoff.sendBack).
--
-- 1. signoff_lists: the "Things to look at before you approve" list, built by code (the engine) from the job's records,
--    stored with its hash. 0001 has only the hash (approvals.look_list_sha256, signoff_links.look_list_sha256) and no
--    place for the list itself, so the page, chat and the gate could not show or compare the same list. A new row whenever
--    the list differs from the job's newest one; the newest row for the job's current EFM hash is the list the page shows.
-- 2. approvals gains the two values 04 §16 / 05 §6.6 ask the approval to carry that 0001 did not name:
--    `ticked` (the one tick box "I have looked at the things above") and `reason_against_recommendation_enc`
--    (04 §16 calls it approvals.reason_against_recommendation; client words, so encrypted like note_enc).
--    Additive columns only; the 02 §7.4 signed fields are unchanged.

CREATE TABLE signoff_lists (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  efm_sha256        bytea NOT NULL,                        -- the locked numbers the list was built on
  look_list_sha256  bytea NOT NULL,                        -- sha256 of the canonical JSON in list_enc
  list_enc          bytea NOT NULL,                        -- canonical JSON: groups, items, per-item and job recommendation
  recommendation    text NOT NULL CHECK (recommendation IN ('approve','send_back')),
  back_to_step      smallint CHECK (back_to_step IN (5, 10, 12)),
  created_at        timestamptz NOT NULL DEFAULT now(),
  CHECK (recommendation <> 'send_back' OR back_to_step IS NOT NULL)
);
CREATE INDEX ON signoff_lists (job_id, created_at DESC);

ALTER TABLE signoff_lists ENABLE ROW LEVEL SECURITY;
ALTER TABLE signoff_lists FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS signoff_lists_client ON signoff_lists;
CREATE POLICY signoff_lists_client ON signoff_lists
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
-- Written by code (the engine); the api and chat only read it.
GRANT SELECT ON signoff_lists TO tivor_api, tivor_mcp;

ALTER TABLE approvals ADD COLUMN ticked boolean;
ALTER TABLE approvals ADD COLUMN reason_against_recommendation_enc bytea;
