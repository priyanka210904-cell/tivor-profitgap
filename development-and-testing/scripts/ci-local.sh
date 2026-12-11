#!/usr/bin/env bash
# Runs the jobs of .github/workflows/ci.yml on this machine, without Docker.
#
#   ./development-and-testing/scripts/ci-local.sh                 # every job
#   ./development-and-testing/scripts/ci-local.sh tests           # one job: rules | quality | mcp-contract | tests | web | images
#
# Settings come from .env.ci (git-ignored; see .env.ci.example). One function per workflow job, running the job's
# `run:` commands in the same order. Steps that only make sense on GitHub (checkout, caches, the Postgres service
# container, docker build/run) are printed as "SKIPPED (GitHub-only): ...".
#
# Differences from GitHub, on purpose:
#  - Postgres: the local server in CI_DATABASE_URL instead of a postgres:17 container. That one database is dropped
#    and made again before each job that uses it (GitHub starts a fresh container per job). No other database is
#    touched; the script refuses a name other than "tivor" or "tivor_ci*", or one your .env uses.
#  - "Write .env": the workflow overwrites .env. Here your .env is copied to CI_TMP first and put back at the end.
#    On Windows (Git Bash) ci_env.sh cannot run as is (PYTHONPATH uses ':'), so its lines are written by this script.
#  - The workflow's DATABASE_URL is exported so it overrides the .env line (the code reads .env with setdefault).
#  - images: no image is built. Only the version pins are compared (.python-version, both Dockerfiles, the
#    devcontainer, pyproject, and the Node/pnpm versions the devcontainer step checks).
#  - No `make` (Windows): the Makefile recipe of the target is run instead, and the script says so.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 2
ALL_JOBS=(rules quality mcp-contract tests web images)

case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ON_WINDOWS=1 ;; *) ON_WINDOWS=0 ;; esac

# ---------------------------------------------------------------- settings (.env.ci)
if [[ ! -f .env.ci ]]; then
  echo "No .env.ci: copy .env.ci.example to .env.ci and fill it in." >&2
  exit 2
fi
while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line%$'\r'}"
  [[ -z "${line// }" || "$line" == \#* || "$line" != *=* ]] && continue
  key="${line%%=*}"; key="${key// /}"
  val="${line#*=}"; val="${val%\"}"; val="${val#\"}"
  [[ -n "$val" ]] && export "$key=$val"
done < .env.ci

: "${CI_BASE_PYTHON:?set CI_BASE_PYTHON in .env.ci (the Python that .python-version pins)}"
: "${CI_DATABASE_URL:?set CI_DATABASE_URL in .env.ci (a database whose name starts with tivor_ci)}"
CI_VENV="${CI_VENV:-$ROOT/.venv-ci}"
CI_TMP="${CI_TMP:-$(mktemp -d)}"
mkdir -p "$CI_TMP/logs" || exit 2

PIN="$(tr -d '[:space:]' < .python-version)"
to_unix() { if (( ON_WINDOWS )) && command -v cygpath >/dev/null; then cygpath -u "$1"; else echo "$1"; fi; }
to_mixed() { if (( ON_WINDOWS )) && command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
if (( ON_WINDOWS )); then VENV_BIN="$(to_unix "$CI_VENV")/Scripts"; else VENV_BIN="$CI_VENV/bin"; fi

# The databases your .env uses: never reset, whatever .env.ci says.
dbname_of() { local u="${1%%\?*}"; echo "${u##*/}"; }
PROTECTED_DBS=""
if [[ -f .env ]]; then
  for k in DATABASE_URL TEST_DATABASE_URL; do
    v="$(grep -E "^$k=" .env | head -n1 | cut -d= -f2- | tr -d '"'"'"'\r')"
    [[ -n "$v" ]] && PROTECTED_DBS="$PROTECTED_DBS,$(dbname_of "$v")"
  done
fi

# Your .env is put back whatever happens (the workflow's "Write .env" step overwrites it).
ENV_BACKUP=""
if [[ -f .env ]]; then ENV_BACKUP="$CI_TMP/env-backup"; cp .env "$ENV_BACKUP"; fi
restore_env() {
  if [[ -n "$ENV_BACKUP" ]]; then cp "$ENV_BACKUP" .env; else rm -f .env; fi
}
trap restore_env EXIT

# ---------------------------------------------------------------- helpers
JOB_RC=0
step() {            # step "<name>" command args...   (stops the job's later steps after a failure, as GitHub does)
  local name="$1"; shift
  if (( JOB_RC != 0 )); then echo "::: not run (an earlier step failed): $name"; return 0; fi
  echo "::: $name"; echo "+ $*"
  "$@"; local rc=$?
  if (( rc != 0 )); then echo "::: FAILED (exit $rc): $name"; JOB_RC=$rc; fi
  return 0
}
step_sh() {         # step_sh "<name>" '<shell command line>'
  local name="$1" cmd="$2"
  if (( JOB_RC != 0 )); then echo "::: not run (an earlier step failed): $name"; return 0; fi
  echo "::: $name"; echo "+ $cmd"
  eval "$cmd"; local rc=$?
  if (( rc != 0 )); then echo "::: FAILED (exit $rc): $name"; JOB_RC=$rc; fi
  return 0
}
skip_gh() { echo "SKIPPED (GitHub-only): $1"; }

setup_python() {    # stands in for actions/setup-python@v5 (python-version-file: .python-version)
  skip_gh "actions/setup-python@v5 (python-version-file: .python-version = $PIN): using the venv $CI_VENV"
  if [[ ! -x "$VENV_BIN/python" && ! -x "$VENV_BIN/python.exe" ]]; then
    step "make the CI venv from CI_BASE_PYTHON" "$CI_BASE_PYTHON" -m venv "$CI_VENV"
  fi
  export PATH="$VENV_BIN:$PATH"
  hash -r
  local got; got="$(python -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null)"
  echo "python is $(command -v python) ($got)"
  if [[ "$got" != "$PIN" ]]; then
    echo "WARNING: CI runs Python $PIN; this is $got. Results can differ from GitHub."
  fi
}

run_make() {        # make <target> PYTHON=python, or the target's recipe when there is no make
  local target="$1"
  if command -v make >/dev/null; then
    step "make $target PYTHON=python" make "$target" PYTHON=python
    return
  fi
  case "$target" in
    rules)     step "make rules PYTHON=python (no make here: its recipe)" python development-and-testing/scripts/rules.py ;;
    test-fast) step "make test-fast PYTHON=python (no make here: its recipe)" \
                 python -m pytest -q -p no:cacheprovider development-and-testing/tests ;;
    *)         echo "no recipe for make $target"; JOB_RC=2 ;;
  esac
}

