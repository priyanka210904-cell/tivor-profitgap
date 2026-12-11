# Runs the jobs of .github/workflows/ci.yml on this machine, without Docker. Same behaviour as development-and-testing/scripts/ci-local.sh.
#
#   .\development-and-testing\scripts\ci-local.ps1          # every job
#   .\development-and-testing\scripts\ci-local.ps1 tests    # one job: rules | quality | mcp-contract | tests | web | images
#   (if scripts are blocked: powershell -ExecutionPolicy Bypass -File .\development-and-testing\scripts\ci-local.ps1 tests)
#
# Settings come from .env.ci (git-ignored; see .env.ci.example). One function per workflow job, running the job's
# `run:` commands in the same order. Steps that only make sense on GitHub (checkout, caches, the Postgres service
# container, docker build/run) are printed as "SKIPPED (GitHub-only): ...".
#
# Differences from GitHub, on purpose (the same as ci-local.sh):
#  - Postgres: the local server in CI_DATABASE_URL instead of a postgres:17 container. That one database is dropped
#    and made again before each job that uses it. No other database is touched; the script refuses a name other than
#    "tivor" or "tivor_ci*", or one your .env uses.
#  - "Write .env": the workflow overwrites .env. Here your .env is copied to CI_TMP first and put back at the end.
#    ci_env.sh is a bash script whose PYTHONPATH uses ':' (Linux); on Windows its lines are written by this script.
#  - The workflow's DATABASE_URL is set in the environment so it overrides the .env line (the code reads .env with
#    setdefault).
#  - images: no image is built. Only the version pins are compared.
#  - No `make` (Windows): the Makefile recipe of the target is run instead, and the script says so.
param([string]$Job = '')

$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Root
$AllJobs = @('rules', 'quality', 'mcp-contract', 'tests', 'web', 'images')
$OnWindows = ($env:OS -eq 'Windows_NT')

# ---------------------------------------------------------------- settings (.env.ci)
if (-not (Test-Path .env.ci)) { Write-Error 'No .env.ci: copy .env.ci.example to .env.ci and fill it in.'; exit 2 }
foreach ($line in Get-Content .env.ci) {
    $line = $line.Trim()
    if (-not $line -or $line.StartsWith('#') -or -not $line.Contains('=')) { continue }
    $key, $val = $line.Split('=', 2)
    $val = $val.Trim().Trim('"').Trim("'")
    if ($val) { Set-Item -Path "env:$($key.Trim())" -Value $val }
}
if (-not $env:CI_BASE_PYTHON) { Write-Error 'Set CI_BASE_PYTHON in .env.ci (the Python that .python-version pins).'; exit 2 }
if (-not $env:CI_DATABASE_URL) { Write-Error 'Set CI_DATABASE_URL in .env.ci (a database whose name starts with tivor_ci).'; exit 2 }
if (-not $env:CI_VENV) { $env:CI_VENV = Join-Path $Root '.venv-ci' }
if (-not $env:CI_TMP) { $env:CI_TMP = Join-Path ([IO.Path]::GetTempPath()) ("ci-local-" + [guid]::NewGuid().ToString('N').Substring(0, 8)) }
try { New-Item -ItemType Directory -Force (Join-Path $env:CI_TMP 'logs') -ErrorAction Stop | Out-Null }
catch { Write-Error "Cannot make the log folder under CI_TMP '$env:CI_TMP': $_"; exit 2 }

$Pin = (Get-Content .python-version -Raw).Trim()
$VenvBin = if ($OnWindows) { Join-Path $env:CI_VENV 'Scripts' } else { Join-Path $env:CI_VENV 'bin' }
$CiYml = Get-Content .github/workflows/ci.yml

# The databases your .env uses: never reset, whatever .env.ci says.
function Get-DbName([string]$url) { ($url.Split('?')[0] -split '/')[-1] }
$ProtectedDbs = @()
if (Test-Path .env) {
    foreach ($k in 'DATABASE_URL', 'TEST_DATABASE_URL') {
        $hit = Get-Content .env | Where-Object { $_ -match "^$k=" } | Select-Object -First 1
        if ($hit) { $ProtectedDbs += Get-DbName (($hit -replace "^$k=", '').Trim().Trim('"').Trim("'")) }
    }
}

