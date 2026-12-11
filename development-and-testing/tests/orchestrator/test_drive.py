"""app.py drive: the worker folders it uses (dev / MVP aid, 2026-11-19)."""

from services.orchestrator import drive


def test_worker_folders_come_from_the_env_list_and_missing_folders_are_skipped(monkeypatch, tmp_path):
    a, b = tmp_path / "w1", tmp_path / "w2"
    a.mkdir()
    b.mkdir()
    monkeypatch.setenv("TIVOR_WORKER_FOLDERS", f"{a}|analyst@tivor.local|analyst; {b}|admin@tivor.local|admin;"
                                               f"{tmp_path / 'gone'}|x@tivor.local|analyst")
    assert drive._folders([]) == [(str(a), "analyst@tivor.local"), (str(b), "admin@tivor.local")]


def test_a_folder_given_on_the_command_line_replaces_the_env_list(monkeypatch, tmp_path):
    monkeypatch.setenv("TIVOR_WORKER_FOLDERS", f"{tmp_path}|a@tivor.local|analyst")
    only = tmp_path / "only"
    only.mkdir()
    assert drive._folders([f"{only}|b@tivor.local|analyst"]) == [(str(only), "b@tivor.local")]


def test_the_prompt_takes_one_task_and_keeps_label_check_rules_in_the_server_form():
    assert "Do only that one task" in drive.PROMPT and "QUEUE EMPTY" in drive.PROMPT
    assert "description contains '<text>' => <category key>" in drive.PROMPT


def test_each_round_rotates_folders_and_offers_work_to_different_people_first():
    folders = [("w1", "analyst@tivor.local"), ("w2", "admin@tivor.local"),
               ("w3", "analyst@tivor.local"), ("w4", "admin@tivor.local")]
    assert [f for f, _ in drive.pick(folders, 1, 0)] == ["w1"]
    assert [f for f, _ in drive.pick(folders, 1, 1)] == ["w2"]          # next round: the next folder, another person
    assert {e for _, e in drive.pick(folders, 2, 0)} == {"analyst@tivor.local", "admin@tivor.local"}
    assert len(drive.pick(folders, 9, 0)) == 4 and len(drive.pick(folders, 0, 0)) == 1


def test_queued_ai_work_runs_while_a_question_waits_then_the_driver_stops_for_the_person(monkeypatch):
    # J-2026-844864: step 1's intake questions were open while step 2's scope work sat queued; the driver stopped
    # and left that work waiting. Work the engine queued does not wait on the answer, so it runs first.
    from contextlib import nullcontext
    rounds = iter([{"queued": 2}, {"queued": 2}, {"queued": 0}])
    base = {"target_done": False, "cards": [], "questions": 3, "waiting_person": [], "now": "1, 2", "claimed": 0,
            "job_status": "running"}
    said, sessions = [], []
    monkeypatch.setattr(drive, "connect", lambda: nullcontext(None))
    monkeypatch.setattr(drive, "state", lambda conn, job, until: {**base, **next(rounds)})
    monkeypatch.setattr(drive, "_folders", lambda given: [("w1", "a@tivor.local"), ("w2", "b@tivor.local")])
    monkeypatch.setattr(drive, "_refresh", lambda folders: None)
    monkeypatch.setattr(drive, "_one_session", lambda folder: sessions.append(folder) or "took one task")
    monkeypatch.setattr(drive, "_say", said.append)
    assert drive.main(["--job", "J-TEST"]) == 0
    assert sorted(sessions) == ["w1", "w2"]                     # the queued work ran despite the open questions
    assert "3 open question(s)" in said[-1]                     # then it stopped for the person


def test_work_held_by_a_session_is_not_idle_time(monkeypatch):
    # J-2026-844864: two sessions ended while holding their tasks; the holds expire after 15 min, but the driver
    # counted the wait as idle and stopped at 10, so nobody picked the tasks up again.
    from contextlib import nullcontext
    clock = iter(range(0, 10_000, 120))                          # each look at the clock is two minutes later
    rounds = iter([{"queued": 0, "claimed": 2}] * 8 + [{"queued": 0, "claimed": 0}] * 8)
    base = {"target_done": False, "cards": [], "questions": 0, "waiting_person": [], "now": "3, 4, 5",
            "job_status": "running"}
    said = []
    monkeypatch.setattr(drive.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(drive.time, "sleep", lambda s: None)
    monkeypatch.setattr(drive, "connect", lambda: nullcontext(None))
    monkeypatch.setattr(drive, "state", lambda conn, job, until: {**base, **next(rounds)})
    monkeypatch.setattr(drive, "_folders", lambda given: [("w1", "a@tivor.local")])
    monkeypatch.setattr(drive, "_refresh", lambda folders: None)
    monkeypatch.setattr(drive, "_say", said.append)
    assert drive.main(["--job", "J-TEST", "--idle-minutes", "10"]) == 0
    stopped = [n for n, line in enumerate(said) if "no AI work for" in line]
    held = [n for n, line in enumerate(said) if "(2 in progress)" in line]
    assert stopped and held and stopped[0] > held[-1]           # it stopped only after the holds ended
