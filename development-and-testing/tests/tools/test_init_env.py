"""`python app.py init-env` (development-and-testing/scripts/init_env.py): makes a working .env and never overwrites anything (audit P1-3).
Key files are made by the real modules when `cryptography` is installed; otherwise a stand-in file shows the rule."""

from __future__ import annotations

import pytest

from scripts import init_env

EXAMPLE = """# comment stays
DATABASE_URL=postgresql://tivor:tivor@localhost:5432/tivor
DEV_JWT_SECRET=
FAKE_KMS_KEY_FILE=data/fake-kms.key
WEB_SESSION_SECRET=
OAUTH_SIGNING_KEY_FILE=
"""


@pytest.fixture()
def fake_keys(monkeypatch):
    made = []

    def create(name, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"stand-in {name}")
        made.append(name)

    monkeypatch.setattr(init_env, "_create_key_file", create)
    return made


def test_makes_env_from_the_example_and_fills_every_required_setting(tmp_path, fake_keys):
    (tmp_path / ".env.example").write_text(EXAMPLE)
    done = init_env.init_env(tmp_path / ".env", example=tmp_path / ".env.example")
    values = init_env.read_values(tmp_path / ".env")
    assert all(values[k] for k in init_env.REQUIRED)
    assert len(values["DEV_JWT_SECRET"]) >= 32 and values["DEV_JWT_SECRET"] != values["WEB_SESSION_SECRET"]
    assert values["OAUTH_SIGNING_KEY_FILE"] == "data/oauth-signing-key.pem"
    assert (tmp_path / "data/fake-kms.key").exists() and (tmp_path / "data/oauth-signing-key.pem").exists()
    assert "# comment stays" in (tmp_path / ".env").read_text()
    assert init_env.missing(tmp_path / ".env") == []
    assert not any(v in " ".join(done) for k, v in values.items() if k in init_env.SECRETS)   # never prints a secret


def test_running_twice_changes_nothing(tmp_path, fake_keys):
    (tmp_path / ".env.example").write_text(EXAMPLE)
    init_env.init_env(tmp_path / ".env", example=tmp_path / ".env.example")
    before = (tmp_path / ".env").read_text(), (tmp_path / "data/fake-kms.key").read_text()
    assert init_env.init_env(tmp_path / ".env", example=tmp_path / ".env.example") == []
    assert ((tmp_path / ".env").read_text(), (tmp_path / "data/fake-kms.key").read_text()) == before


def test_never_overwrites_a_value_or_an_existing_key_file(tmp_path, fake_keys):
    env = tmp_path / ".env"
    env.write_text(EXAMPLE.replace("DEV_JWT_SECRET=", "DEV_JWT_SECRET=mine-" + "x" * 40))
    (tmp_path / "data").mkdir()
    (tmp_path / "data/fake-kms.key").write_text("my existing key")
    init_env.init_env(env)
    assert init_env.read_values(env)["DEV_JWT_SECRET"] == "mine-" + "x" * 40
    assert (tmp_path / "data/fake-kms.key").read_text() == "my existing key"
    assert "FAKE_KMS_KEY_FILE" not in fake_keys


def test_missing_names_what_doctor_must_report(tmp_path):
    env = tmp_path / ".env"
    env.write_text(EXAMPLE)
    gaps = init_env.missing(env)
    assert "DEV_JWT_SECRET" in gaps and "OAUTH_SIGNING_KEY_FILE" in gaps
    assert any(g.startswith("FAKE_KMS_KEY_FILE (file") for g in gaps)


def test_real_key_files_are_made_by_the_real_modules(tmp_path):
    pytest.importorskip("cryptography")
    (tmp_path / ".env.example").write_text(EXAMPLE)
    init_env.init_env(tmp_path / ".env", example=tmp_path / ".env.example")
    assert (tmp_path / "data/fake-kms.key").stat().st_size > 0
    assert (tmp_path / "data/oauth-signing-key.pem").read_text().startswith("-----BEGIN")


def test_with_no_env_file_it_writes_the_built_in_template(tmp_path, fake_keys):
    init_env.init_env(tmp_path / ".env")
    values = init_env.read_values(tmp_path / ".env")
    assert set(init_env._template_keys(init_env.TEMPLATE)) <= set(init_env._template_keys((tmp_path / ".env").read_text()))
    assert values["DATABASE_URL"].startswith("postgresql://") and all(values[k] for k in init_env.REQUIRED)


def test_an_existing_env_gets_the_settings_it_lacks_and_keeps_its_own_values(tmp_path, fake_keys):
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql://me@neon/mine\nDEV_JWT_SECRET=mine-and-long-enough\n")
    done = init_env.init_env(env)
    values = init_env.read_values(env)
    assert values["DATABASE_URL"] == "postgresql://me@neon/mine" and values["DEV_JWT_SECRET"] == "mine-and-long-enough"
    assert "MCP_PUBLIC_URL" in values and "added MCP_PUBLIC_URL" in done
    assert init_env.init_env(env) == []          # a second run has nothing left to add
    assert "mine-and-long-enough" not in "".join(done)
