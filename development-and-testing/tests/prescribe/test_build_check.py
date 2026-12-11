"""Prescribe P3-b: the human build check, reminders and the Opportunities board (`pg.prescribe.build_check`).

Spec: CLAUDE.md §0 items 4-6, §9.2 item 121; build/10-TIVOR-SOLUTIONS.md §6 (ST-17..19, ST-35, ST-37..39, ST-41,
ST-51); 02 DDL `build_checks`, `opportunities`; 04 step 10b (P10b-5..7).

- Only a builder or an admin answers; the AI never answers (the MCP commit needs the person's nonce, tested in
  development-and-testing/tests/mcp/test_solution_tools.py). Answers are `yes` or `not_now` only; `yes` needs the whole estimate; an answer
  against the recommendation needs a reason; `not_now` needs "Why not now?".
- `yes` -> solution confirmed + client_visible, Opportunities card at stage `proposed`; `not_now` -> left out.
- The card carries no client or party name, and a code-suggested build time with its basis.
- Reminders: job owner or admin, at most once per 4 hours per check, in-app, no client data, audited.
- Board: admin or builder; any stage move with a required note, audited, history kept; client names to admins only.
- Request a quote: one click moves the card to `client_interested` and records the request (no email is sent);
  a second click within 24 hours adds nothing; no price or payback anywhere in the answer.

Synthetic data only (S6). Part a's solution rows are written here directly. Applying an answer runs part a's real
pg.prescribe.solutions.apply_build_check_answer; only its projection_spec is given a registered kitchen spec when
the synthetic solution has no projections row (these fixtures have no locked numbers to bind one to).
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api import mock
from services.orchestrator.queue import post_task

ALL_DAY = json.dumps({"tz": "UTC", "start": "00:00", "end": "23:59"})


@pytest.fixture(autouse=True)
def part_a_projection(monkeypatch):
    """Part a's real apply needs a projection spec; synthetic solutions here have no projections row."""
    from pg.prescribe import projection as pj
    from pg.prescribe import solutions as part_a
    from tests.prescribe.test_projection import KITCHEN_BASELINE, KITCHEN_BUILD, KITCHEN_FACTS

    real = part_a.projection_spec

    def spec(conn, solution_id, **kw):
        got = real(conn, solution_id, **kw)
        return got if got is not None else pj.prepare("kitchen_cost_tracker", baseline=KITCHEN_BASELINE,
                                                      builder_estimate=KITCHEN_BUILD, facts=KITCHEN_FACTS,
                                                      country="US", currency="USD")
    monkeypatch.setattr(part_a, "projection_spec", spec)


def bc():
    from pg.prescribe import build_check
    return build_check


# --- a synthetic world: job, solution waiting for a build check, its recommendation, the check ---------------------

