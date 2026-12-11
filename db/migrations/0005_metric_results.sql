-- 0005: Task 2 metric results (packages/py/pg/analysis/financial_metrics.py). Results calculated from one
-- exact locked model version that the analysis input gate admitted. They live beside the model, never in it:
-- nothing here changes efm_versions or the model file. Append-only (DELETE allowed for retention).

CREATE TABLE metric_runs (                              -- one calculation run over one admitted model version
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id              uuid NOT NULL REFERENCES jobs(id),
  client_id           uuid NOT NULL REFERENCES clients(id),
  efm_version_id      uuid NOT NULL REFERENCES efm_versions(id),
  efm_version         int NOT NULL,
  efm_sha256          bytea NOT NULL,                   -- fingerprint of the exact model read
  gate_result_id      uuid NOT NULL REFERENCES gate_results(id),   -- the G10-input PASS this run relied on
  registry_sha        text NOT NULL,                    -- the model's metric registry
  definitions_source  text NOT NULL CHECK (definitions_source IN ('registry','draft')),
  definitions_sha256  bytea NOT NULL,                   -- the metric definitions used (formulas, versions, rules)
  request_sha256      bytea NOT NULL,                   -- the metrics and periods asked for
  engine_version      text NOT NULL,
  result_sha256       bytea NOT NULL,                   -- canonical hash of every result row (no ids, no times)
  actor_kind          actor_t NOT NULL,
  user_id             uuid REFERENCES users(id),
  calculated_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (efm_version_id, definitions_sha256, engine_version, request_sha256)    -- same inputs -> one run
);

CREATE TABLE metric_results (                           -- one row per metric and period
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id              uuid NOT NULL REFERENCES metric_runs(id),
  ordinal             int NOT NULL,
  period              text NOT NULL,                    -- CLAUDE.md §9.3 id, e.g. FY24-25 / FY2025
  metric_id           text NOT NULL,
  display_name        text NOT NULL,
  formula             text,
  formula_version     text,                             -- e.g. revenue_growth_pct@1
  inputs              jsonb NOT NULL,                   -- [{ref, metric_id, period, value, type, unit, currency, status, tag, provenance, depends_on}]
  value               numeric,                          -- exact; NULL unless calculation_status = 'calculated'
  value_text          text,                             -- the same value as a decimal string
  display_text        text,                             -- pg.core.format of value (display rounding only)
  unit                text NOT NULL,                    -- pct | ratio | money | count | per_unit | table | unknown
  currency            char(3),
  scale               smallint,
  rounding            text,
  calculation_status  text NOT NULL CHECK (calculation_status IN
                        ('calculated','missing','invalid','unavailable','not_applicable','mismatch')),
  figure_status       text NOT NULL,                    -- 04 §7.3 status of the figure (not_measurable unless calculated)
  tag                 text CHECK (tag IN ('V','D','A')),
  reason_code         text NOT NULL,
  explanation         text NOT NULL,
  review_flags        text[] NOT NULL DEFAULT '{}',
  calculated_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (run_id, ordinal),
  CHECK ((calculation_status = 'calculated') = (value IS NOT NULL)),
  CHECK ((value IS NULL) = (value_text IS NULL))
);
CREATE INDEX metric_results_run ON metric_results (run_id);

CREATE TRIGGER metric_runs_no_update    BEFORE UPDATE ON metric_runs    FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER metric_results_no_update BEFORE UPDATE ON metric_results FOR EACH ROW EXECUTE FUNCTION forbid_change();
