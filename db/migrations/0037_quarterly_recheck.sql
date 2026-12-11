-- 0037_quarterly_recheck.sql: quarterly re-check, slice 0 (change request "Quarterly tracking and industry comparison",
-- 2026-11-22; add-on F-11 §6 without the cap_ prefix; 11 §7.8, §9.3). Code: packages/py/pg/rediagnosis/
-- (compare.py, compare_sql.py: the comparison on both engines; schedule.py: the quarterly due dates).
--
-- 1. jobs.recheck_of_job_id: the link from this quarter's job to the job it re-checks (11 §7.8 and §9.3 name it; no
--    migration had added it when this was written; 0033 now does). Nullable: a first job re-checks nothing. Never the job itself.
-- 2. rediag_plans: one quarterly plan per client and baseline job (F-11 §6), plus what the daily pass needs to act
--    once: the assignee's time zone, when the heads-up went out, nudges sent, the prepared drafts, lapsed_at.
-- 3. rediag_diffs: one compared figure per row (F-11 §6), with what the add-on draft lacks:
--    - efm_sha256_before / efm_sha256_after: the fingerprints of both locked models (check H-6);
--    - view (quarter on quarter, month, same quarter last year: H-12) and the periods in the unique key, so a metric
--      can have more than one row (F-11's UNIQUE (job_id, metric_id) allowed one);
--    - change_dec, change_kind (H-7: absolute, points, difference) and pct_change with pct_note (new, changed sign,
--      negative base: no percentage);
--    - the locked display strings (H-8, H-10) and the basis of each side (H-1), so the row can be checked again.
--    Written by code only, after both engines agreed (H-5): engines_equal must be true.
-- 4. rediag_restatements: a period present in both locked sets with different values (H-3). Both values and both
--    sources are kept; a person confirms; the earlier value is never replaced.
-- Written by code (the engine); the api and chat only read them.

-- (1. is already done by 0033_jobs_recheck_of.sql on dev: same column, its not-self check and its index. Not repeated.)

CREATE TABLE rediag_plans (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id         uuid NOT NULL REFERENCES clients(id),
  baseline_job_id   uuid NOT NULL REFERENCES jobs(id),       -- the latest delivered job
  cadence_months    int NOT NULL DEFAULT 3 CHECK (cadence_months BETWEEN 1 AND 12),
  next_due          date NOT NULL,                           -- computed by code in the assignee's time zone
  state             text NOT NULL CHECK (state IN ('scheduled','due','waiting_files','running','lapsed','paused')),
  assignee_tz       text NOT NULL,                           -- the job owner's IANA zone (users.working_hours.tz)
  followup_id       uuid REFERENCES followups(id),           -- the recheck_data follow-up (rule fu_rediagnosis_quarter)
  recheck_job_id    uuid REFERENCES jobs(id),                -- the re-check job, once a person started it
  due_notified_at   timestamptz,                             -- heads-up sent and the draft prepared
  nudges_sent       smallint NOT NULL DEFAULT 0 CHECK (nudges_sent >= 0),
  prepared_enc      bytea,                                   -- JSON: New job draft, records list (year to date), email draft
  lapsed_at         timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (client_id, baseline_job_id),
  CHECK ((state = 'lapsed') = (lapsed_at IS NOT NULL))
);

CREATE TABLE rediag_diffs (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id             uuid NOT NULL REFERENCES clients(id),
  job_id                uuid NOT NULL REFERENCES jobs(id),   -- the re-check job
  baseline_job_id       uuid NOT NULL REFERENCES jobs(id),   -- the job it re-checks
  efm_sha256_before     bytea NOT NULL,                      -- H-6
  efm_sha256_after      bytea NOT NULL,
  metric_id             text NOT NULL,
  view                  text NOT NULL CHECK (view IN ('quarter','month','year_on_year')),
  period_before         text NOT NULL,
  period_after          text NOT NULL,
  value_before          numeric(38,10),
  value_after           numeric(38,10),
  display_before        text,
  display_after         text,
  tag_before            text CHECK (tag_before IN ('V','D')),   -- history only: a projection (A) is never compared
  tag_after             text CHECK (tag_after IN ('V','D')),
  basis_before          jsonb NOT NULL,                      -- H-1: definition version, grain, currency, scale, ...
  basis_after           jsonb NOT NULL,
  comparable            boolean NOT NULL,
  not_comparable_reason text,
  change_kind           text CHECK (change_kind IN ('change','points','difference')),
  change_dec            numeric(38,10),
  pct_change            numeric(38,10),
  pct_note              text CHECK (pct_note IN ('new','changed_sign','negative_base')),
  direction             text CHECK (direction IN ('improved','worse','same')),
  wording               text,                                -- the fixed word code chose (H-8, H-9)
  engines_equal         boolean NOT NULL CHECK (engines_equal), -- H-5
  rule_version          text NOT NULL,
  created_at            timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, metric_id, view, period_before, period_after),
  CHECK (job_id <> baseline_job_id),
  CHECK (comparable OR (not_comparable_reason IS NOT NULL AND direction IS NULL AND change_dec IS NULL)),
  CHECK (NOT comparable OR (value_before IS NOT NULL AND value_after IS NOT NULL AND change_dec IS NOT NULL)),
  CHECK (pct_change IS NULL OR pct_note IS NULL)
);
CREATE INDEX ON rediag_diffs (job_id);