def new_person(conn, roles=("analyst",), member_of: str | None = mock.CLIENT_ID) -> tuple[str, str]:
    email = f"bc-{uuid.uuid4().hex[:10]}@tivor.local"
    uid = str(conn.execute(
        """INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
           VALUES (%s, %s, %s, %s::role_t[], %s::jsonb) RETURNING id""",
        (f"test-{email}", email, f"Test {roles[0].title()} {email[3:7]}", list(roles), ALL_DAY)).fetchone()[0])
    if member_of:
        conn.execute("INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)",
                     (member_of, uid, mock.ADMIN_ID))
    conn.execute("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
                    VALUES (%s, now(), 'web_heartbeat')""", (uid,))
    return uid, email


def spec_json(**extra) -> bytes:
    spec = {
        "solution_id": "sol-1", "solution_name": "Collections assistant", "pattern_id": "collections_assistant",
        "kinds": ["ai_assistant", "automation"], "currency": "USD",
        "problem_summary": "Customers pay late, and nobody follows up until the money is badly overdue.",
        "what_it_does": ["Puts a pay-online link on every invoice", "Sends reminders before and after the due date",
                         "Marks payments received from the bank"],
        "users": [{"role": "Accounts lead", "use": "Works the morning call list"}],
        "data_in": [{"system": "QuickBooks Online", "what": "Open invoices"}],
        "data_out": [{"what": "Reminder emails", "to": "Customers"}],
        "integrations": [{"system": "QuickBooks Online", "direction": "read", "method": "connection", "note": ""}],
        "hardware": [],
        "ai_parts": [{"what": "Drafts each reminder", "person_approves": "The accounts lead approves the wording once"}],
        "out_of_scope": ["Changing credit terms"],
        "builder_questions": ["Can we read their invoices every day?"],
        "reuse": {"past_builds": [], "components": [], "none_found": "yes"},
    }
    spec.update(extra)
    return json.dumps(spec).encode()


def make_check(conn, *, owner_id: str, client_id: str = mock.CLIENT_ID, recommend: str = "yes",
               strength: str = "weak", country: str = "US", spec: bytes | None = None,
               wait_hours: int | None = 24, job_status: str = "running", rec: bool = True) -> dict:
    """One solution waiting for its build check. Returns the ids."""
    job = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot)
           VALUES (%s, %s, %s, %s, 'synthetic', 'claude', %s, '{}') RETURNING id""",
        (client_id, f"BC-{uuid.uuid4().hex[:8]}", owner_id, mock.REVIEWER_ID, job_status)).fetchone()[0])
    task = post_task(conn, job_id=job, step_no=10, sub_step="b", kind="build_spec", role_class="worker",
                     input_slice_ids=[], prompt_id="build_spec", prompt_version="v1", schema_id="build_spec",
                     schema_version="v1", model_tier="standard", priority=100, efm_version=1)
    conn.execute("UPDATE tasks SET status = 'accepted' WHERE id = %s", (task,))   # its work is done; not in any queue
    sol = str(conn.execute(
        """INSERT INTO solutions (job_id, client_id, efm_version, problem_id, ordinal, options, pattern_id, kinds,
                                  name_enc, story_enc, status)
           VALUES (%s, %s, 1, %s, 1, '[{"option_key":"A","pattern_id":"collections_assistant"}]',
                   'collections_assistant', ARRAY['ai_assistant','automation'], %s, %s, 'waiting_build_check')
           RETURNING id""",
        (job, client_id, f"F-{uuid.uuid4().hex[:6]}", b"Collections assistant", b'{"parts":"synthetic"}')).fetchone()[0])
    code = conn.execute("SELECT code FROM clients WHERE id = %s", (client_id,)).fetchone()[0]
    scale = json.dumps([{"label": "Sales per year", "display": "$4.9M", "tag": "V"},
                        {"label": "Locations", "display": "3", "tag": "V"}]).encode()
    check = str(conn.execute(
        """INSERT INTO build_checks (solution_id, job_id, client_id, client_code, industry_pack_id, country, spec_enc,
                                     scale_enc, created_by_task, wait_until)
           VALUES (%s, %s, %s, %s, 'services', %s, %s, %s, %s,
                   CASE WHEN %s::int IS NULL THEN NULL ELSE now() + make_interval(hours => %s::int) END)
           RETURNING id""",
        (sol, job, client_id, code, country, spec or spec_json(), scale, task, wait_hours, wait_hours)).fetchone()[0])
    rec_id = None
    if rec:
        rec_id = str(conn.execute(
            """INSERT INTO recommendations (job_id, client_id, subject_type, subject_id, option_id, strength,
                                            reasoning_enc, counter_evidence_enc, flip_condition_enc, created_by_task,
                                            efm_version)
               VALUES (%s, %s, 'build_check', %s, %s, %s, %s, %s, %s, %s, 1) RETURNING id""",
            (job, client_id, check, recommend, strength, b"The pattern fits and needs no new hardware.",
             b"No similar past build was found.", b"A failed first connection test would change our mind.",
             task)).fetchone()[0])
        conn.execute("""INSERT INTO recommendation_evidence (rec_id, client_id, ordinal, kind, ref, printed_value_enc,
                                                             confirmed, confirmed_at)
                        VALUES (%s, %s, 1, 'pattern', '{"pattern_id":"collections_assistant"}', %s, true, now())""",
                     (rec_id, client_id, b"Collections assistant (draft pattern)"))
        conn.execute("UPDATE recommendations SET status = 'shown' WHERE id = %s", (rec_id,))
        conn.execute("UPDATE build_checks SET rec_id = %s WHERE id = %s", (rec_id, check))
    return {"job": job, "task": task, "solution": sol, "check": check, "rec": rec_id, "client": client_id,
            "client_code": code}


def client_name(conn, client_id: str = mock.CLIENT_ID) -> str:
    return conn.execute("SELECT name FROM clients WHERE id = %s", (client_id,)).fetchone()[0]


