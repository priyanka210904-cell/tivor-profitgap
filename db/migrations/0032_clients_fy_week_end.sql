-- 0032: clients.fy_week_end (owner 2026-11-26, "go with option 1"): a 52/53-week fiscal year. When set, each fiscal
-- year ends on that weekday nearest the last day of its last month (Crown Crafts: the Sunday nearest 31 March) and
-- starts the day after the year before ends; NULL (every existing client) keeps month-end years. Period ids do not
-- change. Code: pg.core.periods (Calendar.fy_week_end, year_bounds, quarter_bounds); the freeze writes it into
-- job.json only when set. Additive only; no earlier file is edited (README rule).
ALTER TABLE clients ADD COLUMN fy_week_end text
  CHECK (fy_week_end IN ('monday','tuesday','wednesday','thursday','friday','saturday','sunday'));