CREATE TABLE rediag_restatements (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id         uuid NOT NULL REFERENCES clients(id),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  baseline_job_id   uuid NOT NULL REFERENCES jobs(id),
  metric_id         text NOT NULL,
  period            text NOT NULL,
  value_before      numeric(38,10) NOT NULL,                 -- as locked last quarter
  value_after       numeric(38,10) NOT NULL,                 -- as locked now
  source_before     jsonb NOT NULL,                          -- provenance of each side
  source_after      jsonb NOT NULL,
  confirmed_by      uuid REFERENCES users(id),               -- a person confirms (H-3); null = the step waits
  confirmed_at      timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, metric_id, period),
  CHECK (value_before <> value_after),
  CHECK ((confirmed_by IS NULL) = (confirmed_at IS NULL))
);

-- 5. efm_definitions: which written definition each figure of a locked model was computed with (H-1). A model records
--    one fingerprint for the whole registry (built_from.registry), which changes whenever any metric, label or setting
--    changes; comparing that would call every figure "not comparable" after any edit. Code records, per locked
--    version, the fingerprint of each metric's own registry entry and of the category list (labels.yaml), and only
--    while the registry on disk is still the one the model was built with. A version with no rows is compared only
--    when both models were built on the same registry; otherwise "definition changed". Never guessed.
CREATE TABLE efm_definitions (
  efm_version_id    uuid NOT NULL REFERENCES efm_versions(id),
  client_id         uuid NOT NULL REFERENCES clients(id),
  metric_id         text NOT NULL,
  definition_sha    text NOT NULL,                           -- sha256 of the metric's canonical registry entry
  mapping_sha       text NOT NULL,                           -- sha256 of registry/labels.yaml (the category mapping)
  recorded_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (efm_version_id, metric_id)
);
-- 6. The before-and-after report (add-on D-14 §6; Q-D14-1: made automatically when the re-check job is approved).
--    D-14 hangs its rows on out_packs, which no migration has; the report gets its own row here, and its rows are
--    keyed by position (a metric can appear in several views, and an action row names a metric too).
CREATE TABLE before_after_reports (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id         uuid NOT NULL REFERENCES clients(id),
  job_id            uuid NOT NULL REFERENCES jobs(id),
  baseline_job_id   uuid NOT NULL REFERENCES jobs(id),
  efm_sha256_before bytea NOT NULL,
  efm_sha256_after  bytea NOT NULL,
  audience          text NOT NULL DEFAULT 'internal' CHECK (audience IN ('internal','board')),
  html_sha256       bytea NOT NULL,
  html_r2_key       text NOT NULL,
  pdf_r2_key        text,                                    -- null where WeasyPrint is not installed (not the server)
  pdf_sha256        bytea,
  checks            jsonb NOT NULL,                          -- D14-1..D14-6 and the read-back (H-10), each with pass
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (job_id, efm_sha256_after),
  CHECK ((pdf_r2_key IS NULL) = (pdf_sha256 IS NULL))
);
CREATE TABLE before_after_rows (
  report_id             uuid NOT NULL REFERENCES before_after_reports(id),
  client_id             uuid NOT NULL REFERENCES clients(id),
  row_no                int NOT NULL,
  metric_id             text NOT NULL,
  view                  text NOT NULL CHECK (view IN ('quarter','month','year_on_year','action')),
  period_before         text NOT NULL,
  period_after          text NOT NULL,
  comparable            boolean NOT NULL,
  direction             text CHECK (direction IN ('improved','worse','same')),
  not_comparable_reason text,
  action_ref            text,
  projected_display     text,                                -- tag A, printed in italics with "[assumption]"
  measured_display      text,
  PRIMARY KEY (report_id, row_no),
  CHECK (comparable OR (not_comparable_reason IS NOT NULL AND direction IS NULL))
);
ALTER TABLE before_after_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE before_after_reports FORCE ROW LEVEL SECURITY;
CREATE POLICY before_after_reports_client ON before_after_reports
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
ALTER TABLE before_after_rows ENABLE ROW LEVEL SECURITY;
ALTER TABLE before_after_rows FORCE ROW LEVEL SECURITY;
CREATE POLICY before_after_rows_client ON before_after_rows
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
GRANT SELECT ON before_after_reports, before_after_rows TO tivor_api, tivor_mcp;

ALTER TABLE efm_definitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE efm_definitions FORCE ROW LEVEL SECURITY;
CREATE POLICY efm_definitions_client ON efm_definitions
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
GRANT SELECT ON efm_definitions TO tivor_api, tivor_mcp;

ALTER TABLE rediag_plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE rediag_plans FORCE ROW LEVEL SECURITY;
CREATE POLICY rediag_plans_client ON rediag_plans
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
ALTER TABLE rediag_diffs ENABLE ROW LEVEL SECURITY;
ALTER TABLE rediag_diffs FORCE ROW LEVEL SECURITY;
CREATE POLICY rediag_diffs_client ON rediag_diffs
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
ALTER TABLE rediag_restatements ENABLE ROW LEVEL SECURITY;
ALTER TABLE rediag_restatements FORCE ROW LEVEL SECURITY;
CREATE POLICY rediag_restatements_client ON rediag_restatements
  USING (can_see_client(client_id)) WITH CHECK (can_see_client(client_id));
GRANT SELECT ON rediag_plans, rediag_diffs, rediag_restatements TO tivor_api, tivor_mcp;
-- A person confirms a restatement on the job page (rediagnosis.restatementConfirm): only these two columns change.
GRANT UPDATE (confirmed_by, confirmed_at) ON rediag_restatements TO tivor_api, tivor_mcp;   -- web and chat (P -> H)