YES = {"answer": "yes", "weeks_low": "6", "weeks_high": "8", "cost_low": "18000.00", "cost_high": "26000.00",
       "running_monthly": "400.00", "team": "One full-stack developer and one part-time data engineer",
       "risks": "Their invoice export may change", "reuse": "Nothing yet", "reason": None}
NOT_NOW = {"answer": "not_now", "reason": "We have no one free to build it this quarter."}

BUILDER = ("builder",)
ADMIN = ("admin",)


@pytest.fixture()
def people():
    with connect() as conn:
        owner, _ = new_person(conn)
        builder, _ = new_person(conn, BUILDER, member_of=None)
        other, _ = new_person(conn)
    return {"owner": owner, "builder": builder, "other": other, "admin": mock.ADMIN_ID}


@pytest.fixture()
def world(people):
    with connect() as conn:
        ids = make_check(conn, owner_id=people["owner"])
    yield ids | people
    with connect() as conn:
        conn.execute("UPDATE build_checks SET status = 'cancelled' WHERE id = %s AND status = 'waiting'", (ids["check"],))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (ids["job"],))


def _reason(fn, *a, **kw) -> str:
    with pytest.raises(TivorError) as e:
        fn(*a, **kw)
    return e.value.reason


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _strings(v)


# --- the card (10 §6.2, §6.8; CLAUDE.md §0 item 6) -----------------------------------------------------------------

def test_the_card_holds_the_spec_and_never_the_client_name(world) -> None:
    with connect() as conn:
        card = bc().get_card(conn, world["check"], roles=BUILDER)
        name = client_name(conn)
    assert card["name"] == "Collections assistant"
    assert card["problem"].startswith("Customers pay late")
    assert card["client_code"] == world["client_code"]
    assert card["scale"][0] == {"label": "Sales per year", "display": "$4.9M", "tag": "V"}
    assert card["what_it_does"] and card["users"] and card["ai_parts"][0]["person_approves"]
    assert [o["key"] for o in card["answer_options"]] == ["yes", "not_now"]
    assert [o["label"] for o in card["answer_options"]] == ["Yes, we can build it", "Not now"]
    assert card["recommendation"]["option_key"] == "yes" and card["recommendation"]["strength"] == "weak"
    assert card["reuse"]["none_found"] is True
    assert not any(name.lower() in s.lower() for s in _strings(card)), "the client's name reached the card"
    assert "partner" not in json.dumps(card)                 # C7 #7: no partner answer, no partner_note


def test_the_card_shows_a_code_suggested_build_time_with_its_basis(world) -> None:
    with connect() as conn:
        card = bc().get_card(conn, world["check"], roles=ADMIN)
    s = card["suggested_build_time"]
    assert s["text"].startswith("Suggested: ") and "weeks" in s["text"] and "effort band" in s["text"]
    assert s["basis"]["pattern_id"] == "collections_assistant"
    assert int(s["low"]) >= 1 and int(s["low"]) <= int(s["high"])          # whole weeks as strings (N3)
    assert isinstance(s["low"], str) and isinstance(s["basis"]["similar_builds"], str)
    assert "starting point, not a quote" in card["typical_effort"]["text"]


def test_suggested_weeks_combine_the_band_and_past_builds() -> None:
    m = bc()
    assert m.suggest_weeks_from([(4, 6)], []) == (4, 6)
    assert m.suggest_weeks_from([(4, 6)], [(6, 10)]) == (5, 8)
    assert m.suggest_weeks_from([(4, 6), (6, 8)], [(6, 10), (8, 12)]) == (6, 10)
    assert m.suggest_weeks_from([], []) is None
    assert m.suggest_weeks_from([], [(3, 5)]) == (3, 5)


def test_a_card_naming_the_client_is_refused(people) -> None:
    with connect() as conn:
        name = client_name(conn)
        ids = make_check(conn, owner_id=people["owner"],
                         spec=spec_json(problem_summary=f"{name} has customers who pay late."))
        reason = _reason(bc().get_card, conn, ids["check"], roles=BUILDER)
    assert reason == "REFUSED_PREFLIGHT"


