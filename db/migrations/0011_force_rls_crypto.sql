-- Part C follow-up: 0006 (RLS grants) runs before 0009 on a fresh database, so the two tables made in 0009 need
-- FORCE ROW LEVEL SECURITY here (0009 is applied and never edited).
ALTER TABLE uploads FORCE ROW LEVEL SECURITY;
ALTER TABLE client_key_shreds FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'uploads') THEN
    CREATE POLICY uploads_client ON uploads USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'client_key_shreds') THEN
    CREATE POLICY client_key_shreds_client ON client_key_shreds USING (can_see_client(client_id))
      WITH CHECK (can_see_client(client_id));
  END IF;
END $$;
