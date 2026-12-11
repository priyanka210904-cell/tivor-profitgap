"""Step 3 must accept every control step 6 needs to lock an account ledger (decision 17 stage 1).

Step 6 (`pg.freeze.store.ledger_problems`) refuses an account ledger without its printed `ledger_name`, so the
step-3 grammar may not refuse a reading plan that reads it."""
import json
from pathlib import Path

from pg.recipes.grammar import DOC_TYPE_CONTROLS, check_recipe

ROOT = Path(__file__).resolve().parents[3]


def test_ledger_name_is_a_control_of_an_account_ledger():
    assert {"ledger_name", "balance_side_positive", "opening_balance", "closing_balance"} \
        <= DOC_TYPE_CONTROLS["account_ledger"]


def test_a_ledger_reading_plan_that_reads_the_name_passes_step_3():
    for name in ("sample_in_ledger.json", "sample_in_ledger_b.json"):   # the name rule itself is in constants
        recipe = json.loads((ROOT / "development-and-testing/tests/fixtures/recipes" / name).read_text("utf-8"))
        problems = [p for p in check_recipe(recipe) if p.startswith("controls/")]
        assert problems == [], (name, problems)


def test_an_unknown_ledger_control_is_still_refused():
    recipe = json.loads((ROOT / "development-and-testing/tests/fixtures/recipes/sample_in_ledger.json")
                        .read_text("utf-8"))
    recipe["controls"]["party_name"] = {"label_regex": "^Party,"}
    assert "controls/party_name: not a control of account_ledger" in check_recipe(recipe)