def test_a_card_naming_a_party_of_the_job_is_refused(people, tmp_path) -> None:
    """Task C2 (05 §6.12, 10 §6.8): a real party name planted in the card is refused. The party's name is stored
    the way step 7 stores it (pseudonyms.real_name_enc, encrypted with the client's key); before Task C the scan
    read those bytes as plain text, so a party name could never match (PROGRESS.md D130)."""
    from pg.labels import db as labels_db

    party = "Harbourline Freight Co"                                          # made up
    (tmp_path / "names.json").write_text(json.dumps(
        [{"party_key": "PK-0001", "normalised": "harbourline freight co", "name_as_printed": party}]),
        encoding="utf-8")
    with connect() as conn:
        clean = make_check(conn, owner_id=people["owner"])
        assert labels_db.record_pseudonyms(conn, clean["job"], tmp_path)["written"] == 1
        assert bc().get_card(conn, clean["check"], roles=BUILDER)["name"]       # control: no name, served
        named = make_check(conn, owner_id=people["owner"],
                           spec=spec_json(problem_summary=f"Deliveries from {party} arrive late every month."))
        labels_db.record_pseudonyms(conn, named["job"], tmp_path)
        reason = _reason(bc().get_card, conn, named["check"], roles=BUILDER)
        stored = bytes(conn.execute("SELECT real_name_enc FROM pseudonyms WHERE job_id = %s",
                                    (named["job"],)).fetchone()[0])
    assert reason == "REFUSED_PREFLIGHT"
    assert party.encode() not in stored                                       # the scan had to decrypt it


def test_only_builders_and_admins_read_the_queue_and_cards(world) -> None:
    with connect() as conn:
        assert _reason(bc().list_checks, conn, roles=("analyst",)) == "REFUSED_ROLE"
        assert _reason(bc().get_card, conn, world["check"], roles=("reviewer",)) == "REFUSED_ROLE"
        assert _reason(bc().get_card, conn, str(uuid.uuid4()), roles=BUILDER) == "NOT_FOUND"
        assert _reason(bc().get_card, conn, "not-a-uuid", roles=BUILDER) == "NOT_FOUND"


def test_the_queue_lists_waiting_checks_without_client_names(world) -> None:
    with connect() as conn:
        out = bc().list_checks(conn, roles=BUILDER, filter="waiting", page=1, page_size=200)
        name = client_name(conn)
    row = next(c for c in out["checks"] if c["build_check_id"] == world["check"])
    assert row["name"] == "Collections assistant" and row["industry"] == "Professional services & agencies"
    assert row["country"] == "United States" and row["hardware"] is False
    assert row["kinds_text"] and row["hours_left"] is not None
    assert not any(name.lower() in s.lower() for s in _strings(out))
    assert set(out["counts"]) == {"waiting", "answered", "all"}


def test_an_empty_queue_returns_the_fixed_shape() -> None:
    """ST-51 / 04 §6.7: `{checks: [], next_check_at: null, message}`."""
    with connect() as conn:
        out = bc().list_checks(conn, roles=BUILDER, filter="answered", page=99999)
    assert out["checks"] == [] and out["next_check_at"] is None and out["message"]
    with pytest.raises(TivorError):
        with connect() as conn:
            bc().list_checks(conn, roles=BUILDER, filter="partner")


# --- answers (10 §6.4, §6.5; ST-19, ST-37; P10b-5..7) ---------------------------------------------------------------

def test_yes_confirms_the_solution_and_adds_it_to_the_board(world) -> None:
    with connect() as conn:
        out = bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES, via="web")
        assert out["build_check"]["status"] == "answered" and out["build_check"]["followed"] is True
        assert out["solution"]["status"] == "confirmed"
        sol = conn.execute("SELECT status, client_visible, left_out_reason FROM solutions WHERE id = %s",
                           (world["solution"],)).fetchone()
        row = conn.execute("""SELECT answer, weeks_low, weeks_high, currency, cost_low::text, answered_by::text,
                                     answered_via FROM build_checks WHERE id = %s""", (world["check"],)).fetchone()
        opp = conn.execute("SELECT stage, solution_id::text, job_id::text FROM opportunities WHERE build_check_id = %s",
                           (world["check"],)).fetchone()
        rec = conn.execute("SELECT decided_option_id, followed FROM recommendations WHERE id = %s",
                           (world["rec"],)).fetchone()
        audit = conn.execute("""SELECT outcome::text, reason FROM audit_events WHERE action = 'build_check.answer'
                                AND user_id = %s ORDER BY seq DESC LIMIT 1""", (world["builder"],)).fetchone()
        told = conn.execute("""SELECT kind, text FROM notifications WHERE user_id = %s AND job_id = %s""",
                            (world["owner"], world["job"])).fetchall()
    assert sol == ("confirmed", True, None)
    assert row == ("yes", 6, 8, "USD", "18000.000000", world["builder"], "web")
    assert opp == ("proposed", world["solution"], world["job"])
    assert rec == ("yes", True)
    assert audit[0] == "ok" and "yes" in audit[1]
    assert [k for k, _ in told] == ["build_check_answered"]
    assert not any(c.isdigit() for _, t in told for c in t), "the notification carries no figures"


