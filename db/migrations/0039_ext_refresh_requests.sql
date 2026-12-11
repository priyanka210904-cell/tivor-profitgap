-- 0039_ext_refresh_requests.sql (written as 0031, then 0035; renumbered again 2026-12-02 at the merge into dev, README rule 5): the doors to outside data (change request 2026-11-22 B1-B4; add-on C-10 §5, §7), and the Excel twin of the before-and-after report (A-10, at the end):
-- asking an outside source again (action ext.refresh) and recording a public figure from a downloaded file for one
-- client (action ext.register, IRS SOI and RBI). Code: packages/py/pg/ext/actions.py, references.py,
-- services/api/routes/ext.py, services/mcp/tools/ext_sources.py; the orchestrator loop does the fetch.
--
-- The web and chat roles only read the store (0034). A person's "refresh" is a request row; the orchestrator, which
-- runs the read-only adapter, fetches it on its next pass, alongside the scheduled refresh, and writes the outcome.
-- So the API never calls out to a publisher and never writes a fetch or an observation itself.
-- The owner's approval of a source is made in the registry (C7 #31) and recorded by the engine, so the web and chat
-- roles get no write on ext_source.
--
-- Branch note: numbered on branch quaterly-comparison after dev's 0029, 0030 and 0032 (with 0033 and 0034); if the
-- integration branch has moved past them by the merge, it moves again (README rule 5).

CREATE TABLE ext_refresh_requests (                         -- public series: no client_id, no client data
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id     text NOT NULL REFERENCES ext_source,
  requested_by  uuid NOT NULL REFERENCES users(id),
  requested_at  timestamptz NOT NULL DEFAULT now(),
  done_at       timestamptz,
  outcome       text CHECK (outcome IN ('changed', 'unchanged', 'failed')),
  fetch_id      bigint REFERENCES ext_fetch,
  note          text,
  CHECK ((done_at IS NULL) = (outcome IS NULL))
);
CREATE UNIQUE INDEX ext_refresh_requests_one_open ON ext_refresh_requests (source_id) WHERE done_at IS NULL;

GRANT SELECT, INSERT ON ext_refresh_requests TO tivor_api, tivor_mcp;

-- A public figure from a downloaded file (ext.register): which registry source it came from, which client figure it
-- gives context to, and where in the file code read it (both engines agreed on that place). Rows the person adds
-- through the web or chat stay under the client's row-level security (0034 policy: can_see_client).
ALTER TABLE ext_client_reference
  ADD COLUMN source_id     text REFERENCES ext_source,
  ADD COLUMN client_metric text,
  ADD COLUMN locator       jsonb;
GRANT INSERT ON ext_client_reference TO tivor_api, tivor_mcp;

-- H-11 at sign-off: when the engine last asked each source again for a job waiting for its reviewer (in_review), so
-- the look list shows a revision before approval and the engine does not ask on every pass.
ALTER TABLE ext_comparison ADD COLUMN rechecked_at timestamptz;

-- The Excel twin of the before-and-after report (add-on D-14 §4; change request A-10): stored next to the PDF, read
-- back with both reading engines before it is kept (pg/rediagnosis/report_xlsx.py). Reports made before this have none.
ALTER TABLE before_after_reports
  ADD COLUMN xlsx_r2_key text,
  ADD COLUMN xlsx_sha256 bytea,
  ADD CONSTRAINT before_after_reports_xlsx_pair CHECK ((xlsx_r2_key IS NULL) = (xlsx_sha256 IS NULL));
