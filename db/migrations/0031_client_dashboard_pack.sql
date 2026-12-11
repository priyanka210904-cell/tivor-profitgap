-- The client's confirmed dashboard style (09 §4.5 step 3; CLAUDE.md §9.2 item 115). Chosen at client creation from
-- a code suggestion; a job copies it into dashboard_specs.industry_pack_id when step 12b runs.
ALTER TABLE clients ADD COLUMN dashboard_pack text NOT NULL DEFAULT 'generic'
  CHECK (dashboard_pack IN ('agro_exports','textiles','manufacturing','wholesale','restaurants','retail_ecom',
                            'hospitality','healthcare','services','construction','logistics','saas','generic'));
-- Existing clients: the same suggestion code makes with no sub-industry text (a group given as a pack id keeps it).
UPDATE clients SET dashboard_pack = industry_group
 WHERE industry_group IN ('agro_exports','textiles','manufacturing','wholesale','restaurants','retail_ecom',
                          'hospitality','healthcare','services','construction','logistics','saas');