def test_not_now_keeps_the_solution_away_from_the_client(world) -> None:
    with connect() as conn:
        bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER,
                    args=NOT_NOW | {"reason": "No one free this quarter."}, via="web")
        sol = conn.execute("SELECT status, client_visible, left_out_reason FROM solutions WHERE id = %s",
                           (world["solution"],)).fetchone()
        opp = conn.execute("SELECT count(*) FROM opportunities WHERE build_check_id = %s", (world["check"],)).fetchone()
        rec = conn.execute("SELECT decided_option_id, followed, override_reason_enc FROM recommendations WHERE id = %s",
                           (world["rec"],)).fetchone()
    assert sol == ("not_now", False, "not_now")
    assert opp == (0,)
    assert rec[0] == "not_now" and rec[1] is False and bytes(rec[2]).decode() == "No one free this quarter."


@pytest.mark.parametrize("args, why", [
    ({k: v for k, v in YES.items() if k not in ("weeks_low", "weeks_high")}, "yes without weeks"),
    ({**YES, "cost_low": None}, "yes without a cost"),
    ({**YES, "team": None}, "yes without a team"),
    ({**YES, "risks": ""}, "yes without risks"),
    ({**YES, "reuse": "  "}, "yes without reuse"),
    ({**YES, "weeks_low": "9", "weeks_high": "8"}, "low weeks above high"),
    ({**YES, "weeks_low": "0"}, "zero weeks"),
    ({**YES, "weeks_high": "105"}, "weeks above the cap"),
    ({**YES, "weeks_low": "6.5"}, "weeks not whole"),
    ({**YES, "cost_high": "1000000.01"}, "cost above the currency cap"),
    ({**YES, "cost_low": "30000", "cost_high": "26000"}, "low cost above high"),
    ({**YES, "cost_low": "0"}, "zero build cost"),
    ({**YES, "cost_low": "-5"}, "negative cost"),
    ({**YES, "cost_low": "1e4"}, "not a plain decimal"),
    ({**YES, "running_monthly": "30000"}, "running cost above the build cost"),
    ({**YES, "team": "ab"}, "team too short"),
    ({"answer": "not_now"}, "not now without a reason"),
    ({"answer": "not_now", "reason": "no"}, "reason too short"),
    ({"answer": "partner", "reason": "A partner would build it."}, "no partner answer (C7 #7)"),
    ({**YES, "partner_note": "x"}, "no partner_note field (C7 #7)"),
    ({**YES, "weeks_low": 6}, "numbers travel as strings"),
])
def test_answer_validation(world, args, why) -> None:
    with connect() as conn:
        assert _reason(bc().answer, conn, world["check"], user_id=world["builder"], roles=BUILDER, args=args,
                       via="web") == "SCHEMA", why
        assert conn.execute("SELECT status FROM build_checks WHERE id = %s", (world["check"],)).fetchone()[0] == "waiting"


def test_an_answer_against_the_recommendation_needs_a_reason(people) -> None:
    with connect() as conn:
        ids = make_check(conn, owner_id=people["owner"], recommend="not_now")
        assert _reason(bc().answer, conn, ids["check"], user_id=people["builder"], roles=BUILDER,
                       args=YES, via="web") == "SCHEMA"
        out = bc().answer(conn, ids["check"], user_id=people["builder"], roles=BUILDER,
                          args=YES | {"reason": "We built nearly the same thing last month."}, via="web")
        rec = conn.execute("SELECT followed, override_reason_enc FROM recommendations WHERE id = %s",
                           (ids["rec"],)).fetchone()
    assert out["build_check"]["followed"] is False
    assert rec[0] is False and bytes(rec[1]).decode().startswith("We built nearly")