# Your .env is put back whatever happens (the workflow's "Write .env" step overwrites it).
$EnvBackup = $null
if (Test-Path .env) { $EnvBackup = Join-Path $env:CI_TMP 'env-backup'; Copy-Item .env $EnvBackup -Force }
function Restore-Env {
    if ($EnvBackup) { Copy-Item $EnvBackup (Join-Path $Root '.env') -Force }
    elseif (Test-Path (Join-Path $Root '.env')) { Remove-Item (Join-Path $Root '.env') -Force }
}

# ---------------------------------------------------------------- helpers
$script:JobRc = 0
function Invoke-Step {      # stops the job's later steps after a failure, as GitHub does
    param([string]$Name, [scriptblock]$Block)
    if ($script:JobRc -ne 0) { "::: not run (an earlier step failed): $Name"; return }
    "::: $Name"
    $global:LASTEXITCODE = 0
    $threw = $false
    try { & $Block 2>&1 | ForEach-Object { "$_" } } catch { "ERROR: $_"; $threw = $true }
    $rc = if ($threw) { 1 } else { $global:LASTEXITCODE }
    if ($rc -ne 0) { "::: FAILED (exit $rc): $Name"; $script:JobRc = $rc }
}
function Skip-GitHub([string]$What) { "SKIPPED (GitHub-only): $What" }

function Get-CiValue([string]$Action, [string]$Key) {   # the `with:` value of a step in ci.yml
    $found = $false
    foreach ($l in $CiYml) {
        if ($l -match [regex]::Escape("uses: $Action")) { $found = $true; continue }
        if ($found -and $l -match "^\s*${Key}:\s*(.+)$") { return $Matches[1].Trim() }
        if ($found -and $l -match '- (uses|run|name):') { $found = $false }
    }
    return ''
}

function Initialize-Python {    # stands in for actions/setup-python@v5 (python-version-file: .python-version)
    Skip-GitHub "actions/setup-python@v5 (python-version-file: .python-version = $Pin): using the venv $env:CI_VENV"
    $py = Join-Path $VenvBin $(if ($OnWindows) { 'python.exe' } else { 'python' })
    if (-not (Test-Path $py)) {
        Invoke-Step 'make the CI venv from CI_BASE_PYTHON' { & $env:CI_BASE_PYTHON -m venv $env:CI_VENV }
    }
    $sep = [IO.Path]::PathSeparator
    if (-not ($env:PATH.Split($sep) -contains $VenvBin)) { $env:PATH = "$VenvBin$sep$env:PATH" }
    $got = (& python -c "import sys; print('.'.join(map(str, sys.version_info[:3])))" 2>$null)
    "python is $((Get-Command python).Source) ($got)"
    if ($got -ne $Pin) { "WARNING: CI runs Python $Pin; this is $got. Results can differ from GitHub." }
}

function Invoke-Make([string]$Target) {   # make <target> PYTHON=python, or the target's recipe when there is no make
    if (Get-Command make -ErrorAction SilentlyContinue) {
        Invoke-Step "make $Target PYTHON=python" { & make $Target PYTHON=python }
        return
    }
    switch ($Target) {
        'rules'     { Invoke-Step 'make rules PYTHON=python (no make here: its recipe)' { & python development-and-testing/scripts/rules.py } }
        'test-fast' { Invoke-Step 'make test-fast PYTHON=python (no make here: its recipe)' { & python -m pytest -q -p no:cacheprovider development-and-testing/tests } }
        default     { "no recipe for make $Target"; $script:JobRc = 2 }
    }
}

function Reset-CiDatabase {     # stands in for the job's postgres:17 service container (fresh per job)
    Skip-GitHub 'services.postgres (postgres:17 container): using the local server in CI_DATABASE_URL'
    $code = @'
import re
import sys

import psycopg

url = sys.argv[1]   # Windows PowerShell drops an empty argument, so "no protected database" may arrive as no argv[2]
protected = {p for p in (sys.argv[2] if len(sys.argv) > 2 else "").split(",") if p}
base, _, name = url.split("?")[0].rpartition("/")
if not re.fullmatch(r"tivor_ci\w*", name) or name in protected:
    sys.exit(f"refusing to reset database {name!r}: the CI database name must start with 'tivor_ci' "
             f"and must not be one your .env uses ({sorted(protected)})")
with psycopg.connect(base + "/postgres", autocommit=True) as conn:
    conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    conn.execute(f'CREATE DATABASE "{name}"')
print(f"fresh database {name}")
'@
    $file = Join-Path $env:CI_TMP 'reset_db.py'
    [IO.File]::WriteAllText($file, $code, (New-Object Text.UTF8Encoding $false))
    $prot = ($ProtectedDbs -join ',')
    Invoke-Step 'fresh CI database' { & python $file $env:CI_DATABASE_URL $prot }
}

