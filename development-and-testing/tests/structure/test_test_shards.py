"""CI runs the suite in 4 shards (ci.yml `tests`, development-and-testing/scripts/test_shard.py): every test file is
in exactly one shard, so nothing is skipped and nothing runs twice."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "test_shard.py"


def _shard():
    spec = importlib.util.spec_from_file_location("test_shard_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_test_file_is_in_exactly_one_of_the_four_shards():
    mod = _shard()
    shards = mod.split(4)
    every = [f for s in shards for f in s]
    assert sorted(every) == mod.files() and len(every) == len(set(every))
    assert all(shards)


def test_the_shards_carry_about_the_same_weight():
    mod = _shard()
    loads = [sum(mod.weight(f) for f in s) for s in mod.split(4)]
    assert max(loads) <= 1.2 * min(loads)


def test_ci_runs_the_four_shards():
    ci = (Path(__file__).resolve().parents[3] / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "shard: [1, 2, 3, 4]" in ci and "test_shard.py ${{ matrix.shard }} 4" in ci
