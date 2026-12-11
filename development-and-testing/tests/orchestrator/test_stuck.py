"""`python app.py stuck`: each open row names who acts next. These cases need no database (the note decides)."""

from services.orchestrator.stuck import TEST_OWNER, client_problems, explain


def row(key, status, note="", file_id=None):
    return {"id": "s1", "key": key, "file_id": file_id, "status": status, "note": note, "attempt": 1, "max": 3,
            "rerun": None}


def test_a_client_without_systems_is_a_setup_job():
    actor, text = explain(None, row("0", "working", "blocked: the checklist is built from the client's systems and "
                                                    "bank accounts; add them to the client first"), {"0"})
    assert actor == "SETUP" and "add its accounting system" in text


def test_the_owner_saying_all_files_are_in_is_yours():
    assert explain(None, row("1", "working", "waiting for the job owner to say all the files are in"), {"1"})[0] == "YOU"
    assert explain(None, row("2", "waiting_person"), {"2"}) == ("YOU", "Job page -> approve or change the scope.")


def test_a_step_waiting_for_its_check_is_ai_work():
    assert explain(None, row("8a", "working", "blocked: waiting for the check of the proposed matches"), {"8a"})[0] == "AI"


def test_a_step_with_no_definition_is_code_and_a_stale_one_waits():
    assert explain(None, row("11", "ready"), {"10"})[0] == "CODE"
    assert explain(None, row("3", "stale"), {"3"})[0] == "WAIT"


def test_test_owners_are_told_apart_from_people():
    assert TEST_OWNER.search("api-owner-6ce0356b@test.tivor.local")
    assert TEST_OWNER.search("crypto-b5b0a5fd2a@tivor.local") and TEST_OWNER.search("pipeline-analyst-51e107a9@tivor.local")
    assert not TEST_OWNER.search("analyst@tivor.local") and not TEST_OWNER.search("admin@tivor.local")


def test_a_client_set_up_that_misreads_its_files_is_named():
    assert client_problems("IN", "INR", {"date_order": "MDY"}) == ["date order is MDY, but IN prints DMY"]
    assert client_problems("US", "USD", {"date_order": "MDY"}) == []
    assert client_problems("IN", "USD", {"date_order": "DMY"}) == ["currency is USD, but a IN business usually keeps INR"]
    assert client_problems("IN", "INR", None) == []                       # nothing set: nothing to say


def _claude_json(tmp_path, monkeypatch, folders: dict[str, str | None]) -> None:
    """A home folder whose ~/.claude.json holds a Tivor sign-in per work folder (None: no Tivor server there)."""
    import json
    from pathlib import Path

    projects = {f: {"mcpServers": {"tivor": {"type": "http", "headers": {"Authorization": f"Bearer {t}"}}}
                    if t is not None else {}} for f, t in folders.items()}
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": projects}), encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("TIVOR_WORKER_FOLDERS", ";".join(f"{f}|someone@tivor.local|analyst" for f in folders))


def test_a_work_folder_signed_in_by_another_copy_of_tivor_is_setup(tmp_path, monkeypatch):
    """2026-11-06: worker-admin's token was signed by another copy's DEV_JWT_SECRET (HTTP 401, InvalidSignatureError)
    and the job waited for AI with nothing saying why."""
    import jwt

    from services.orchestrator.stuck import worker_signins

    foreign = jwt.encode({"sub": "x", "exp": 9999999999}, "another copy's secret " * 3, algorithm="HS256")
    _claude_json(tmp_path, monkeypatch, {str(tmp_path / "worker-admin"): foreign, str(tmp_path / "worker"): None})
    lines = worker_signins()
    assert len(lines) == 2 and all(line.startswith("SETUP") and "worker-refresh" in line for line in lines)
    assert "not valid" in lines[0] and "no Tivor sign-in" in lines[1]


def test_a_good_work_folder_sign_in_says_nothing(tmp_path, monkeypatch):
    from services.orchestrator import stuck

    _claude_json(tmp_path, monkeypatch, {str(tmp_path / "worker"): "good"})
    monkeypatch.setattr("services.mcp.auth.check_token", lambda token: None)
    assert stuck.worker_signins() == []
