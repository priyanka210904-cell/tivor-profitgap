"""Step 3 (reading recipe), batch 1 of the recipe rework (2026-11-13). A retry used to get exactly the inputs of the
failed try, so the writer repeated its mistake until a person stepped in; and the writer saw only the first 80 and
last 25 rows, so a subtotal, heading or broken row in the middle was never seen.

A) A retry is served what went wrong: the previous plan, each failed check with code's note, the rows the checks
   point to as printed, code's likely causes, and the tester's problems. Facts only, never the answer (W7).
B) The sample also shows one example of every row shape the first and last rows do not (totals, headings, notes,
   rows whose date or amount does not read), capped.
"""

import pytest

from services.orchestrator import recipe_step, views

FAILED_TIE = {
    "passed": False,
    "checks": [{"check_id": "A-03", "pass": True, "note": "Line footing"},
               {"check_id": "A-11", "pass": False, "note": 'Flags and controls: {"problems": ["printed_grand_total missing"]}'},
               {"check_id": "A-13", "pass": False, "note": 'Unresolved flags block: {"open": {"R-0039": ["date_impossible"]}}'}],
    "problem_rows": {"R-0039": "Sales!41 | A41: Total for April | E41: 1,20,450.00"},
    "diagnosis": [{"check_id": "A-01", "where": "grand_total",
                   "causes": ["subtotal_counted_as_record: 'Total for April' prints this amount"]}],
}
PREVIOUS = {"recipe": {"schema": "pg.recipe.v1", "doc_type": "sales_register", "columns": {"amount": {"col": 5}}},
            "tester": {"checklist": {"totals": {"verdict": "problem", "note": "the grand total row is read as a sale"}},
                       "findings": [{"severity": "blocking", "kind": "totals", "text": "row 41 is a subtotal"}]}}


# --- A) retry feedback -------------------------------------------------------------------------------------------------

def test_the_feedback_names_the_failed_checks_the_rows_the_causes_the_plan_and_the_tester():
    text = recipe_step.retry_feedback(2, FAILED_TIE, PREVIOUS)
    assert "try 1" in text
    assert "A-11" in text and "printed_grand_total missing" in text and "A-13" in text
    assert "A-03" not in text                                               # passed checks are not listed
    assert "R-0039" in text and "Sales!41 | A41: Total for April | E41: 1,20,450.00" in text
    assert "subtotal_counted_as_record" in text
    assert '"doc_type": "sales_register"' in text                           # the plan it wrote last time
    assert "the grand total row is read as a sale" in text and "row 41 is a subtotal" in text
    assert "facts" in text.lower()                                          # what it is: facts, not the answer


def test_a_first_try_or_a_try_with_nothing_wrong_gets_no_feedback():
    assert recipe_step.retry_feedback(1, FAILED_TIE, PREVIOUS) is None
    assert recipe_step.retry_feedback(2, None, {"recipe": None, "tester": None}) is None
    assert recipe_step.retry_feedback(2, {"passed": True, "checks": []}, {"recipe": {}, "tester": None}) is None


def test_a_second_try_is_served_the_feedback_beside_the_sample_and_the_guide(monkeypatch):
    slices = []
    monkeypatch.setattr(recipe_step, "_structured", lambda ctx: None)
    monkeypatch.setattr(recipe_step, "_fingerprint", lambda ctx: "csv:abc")
    monkeypatch.setattr(recipe_step, "template_for", lambda conn, fp: None)
    monkeypatch.setattr(recipe_step, "hand_map", lambda conn, step: None)
    monkeypatch.setattr(recipe_step.hooks, "get", lambda name: (lambda conn, job, file: ["s1"]) if name == "sample_slices" else None)
    monkeypatch.setattr(recipe_step, "add_slice", lambda conn, **kw: slices.append(kw) or f"x{len(slices)}")
    monkeypatch.setattr(recipe_step, "previous_try", lambda ctx: (FAILED_TIE, PREVIOUS))

    class Conn:
        def execute(self, *a):
            class R:
                def fetchone(self):
                    return ("xlsx",)
            return R()

    from types import SimpleNamespace
    ctx = SimpleNamespace(conn=Conn(), job={"id": "j"}, step={"id": "s", "file_id": "f", "attempt": 2}, tasks=[])
    [task] = recipe_step.RecipeStep().make_tasks(ctx)
    assert [s["kind"] for s in slices] == ["fact_sheet", "fact_sheet"]       # the guide, then the feedback
    assert "A-11" in slices[1]["content"] and task["input_slice_ids"] == ["s1", "x1", "x2"]

    slices.clear()
    ctx.step["attempt"] = 1
    [task] = recipe_step.RecipeStep().make_tasks(ctx)
    assert len(slices) == 1 and task["input_slice_ids"] == ["s1", "x1"]     # a first try: no feedback