reset_ci_database() {   # stands in for the job's postgres:17 service container (fresh per job)
  skip_gh "services.postgres (postgres:17 container): using the local server in CI_DATABASE_URL"
  step "fresh CI database" python - "$CI_DATABASE_URL" "$PROTECTED_DBS" <<'PY'
import re
import sys

import psycopg

url, protected = sys.argv[1], {p for p in sys.argv[2].split(",") if p}
base, _, name = url.split("?")[0].rpartition("/")
if not re.fullmatch(r"tivor_ci\w*", name) or name in protected:
    sys.exit(f"refusing to reset database {name!r}: the CI database name must start with 'tivor_ci' "
             f"and must not be one your .env uses ({sorted(protected)})")
with psycopg.connect(base + "/postgres", autocommit=True) as conn:
    conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    conn.execute(f'CREATE DATABASE "{name}"')
print(f"fresh database {name}")
PY
}

write_env() {       # the workflow step "Write .env (this run only)": bash development-and-testing/scripts/ci_env.sh "${{ runner.temp }}"
  local runner_temp="$CI_TMP/runner-$1"
  mkdir -p "$runner_temp"
  if (( ON_WINDOWS )); then
    local tmp; tmp="$(to_mixed "$runner_temp")"
    step_sh "Write .env (this run only) [ci_env.sh's lines; Windows PYTHONPATH uses ';']" "
      {
        echo 'DATABASE_URL=postgresql://tivor:tivor@localhost:5432/tivor'
        echo 'FILES_DIR=$tmp/files'
        echo 'DEV_JWT_SECRET='
        echo 'MCP_PUBLIC_URL=http://localhost:8001/mcp'
        echo 'MCP_ISSUER_URL=http://localhost:8000'
        echo 'FAKE_KMS_KEY_FILE=$tmp/fake-kms.key'
        echo 'WEB_SESSION_SECRET='
        echo 'OAUTH_SIGNING_KEY_FILE=$tmp/oauth-signing-key.pem'
      } > .env && PYTHONPATH='packages/py;.;development-and-testing' python -m scripts.init_env --env .env"
  else
    step "Write .env (this run only)" bash development-and-testing/scripts/ci_env.sh "$runner_temp"
  fi
  export DATABASE_URL="$CI_DATABASE_URL"   # overrides the .env line: the local CI database
  unset TEST_DATABASE_URL
}

