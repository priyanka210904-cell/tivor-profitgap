# Tivor

Tivor turns a client's financial files into a verified dashboard and a turnaround playbook.
The full spec is in `build/` (start with `build/00a-PLATFORM-OVERVIEW.md`). Rules for Claude Code are in `CLAUDE.md`.

This is the **base**: everything starts and runs locally, and most API endpoints return **mock data** so each developer can build their part without waiting for the others.

## Setup

Full step-by-step guide, with troubleshooting: **[documentation/guides/SETUP.md](documentation/guides/SETUP.md)**. In short:

```bash
python -m venv .venv && .venv\Scripts\activate     # Mac/Linux: source .venv/bin/activate
python app.py setup                                 # Python and front-end libraries
python app.py init-env                              # .env with its secrets and key files
python app.py db && python app.py migrate && python app.py seed
python app.py                                       # API :8000/docs, console :5173, dashboard :5174
```

## Run the MCP server and the job engine locally

The MCP server (`services/mcp/`) is what Claude and ChatGPT connect to; the job engine (`services/orchestrator/`)
walks jobs through the steps and posts their AI work. **Team setup in about 10 minutes: `ops/runbooks/mcp-connect.md`.**

```bash
python app.py mcp             # MCP server on http://127.0.0.1:8001/mcp (no --reload on Windows)
python app.py orchestrator    # job engine loop (every 15 s and on job changes)
python app.py steps           # where the demo job stands (steps not built yet say so; nothing passes by default)
python app.py worker-setup --dir C:\Projects\Altiq\worker --role analyst   # Claude Code work folder + connect command
python app.py demo-job        # a synthetic running job; the engine posts its scope work
python app.py presence        # dev stand-in for "I'm at my desk" (in chat: pg_checkin_prepare)
python app.py scripted --fixtures development-and-testing/tests/fixtures/replay/demo   # do queued AI work from recorded answers, no AI
python app.py contract-lock   # after ADDING MCP tools or fields (the contract is add-only)
```

Every request needs a sign-in token (03 §4); locally a **dev token** signed with `DEV_JWT_SECRET` (`python app.py token`).
Changes a person must make (confirm the scope, a reading plan, answers, escalation decisions, "I'm here") are prepared
by the AI and confirmed by the person in Claude Code's confirm form; the AI can never confirm. Sign-off happens only on
the web page with password + code (`pg_signoff_start` gives the link). Tests: `python app.py test` (needs the database:
`python app.py db`). What is built and what is waiting for other owners: `build/PROGRESS.md` (KM-01 to KM-18).

> **Windows with Avast:** Avast's Web Shield rewrites some local HTTP replies, and Node clients such as Claude Code then fail with "Invalid character in chunk size". In Avast: Menu → Settings → General → Exceptions → Add exception → Website/Domain → `http://127.0.0.1/*` (Avast rejects `localhost` and port numbers). Then connect Claude Code to `http://127.0.0.1:8001/mcp`.
>
> **Old server still answering?** On Windows an old `--reload` server can keep port 8001 after its window closes, and it silently answers instead of the new one. If tools are missing, stop every old uvicorn/python process and start again.

## See a job go from step 4 to Prepare (developers)

One command runs a job through the real steps, in order, on synthetic files, and saves what each step did:

```
python app.py migrate                  # once: step 10 records the job in Postgres
python app.py pipeline sample us       # the US sample (development-and-testing/testdata/sample78): steps 4, 5, 6, 7, 8, 10 + Prepare
python app.py pipeline files a.csv b.csv
python app.py pipeline list            # earlier runs
python app.py pipeline rerun <run id> labels
python app.py pipeline review <run id> # act as the reviewer when step 10 waits for one
```

To see it in the console, start `python app.py dev` and open **http://localhost:5173/dev/pipeline**. Each step shows its status in words, the checks of its gate, the data at that point (tables), every file it wrote (click to open), and every **stand-in** it used. Stand-ins are code doing the work an AI session or a person does in a real job (the step-5 tester, the step-7 label votes, the step-8 tester); each is labelled on the page. Runs are saved under `data/pipeline/` (not committed).

| Step | Code | Pipeline wrapper |
|---|---|---|
| 4 Two independent readers | `pg.parsers.reading` | `pg/pipeline/steps/read.py` |
| 5 Prove the reading | `pg.checks.extraction_gate` | `pg/pipeline/steps/gate.py` |
| 6 Lock the data | `pg.freeze.step6` (hand-over: `pg.freeze.handoff`) | `pg/pipeline/steps/freeze.py` |
| 7 Label transactions | `pg.labels.step7` | `pg/pipeline/steps/labels.py` |
| 8 Compute twice | `pg.efm.step8` | `pg/pipeline/steps/compute.py` |
| 10 Checks before analysis + Prepare | `pg.analysis.input_gate`, `pg.analysis.prepare` | `pg/pipeline/steps/prepare.py` |

