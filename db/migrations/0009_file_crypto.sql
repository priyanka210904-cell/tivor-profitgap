-- Phase 2 part C: encrypted file storage and the upload path (02 §5.2, §6, §19.5/§19.6; CLAUDE.md S2, S3, item 29, 32).

-- Crypto-shred record (02 §5.2 "the deletion record says when shredding becomes complete"). Holds no key material:
-- the wrapped key row in client_keys is deleted; this row only remembers that it was, so a read fails with a plain
-- "this client's key was destroyed" and no new key is ever made for that client.
CREATE TABLE client_key_shreds (
  client_id      uuid PRIMARY KEY REFERENCES clients(id),
  kms_key_arn    text NOT NULL,
  key_version    int NOT NULL,
  shredded_at    timestamptz NOT NULL DEFAULT now(),
  shredded_by    uuid REFERENCES users(id),
  complete_after timestamptz NOT NULL                    -- backups holding the wrapped key expire (item 32: 35 days)
);

-- One upload in progress (uploads.create -> parts -> uploads.complete). Parts are kept encrypted with the
-- client key in the inbox prefix until complete; nothing plain is written to disk.
CREATE TABLE uploads (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id           uuid NOT NULL REFERENCES jobs(id),
  client_id        uuid NOT NULL REFERENCES clients(id),
  created_by       uuid NOT NULL REFERENCES users(id),
  via              text NOT NULL CHECK (via IN ('web','upload_link')),
  upload_link_id   uuid REFERENCES upload_links(id),
  name_enc         bytea NOT NULL,                       -- encrypted with the client key (uploads:name_enc:<id>)
  size_bytes       bigint NOT NULL CHECK (size_bytes >= 0),
  sha256           bytea NOT NULL,
  part_size        bigint NOT NULL,
  parts_expected   int NOT NULL,
  parts_received   int[] NOT NULL DEFAULT '{}',
  expires_at       timestamptz NOT NULL,                 -- 15 min for the part URLs (02 §6)
  file_id          uuid REFERENCES files(id),            -- set by complete
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX uploads_job ON uploads (job_id);

-- The upload link page opens only after the person's 6-digit code (item 29).
ALTER TABLE upload_links ADD COLUMN opened_at timestamptz;

ALTER TABLE uploads ENABLE ROW LEVEL SECURITY;
CREATE POLICY uploads_member ON uploads USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
ALTER TABLE client_key_shreds ENABLE ROW LEVEL SECURITY;
CREATE POLICY client_key_shreds_member ON client_key_shreds USING (can_see_client(client_id))
  WITH CHECK (can_see_client(client_id));

GRANT SELECT, INSERT, UPDATE ON uploads TO tivor_api, tivor_worker;
GRANT SELECT, INSERT ON client_key_shreds TO tivor_api, tivor_worker;
