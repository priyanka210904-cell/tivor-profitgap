"""Reading settings (CLAUDE.md §2.3 S1).

- `require_env(name)`: for anything secret or required. Missing means stop, never a default value.
- `setting(name, default)`: only for harmless, non-secret settings such as a folder path.
"""

from __future__ import annotations

import os


class MissingSettingError(RuntimeError):
    pass


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise MissingSettingError(f"Required setting {name} is not set. Add it to .env (python app.py init-env adds every setting).")
    return value


def setting(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default
