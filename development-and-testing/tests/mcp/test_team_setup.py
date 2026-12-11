"""KM-18: worker folder set-up from the instruction pack, and attended-run evidence (CLAUDE.md §9.2 item 68)."""

from __future__ import annotations

import json

from pg.db.connect import connect
from services.mcp import team_setup


def test_worker_setup_never_prints_a_token(tmp_path, monkeypatch, capsys) -> None:
    """note-dev-authors-2026-11-25: a token in a command is kept in shell history, screens and logs."""
    monkeypatch.setattr("sys.argv", ["team_setup", "worker-setup", "--dir", str(tmp_path), "--role", "analyst"])
    team_setup.main()
    out = capsys.readouterr().out
    assert "claude mcp add --transport http tivor" in out
    assert "Bearer" not in out and "Authorization" not in out and "--header" not in out


def test_the_dev_shortcut_connects_without_printing_the_token(tmp_path, monkeypatch, capsys) -> None:
    seen = {}
    monkeypatch.setattr(team_setup, "worker_refresh", lambda entries, url, ttl: (
        seen.setdefault("entries", entries), [f"{tmp_path}: analyst@tivor.local (analyst) connected for 8 h"])[1])
    monkeypatch.setattr("sys.argv", ["team_setup", "worker-setup", "--dir", str(tmp_path), "--dev-token"])
    team_setup.main()
    out = capsys.readouterr().out
    assert seen["entries"] == [f"{tmp_path}|analyst@tivor.local|analyst"]
    assert "Bearer" not in out and "connected for 8 h" in out


def test_project_instructions_are_the_packs_paste_block(tmp_path) -> None:
    command = team_setup.worker_setup(str(tmp_path), "reviewer", "reviewer@tivor.local", "http://127.0.0.1:8001/mcp", 600)
    text = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    block = team_setup.paste_block("reviewer")
    assert block in text and "<your role>" not in text and "I work at Tivor as a reviewer." in block
    assert len(team_setup.paste_block("analyst")) <= 1500                 # 13 MI-10: under 1,500 characters
    assert command == "claude mcp add --transport http tivor http://127.0.0.1:8001/mcp"   # Claude signs in (OAuth)
    with_token = team_setup.worker_setup(str(tmp_path), "reviewer", "reviewer@tivor.local",
                                         "http://127.0.0.1:8001/mcp", 600, dev_token=True)
    assert with_token.startswith("claude mcp add --transport http tivor http://127.0.0.1:8001/mcp --header")


def test_a_local_attended_run_never_counts_as_a_pass() -> None:
    with connect() as conn:
        job = conn.execute("SELECT id::text FROM jobs ORDER BY created_at LIMIT 1").fetchone()[0]
    out = team_setup.attended("AT-TEST", job, "Test person", "pass", "local", "unit test")
    try:
        evidence = json.loads(out.read_text(encoding="utf-8"))
        assert out.name == "AT-TEST.local.json"
        assert evidence["result"].startswith("pass (local run: does not count")
        assert len(evidence["audit_export_sha256"]) == 64
        assert set(evidence) >= {"who", "ai_vendor", "model_self_report", "date", "job_code", "audit_export_sha256",
                                 "result", "notes"}
    finally:
        out.unlink()