ci_value() {        # ci_value <action> <key>: the `with:` value of a step in ci.yml (e.g. pnpm/action-setup version)
  awk -v act="$1" -v key="$2" '
    index($0, "uses: " act) { found = 1; next }
    found && $0 ~ "^[[:space:]]*" key ":" { sub("^[^:]*:[[:space:]]*", ""); print; exit }
    found && /- (uses|run|name):/ { found = 0 }' .github/workflows/ci.yml
}

# ---------------------------------------------------------------- one function per job
job_rules() {           # rule checks (make rules)
  skip_gh "actions/checkout@v4 (runs on this working tree)"
  setup_python
  step "python -m pip install -r requirements.txt" python -m pip install -r requirements.txt
  run_make rules
}

job_quality() {         # lint and type-check (report only); continue-on-error: never fails the overall run
  skip_gh "actions/checkout@v4 (runs on this working tree)"
  setup_python
  step "python -m pip install ruff==0.11.0 mypy==1.15.0" python -m pip install ruff==0.11.0 mypy==1.15.0
  step_sh "python -m ruff check . --statistics || true" "python -m ruff check . --statistics || true"
  step_sh "python -m mypy || true" "python -m mypy || true"
}

job_mcp_contract() {    # mcp-contract (add-only tool contract, no forbidden tools)
  skip_gh "actions/checkout@v4 (runs on this working tree)"
  setup_python
  skip_gh "setup-python cache: pip"
  step "python -m pip install -r requirements-dev.txt" python -m pip install -r requirements-dev.txt
  reset_ci_database
  write_env mcp-contract
  step "Contract lock and forbidden tools" python -m pytest -q -rfE \
    development-and-testing/tests/mcp/test_contract_lock.py \
    development-and-testing/tests/mcp/test_pack_and_tools.py::test_no_forbidden_tool_for_any_role
}

job_tests() {           # tests (pinned Python, every library, Postgres 17)
  echo "NOTE: on GitHub this job runs only on pull requests and on pushes to TEST (job 'if:'); here it always runs."
  echo "NOTE: GitHub stops it after 90 minutes (timeout-minutes); no limit here."
  skip_gh "actions/checkout@v4 (runs on this working tree)"
  setup_python
  skip_gh "setup-python cache: pip"
  step "python -m pip install --upgrade pip" python -m pip install --upgrade pip
  step "python -m pip install -r requirements-dev.txt" python -m pip install -r requirements-dev.txt
  step "python -m pip check" python -m pip check
  step "The interpreter is the pinned one" python -c "import sys, pathlib; want = pathlib.Path('.python-version').read_text().strip(); got = '.'.join(map(str, sys.version_info[:3])); assert got == want, (got, want)"
  reset_ci_database
  write_env tests
  run_make test-fast
}

job_web() {             # console and dashboard type-check
  skip_gh "actions/checkout@v4 (runs on this working tree)"
  local want_pnpm want_node have_pnpm have_node
  want_pnpm="$(ci_value pnpm/action-setup version)"; want_node="$(ci_value actions/setup-node node-version)"
  have_pnpm="$(pnpm --version 2>/dev/null)"; have_node="$(node --version 2>/dev/null)"
  skip_gh "pnpm/action-setup@v4 (version $want_pnpm): using local pnpm ${have_pnpm:-<none>}"
  skip_gh "actions/setup-node@v4 (node-version $want_node, cache: pnpm): using local node ${have_node:-<none>}"
  [[ "$have_pnpm" != "$want_pnpm" ]] && echo "WARNING: CI uses pnpm $want_pnpm; this is ${have_pnpm:-missing}."
  [[ "${have_node#v}" != "$want_node"* ]] && echo "WARNING: CI uses Node $want_node; this is ${have_node:-missing}."
  step "pnpm install --frozen-lockfile" pnpm install --frozen-lockfile
  step "pnpm --filter @tivor/web exec tsc --noEmit -p ." pnpm --filter @tivor/web exec tsc --noEmit -p .
  step "pnpm --filter @tivor/dashboard exec tsc --noEmit -p ." pnpm --filter @tivor/dashboard exec tsc --noEmit -p .
}