def test_only_a_builder_or_an_admin_answers(world) -> None:
    with connect() as conn:
        for roles in (("analyst",), ("reviewer",), ("analyst", "reviewer")):
            assert _reason(bc().answer, conn, world["check"], user_id=world["other"], roles=roles, args=YES,
                           via="web") == "REFUSED_ROLE"
        out = bc().answer(conn, world["check"], user_id=mock.ADMIN_ID, roles=("admin", "analyst"), args=YES,
                          via="panel")
    assert out["solution"]["status"] == "confirmed"


def test_the_answer_shows_on_the_card_as_code_made_display_strings(world) -> None:
    with connect() as conn:
        bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES, via="web")
        card = bc().get_card(conn, world["check"], roles=BUILDER)
    a = card["answer"]
    assert a["answer"] == "yes" and a["label"] == "Yes, we can build it"
    assert a["weeks"] == "6–8 weeks"
    assert a["cost"] == "$18,000–$26,000" and a["running"] == "$400 a month"
    assert a["followed"] is True


def test_changing_an_answer_before_delivery_and_not_after(world) -> None:
    with connect() as conn:
        bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES, via="web")
        bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER,
                    args=NOT_NOW | {"reason": "The client's system turned out to be closed."}, via="web")
        sol = conn.execute("SELECT status, client_visible FROM solutions WHERE id = %s", (world["solution"],)).fetchone()
        opp = conn.execute("SELECT stage FROM opportunities WHERE build_check_id = %s", (world["check"],)).fetchone()
        assert sol == ("not_now", False)
        assert opp == ("closed",)                            # never deleted (C7 #32); closed with a note
        conn.execute("UPDATE jobs SET status = 'delivered' WHERE id = %s", (world["job"],))
        assert _reason(bc().answer, conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES,
                       via="web") == "VERSION_MOVED"


def test_a_late_answer_adds_the_card_but_leaves_the_solution_out(world) -> None:
    """ST-18: after expiry the answer is recorded and reaches the board; the delivered outputs do not change."""
    with connect() as conn:
        conn.execute("UPDATE build_checks SET status = 'expired' WHERE id = %s", (world["check"],))
        conn.execute("UPDATE solutions SET left_out_reason = 'no_answer_in_time' WHERE id = %s", (world["solution"],))
        out = bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES, via="web")
        sol = conn.execute("SELECT status, client_visible, left_out_reason FROM solutions WHERE id = %s",
                           (world["solution"],)).fetchone()
        opp = conn.execute("SELECT stage FROM opportunities WHERE build_check_id = %s", (world["check"],)).fetchone()
    assert out["build_check"]["late"] is True
    assert sol == ("waiting_build_check", False, "no_answer_in_time")
    assert opp == ("proposed",)


def test_builder_estimate_for_the_projection(world) -> None:
    with connect() as conn:
        assert bc().builder_estimate(conn, world["solution"]) is None
        bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES, via="web")
        est = bc().builder_estimate(conn, world["solution"])
    assert est == {"weeks_low": 6, "weeks_high": 8, "cost_low": "18000", "cost_high": "26000",
                   "running_monthly": "400", "currency": "USD"}


# --- reminders (10 §6.6; ST-38) ----------------------------------------------------------------------------------------

def test_the_job_owner_reminds_once_per_four_hours(world) -> None:
    with connect() as conn:
        out = bc().remind(conn, world["check"], user_id=world["owner"], roles=("analyst",), channel="web")
        assert out["reminded"] is True and out["next_allowed_at"]
        notes = conn.execute("""SELECT n.text, n.job_id FROM notifications n JOIN users u ON u.id = n.user_id
                                WHERE n.kind = 'build_check_waiting' AND u.id = %s ORDER BY n.created_at DESC""",
                             (world["builder"],)).fetchall()
        name = client_name(conn)
        assert notes and name.lower() not in notes[0][0].lower() and notes[0][1] is None
        assert not any(c.isdigit() for c in notes[0][0])
        err = pytest.raises(TivorError, bc().remind, conn, world["check"], user_id=mock.ADMIN_ID, roles=ADMIN,
                            channel="web")
        assert err.value.reason == "RATE_LIMITED" and int(err.value.details["retry_after_s"]) > 3 * 3600
        conn.execute("UPDATE build_checks SET last_reminded_at = now() - interval '5 hours' WHERE id = %s",
                     (world["check"],))
        assert bc().remind(conn, world["check"], user_id=mock.ADMIN_ID, roles=ADMIN, channel="web")["reminded"]
        audit = conn.execute("""SELECT count(*) FROM audit_events WHERE action = 'build_check.remind'
                                AND user_id = ANY(%s::uuid[])""", ([world["owner"], mock.ADMIN_ID],)).fetchone()[0]
    assert audit >= 2


