"""`python app.py init-env`: make a working .env for local development, without ever overwriting anything.

    python app.py init-env                 make .env if missing, add any setting it lacks, fill what is still empty
    python -m scripts.init_env --env .env  the same, for scripts (CI calls this through development-and-testing/scripts/ci_env.sh)

What it fills (CLAUDE.md S1: these have no defaults, so the services refuse to start without them):

    DEV_JWT_SECRET          a fresh random secret        (MCP dev sign-in tokens)
    WEB_SESSION_SECRET      a fresh random secret        (web sessions and CSRF)
    FAKE_KMS_KEY_FILE       data/fake-kms.key            (created if the file does not exist; local only)
    OAUTH_SIGNING_KEY_FILE  data/oauth-signing-key.pem   (created if the file does not exist)

There is no .env.example: the template is TEMPLATE below, and .env (never committed) is the one settings file.
A setting that already has a value is left as it is, and an existing key file is never replaced: replacing the
fake KMS key would make every file already encrypted with it unreadable. Secret values are never printed.
"""

from __future__ import annotations

import argparse
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SECRETS = ("DEV_JWT_SECRET", "WEB_SESSION_SECRET")
KEY_FILES = {"FAKE_KMS_KEY_FILE": "data/fake-kms.key", "OAUTH_SIGNING_KEY_FILE": "data/oauth-signing-key.pem"}
REQUIRED = SECRETS + tuple(KEY_FILES)

# Every setting, with what it is for. init-env writes this as a new .env, and adds to an existing .env any
# setting it lacks. No secret values here: the empty ones are filled by init-env or by hand.
TEMPLATE = """# Local settings, made by:  python app.py init-env  (fills the secrets and key files below). Never commit .env.

# Local Postgres from docker-compose.yml. Using Neon instead? Paste its connection string here.
DATABASE_URL=postgresql://tivor:tivor@localhost:5432/tivor

# Where uploaded files are saved (git-ignored)
FILES_DIR=data/files

# Step 3: a common layout that one of Tivor's saved reading plans (packages/py/pg/recipes/templates) reads with
# every code check passing is read with it, and no AI writes a plan (auto, the default). draft_only = only
# show the saved plan to the AI as a starting point.
LIBRARY_TEMPLATES=auto

# MCP server (services/mcp). Local sign-in uses dev tokens signed with this secret.
# Generate one:  python -c "import secrets; print(secrets.token_urlsafe(48))"
# Required: the MCP server refuses to start without it (no default).
DEV_JWT_SECRET=
# Public URL of the MCP endpoint (token audience) and the sign-in server (token issuer). Locally the API hosts the
# sign-in server (/oauth2/*), so MCP_ISSUER_URL=http://127.0.0.1:8000. Use 127.0.0.1, not localhost: the servers
# listen on 127.0.0.1, and Claude Code (Node) may look "localhost" up as the IPv6 address ::1 first and not connect.
# The address Claude Code is given must be exactly MCP_PUBLIC_URL (tokens are issued for that address).
MCP_PUBLIC_URL=http://127.0.0.1:8001/mcp
MCP_ISSUER_URL=http://127.0.0.1:8000
# MCP_STATELESS=false  (true = no MCP sessions; confirm forms in Claude Code then fall back to the confirm link)
# APP_URL=http://localhost:5173  (web app; confirm links point here)

# Fake KMS key file for local development (02 §16.5). Required: files are encrypted with it; no default.
# Make one: python -m pg.crypto.fake_kms create data/fake-kms.key   (PYTHONPATH=packages/py)
FAKE_KMS_KEY_FILE=data/fake-kms.key

# Signs web session and CSRF tokens (at least 32 characters). Generate: python -c "import secrets; print(secrets.token_urlsafe(48))"
WEB_SESSION_SECRET=

# OAuth 2.1 sign-in server (services/api/routes/oauth.py, 02 §7.5): ES256 signing key file. Required: the API refuses
# to start without it (no default). Make one: python -m services.mcp.oauth.keys create data/oauth-signing-key.pem
OAUTH_SIGNING_KEY_FILE=
# Optional: where the MCP server fetches the sign-in server's public keys (default <MCP_ISSUER_URL>/oauth2/jwks).
# MCP_JWKS_URL=

# Who may take AI work (services/orchestrator/queue/claim.py; owner decision 2026-11-05):
# PRESENCE_RULE=session       a person's own connected Claude/ChatGPT session works the queue on its own (default)
# PRESENCE_RULE=human_signal  also needs a web heartbeat or "I'm here" in the last 15 minutes (CLAUDE.md §9.2 item 11)
# WORKING_HOURS=off           off by default on a local stack; on elsewhere (each person's working-hours window)

# Reader limits on client files (pg/core/file_limits.py). A file over a limit is refused, never read in part.
# READER_MAX_UNZIPPED_MB=500
# READER_MAX_ZIP_RATIO=200
# READER_MAX_ZIP_ENTRIES=10000
# READER_MAX_PDF_PAGES=2000
"""


