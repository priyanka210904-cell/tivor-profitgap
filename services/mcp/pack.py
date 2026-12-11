"""The served instruction pack (13 §7): server instructions and tool descriptions, byte for byte.

Source of truth: build/mcp/ (changed only with the owner's OK). services/mcp/pack/ holds exact copies plus
HASHES; the server refuses to start if a copy is missing or its hash differs (no silent fallback, CLAUDE.md S1).
"""

from __future__ import annotations

import base64
import hashlib
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PACK_DIR = Path(__file__).resolve().parent / "pack"
INSTRUCTIONS_FILE = "server-instructions.team.md"
TOOLS_FILE = "tool-descriptions.team.yaml"
FIXED_BLOCK_CHARS = 440          # 03 §4.7: the owner's fixed opening block (5 lines)


class PackError(RuntimeError):
    pass


@dataclass(frozen=True)
class Pack:
    instructions: str
    instructions_version: str
    core_rules: list[str]
    tools: dict[str, dict[str, Any]] = field(repr=False)
    descriptions_version: str = ""

    @staticmethod
    def session_id(value: uuid.UUID) -> str:
        """work_sessions.id (uuid) shown to the AI as ws_<base32> (02 §5.5)."""
        return "ws_" + base64.b32encode(value.bytes).decode().rstrip("=").lower()

    @staticmethod
    def session_uuid(session_id: str) -> uuid.UUID | None:
        if not re.fullmatch(r"ws_[a-z2-7]{26}", session_id or ""):
            return None
        raw = session_id[3:].upper() + "======"
        return uuid.UUID(bytes=base64.b32decode(raw))


def _hashes(pack_dir: Path) -> dict[str, str]:
    path = pack_dir / "HASHES"
    if not path.exists():
        raise PackError(f"{path} is missing")
    pairs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, name = line.split(maxsplit=1)
            pairs[name.strip()] = digest
    return pairs


def _read_checked(pack_dir: Path, name: str, expected: dict[str, str]) -> bytes:
    path = pack_dir / name
    if not path.exists():
        raise PackError(f"{path} is missing")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected.get(name):
        raise PackError(f"{name} does not match services/mcp/pack/HASHES; copy it again from build/mcp/")
    return data


def _core_rules(text: str) -> list[str]:
    """13 §7.4: the lines after the fixed block and before the first '## ' heading, blanks dropped."""
    rest = text[FIXED_BLOCK_CHARS:]
    before_heading = rest.split("\n## ", 1)[0]
    return [line for line in before_heading.splitlines() if line.strip()]


def load_pack(pack_dir: Path = PACK_DIR) -> Pack:
    expected = _hashes(pack_dir)
    text = _read_checked(pack_dir, INSTRUCTIONS_FILE, expected).decode("utf-8")
    tools_doc = yaml.safe_load(_read_checked(pack_dir, TOOLS_FILE, expected).decode("utf-8"))
    version = re.search(r"Instructions version: (\S+?) \(", text)
    if not version:
        raise PackError("server instructions carry no 'Instructions version:' line")
    tools = {t["name"]: t for t in tools_doc["tools"]}
    return Pack(instructions=text, instructions_version=version.group(1), core_rules=_core_rules(text),
                tools=tools, descriptions_version=tools_doc["meta"]["descriptions_version"])


PACK = load_pack()
