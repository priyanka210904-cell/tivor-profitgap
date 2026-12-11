"""The public Crown Crafts FY2022-FY2024 statements CSV (SEC filings; one row per line and period) read with the plan
in fixtures/recipes/crown_fs_csv.json. Truth is the file's own printed totals (N9): every one of them foots against
its own period's lines, to the dollar, with no tolerance (N7).

The file's unit column calls the three common-stock rows "USD per share"; the equity totals tie only when they are
read in thousands like the rest. A plan that believes the unit column fails the footing of total equity, so the
mismatch cannot pass unseen.
"""

from __future__ import annotations

import copy
import re
import json
from pathlib import Path

from test_reader_batch3 import _checks, _read

from pg.recipes.grammar import check_recipe

HERE = Path(__file__).resolve().parents[1]
CSV = HERE.parent / "testdata/us/corpus/crown_crafts_FY2022-FY2024_statements.csv"
PLAN = json.loads((HERE / "fixtures/recipes/crown_fs_csv.json").read_text(encoding="utf-8"))
ENDS = ["2024-03-31", "2023-04-02", "2022-04-03"]


def _run(plan):
    inv, ext = _read(CSV.read_bytes(), "csv", plan)
    return ext, _checks(inv, ext)


def test_the_plan_is_valid_and_every_printed_total_foots_in_every_period():
    assert check_recipe(PLAN) == []
    ext, checks = _run(PLAN)
    assert ext["status"] == "extracted" and ext["flags"] == []
    a03 = checks["A-03"]
    assert a03["passed"] is True, a03["evidence"].get("problems")
    assert a03["evidence"]["totals"] == a03["evidence"]["footed"] == 60   # 20 printed totals x 3 years
    assert all(c["passed"] is not False for c in checks.values())


def test_the_statement_totals_are_the_printed_ones_per_period():
    ext, _ = _run(PLAN)
    printed = {   # the CSV's own rows, in thousands, FY2024 / FY2023 / FY2022
        "revenue": ["87632", "75053", "87360"], "net_income": ["4894", "5650", "9918"],
        "total_assets": ["82706", "90972", "60155"], "total_equity": ["51601", "49214", "45801"],
        "cash_beginning": ["1742", "1598", "613"], "cash_ending": ["829", "1742", "1598"],
        "net_cash_operating": ["7084", "7738", "8264"]}
    for name, values in printed.items():
        assert ext["controls"][name] == {end: v + "000" for end, v in zip(ENDS, values)}, name


def test_the_step_5_tester_is_shown_every_control_with_its_value_and_its_printed_place():
    """Found by the Crown rehearsal (2026-11-27): a total kept per period was served with the value None (the lookup
    wanted one name level more than the store holds), and the footed totals with no place, so the tester could only
    answer "cannot see"."""
    from pg.checks.layer_d import _value, control_ids

    inv, ext = _read(CSV.read_bytes(), "csv", PLAN)
    ids = control_ids(ext)
    assert len([i for i in ids if re.match(r"controls\.total\d+\.", i)]) == 60
    for vid in ids:
        value, cid, _, _ = _value(ext, inv, vid)
        assert value is not None and cid is not None, vid
        printed = inv["cells"][cid]["printed_text"]
        assert value in (printed, printed + "000"), (vid, value, printed)


def test_reading_the_common_stock_as_per_share_fails_the_equity_footing():
    plan = copy.deepcopy(PLAN)
    plan["scale"]["per_line_exceptions"].append({"label_regex": "^Common stock", "scale": "units"})
    _, checks = _run(plan)
    assert checks["A-03"]["passed"] is False
    failed = {p["total"] for p in checks["A-03"]["evidence"]["problems"]}
    # equity fails; its lines stay open, so the total of liabilities and equity above it fails as well
    assert failed == {"Total shareholders' equity", "Total Liabilities and Shareholders' Equity"}
