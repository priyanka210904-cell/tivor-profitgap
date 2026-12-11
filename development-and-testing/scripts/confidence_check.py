"""Check the New job cards' confidence statements against their backing (06 U-CONF-04).

    python development-and-testing/scripts/confidence_check.py           # exit 1 when `shown` is out of date
    python development-and-testing/scripts/confidence_check.py --write   # bring `shown` up to date

Each statement in `evidence/confidence.yaml` names what backs it (a design-phase result document quoted word for word,
or a passing result file of this build's runners). A statement whose backing is missing or failing reverts to its
"Not yet tested" text. Only the `shown:` lines change on --write; the rest of the file is kept as it is.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "py"))

from pg import confidence as C  # noqa: E402


def main(argv: list[str]) -> int:
    doc = C.load()
    want = C.check(doc, ROOT)
    have = {s["key"]: s["shown"] for s in doc["sources"]}
    changed = {k: (have[k], v) for k, v in want.items() if have[k] != v}
    for k, (old, new) in changed.items():
        print(f"{k}: shown {old} -> {new}")
    if not changed:
        print("confidence statements match their backing")
        return 0
    if "--write" not in argv:
        print("run with --write to update evidence/confidence.yaml")
        return 1
    lines = C.FILE.read_text(encoding="utf-8").split("\n")
    key = None
    for i, line in enumerate(lines):
        m = re.match(r"\s*- key: (\w+)\s*$", line)
        if m:
            key = m.group(1)
        elif key in changed and re.match(r"\s+shown: \w+\s*$", line):
            lines[i] = re.sub(r"shown: \w+", f"shown: {changed[key][1]}", line)
    C.FILE.write_bytes("\n".join(lines).encode("utf-8"))
    print("evidence/confidence.yaml updated")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
