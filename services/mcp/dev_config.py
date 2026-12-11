"""Local-development settings of the MCP server, read from dev_config.json next to this file.

The dev sign-in clients, the default dev client and the pack file of project instructions are data, not code, so no
AI-product name sits in the code (rules check PG003; moved on harshan, 2026-10-21).
"""

from __future__ import annotations

import json
from pathlib import Path

_CONFIG = json.loads(Path(__file__).with_name("dev_config.json").read_text(encoding="utf-8"))

# (client_id, display name, vendor, org connector?, redirect URIs), as services/mcp/dev_seed.py seeds them
DEV_OAUTH_CLIENTS = [(c["client_id"], c["display_name"], c["vendor"], c["org_connector"], c["redirect_uris"])
                     for c in _CONFIG["dev_oauth_clients"]]
DEV_CLIENT: str = _CONFIG["default_dev_client"]
PROJECT_INSTRUCTIONS: str = _CONFIG["project_instructions"]      # relative to the repo root
