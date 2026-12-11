"""Read the file, part 3: each failed check names its cause (plan A, plan B, both plans, the file, unclear)."""

from services.orchestrator.gate_step import label_causes


def _f(*ids):
    return [{"check_id": i, "pass": False, "note": "x"} for i in ids]


def _b(*agrees):
    return {"b": {"differences": [{"third_method": {"agrees_with": a}} for a in agrees]}}


def test_a_reading_failing_alone_names_its_plan():
    assert label_causes(_f("a:reader_a"), None) == {"plan_a"}
    assert label_causes(_f("a:reader_b"), None) == {"plan_b"}


def test_both_readings_failing_the_same_while_agreeing_points_at_the_file():
    assert label_causes(_f("a:reader_a", "a:reader_b"), None) == {"file"}
    assert label_causes(_f("a:reader_a", "a:reader_b", "b:readers_agree"), _b("reading_1")) == {"both_plans", "plan_b"}


def test_the_third_read_decides_which_plan_misread():
    assert label_causes(_f("b:readers_agree"), _b("reading_1")) == {"plan_b"}
    assert label_causes(_f("b:readers_agree"), _b("reading_2")) == {"plan_a"}
    assert label_causes(_f("b:readers_agree"), _b("reading_1", "reading_2")) == {"both_plans"}
    assert label_causes(_f("b:readers_agree"), _b("both")) == {"unclear"}


def test_tester_and_twin_failures():
    checks = _f("d:wrong_value:R-1.amount", "d:cannot_see", "c:twins")
    assert label_causes(checks, None) == {"both_plans", "unclear", "file"}
    assert checks[0]["note"].endswith("(cause: both plans)")