def test_only_the_job_owner_or_an_admin_reminds(world) -> None:
    with connect() as conn:
        assert _reason(bc().remind, conn, world["check"], user_id=world["other"], roles=("analyst",),
                       channel="web") == "REFUSED_ROLE"
        assert _reason(bc().remind, conn, world["check"], user_id=world["builder"], roles=BUILDER,
                       channel="web") == "REFUSED_ROLE"


def test_an_answered_check_needs_no_reminder(world) -> None:
    with connect() as conn:
        bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES, via="web")
        assert _reason(bc().remind, conn, world["check"], user_id=world["owner"], roles=("analyst",),
                       channel="web") == "VERSION_MOVED"


# --- the Opportunities board (10 §6.9; ST-39) -------------------------------------------------------------------------

@pytest.fixture()
def card(world):
    with connect() as conn:
        bc().answer(conn, world["check"], user_id=world["builder"], roles=BUILDER, args=YES, via="web")
        opp = str(conn.execute("SELECT id FROM opportunities WHERE build_check_id = %s", (world["check"],)).fetchone()[0])
    return world | {"opp": opp}


def test_the_board_shows_client_names_to_admins_only(card) -> None:
    with connect() as conn:
        name = client_name(conn)
        admin = bc().list_opportunities(conn, roles=ADMIN, page_size=500)
        builder = bc().list_opportunities(conn, roles=BUILDER, page_size=500)
    a = next(o for o in admin["opportunities"] if o["opportunity_id"] == card["opp"])
    b = next(o for o in builder["opportunities"] if o["opportunity_id"] == card["opp"])
    assert a["client_name"] == name and a["client_code"] == card["client_code"]
    assert "client_name" not in b and b["client_code"] == card["client_code"]
    assert not any(name.lower() in s.lower() for s in _strings(builder))
    assert a["stage"] == "proposed" and a["stage_text"] == "Proposed"
    assert a["name"] == "Collections assistant" and a["estimate"]["weeks"] == "6–8 weeks"
    assert a["projected"]["note"] == "Projection, not a promise"
    assert admin["quote_request_to"] == "info@tivor.us"
    assert [s["id"] for s in admin["stages"]] == ["proposed", "client_interested", "building", "live", "closed"]


def test_only_admins_and_builders_see_or_move_the_board(card) -> None:
    with connect() as conn:
        assert _reason(bc().list_opportunities, conn, roles=("analyst",)) == "REFUSED_ROLE"
        assert _reason(bc().update_opportunity, conn, card["opp"], user_id=card["other"], roles=("reviewer",),
                       stage="building", note="Starting next week", via="web") == "REFUSED_ROLE"


def test_a_stage_move_needs_a_note_and_a_known_stage(card) -> None:
    with connect() as conn:
        for stage, note in (("building", ""), ("building", "ok"), ("won", "The client signed"), ("partner", "x y z")):
            assert _reason(bc().update_opportunity, conn, card["opp"], user_id=card["builder"], roles=BUILDER,
                           stage=stage, note=note, via="web") == "SCHEMA"
        assert conn.execute("SELECT stage FROM opportunities WHERE id = %s", (card["opp"],)).fetchone()[0] == "proposed"


def test_every_move_is_kept_and_audited(card) -> None:
    with connect() as conn:
        bc().update_opportunity(conn, card["opp"], user_id=card["builder"], roles=BUILDER, stage="building",
                                note="Kick-off booked for Monday", via="web")
        out = bc().update_opportunity(conn, card["opp"], user_id=mock.ADMIN_ID, roles=ADMIN, stage="live",
                                      note="Running at the client since today", via="panel")
        row = conn.execute("SELECT stage, note_enc, history_enc, updated_by::text FROM opportunities WHERE id = %s",
                           (card["opp"],)).fetchone()
        audits = conn.execute("""SELECT count(*) FROM audit_events WHERE action = 'opportunity.update'
                                 AND user_id = ANY(%s::uuid[])""", ([card["builder"], mock.ADMIN_ID],)).fetchone()[0]
    assert out["opportunity"]["stage"] == "live"
    assert row[0] == "live" and bytes(row[1]).decode() == "Running at the client since today"
    history = json.loads(bytes(row[2]))
    assert [h["stage"] for h in history][-2:] == ["building", "live"]
    assert row[3] == mock.ADMIN_ID and audits >= 2