The API is `services/api/routes/pipeline.py` (`/api/pipeline/...`). The older mock console and reader test lab moved to `/dev/demo` (`apps/web/src/dev/`, API `services/api/demo/`, paths `/api/demo/...`).

## Where things live

Three places, one rule each (full map and old -> new paths: [documentation/PATHS.md](documentation/PATHS.md)):
**production code** stays at the root, **development-only material** is under `development-and-testing/`, **documentation** is under
`documentation/`. Infrastructure and configuration stay at the root or in their own folders.

```
apps/  services/  packages/  db/  registry/  schemas/  prompts/     production (what the server runs)
development-and-testing/            tests/ testdata/ scripts/ tools/ prototypes/ design/ test-results/
documentation/  architecture/ guides/ reference/
infra/  ops/  .github/  .devcontainer/  app.py  Makefile  requirements*.txt  pyproject.toml  …   infrastructure, config
build/          the spec pack (with CLAUDE.md) and reports         private-files/   not touched
```

**How a job runs:** [documentation/architecture/HOW-A-JOB-RUNS.md](documentation/architecture/HOW-A-JOB-RUNS.md) (the engine, each step's code and status, the developer tools).

**Production**

| Folder | What | Owner |
|---|---|---|
| `services/api/` | Backend web server (FastAPI). `routes/` = the product API, `demo/` = the mock demo API (`/api/demo`, local only), `mock.py` = the mock data | Dev 2 |
| `services/mcp/` | MCP server that Claude and ChatGPT connect to. `main.py` = server, `tools/` = one file per tool group | Dev 4 |
| `services/orchestrator/` | The job engine: `engine.py` runs the steps in `steps_registry.py`; `hooks.py` = where other owners' code plugs in; `standins/` = stand-in steps 4-5 | Dev 4 |
| `packages/py/pg/` | The shared Python code, one package per step. **Map: [`packages/py/pg/README.md`](packages/py/pg/README.md)** | per step |
| `apps/web/`, `apps/dashboard/` | Console and dashboard (Vite + TypeScript). Developer pages in `apps/web/src/dev/` (`/dev`) | Dev 3 |
| `packages/js/` | Design tokens and shared front-end components (`ui-kit`) | Dev 3 |
| `db/migrations/` | Database tables, as numbered SQL files ([numbering rules](db/migrations/README.md)) | Dev 2 |
| `registry/`, `schemas/`, `prompts/` | Settings and metric registry, JSON Schemas, AI task briefs (loaded by name at runtime: do not move) | everyone |

**Development only (`development-and-testing/`)**

| Folder | What |
|---|---|
| `development-and-testing/tests/` | Every automated test, one folder per area: `readers/` (steps 4-5), `steps78/` (steps 6-8), `analysis/`, `api/`, `mcp/`, `orchestrator/`, `console/`, `security/`, `standins/`, `structure/` (imports, layout, migrations), `tools/` (rule checks), `ui/`, `e2e/` |
| `development-and-testing/testdata/` | Synthetic and public files with answer keys (`sample78` = the US sample the pipeline runs) |
| `development-and-testing/scripts/` | Helper commands: `rules.py` (all rule checks: `make rules`), `phase_check.py`, `init_env.py`, `seed.py`, … |
| `development-and-testing/tools/`, `development-and-testing/prototypes/`, `development-and-testing/design/` | PDF builders; the measured prototype code the readers were ported from; UI mockups (`mockups-v3/` is the design to build from) and dashboard templates |

**Documentation (`documentation/`)** — `architecture/` (how a job runs), `guides/` ([setup](documentation/guides/SETUP.md)),
`reference/` (design history and research). The spec pack and the rules stay in `build/` and `CLAUDE.md`.

Not in git: `data/` (local files, pipeline runs), `.env`, `testdata-private/`.

## Rules that matter from day one

- **Numbers come only from code.** Money is an exact `Decimal`, never a float. The browser only shows the `display` strings the API sends.
- **One formatter.** Format numbers only with `pg.core.format.fmt`.
- **Secrets only through `require_env()`**, never with a default value. Never commit `.env`.
- **Database changes go in a new numbered file** in `db/migrations/`. Never edit an applied one.
- **No real client data** in code, tests or demos. The demo data is synthetic.
- Branch from `dev`, merge back through a pull request. Keep `build/PROGRESS.md` up to date.
- ##DEMO VIDEO
- 
https://drive.google.com/file/d/1L4zBPjz98rw4Talhe7u7sqtdDbO7KpDn/view?usp=sharing





