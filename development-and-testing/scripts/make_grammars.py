"""Generate config/placeholder_grammar.v1.json and config/period_grammar.v1.json from config/grammar_source.v1.yaml
(02-ARCHITECTURE.md §12.1; definition copied from 04-PIPELINE.md §14.2 and CLAUDE.md §9.3).

    python development-and-testing/scripts/make_grammars.py           # (re)write both files
    python development-and-testing/scripts/make_grammars.py --check   # drift check: exit 1 on any difference

Decision 2026-11-20 (default, owner can change): the pack names the generated files but no generator; this one script
makes both from one checked-in definition, and `make rules` (CI) runs the drift check.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path("config") / "grammar_source.v1.yaml"
OUTPUTS = {"placeholder": Path("config") / "placeholder_grammar.v1.json",
           "period": Path("config") / "period_grammar.v1.json"}
HEADER = "generated from config/grammar_source.v1.yaml by development-and-testing/scripts/make_grammars.py; do not edit"


def _expand(pattern: str, period_token: str, scenarios: list[str]) -> str:
    out = pattern.replace("{period}", f"(?P<period>{period_token})").replace("{scenarios}", "|".join(scenarios))
    re.compile(out)                                     # a definition that does not compile never reaches a file
    return out


def build(definition: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The two generated objects, keyed "placeholder" and "period"."""
    ph, per = definition["placeholder"], definition["period"]
    kinds = {}
    for kind, spec in ph["kinds"].items():
        entry = {"body": _expand(spec["body"], per["token"], ph["scenarios"])}
        if "options" in spec:
            entry["options"] = list(spec["options"])
        kinds[kind] = entry
    for group in ("figure_kinds", "forecast_kinds", "live_kinds"):
        unknown = sorted(set(ph[group]) - set(kinds))
        if unknown:
            raise ValueError(f"{group} names kinds that are not defined: {unknown}")
    placeholder = {
        "_generated": HEADER, "version": 1, "source": ph["source"],
        "token": _expand(ph["token"], per["token"], ph["scenarios"]),
        "period_token": per["token"],
        "fmt_ids": list(ph["fmt_ids"]), "scenarios": list(ph["scenarios"]),
        "kinds": kinds,
        "figure_kinds": list(ph["figure_kinds"]), "forecast_kinds": list(ph["forecast_kinds"]),
        "live_kinds": list(ph["live_kinds"]),
        "blocks": {k: list(v) for k, v in ph["blocks"].items()},
        "section_id": _expand(ph["section_id"], per["token"], ph["scenarios"]),
    }
    forms = {}
    for name, spec in per["forms"].items():
        re.compile(spec["pattern"])
        forms[name] = dict(spec)
    period = {"_generated": HEADER, "version": 1, "source": per["source"], "token": per["token"], "forms": forms,
              "special": dict(per["special"]), "rules": list(per["rules"])}
    return {"placeholder": placeholder, "period": period}


def render(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def expected(root: Path = ROOT) -> dict[str, str]:
    definition = yaml.safe_load((root / SOURCE).read_text(encoding="utf-8"))
    built = build(definition)
    return {key: render(built[key]) for key in OUTPUTS}


def check(root: Path = ROOT) -> list[str]:
    """[] when both generated files equal what the definition produces, else one line per difference."""
    try:
        want = expected(root)
    except (OSError, ValueError, KeyError, yaml.YAMLError, re.error) as exc:
        return [f"{SOURCE.as_posix()}: cannot build the grammar files ({exc})"]
    problems = []
    for key, rel in OUTPUTS.items():
        path = root / rel
        if not path.is_file():
            problems.append(f"{rel.as_posix()}: missing; run make_grammars.py")
        elif path.read_text(encoding="utf-8") != want[key]:
            problems.append(f"{rel.as_posix()}: differs from {SOURCE.as_posix()}; run make_grammars.py "
                            "(never edit the generated file)")
    return problems


def write(root: Path = ROOT) -> list[Path]:
    want = expected(root)
    written = []
    for key, rel in OUTPUTS.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(want[key], encoding="utf-8", newline="\n")
        written.append(path)
    return written


def main(argv: list[str]) -> int:
    if "--check" in argv:
        problems = check()
        for p in problems:
            print(p)
        print("grammar files: up to date" if not problems else f"grammar files: {len(problems)} problem(s)")
        return 1 if problems else 0
    for path in write():
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