function Write-CiEnv([string]$JobName) {   # "Write .env (this run only)": bash development-and-testing/scripts/ci_env.sh "${{ runner.temp }}"
    $runnerTemp = Join-Path $env:CI_TMP "runner-$JobName"
    New-Item -ItemType Directory -Force $runnerTemp | Out-Null
    $tmp = $runnerTemp -replace '\\', '/'
    Invoke-Step "Write .env (this run only) [ci_env.sh's lines, written here]" {
        $lines = @(
            'DATABASE_URL=postgresql://tivor:tivor@localhost:5432/tivor',
            "FILES_DIR=$tmp/files",
            'DEV_JWT_SECRET=',
            'MCP_PUBLIC_URL=http://localhost:8001/mcp',
            'MCP_ISSUER_URL=http://localhost:8000',
            "FAKE_KMS_KEY_FILE=$tmp/fake-kms.key",
            'WEB_SESSION_SECRET=',
            "OAUTH_SIGNING_KEY_FILE=$tmp/oauth-signing-key.pem"
        )
        [IO.File]::WriteAllLines((Join-Path $Root '.env'), $lines, (New-Object Text.UTF8Encoding $false))
        $sep = [IO.Path]::PathSeparator
        $old = $env:PYTHONPATH
        $env:PYTHONPATH = "packages/py${sep}.${sep}development-and-testing"
        & python -m scripts.init_env --env .env
        $env:PYTHONPATH = $old
    }
    $env:DATABASE_URL = $env:CI_DATABASE_URL     # overrides the .env line: the local CI database
    Remove-Item env:TEST_DATABASE_URL -ErrorAction SilentlyContinue
}

# ---------------------------------------------------------------- one function per job
function job_rules {            # rule checks (make rules)
    Skip-GitHub 'actions/checkout@v4 (runs on this working tree)'
    Initialize-Python
    Invoke-Step 'python -m pip install -r requirements.txt' { & python -m pip install -r requirements.txt }
    Invoke-Make 'rules'
}

function job_quality {          # lint and type-check (report only); continue-on-error: never fails the overall run
    Skip-GitHub 'actions/checkout@v4 (runs on this working tree)'
    Initialize-Python
    Invoke-Step 'python -m pip install ruff==0.11.0 mypy==1.15.0' { & python -m pip install ruff==0.11.0 mypy==1.15.0 }
    Invoke-Step 'python -m ruff check . --statistics || true' { & python -m ruff check . --statistics; $global:LASTEXITCODE = 0 }
    Invoke-Step 'python -m mypy || true' { & python -m mypy; $global:LASTEXITCODE = 0 }
}

