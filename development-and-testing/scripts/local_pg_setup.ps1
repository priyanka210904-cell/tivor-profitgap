# One-time setup of the Tivor database in the Postgres installed on this laptop (no Docker).
# Run from the repo root in PowerShell:   .\development-and-testing\scripts\local_pg_setup.ps1
# It asks for the local Postgres admin ("postgres") password; the tivor password is read from .env, never shown.
$ErrorActionPreference = "Stop"
$psql = "C:\Program Files\PostgreSQL\18\bin\psql.exe"
$line = (Get-Content .env | Where-Object { $_ -match '^DATABASE_URL=' }) -replace '^DATABASE_URL=', ''
if ($line -notmatch '^postgresql://([^:]+):([^@]+)@[^/]+/(.+)$') { throw "DATABASE_URL in .env is not postgresql://user:password@host/db" }
$user, $pw, $db = $Matches[1], [uri]::UnescapeDataString($Matches[2]), $Matches[3]
$sql = @"
SELECT 'CREATE ROLE $user LOGIN SUPERUSER' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$user')\gexec
ALTER ROLE $user WITH LOGIN SUPERUSER PASSWORD :'pw';
SELECT 'CREATE DATABASE $db OWNER $user' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$db')\gexec
"@
$tmp = New-TemporaryFile
Set-Content -Path $tmp -Value $sql -Encoding ascii
& $psql -h localhost -p 5432 -U postgres -d postgres -v ON_ERROR_STOP=1 -v "pw=$pw" -f $tmp
$code = $LASTEXITCODE
Remove-Item $tmp
if ($code -eq 0) { Write-Host "Done: role '$user' and database '$db' are ready on port 5432." } else { Write-Host "psql failed (exit $code)." }