job_images() {          # server and devcontainer images (Python pin): pins only, no image is built
  skip_gh "actions/checkout@v4 (runs on this working tree)"
  skip_gh "docker build -f infra/docker/Dockerfile.server -t tivor-server:ci ."
  skip_gh "docker build -f .devcontainer/Dockerfile -t tivor-dev:ci ."
  skip_gh "docker run ... (the images' Python, Node and pnpm): replaced by the pin comparison below"
  echo "::: Python pin agrees everywhere (.python-version = $PIN)"
  local bad=0 f froms
  for f in infra/docker/Dockerfile.server .devcontainer/Dockerfile; do
    # the final stage is the image that runs; earlier stages only build files for it (Dockerfile.server, 8ccc000)
    froms="$(grep -E '^FROM[[:space:]]' "$f" | awk '{print $2}' | tail -n 1)"
    if [[ "$froms" == "python:$PIN-"* ]]; then
      echo "ok   $f: FROM $froms (final stage)"
    else
      echo "FAIL $f: final stage FROM ${froms:-<none>} (want python:$PIN-...)"; bad=1
    fi
  done
  if grep -q 'dockerfile: .devcontainer/Dockerfile' .devcontainer/docker-compose.devcontainer.yml 2>/dev/null \
     && grep -q 'docker-compose.devcontainer.yml' .devcontainer/devcontainer.json; then
    echo "ok   .devcontainer/devcontainer.json: builds .devcontainer/Dockerfile (checked above)"
  else
    echo "FAIL .devcontainer/devcontainer.json: does not build .devcontainer/Dockerfile"; bad=1
  fi
  local rp; rp="$(grep -E '^[[:space:]]*requires-python' pyproject.toml | head -n1)"
  if [[ -n "$rp" ]]; then
    if [[ "$rp" == *"$PIN"* || "$rp" == *"${PIN%.*}"* ]]; then echo "ok   pyproject.toml: $rp"
    else echo "FAIL pyproject.toml: $rp (pin $PIN)"; bad=1; fi
  else
    echo "info pyproject.toml: no requires-python (Tivor is not an installable package); [tool.mypy] $(grep -E '^python_version' pyproject.toml | head -n1) is mypy's target, not compared"
  fi
  echo "::: Node and pnpm the devcontainer installs = what CI's web job uses"
  local node_major pnpm_v want_node want_pnpm
  node_major="$(grep -E '^ARG NODE_MAJOR=' .devcontainer/Dockerfile | cut -d= -f2)"
  pnpm_v="$(grep -E '^ARG PNPM_VERSION=' .devcontainer/Dockerfile | cut -d= -f2)"
  want_node="$(ci_value actions/setup-node node-version)"; want_pnpm="$(ci_value pnpm/action-setup version)"
  if [[ "$node_major" == "$want_node" ]]; then echo "ok   Node $node_major"; else echo "FAIL Node: devcontainer $node_major, CI $want_node"; bad=1; fi
  if [[ "$pnpm_v" == "$want_pnpm" ]]; then echo "ok   pnpm $pnpm_v"; else echo "FAIL pnpm: devcontainer $pnpm_v, CI $want_pnpm"; bad=1; fi
  (( bad )) && JOB_RC=1
  return 0
}

# ---------------------------------------------------------------- main
if (( $# > 1 )); then echo "usage: $0 [${ALL_JOBS[*]}]" >&2; exit 2; fi
if (( $# == 1 )); then
  [[ " ${ALL_JOBS[*]} " == *" $1 "* ]] || { echo "unknown job '$1' (jobs: ${ALL_JOBS[*]})" >&2; exit 2; }
  JOBS=("$1")
else
  JOBS=("${ALL_JOBS[@]}")
fi

declare -A RESULT TIME
overall=0
for job in "${JOBS[@]}"; do
  fn="job_${job//-/_}"
  log="$CI_TMP/logs/$job.log"
  echo; echo "================ $job ================"
  start=$SECONDS
  ( JOB_RC=0; "$fn"; exit "$JOB_RC" ) 2>&1 | tee "$log"
  rc=${PIPESTATUS[0]}
  secs=$((SECONDS - start)); TIME[$job]="$((secs / 60))m$(printf '%02d' $((secs % 60)))s"
  if [[ "$job" == quality ]]; then
    if (( rc == 0 )); then RESULT[$job]="PASS (report only)"; else RESULT[$job]="FAIL (ignored: report only)"; fi
  elif (( rc == 0 )); then RESULT[$job]="PASS"
  else RESULT[$job]="FAIL"; overall=1
  fi
  [[ -f "$ENV_BACKUP" ]] && cp "$ENV_BACKUP" .env    # your .env back between jobs too
done

echo
printf '%-14s | %-28s | %s\n' job result time
printf '%-14s-+-%-28s-+-%s\n' -------------- ---------------------------- -------
for job in "${ALL_JOBS[@]}"; do
  if [[ -n "${RESULT[$job]:-}" ]]; then printf '%-14s | %-28s | %s\n' "$job" "${RESULT[$job]}" "${TIME[$job]}"
  else printf '%-14s | %-28s | %s\n' "$job" "SKIPPED (not selected)" "-"; fi
done
echo "logs: $CI_TMP/logs"
exit "$overall"
