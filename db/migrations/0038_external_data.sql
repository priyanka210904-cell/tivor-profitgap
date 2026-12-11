-- 0038_external_data.sql: the external-data store for industry comparison (change request 2026-11-22 Part B, B1, B-2;
-- add-on C-00.3 public tables, C-10 US public benchmarks, C-11 India by file). Code: packages/py/pg/ext/ (store.py,
-- adapters/bls.py, compare.py, india.py). Only what this change needs from C-00: the public series store, the per-client
-- references (India) and the comparison lines. C-00's context items (voice, emails, reviews) are not part of it.
--
-- Rules the tables hold:
--   - outside numbers never mix with client figures: their own tables, their own tag E (CLAUDE.md N11 once the owner
--     approves B-1), never a headline;
--   - every observation names the fetch it came from: source, vintage, licence (on the source), when, checksum (B1);
--   - fetches and observations are append-only: a revised value is a new fetch with a new vintage, never an update;
--   - written by code only (the read-only adapter in the conn service, or a person's file upload for India); never by
--     an AI (W8).

CREATE TABLE ext_source (                                   -- public, no client_id
  source_id           text PRIMARY KEY,                     -- e.g. 'bls.ces.avg_hourly_earnings.retail.sa'
  publisher           text NOT NULL,
  series_title        text NOT NULL,
  series_code         text NOT NULL,                        -- the publisher's own id, e.g. 'CES4200000003'
  licence             text NOT NULL CHECK (length(licence) > 0),
  attribution         text NOT NULL,
  endorsement_notice  text,                                 -- Census: "not endorsed or certified by the Census Bureau"
  terms_url           text NOT NULL,
  unit                text NOT NULL,
  scale               int NOT NULL,
  country             text NOT NULL,
  frequency           text NOT NULL CHECK (frequency IN ('daily','weekly','monthly','quarterly','annual','irregular')),
  seasonal_adjustment text NOT NULL CHECK (seasonal_adjustment IN ('sa','nsa','none')),   -- H-11: fixed per series
  route               text NOT NULL CHECK (route IN ('api','page_twin','file_upload','hub_bundle')),
  status              text NOT NULL CHECK (status IN ('approved','pending','retired')),
  approved_by         uuid REFERENCES users(id),
  approved_at         timestamptz,
  CHECK (status <> 'approved' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL))
);

CREATE TABLE ext_fetch (
  fetch_id      bigserial PRIMARY KEY,
  source_id     text NOT NULL REFERENCES ext_source,
  url           text NOT NULL,                              -- without any key
  retrieved_on  date NOT NULL,
  retrieved_at  timestamptz NOT NULL DEFAULT now(),
  route         text NOT NULL CHECK (route IN ('api','page_twin','file_upload','hub_bundle')),
  raw_sha256    bytea NOT NULL,                             -- checksum of the bytes as received (B1, H-11)
  raw_r2_key    text NOT NULL,                              -- the bytes themselves, so the checksum can be re-checked
  vintage       text NOT NULL CHECK (length(vintage) > 0),  -- "data through 2026-09" as the publisher released it
  twin_fetch_id bigint REFERENCES ext_fetch
);

CREATE TABLE ext_obs (
  source_id     text NOT NULL REFERENCES ext_source,
  period        text NOT NULL,                              -- '2026-09', '2026-Q3' (the publisher's months/quarters)
  value_printed text,
  value_dec     numeric(38,10),
  flag          text,                                       -- suppressed / not published: kept, never shown as zero
  fetch_id      bigint NOT NULL REFERENCES ext_fetch,
  PRIMARY KEY (source_id, period, fetch_id),
  CHECK ((value_dec IS NOT NULL AND flag IS NULL) OR (value_dec IS NULL AND flag IS NOT NULL))
);

-- India (C-11): a figure a person downloaded from RBI and uploaded; licence scope this client only; one route.
CREATE TABLE ext_client_reference (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id         uuid NOT NULL REFERENCES clients(id),
  file_id           uuid REFERENCES files(id),
  label             text NOT NULL,
  publisher         text NOT NULL,
  licence_note_enc  bytea NOT NULL,
  licence_scope     text NOT NULL DEFAULT 'this_client_only' CHECK (licence_scope = 'this_client_only'),
  period            text NOT NULL,
  value_printed     text NOT NULL,
  value_dec         numeric(38,6) NOT NULL,
  unit              text NOT NULL,
  raw_sha256        bytea NOT NULL,
  downloaded_on     date NOT NULL,
  recorded_by       uuid NOT NULL REFERENCES users(id),
  recorded_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (client_id, label, period)
);

-- Which industry (and place) a client is compared with: confirmed by a person, never guessed (C-10).
CREATE TABLE ext_naics_map (
  client_id     uuid NOT NULL REFERENCES clients(id),
  naics_code    text NOT NULL,
  place         text,
  basis         text NOT NULL,
  confirmed_by  uuid NOT NULL REFERENCES users(id),
  confirmed_at  timestamptz NOT NULL,
  PRIMARY KEY (client_id, naics_code)
);

-- One comparison line per client figure and job (B3): written by code from fixed templates; context, never a target.
CREATE TABLE ext_comparison (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id             uuid NOT NULL REFERENCES clients(id),
  job_id                uuid NOT NULL REFERENCES jobs(id),
  pairing_id            text NOT NULL,                      -- registry benchmarks.yaml pairing
  client_metric         text NOT NULL,
  client_period_before  text NOT NULL,
  client_period_after   text NOT NULL,
  source_id             text REFERENCES ext_source,
  reference_id          uuid REFERENCES ext_client_reference,
  fetch_id              bigint REFERENCES ext_fetch,
  vintage               text NOT NULL,
  months                text[] NOT NULL,                    -- H-11: the months both sides cover
  client_pct            numeric(38,10),
  outside_pct           numeric(38,10),
  engines_equal         boolean NOT NULL CHECK (engines_equal),
  line_template         text NOT NULL,
  rendered_line_enc     bytea NOT NULL,
  comparable            boolean NOT NULL,
  not_comparable_reason text,
  revised_at_signoff    boolean NOT NULL DEFAULT false,     -- H-11: the source changed the value since it was fetched
  computed_at           timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, pairing_id),
  CHECK ((source_id IS NULL) <> (reference_id IS NULL)),
  CHECK (comparable OR not_comparable_reason IS NOT NULL)
);

ALTER TABLE ext_client_reference ENABLE ROW LEVEL SECURITY;
ALTER TABLE ext_client_reference FORCE ROW LEVEL SECURITY;
CREATE POLICY ext_client_reference_client ON ext_client_reference
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
ALTER TABLE ext_naics_map ENABLE ROW LEVEL SECURITY;
ALTER TABLE ext_naics_map FORCE ROW LEVEL SECURITY;
CREATE POLICY ext_naics_map_client ON ext_naics_map
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
ALTER TABLE ext_comparison ENABLE ROW LEVEL SECURITY;
ALTER TABLE ext_comparison FORCE ROW LEVEL SECURITY;
CREATE POLICY ext_comparison_client ON ext_comparison
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));

-- Public tables: everyone reads; nothing outside code adds or changes them.
GRANT SELECT ON ext_source, ext_fetch, ext_obs TO tivor_api, tivor_mcp;
GRANT SELECT ON ext_client_reference, ext_naics_map, ext_comparison TO tivor_api, tivor_mcp;
REVOKE UPDATE, DELETE ON ext_fetch, ext_obs FROM PUBLIC;