# --- B) every row shape in the sample ------------------------------------------------------------------------------------

def _inv(rows):
    cells, out = {}, []
    for n, texts in enumerate(rows, start=1):
        ids = []
        for j, t in enumerate(texts):
            if t == "":
                ids.append(None)
                continue
            cid = f"c{n}_{j}"
            cells[cid] = {"printed_text": t, "locator": {"cell": f"{chr(65 + j)}{n}"}}
            ids.append(cid)
        out.append({"line": n, "cells": ids})
    return {"rows": out, "cells": cells, "engine": "a"}


def _register(n_records, odd_at):
    rows = [["Invoice", "Date", "Customer", "Amount"]]
    for k in range(n_records):
        rows.append([f"S-{k:04d}", "01-04-2025", f"Customer {k % 7}", "1,250.00"])
        if k == odd_at:
            rows.append(["", "", "Total for April", "1,20,450.00"])         # a subtotal row, in the middle
            rows.append(["S-9999", "31-02-2025", "Customer X", "abc"])       # a date and an amount that do not read
            rows.append(["Notes: goods once sold are not returned", "", "", ""])
    rows.append(["", "", "Grand Total", "3,75,000.00"])
    return rows


def test_the_sample_shows_each_row_shape_the_first_and_last_rows_do_not():
    inv = _inv(_register(300, odd_at=150))
    text = "\n".join(views.view_lines(inv, sample=True))
    assert "Total for April" in text and "31-02-2025" in text and "Notes: goods once sold" in text
    assert "Grand Total" in text                                             # the last rows, as before
    assert text.count("Customer 3") < 60                                     # ordinary rows are not all repeated


def test_the_extra_rows_are_capped_and_say_how_many_rows_were_left_out():
    rows = [["Invoice", "Date", "Amount"]] + [[f"S-{k}", "01-04-2025", "10.00"] for k in range(400)]
    for k in range(200):                                                     # 200 different shapes in the middle
        rows.insert(150 + k, ["x"] * (k % 5 + 1) + [""] * 3 + [f"note {k}"] * (k % 3))
    lines = views.view_lines(_inv(rows), sample=True)
    extra = [ln for ln in lines if ln.startswith("... ")]
    assert len(lines) <= views.HEAD_ROWS + views.TAIL_ROWS + views.SHAPE_ROWS + 3
    assert extra and "not shown" in extra[0]


@pytest.mark.parametrize("text,kind", [("1,20,450.00", "N"), ("(1,250.00)", "N"), ("01-04-2025", "D"),
                                       ("Apr 1, 2025", "D"), ("Total for April", "T"), ("Grand Total", "T"),
                                       ("Customer 3", "W")])
def test_a_cell_is_seen_as_number_date_total_word_or_text(text, kind):
    assert views.cell_kind(text) == kind


# --- A) code keeps the rows and causes behind a failed check, for the next try ---------------------------------------

def test_a_failed_check_keeps_the_rows_it_names_and_codes_likely_causes(monkeypatch):
    from services.orchestrator import reading
    inv = _inv([["Invoice", "Date", "Amount"], ["S-1", "01-04-2025", "10.00"], ["", "Total for April", "10.00"]])
    ext = {"records": [{"record_id": "R-0001", "inventory_ids": ["c2_0", "c2_1", "c2_2"]},
                       {"record_id": "R-0002", "inventory_ids": ["c3_1", "c3_2"]}]}
    result = {"checks": [{"check_id": "A-13", "passed": False, "evidence": {"open": {"R-0002": ["date_impossible"]}}},
                         {"check_id": "A-03", "passed": True, "evidence": {"R-0001": "fine"}}]}
    monkeypatch.setattr(reading.layer_a, "diagnose", lambda res, e, i: [
        {"check_id": "A-01", "where": "closing", "difference": "10.00",
         "signatures": [{"cause": "subtotal_counted_as_record", "detail": "'Total for April' prints this amount"}]}])
    rows, diagnosis = reading.explain_failures(result, ext, inv)
    assert rows == {"R-0002": "3 | B3: Total for April | C3: 10.00"}             # only failed checks' records
    assert diagnosis == [{"check_id": "A-01", "where": "closing",
                          "causes": ["subtotal_counted_as_record: 'Total for April' prints this amount"]}]
