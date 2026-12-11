"""Part A1 (2026-10-24): the five owner-approved fact kinds (04 §8; `build/reports/groupA-fact-kinds-draft.md`) read and
checked once by shared code `pg.compute.fact_kinds`: only active, person-recorded facts count; a party is matched by
its normalised name to this job's party key; a fact that fails a check is never used and is listed with its reason;
two facts that disagree about the same thing are both left unused.

A job folder with only `facts.json` and step 7's `names.json` (synthetic names).
"""

from __future__ import annotations

import json

from pg.compute import fact_kinds as F

PERSON = "00000000-0000-4000-8000-000000000002"
NAMES = [("PK-0001", "STATE BANK OF INDIA", "state bank of india"), ("PK-0002", "Prime Packaging", "prime packaging"),
         ("PK-0003", "Sai Agro Industries", "sai agro industries")]


def _fact(fid, kind, subject, v, vtype="text", status="active", recorded_by=PERSON):
    return {"fact_id": fid, "kind": kind, "subject": subject, "statement": "synthetic", "value": {"type": vtype, "v": v},
            "scope": {"periods": []}, "status": status, "recorded_by": recorded_by}


def _read(tmp_path, facts):
    (tmp_path / "step7").mkdir(parents=True, exist_ok=True)
    (tmp_path / "step7" / "names.json").write_text(json.dumps(
        [{"party_key": k, "name_as_printed": p, "normalised": n} for k, p, n in NAMES]), encoding="utf-8")
    (tmp_path / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    return F.read(tmp_path)


FACILITY = {"facility_id": "PC-1", "facility_type": "packing_credit",
            "sanctioned_limit": {"amount": "1500000.00", "currency": "INR"}, "as_at": "2024-04-01",
            "narration_ref": "PCFC"}
SCHEDULE = [{"due_date": "2024-06-30", "principal": "250000.00", "interest": "12500.00", "currency": "INR"},
            {"due_date": "2024-05-31", "principal": "250000.00", "interest": "", "currency": "INR"}]


def test_each_kind_is_read_and_matched_to_this_jobs_party_keys(tmp_path) -> None:
    out = _read(tmp_path, [
        _fact("F-1", "facility", "State Bank of India", FACILITY, "facility"),
        _fact("F-2", "repayment_schedule", "State Bank of India/PC-1", SCHEDULE, "schedule"),
        _fact("F-3", "segment", "Sai Agro Industries", "export", "enum"),
        _fact("F-4", "payment_terms", "Prime Packaging", "45", "count"),
        _fact("F-5", "main_material", "main_material", {"unit": "kg", "suppliers": ["Prime Packaging"], "line_text": ""},
              "main_material")])
    assert out["problems"] == []
    assert out["facilities"] == [{"fact_id": "F-1", "party_key": "PK-0001", "facility_id": "PC-1",
                                  "facility_type": "packing_credit", "limit": "1500000.00", "currency": "INR",
                                  "as_at": "2024-04-01", "narration_ref": "PCFC",
                                  "loan_ledger": ""}]   # B2: no ledger linked
    assert out["schedules"][0]["party_key"] == "PK-0001" and out["schedules"][0]["facility_id"] == "PC-1"
    assert [r["due_date"] for r in out["schedules"][0]["rows"]] == ["2024-05-31", "2024-06-30"]   # in date order
    assert out["segments"] == {"PK-0003": {"fact_id": "F-3", "segment": "export"}}
    assert out["payment_terms"] == {"PK-0002": {"fact_id": "F-4", "days": "45"}}
    assert out["main_material"] == {"fact_id": "F-5", "unit": "kg", "suppliers": ["PK-0002"], "line_text": ""}


def test_only_active_person_recorded_facts_count(tmp_path) -> None:
    out = _read(tmp_path, [_fact("F-1", "segment", "Sai Agro Industries", "export", "enum", status="superseded"),
                           _fact("F-2", "segment", "Sai Agro Industries", "domestic", "enum", recorded_by=None)])
    assert out["segments"] == {} and out["problems"] == []


def test_a_fact_that_fails_a_check_is_never_used_and_says_why(tmp_path) -> None:
    out = _read(tmp_path, [
        _fact("F-1", "facility", "State Bank of India", dict(FACILITY, sanctioned_limit={"amount": "15,00,000",
                                                                                          "currency": "INR"}), "facility"),
        _fact("F-2", "facility", "Nobody Ltd", FACILITY, "facility"),
        _fact("F-3", "payment_terms", "Prime Packaging", "45.5", "count"),
        _fact("F-4", "repayment_schedule", "State Bank of India", [{"due_date": "31/05/2024", "principal": "1",
                                                                   "currency": "INR"}], "schedule"),
        _fact("F-5", "main_material", "main_material", {"unit": "kg", "suppliers": []}, "main_material")])
    assert out["facilities"] == [] and out["payment_terms"] == {} and out["schedules"] == []
    assert out["main_material"] is None
    why = {p["fact_id"]: p["problem"] for p in out["problems"]}
    assert why["F-1"] == "the sanctioned limit is not an exact amount"       # grouped digits are never parsed here
    assert why["F-2"] == "no party named 'Nobody Ltd' in this job"
    assert why["F-3"] == "the terms are not a whole number of days"
    assert why["F-4"].startswith("row 1 needs a due date")
    assert why["F-5"] == "no supplier named"


def test_two_facts_that_disagree_leave_both_unused(tmp_path) -> None:
    out = _read(tmp_path, [_fact("F-1", "segment", "Sai Agro Industries", "export", "enum"),
                           _fact("F-2", "segment", "Sai Agro Industries", "domestic", "enum"),
                           _fact("F-3", "payment_terms", "Prime Packaging", "30", "count"),
                           _fact("F-4", "payment_terms", "Prime Packaging", "30", "count"),       # agree: kept
                           _fact("F-5", "facility", "State Bank of India", FACILITY, "facility"),
                           _fact("F-6", "facility", "State Bank of India", FACILITY, "facility")])
    assert out["segments"] == {} and out["facilities"] == []
    assert out["payment_terms"] == {"PK-0002": {"fact_id": "F-3", "days": "30"}}
    assert {p["fact_id"] for p in out["problems"]} == {"F-1", "F-2", "F-5", "F-6"}


def test_no_facts_file_gives_nothing(tmp_path) -> None:
    assert F.read(tmp_path) == {"facilities": [], "schedules": [], "segments": {}, "payment_terms": {},
                                "customer_terms": None, "main_material": None, "problems": []}


def test_customer_terms_are_the_owners_days_for_all_customers_tagged_a(tmp_path) -> None:
    out = _read(tmp_path, [_fact("F-1", "payment_terms", "all_customers", "30", "count"),
                           _fact("F-2", "payment_terms", "Prime Packaging", "45", "count")])
    assert out["customer_terms"] == {"fact_id": "F-1", "days": "30", "tag": "A"}
    assert out["payment_terms"] == {"PK-0002": {"fact_id": "F-2", "days": "45"}}      # never mixed with suppliers'
    assert out["problems"] == []


def test_customer_terms_that_disagree_or_are_not_whole_days_are_never_used(tmp_path) -> None:
    two = _read(tmp_path, [_fact("F-1", "payment_terms", "all_customers", "30", "count"),
                           _fact("F-2", "payment_terms", "all_customers", "45", "count")])
    assert two["customer_terms"] is None and {p["fact_id"] for p in two["problems"]} == {"F-1", "F-2"}
    bad = _read(tmp_path, [_fact("F-1", "payment_terms", "all_customers", "net 30", "count")])
    assert bad["customer_terms"] is None and bad["problems"][0]["problem"] == "the terms are not a whole number of days"


def test_customer_terms_can_be_entered_in_chat_as_whole_days_only() -> None:
    import pytest

    from pg.core.errors import TivorError
    from services.mcp.tools import client_files as CF

    args = {"kind": "payment_terms", "subject": F.ALL_CUSTOMERS, "statement": "Customers get thirty days.",
            "value": {"type": "count", "v": "30"}, "source": "owner", "channel": "call", "confidence": "owner_stated"}
    assert CF._fact_input(args)["value"] == {"type": "count", "v": "30"}
    for bad in ({"type": "text", "v": "30 days"}, {"type": "count", "v": "30.5"}):
        with pytest.raises(TivorError):
            CF._fact_input(dict(args, value=bad))


def test_the_database_accepts_the_kind() -> None:
    import pytest

    from pg.db.connect import connect, ping
    from pg.db.migrate import migrate

    if not ping():
        pytest.skip("needs Postgres")
    migrate()
    with connect() as conn:
        rule = conn.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = "
                            "'client_facts_kind_check'").fetchone()[0]
    assert "'payment_terms'" in rule and "'credit_terms'" in rule and "'facility'" in rule      # added, none dropped
