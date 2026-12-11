"""Split the test suite into N shards that CI runs side by side (ci.yml `tests`, one Postgres each).

    python development-and-testing/scripts/test_shard.py 2 4     # prints the test files of shard 2 of 4, one a line

Each test file goes to exactly one shard. Files are weighed by how many tests they hold, times a factor for the
folders whose tests drive the database and the step engine (they take most of the time; slowest-25 lists of the CI
runs of 2026-12-02), and placed largest first on the lightest shard. The split depends only on the files in the
repository, so every shard of one run computes the same split.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1] / "tests"

# seconds a test of this folder takes, roughly (CI run #378: 7,237 tests in 103 minutes)
FOLDER_WEIGHT = {"e2e": 40.0, "mcp": 3.0, "steps78": 2.0, "orchestrator": 2.0, "console": 2.0, "gates": 3.0,
                 "golden": 2.0, "intake": 2.0, "rediagnosis": 1.5, "readers": 1.5, "api": 1.5}
# files with a test that took over 30 seconds in run #378 (its slowest 25)
SLOW_FILES = {"mcp/test_changed_answers.py": 200, "e2e/test_job_0_to_10.py": 160, "mcp/test_steps78_handlers.py": 350,
              "steps78/test_step8_compute_twice.py": 95, "mcp/test_efm_db.py": 190, "mcp/test_steps78_engine.py": 95,
              "mcp/test_match_answers_engine.py": 80, "steps78/test_verify_live_recompute.py": 55,
              "e2e/test_job_10_to_14.py": 45, "steps78/test_match_builders.py": 95}
TEST_DEF = re.compile(r"^(?:async\s+)?def test_", re.M)


def files() -> list[str]:
    return sorted(p.relative_to(TESTS).as_posix() for p in TESTS.rglob("test_*.py") if "__pycache__" not in p.parts)


def weight(rel: str) -> float:
    count = max(1, len(TEST_DEF.findall((TESTS / rel).read_text(encoding="utf-8", errors="replace"))))
    return count * FOLDER_WEIGHT.get(rel.split("/", 1)[0], 1.0) + SLOW_FILES.get(rel, 0)


def split(n: int) -> list[list[str]]:
    shards: list[list[str]] = [[] for _ in range(n)]
    load = [0.0] * n
    for rel in sorted(files(), key=lambda r: (-weight(r), r)):
        i = min(range(n), key=lambda k: (load[k], k))
        shards[i].append(rel)
        load[i] += weight(rel)
    return [sorted(s) for s in shards]


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not all(a.isdigit() for a in argv) or not 1 <= int(argv[0]) <= int(argv[1]):
        print("usage: test_shard.py <shard, from 1> <number of shards>", file=sys.stderr)
        return 2
    for rel in split(int(argv[1]))[int(argv[0]) - 1]:
        print(f"development-and-testing/tests/{rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
