#!/usr/bin/env bash
# Writes the .env a CI run uses (git-ignored; fresh secrets every run) and the local key files it names.
# The secrets and key files are made by development-and-testing/scripts/init_env.py, the same code `python app.py init-env` runs.
# Usage: bash development-and-testing/scripts/ci_env.sh <a temporary folder>
set -euo pipefail
tmp="$1"
{
  echo "DATABASE_URL=postgresql://tivor:tivor@localhost:5432/tivor"
  echo "FILES_DIR=$tmp/files"
  echo "DEV_JWT_SECRET="
  echo "MCP_PUBLIC_URL=http://localhost:8001/mcp"
  echo "MCP_ISSUER_URL=http://localhost:8000"
  echo "FAKE_KMS_KEY_FILE=$tmp/fake-kms.key"
  echo "WEB_SESSION_SECRET="
  echo "OAUTH_SIGNING_KEY_FILE=$tmp/oauth-signing-key.pem"
} > .env
PYTHONPATH=packages/py:.:development-and-testing python -m scripts.init_env --env .env
