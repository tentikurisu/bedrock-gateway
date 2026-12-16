import json
import os
from pathlib import Path

import pytest

from bedrock_gateway.admin import claude_environment, launch_claude


@pytest.fixture
def project():
    return {"models": ["example-alias"], "key": "sk-project", "gateway_url": "http://127.0.0.1:4000", "max_output_tokens": 4096}


def test_claude_environment_uses_gateway_and_pins_all_tiers(monkeypatch, project):
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "old-secret")
    env = claude_environment(project, "example-alias")
    assert env["CLAUDE_CODE_USE_BEDROCK"] == ""
    assert env["ANTHROPIC_API_KEY"] == ""
    assert env["ANTHROPIC_BASE_URL"] == project["gateway_url"]
    for tier in ("SONNET", "OPUS", "HAIKU"):
        assert env[f"ANTHROPIC_DEFAULT_{tier}_MODEL"] == "example-alias"
    assert env["CLAUDE_CODE_SUBAGENT_MODEL"] == "example-alias"
    assert env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "4096"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "sk-project"
    # The launching terminal is untouched.
    assert os.environ["CLAUDE_CODE_USE_BEDROCK"] == "1"
    assert os.environ["ANTHROPIC_API_KEY"] == "old-secret"


@pytest.mark.parametrize("exit_code", [0, 7])
def test_launch_passes_private_temporary_settings_and_preserves_project_settings(monkeypatch, tmp_path, project, exit_code):
    monkeypatch.setattr("shutil.which", lambda command: "/test/claude")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://old.example.invalid")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "synthetic-aws-secret")
    existing = tmp_path / ".claude" / "settings.json"
    existing.parent.mkdir()
    original = '{"env":{"CLAUDE_CODE_USE_BEDROCK":"1"},"permissions":{"deny":["Read(./.env)"]}}'
    existing.write_text(original, encoding="utf-8")
    paths = []

    def call(command, **kwargs):
        assert command[:2] == ["/test/claude", "--settings"]
        assert command[3:] == ["--print", "Hello"]
        assert project["key"] not in " ".join(command)
        path = Path(command[2])
        paths.append(path)
        settings = json.loads(path.read_text(encoding="utf-8"))
        assert set(settings) == {"env", "model", "apiKeyHelper"}
        assert settings["model"] == "example-alias"
        assert settings["apiKeyHelper"] == ""
        env = settings["env"]
        assert env["ANTHROPIC_BASE_URL"] == project["gateway_url"]
        assert env["ANTHROPIC_AUTH_TOKEN"] == project["key"]
        assert env["ANTHROPIC_MODEL"] == "example-alias"
        for provider in ("BEDROCK", "VERTEX", "FOUNDRY", "MANTLE", "ANTHROPIC_AWS", "ANTHROPIC_GOOGLE_CLOUD"):
            assert env[f"CLAUDE_CODE_USE_{provider}"] == ""
        assert env["ANTHROPIC_API_KEY"] == env["ANTHROPIC_CUSTOM_HEADERS"] == ""
        assert "AWS_SECRET_ACCESS_KEY" not in env
        assert "CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST" not in env
        assert all(kwargs["env"][key] == value for key, value in env.items())
        assert kwargs["cwd"] == tmp_path.resolve()
        assert kwargs["shell"] is False
        if os.name != "nt":
            assert path.stat().st_mode & 0o777 == 0o600
        return exit_code

    monkeypatch.setattr("subprocess.call", call)
    assert launch_claude(project, "example-alias", ["--print", "Hello"], cwd=tmp_path) == exit_code
    assert paths and not paths[0].parent.exists()
    assert existing.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_temporary_settings_are_removed_when_launch_raises(monkeypatch, project, failure):
    monkeypatch.setattr("shutil.which", lambda command: "/test/claude")
    paths = []

    def call(command, **kwargs):
        paths.append(Path(command[2]))
        assert paths[0].is_file()
        raise failure("Synthetic child failure")

    monkeypatch.setattr("subprocess.call", call)
    with pytest.raises(failure):
        launch_claude(project, "example-alias", [])
    assert paths and not paths[0].parent.exists()


def test_settings_write_failure_cleans_up_and_does_not_start_claude(monkeypatch, project):
    monkeypatch.setattr("shutil.which", lambda command: "/test/claude")
    paths = []

    def write(path, value):
        paths.append(path)
        raise OSError("Synthetic write failure")

    monkeypatch.setattr("bedrock_gateway.admin.atomic_json", write)
    monkeypatch.setattr("subprocess.call", lambda *a, **k: pytest.fail("Must not start without settings"))
    with pytest.raises(OSError, match="write failure"):
        launch_claude(project, "example-alias", [])
    assert paths and not paths[0].parent.exists()


@pytest.mark.parametrize("extra", [["--settings", "other.json"], ["--settings={}"]])
def test_extra_settings_cannot_replace_connection_settings(monkeypatch, project, extra):
    monkeypatch.setattr("subprocess.call", lambda *a, **k: pytest.fail("Must not start with conflicting settings"))
    with pytest.raises(ValueError, match="--settings is supplied"):
        launch_claude(project, "example-alias", extra)


def test_unapproved_alias_is_refused(project):
    with pytest.raises(ValueError, match="allowed model aliases"):
        claude_environment(project, "unapproved-alias")
