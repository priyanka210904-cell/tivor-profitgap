-- 0041: row-level security on panel_tokens (02 §5.3-§5.4: "Row-level security ... repeat for every table with
-- client_id"; the only exemption, by name, is audit_events; CI test tests/security/rls). 0036 made the table without it.
-- The same rule as every client table (view_links, 0021): a row is visible to whoever may see its client. A team
-- token (scope 'team', no client) is visible only to the person it was issued to.
-- Who is affected (as 0006): the local owner login is a superuser and bypasses row-level security, so the MCP server
-- issuing tokens and the API checking them through pg.db.connect are unchanged; in staging and production those
-- paths connect as the owner with BYPASSRLS (the caveat recorded in 0006 and 0035), and any other role reading the
-- table (tivor_api through rls_connection, tivor_mcp) sees only the rows of clients it may see.

ALTER TABLE panel_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE panel_tokens FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS panel_tokens_client ON panel_tokens;
CREATE POLICY panel_tokens_client ON panel_tokens
  USING (CASE WHEN client_id IS NULL THEN user_id = app_user() ELSE can_see_client(client_id) END)
  WITH CHECK (CASE WHEN client_id IS NULL THEN user_id = app_user() ELSE can_see_client(client_id) END);
