# The one Makefile of CLAUDE.md §11 (owner decision 20, 2026-10-15: `make phase-check` and `make rules` must exist
# before any phase is called done). Runs in the devcontainer, Docker and CI (Python 3.14 pinned: .python-version).
# On Windows without make, the same commands are `python app.py rules`, `python app.py phase-check <n>`, ...
# A target for something not built yet stops with a clear message and a non-zero exit; it never pretends.

PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,$(if $(wildcard .venv/Scripts/python.exe),.venv/Scripts/python.exe,python3))
SEP := $(if $(filter Windows_NT,$(OS)),;,:)
export PYTHONPATH := packages/py$(SEP).$(SEP)development-and-testing
export PYTHONDONTWRITEBYTECODE := 1
PYTEST := $(PYTHON) -m pytest -q -p no:cacheprovider

.PHONY: setup dev check-inputs test-fast test test-golden regression test-mutation test-e2e e2e test-ui ui-qa \
        test-load test-all rules clean-rerun phase-check accept infra-plan rollback not-built \
        mcp-dev dev-token lint typecheck

setup:                 ## project-local environments (.venv, node_modules)
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install -r requirements-dev.txt
	pnpm install --frozen-lockfile

dev:                   ## API, console and dashboard (the database runs as the `db` service)
	$(PYTHON) app.py dev

check-inputs:          ## development-and-testing/scripts/check_inputs.py (00 §3.2) is not built yet
	@$(MAKE) --no-print-directory not-built WHAT="check-inputs (development-and-testing/scripts/check_inputs.py, 00 §3.2)"

test-fast:             ## the unit, property and step suites that exist today (06 §2.4)
	$(PYTEST) development-and-testing/tests

test: test-fast

test-golden:           ## golden corpora through the gates: readers (Phase 4) not built
	@$(MAKE) --no-print-directory not-built WHAT="test-golden (golden corpora need the readers, Phase 4)"

regression: test-golden

test-mutation:         ## planted defects: the step-12 writer-gate suite (Task B); the 06 §6 reading mutations M1-M15 are not built yet
	$(PYTHON) -m pytest development-and-testing/tests/render/test_playbook_defects.py -q -rxX -p no:cacheprovider
	$(PYTHON) -m tests.render.playbook_defects

test-e2e:              ## scripted whole jobs through the MCP server with replay fixtures, no AI (needs the database)
	$(PYTHON) -m pytest development-and-testing/tests/e2e -q -rfE

e2e: test-e2e

test-ui:
	@$(MAKE) --no-print-directory not-built WHAT="test-ui (Playwright matrix, 06 §13)"

ui-qa: test-ui

test-load:
	@$(MAKE) --no-print-directory not-built WHAT="test-load (benchmarks and load test, 06 §15)"

test-all: test-fast rules test-golden test-mutation test-e2e test-ui test-load

lint:                  ## lint report (ruff, pyproject.toml); report-only for now
	$(PYTHON) -m ruff check .

typecheck:             ## type-check report (mypy, pyproject.toml); report-only for now
	$(PYTHON) -m mypy

rules:                 ## CLAUDE.md §4.3 item 4 rule checks; writes development-and-testing/test-results/rules.json
	$(PYTHON) development-and-testing/scripts/rules.py

clean-rerun:           ## delete outputs, rerun the samples, compare byte for byte (06 §2.4)
	@$(MAKE) --no-print-directory not-built WHAT="clean-rerun (needs test-golden and test-e2e)"

phase-check:           ## the Phase N acceptance tests of 08 and 06 §19; writes build/reports/phase-N.md
	@test -n "$(N)" || (echo "usage: make phase-check N=<phase number>"; exit 2)
	$(PYTHON) development-and-testing/scripts/phase_check.py $(N)

accept:                ## alias: make accept PHASE=<n>
	@$(MAKE) --no-print-directory phase-check N=$(PHASE)

attended-%:
	@$(MAKE) --no-print-directory not-built WHAT="attended-$* (06 §7.4 checklists)"

infra-plan:
	@$(MAKE) --no-print-directory not-built WHAT="infra-plan (infra/terraform, 07)"

rollback:
	@$(MAKE) --no-print-directory not-built WHAT="rollback (07 §4.3)"

mcp-dev:               ## MCP server with auto-reload at http://localhost:8001/mcp (copied from kamal/mcp)
	$(PYTHON) -m uvicorn services.mcp.main:app --reload --port 8001

# Dev sign-in token for the MCP server: make dev-token USER_EMAIL=analyst@tivor.local CLIENT=claude-code-dev
USER_EMAIL ?= analyst@tivor.local
CLIENT ?= claude-code-dev
dev-token:             ## (copied from kamal/mcp)
	$(PYTHON) -m services.mcp.dev_tokens --user $(USER_EMAIL) --client $(CLIENT)

not-built:
	@echo "NOT BUILT: $(WHAT)"; exit 1