function job_mcp_contract {     # mcp-contract (add-only tool contract, no forbidden tools)
    Skip-GitHub 'actions/checkout@v4 (runs on this working tree)'
    Initialize-Python
    Skip-GitHub 'setup-python cache: pip'
    Invoke-Step 'python -m pip install -r requirements-dev.txt' { & python -m pip install -r requirements-dev.txt }
    Reset-CiDatabase
    Write-CiEnv 'mcp-contract'
    Invoke-Step 'Contract lock and forbidden tools' {
        & python -m pytest -q -rfE development-and-testing/tests/mcp/test_contract_lock.py `
            'development-and-testing/tests/mcp/test_pack_and_tools.py::test_no_forbidden_tool_for_any_role'
    }
}

function job_tests {            # tests (pinned Python, every library, Postgres 17)
    "NOTE: on GitHub this job runs only on pull requests and on pushes to TEST (job 'if:'); here it always runs."
    'NOTE: GitHub stops it after 90 minutes (timeout-minutes); no limit here.'
    Skip-GitHub 'actions/checkout@v4 (runs on this working tree)'
    Initialize-Python
    Skip-GitHub 'setup-python cache: pip'
    Invoke-Step 'python -m pip install --upgrade pip' { & python -m pip install --upgrade pip }
    Invoke-Step 'python -m pip install -r requirements-dev.txt' { & python -m pip install -r requirements-dev.txt }
    Invoke-Step 'python -m pip check' { & python -m pip check }
    Invoke-Step 'The interpreter is the pinned one' {
        & python -c "import sys, pathlib; want = pathlib.Path('.python-version').read_text().strip(); got = '.'.join(map(str, sys.version_info[:3])); assert got == want, (got, want)"
    }
    Reset-CiDatabase
    Write-CiEnv 'tests'
    Invoke-Make 'test-fast'
}

function job_web {              # console and dashboard type-check
    Skip-GitHub 'actions/checkout@v4 (runs on this working tree)'
    $wantPnpm = Get-CiValue 'pnpm/action-setup' 'version'; $wantNode = Get-CiValue 'actions/setup-node' 'node-version'
    $havePnpm = (& pnpm --version 2>$null); $haveNode = (& node --version 2>$null)
    Skip-GitHub "pnpm/action-setup@v4 (version $wantPnpm): using local pnpm $havePnpm"
    Skip-GitHub "actions/setup-node@v4 (node-version $wantNode, cache: pnpm): using local node $haveNode"
    if ($havePnpm -ne $wantPnpm) { "WARNING: CI uses pnpm $wantPnpm; this is $havePnpm." }
    if (-not ("$haveNode".TrimStart('v') -like "$wantNode*")) { "WARNING: CI uses Node $wantNode; this is $haveNode." }
    Invoke-Step 'pnpm install --frozen-lockfile' { & pnpm install --frozen-lockfile }
    Invoke-Step 'pnpm --filter @tivor/web exec tsc --noEmit -p .' { & pnpm --filter '@tivor/web' exec tsc --noEmit -p . }
    Invoke-Step 'pnpm --filter @tivor/dashboard exec tsc --noEmit -p .' { & pnpm --filter '@tivor/dashboard' exec tsc --noEmit -p . }
}

function job_images {           # server and devcontainer images (Python pin): pins only, no image is built
    Skip-GitHub 'actions/checkout@v4 (runs on this working tree)'
    Skip-GitHub 'docker build -f infra/docker/Dockerfile.server -t tivor-server:ci .'
    Skip-GitHub 'docker build -f .devcontainer/Dockerfile -t tivor-dev:ci .'
    Skip-GitHub "docker run ... (the images' Python, Node and pnpm): replaced by the pin comparison below"
    "::: Python pin agrees everywhere (.python-version = $Pin)"
    $bad = $false
    foreach ($f in 'infra/docker/Dockerfile.server', '.devcontainer/Dockerfile') {
        # The final stage is the image that runs; earlier stages only build files for it (Dockerfile.server builds
        # the dashboard bundle on node first, 8ccc000).
        $froms = @(Get-Content $f | Where-Object { $_ -match '^FROM\s' } | ForEach-Object { ($_ -split '\s+')[1] })
        $final = if ($froms.Count) { $froms[-1] } else { '' }
        if ($final.StartsWith("python:$Pin-")) { "ok   ${f}: FROM $final (final stage)" }
        else { "FAIL ${f}: final stage FROM $(if ($final) { $final } else { '<none>' }) (want python:$Pin-...)"; $bad = $true }
    }
    $compose = Get-Content .devcontainer/docker-compose.devcontainer.yml -Raw -ErrorAction SilentlyContinue
    $dcj = Get-Content .devcontainer/devcontainer.json -Raw
    if ($compose -match 'dockerfile: \.devcontainer/Dockerfile' -and $dcj -match 'docker-compose\.devcontainer\.yml') {
        'ok   .devcontainer/devcontainer.json: builds .devcontainer/Dockerfile (checked above)'
    } else { 'FAIL .devcontainer/devcontainer.json: does not build .devcontainer/Dockerfile'; $bad = $true }
    $rp = Get-Content pyproject.toml | Where-Object { $_ -match '^\s*requires-python' } | Select-Object -First 1
    if ($rp) {
        $minor = $Pin.Substring(0, $Pin.LastIndexOf('.'))
        if ($rp.Contains($Pin) -or $rp.Contains($minor)) { "ok   pyproject.toml: $rp" } else { "FAIL pyproject.toml: $rp (pin $Pin)"; $bad = $true }
    } else {
        $mypy = Get-Content pyproject.toml | Where-Object { $_ -match '^python_version' } | Select-Object -First 1
        "info pyproject.toml: no requires-python (Tivor is not an installable package); [tool.mypy] $mypy is mypy's target, not compared"
    }
    '::: Node and pnpm the devcontainer installs = what CI''s web job uses'
    $df = Get-Content .devcontainer/Dockerfile
    $nodeMajor = (($df | Where-Object { $_ -match '^ARG NODE_MAJOR=' }) -replace '^ARG NODE_MAJOR=', '')
    $pnpmV = (($df | Where-Object { $_ -match '^ARG PNPM_VERSION=' }) -replace '^ARG PNPM_VERSION=', '')
    $wantNode = Get-CiValue 'actions/setup-node' 'node-version'; $wantPnpm = Get-CiValue 'pnpm/action-setup' 'version'
    if ($nodeMajor -eq $wantNode) { "ok   Node $nodeMajor" } else { "FAIL Node: devcontainer $nodeMajor, CI $wantNode"; $bad = $true }
    if ($pnpmV -eq $wantPnpm) { "ok   pnpm $pnpmV" } else { "FAIL pnpm: devcontainer $pnpmV, CI $wantPnpm"; $bad = $true }
    if ($bad) { $script:JobRc = 1 }
}

# ---------------------------------------------------------------- main
if ($Job -and $AllJobs -notcontains $Job) { Write-Error "unknown job '$Job' (jobs: $($AllJobs -join ', '))"; exit 2 }
$Jobs = if ($Job) { @($Job) } else { $AllJobs }

$Result = @{}; $Time = @{}; $overall = 0
$baseEnv = @{ PATH = $env:PATH; DATABASE_URL = $env:DATABASE_URL; TEST_DATABASE_URL = $env:TEST_DATABASE_URL }
try {
    foreach ($j in $Jobs) {
        $fn = 'job_' + ($j -replace '-', '_')
        $log = Join-Path $env:CI_TMP "logs/$j.log"
        ''; "================ $j ================"
        $script:JobRc = 0
        $sw = [Diagnostics.Stopwatch]::StartNew()
        try { & $fn | Tee-Object -FilePath $log | Out-Host }
        catch { "::: ERROR (the job stopped): $_" | Out-Host; if ($script:JobRc -eq 0) { $script:JobRc = 1 } }
        $sw.Stop()
        $Time[$j] = '{0}m{1:00}s' -f [int][math]::Floor($sw.Elapsed.TotalMinutes), $sw.Elapsed.Seconds
        if ($j -eq 'quality') {
            $Result[$j] = if ($script:JobRc -eq 0) { 'PASS (report only)' } else { 'FAIL (ignored: report only)' }
        } elseif ($script:JobRc -eq 0) { $Result[$j] = 'PASS' }
        else { $Result[$j] = 'FAIL'; $overall = 1 }
        # every job starts like a fresh runner: no settings carried over from the job before; your .env back
        foreach ($k in $baseEnv.Keys) {
            if ($null -eq $baseEnv[$k]) { Remove-Item "env:$k" -ErrorAction SilentlyContinue } else { Set-Item "env:$k" $baseEnv[$k] }
        }
        Restore-Env
    }
} finally {
    Restore-Env
}

''
'{0,-14} | {1,-28} | {2}' -f 'job', 'result', 'time'
'{0,-14}-+-{1,-28}-+-{2}' -f ('-' * 14), ('-' * 28), '-------'
foreach ($j in $AllJobs) {
    if ($Result.ContainsKey($j)) { '{0,-14} | {1,-28} | {2}' -f $j, $Result[$j], $Time[$j] }
    else { '{0,-14} | {1,-28} | {2}' -f $j, 'SKIPPED (not selected)', '-' }
}
"logs: $(Join-Path $env:CI_TMP 'logs')"
exit $overall