def test_nothing_moves_a_stage_by_itself(card) -> None:
    """A second confirmed answer or a listing never moves an existing card."""
    with connect() as conn:
        bc().update_opportunity(conn, card["opp"], user_id=card["builder"], roles=BUILDER, stage="building",
                                note="Kick-off booked", via="web")
        bc().list_opportunities(conn, roles=ADMIN)
        bc().answer(conn, card["check"], user_id=card["builder"], roles=BUILDER,
                    args=YES | {"weeks_high": "9"}, via="web")
        assert conn.execute("SELECT stage FROM opportunities WHERE id = %s", (card["opp"],)).fetchone()[0] == "building"


# --- Request a quote (CLAUDE.md §0 item 4; ST-41) ---------------------------------------------------------------------

def test_request_a_quote_moves_the_card_and_records_the_request(card) -> None:
    with connect() as conn:
        out = bc().request_quote(conn, card["solution"], channel="client")
        again = bc().request_quote(conn, card["solution"], channel="client")
        row = conn.execute("SELECT stage, history_enc FROM opportunities WHERE id = %s", (card["opp"],)).fetchone()
        audit = conn.execute("""SELECT count(*) FROM audit_events WHERE action = 'quote.request'
                                AND client_id = %s AND job_id = %s""", (card["client"], card["job"])).fetchone()[0]
    assert out["stage"] == "client_interested" and out["recorded"] is True
    assert out["quote_request_to"] == "info@tivor.us" and out["fallback"] == "or email info@tivor.us"
    assert out["email_sent"] is False                                  # no email is sent (W11, the brief for P3-b)
    assert again["recorded"] is False and again["stage"] == "client_interested"
    assert row[0] == "client_interested"
    requests = [h for h in json.loads(bytes(row[1])) if h.get("source") == "quote_request"]
    assert len(requests) == 1
    assert audit == 1
    text = json.dumps(out).lower()
    for word in ("cost", "price", "payback", "18000", "26000", "running"):
        assert word not in text, word                                    # C7 #2: no build price, no payback


def test_request_a_quote_uses_the_quote_address_setting(card) -> None:
    with connect() as conn:
        before = conn.execute("SELECT value FROM settings WHERE key = 'quote_request_to'").fetchone()
        conn.execute("""INSERT INTO settings (key, value) VALUES ('quote_request_to', '"quotes@example.test"')
                        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
        try:
            assert bc().quote_request_to(conn) == "quotes@example.test"
            out = bc().request_quote(conn, card["solution"], channel="client")
            assert out["quote_request_to"] == "quotes@example.test"
        finally:
            conn.rollback()
    del before


def test_request_a_quote_only_for_a_confirmed_solution(world) -> None:
    with connect() as conn:
        assert _reason(bc().request_quote, conn, world["solution"], channel="client") == "NOT_FOUND"
        assert _reason(bc().request_quote, conn, str(uuid.uuid4()), channel="client") == "NOT_FOUND"


def test_a_quote_request_does_not_move_a_card_backwards(card) -> None:
    with connect() as conn:
        bc().update_opportunity(conn, card["opp"], user_id=card["builder"], roles=BUILDER, stage="building",
                                note="Kick-off booked", via="web")
        out = bc().request_quote(conn, card["solution"], channel="client")
    assert out["stage"] == "building" and out["recorded"] is True


# --- client views never show a build price or payback (CLAUDE.md §0 item 4) ----------------------------------------

def test_client_safe_strips_internal_figures() -> None:
    m = bc()
    view = {"outputs": [{"id": "gain", "display": "$39,541", "internal": False},
                        {"id": "payback", "display": "14.7 months", "internal": True}],
            "curve": {"internal": True, "points": []}, "estimate": {"cost": "$18,000–$26,000", "internal": True},
            "note": "Projection, not a promise"}
    safe = m.client_safe(view)
    assert safe == {"outputs": [{"id": "gain", "display": "$39,541", "internal": False}],
                    "note": "Projection, not a promise"}