def read_values(path: Path) -> dict[str, str]:
    """KEY=value lines of an env file (comments and blank lines skipped; quotes stripped)."""
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _set_empty(path: Path, new: dict[str, str]) -> None:
    """Write `new` into the env file: fill a `KEY=` line that is empty, or append the key. Comments stay."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    done = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in new and not line.split("=", 1)[1].strip():
            lines[i] = f"{key}={new[key]}"
            done.add(key)
    lines += [f"{k}={v}" for k, v in new.items() if k not in done]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _create_key_file(name: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if name == "FAKE_KMS_KEY_FILE":
        from pg.crypto.fake_kms import create_key_file
    else:
        from services.mcp.oauth.keys import create_key_file
    create_key_file(path)


def _template_keys(text: str) -> dict[str, str]:
    """KEY -> the template line for every setting the template names, active (`KEY=`) or commented (`# KEY=`)."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^#?\s*([A-Z][A-Z0-9_]*)=", line.strip())
        if m:
            out.setdefault(m.group(1), line)
    return out


def init_env(env_path: Path, example: Path | None = None) -> list[str]:
    """Fill what is missing; returns one plain line per thing done (never a secret value).
    `example` replaces the built-in TEMPLATE (tests use it)."""
    template = example.read_text(encoding="utf-8") if example else TEMPLATE
    done = []
    if not env_path.exists():
        env_path.write_text(template, encoding="utf-8")
        done.append(f"made {env_path.name}")
    else:
        have = _template_keys(env_path.read_text(encoding="utf-8-sig"))
        lacking = [line for key, line in _template_keys(template).items() if key not in have]
        if lacking:
            text = env_path.read_text(encoding="utf-8-sig").rstrip("\n")
            env_path.write_text(text + "\n\n# Added by init-env (settings this file did not mention yet)\n"
                                + "\n".join(lacking) + "\n", encoding="utf-8")
            done += [f"added {_template_keys(line).popitem()[0]}" for line in lacking]
    values = read_values(env_path)
    new = {k: secrets.token_urlsafe(48) for k in SECRETS if not values.get(k)}
    new |= {k: default for k, default in KEY_FILES.items() if not values.get(k)}
    if new:
        _set_empty(env_path, new)
        done += [f"set {k}" for k in new]
    values = read_values(env_path)
    for name in KEY_FILES:
        key_path = Path(values[name])
        key_path = key_path if key_path.is_absolute() else env_path.parent / key_path
        if not key_path.exists():
            _create_key_file(name, key_path)
            done.append(f"created {name} at {values[name]}")
    return done


def missing(env_path: Path) -> list[str]:
    """What `doctor` reports: required settings that are empty, and key files that do not exist."""
    if not env_path.exists():
        return list(REQUIRED)
    values = read_values(env_path)
    out = [k for k in REQUIRED if not values.get(k)]
    for name in KEY_FILES:
        if values.get(name):
            p = Path(values[name])
            if not (p if p.is_absolute() else env_path.parent / p).exists():
                out.append(f"{name} (file {values[name]} not found)")
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python app.py init-env", description=__doc__.splitlines()[0])
    parser.add_argument("--env", default=str(ROOT / ".env"), help="the env file to fill (default: .env)")
    args = parser.parse_args(argv)
    done = init_env(Path(args.env))
    print("\n".join(f"  {line}" for line in done) if done else "  nothing to do: every required setting is set")
    return 0


if __name__ == "__main__":
    for p in (str(ROOT), str(ROOT / "packages" / "py")):
        if p not in sys.path:
            sys.path.insert(0, p)
    sys.exit(main(sys.argv[1:]))
