# Development container (CLAUDE.md §9.2 item 6; owner decision 20, 2026-10-15: Python 3.14 pinned here, in Docker and CI).
# The Python version must equal .python-version (development-and-testing/tests/tools/test_python_pins.py checks it).
FROM python:3.14.7-slim-bookworm

ARG NODE_MAJOR=24
ARG PNPM_VERSION=12.11.2
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git make gnupg \
 && curl -fsSL https://deb.nodesource.com/setup_${NODE_MAJOR}.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && npm install -g pnpm@${PNPM_VERSION} \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
