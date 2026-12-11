# `pg`: the shared Python code, by step

Import root: `packages/py` (so `import pg.core.money`). Services (`services/api`, `services/mcp`, `services/orchestrator`)
call into these packages; the packages never import a service.

**Status** says what a package holds today:
- **built**: working code with tests.
- **placeholder**: only its docstring so far. The folder is kept because `02-ARCHITECTURE.md` §4 names it.
- **stand-in**: placeholder code, to be replaced. Stand-ins all live in `standins/`.

## Shared

| Package | What | Status |
|---|---|---|
| `core/` | Money (the only parser) and number formatting, dates, periods, locators, flags, settings, errors, logging | built |
| `db/` | Postgres connection, migration runner, one query module per area | built |
| `crypto/` | Per-client keys and file encryption (fake KMS in local development) | built |
| `auth/` | Sign-in: password, 6-digit app code, browser sessions | built |
| `audit/` | The append-only, hash-chained audit log | built |
| `storage/` | Object storage (local files now, R2 in production) | built |
| `schemas/` | Loads the JSON Schemas in `schemas/` | built |
| `pipeline/` | Developer tool: runs one job from step 4 to Prepare in order and records each step (`python app.py pipeline`) | built |

## The steps, in order

| Step | Package | What | Status |
|---|---|---|---|
| 0 | `checklist/` | The client checklist (two versions of each record) | placeholder |
| 1 | `intake/` | Identify every file: type, period, currency, units | placeholder (fingerprint stand-in in `standins/`) |
| 2 | `scope/` | Restate the problem, choose the areas | built |
| 3 | `recipes/` | Reading recipes: the layout of a file as JSON. Saved templates are in `recipes/templates/` | built |
| 4 | `parsers/` | Reader A: engine A per format (`csv_a`, `xlsx_a`, `pdf_a`, `docx_a`) + `reading.py` (runs both readers) | built |
| 4 | `parsers_b/` | Reader B: an independent engine per format (`csv_b`, `xlsx_b`, `pdf_b`, `docx_b`) | built |
| 5 | `checks/` | The extraction gate: layers a, b, d and `extraction_gate.py` | built |
| 5 | `compare/` | Reader A vs reader B, PDF vs Excel twin (today inside `checks/layer_b.py`) | placeholder |
| 6 | `freeze/` | Lock the proved records (Parquet) and their fingerprint; `handoff.py` takes step 5's output | built |
| 7 | `labels/` | Label transactions: saved rules first, then a vote for unknown names | built |
| 8 | `compute/` | Formula grammar, metric registry, engine inputs, invoice-to-payment matching | built |
| 8 | `compute_py/`, `compute_sql/` | The two independent engines (Python Decimal, DuckDB SQL); they must agree exactly | built |
| 8 | `xtests/` | Cross-metric tests on the agreed output | built |
| 8 | `efm/` | The locked financial model every output reads from | built |
| 8 | `verify/` | `pg_verify`: read-only queries on the SQL path | built |
| 9 | `questions/` | Questions only a person can answer, with both outcomes computed | placeholder (logic in `db/questions.py`) |
| 10 | `analysis/` | The gate before analysis (`input_gate/`) and the Prepare phase (`prepare.py`) | built |
| 11 | `attack/` | Red team | placeholder |
| 12 | `render/` | Fill placeholders from the model; dashboard data, Word, PDF | placeholder |
| 13 | `final_checks/` | Every number from the model, no typed numbers | placeholder |
| 15 | `publish/` | Publish the dashboard, export the playbook | placeholder |

## Stand-ins (`standins/`)

This is placeholder code that the job engine (`services/orchestrator`, `services/mcp`) still calls. It stays in one place
until the real module replaces it. **Nothing new should import from `standins/`.** The table in
`standins/__init__.py` lists each stand-in with what replaces it. When a replacement exists:
1. Point the caller (usually `services/orchestrator/hooks.py`) at it.
2. Delete the stand-in and its test (`development-and-testing/tests/standins/`).

## Rules for this folder

- **Money:** money is parsed only in `core/money.py` and formatted only in `core/format.py`. Never use `float` for
  money; a non-money float (page geometry) carries `# float-ok: <reason>` on its line.
- **Imports:** every import of our own code must resolve, which `development-and-testing/tests/structure/test_imports.py` checks. Move a
  module with `git mv` and update its importers in the same commit.
