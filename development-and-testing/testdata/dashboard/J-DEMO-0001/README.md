# Dashboard fixture: locked financial model for J-DEMO-0001 (synthetic)

The data to build and test the dashboard against, until the dashboard API exists. Made-up client, US dollars, FY2022 to FY2023 plus quarters and `ALL`. No real client data (CLAUDE.md S6).

| File | What it is |
|---|---|
| `efm.json` | The locked financial model from step 8, copied byte for byte. 93 metrics × 11 periods = 1,023 figures, 31 tables, 41 cross-checks |
| `data.json` | The same figures as dashboard figure objects `{id, period, amount, currency, display, displayShort, tag, status, prov}` (§9.2 item 89), plus metric definitions, tables with display strings, caveats and cross-checks |
| `manifest.json` | Fingerprints: `efm_sha256`, code commit, registry, fact store, engines' agreed payload |

## How it was made

1. `python app.py sample` on a clean checkout of commit `30d2e1d` (steps 6, 7 and 8 on `development-and-testing/testdata/sample78`). Step 8 passed: the Python and DuckDB engines were byte-equal, every blocking cross-check passed, the separate check matched.
2. `python development-and-testing/scripts/make_dashboard_fixture.py <that efm.json> development-and-testing/testdata/dashboard/J-DEMO-0001`. The script refuses a model whose step-8 gate did not pass or whose fingerprint differs. Every `display` string comes from `pg.core.format` with the format id in `registry/metrics.yaml`; nothing is typed by hand.

## What the figures say

| Status | Tag | Figures |
|---|---|---|
| `single_source` | V | 306 |
| `derived` | D | 219 |
| `assumption` | A | 27 |
| `not_measurable` | none | 471 (amount `null`, display "Not measurable", with the reason) |

Every figure here is "Checked: one source": the sample has one version of each record, so none is "Fully checked". Many figures are not measurable because the sample has no balance sheet, trial balance or payroll register; the dashboard must show those as "Not measurable", never as 0.

Two cross-checks are open questions for a person, not failures: X-06 (interest against debt, both years) and X-17 (two receipts to review).

## Using it

- Read `data.json` in the dashboard app instead of the mock `/api/jobs/{id}/figures` route. Print `display` / `displayShort`; never format `amount` in the browser.
- Table rows keep `amount` strings and add `<column>_display` and `share_display`; columns that are not money are left as they are.
- This is a fixture, not the `dashboard.data.v1` schema, which is still to be written (dashboard plan, phase 1).

## Rebuilding

Run both steps above again. The figures are deterministic; `efm_sha256` changes only when the code commit, registry or inputs change. `development-and-testing/tests/render/test_dashboard_fixture.py` checks the files still agree with each other and with the formatter.
