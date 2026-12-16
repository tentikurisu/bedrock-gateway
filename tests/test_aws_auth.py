import json
import os
from types import SimpleNamespace

import pytest
import yaml

from bedrock_gateway.aws_auth import compose_auth, create_session, resolve_auth, save_selection
from bedrock_gateway.cli import initialize
from bedrock_gateway.containers import run_compose


def file_environment(tmp_path):
    home = tmp_path / "aws"
    home.mkdir()
    credentials = home / "credentials"
    credentials.write_text("[work]\naws_access_key_id = file-test-key\naws_secret_access_key = file-test-secret\naws_session_token = file-test-token\n")
    return {"AWS_HOME": str(home), "AWS_SHARED_CREDENTIALS_FILE": str(credentials), "AWS_CONFIG_FILE": str(home / "config")}


def test_auto_prefers_complete_terminal_credentials_without_any_aws_files(tmp_path):
    auth = resolve_auth(tmp_path, environ={"AWS_ACCESS_KEY_ID": "env-test-key", "AWS_SECRET_ACCESS_KEY": "env-test-secret", "AWS_SESSION_TOKEN": "env-test-token"})
    assert auth.mode == "env"
    assert auth.session_token == "env-test-token"
    assert "env-test" not in repr(auth)


@pytest.mark.parametrize("mode", ["auto", "env"])
def test_partial_terminal_pair_does_not_silently_switch_identity(tmp_path, mode):
    with pytest.raises(ValueError, match="incomplete"):
        resolve_auth(tmp_path, mode=mode, environ={"AWS_ACCESS_KEY_ID": "env-test-key"})


def test_environment_mode_requires_credentials_in_the_current_process(tmp_path):
    with pytest.raises(ValueError, match="Export"):
        resolve_auth(tmp_path, mode="env", environ={})


def test_real_boto3_uses_terminal_keys_even_with_a_stale_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("AWS_PROFILE", "profile-that-does-not-exist")
    auth = resolve_auth(tmp_path, environ={"AWS_ACCESS_KEY_ID": "env-test-key", "AWS_SECRET_ACCESS_KEY": "env-test-secret"})
    session = create_session(auth, "eu-west-2")
    credentials = session.get_credentials().get_frozen_credentials()
    assert credentials.access_key == "env-test-key"
    assert session.region_name == "eu-west-2"


def test_real_boto3_reads_named_credentials_file_and_ignores_terminal_keys(monkeypatch, tmp_path):
    env = file_environment(tmp_path)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "unwanted-env-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "unwanted-env-secret")
    auth = resolve_auth(tmp_path, profile="work", environ=env)
    session = create_session(auth, "eu-west-2")
    credentials = session.get_credentials().get_frozen_credentials()
    assert credentials.access_key == "file-test-key"
    assert credentials.token == "file-test-token"
    assert session.get_credentials().method == "shared-credentials-file"


def test_env_compose_overlay_never_writes_secret_values(tmp_path):
    env = {"AWS_ACCESS_KEY_ID": "env-test-key", "AWS_SECRET_ACCESS_KEY": "env-test-secret", "AWS_SESSION_TOKEN": "env-test-token", "AWS_PROFILE": "stale"}
    auth = resolve_auth(tmp_path, environ=env)
    overlay, runner = compose_auth(auth, environ=env)
    serialized = yaml.safe_dump(overlay)
    assert "env-test" not in serialized
    assert "AWS_PROFILE" not in overlay["services"]["gateway"]["environment"]
    assert "volumes" not in overlay["services"]["gateway"]
    assert runner["AWS_SESSION_TOKEN"] == "env-test-token"
    assert "AWS_PROFILE" not in runner


def test_file_profile_is_resolved_on_host_and_only_selected_keys_reach_docker(tmp_path):
    env = file_environment(tmp_path)
    auth = resolve_auth(tmp_path, profile="work", environ=env)
    overlay, runner = compose_auth(auth, environ={"AWS_ACCESS_KEY_ID": "unwanted-key", "AWS_SECRET_ACCESS_KEY": "unwanted-secret"})
    gateway = overlay["services"]["gateway"]
    assert "AWS_PROFILE" not in gateway["environment"]
    assert gateway["environment"]["AWS_ACCESS_KEY_ID"] is None
    assert "volumes" not in gateway
    assert runner["AWS_ACCESS_KEY_ID"] == "file-test-key"
    assert runner["AWS_SESSION_TOKEN"] == "file-test-token"
    assert "unwanted" not in json.dumps(overlay)


def test_container_receives_only_the_selected_profile_not_the_whole_aws_home(tmp_path):
    """The gateway must not be handed every other profile's keys."""
    env = file_environment(tmp_path)
    home = tmp_path / "aws"
    (home / "another-profile").write_text("other_secret = value")
    (home / "sso" / "cache").mkdir(parents=True)
    (home / "sso" / "cache" / "token.json").write_text("{}")
    auth = resolve_auth(tmp_path, profile="work", environ=env)
    overlay, runner = compose_auth(auth, environ=env)
    gateway = overlay["services"]["gateway"]
    assert "volumes" not in gateway
    assert runner["AWS_ACCESS_KEY_ID"] == "file-test-key"
    assert "other_secret" not in json.dumps(overlay)


def test_source_files_and_sso_cache_are_not_exposed_to_the_container(tmp_path):
    env = file_environment(tmp_path)
    home = tmp_path / "aws"
    (home / "sso" / "cache").mkdir(parents=True)
    auth = resolve_auth(tmp_path, profile="work", environ=env)
    overlay, runner = compose_auth(auth, environ=env)
    assert "volumes" not in overlay["services"]["gateway"]


def test_owner_only_credentials_file_works_without_changing_its_permissions(tmp_path):
    env = file_environment(tmp_path)
    path = tmp_path / "aws" / "credentials"
    path.chmod(0o600)
    auth = resolve_auth(tmp_path, profile="work", environ=env)
    overlay, runner = compose_auth(auth, environ=env)
    assert runner["AWS_SECRET_ACCESS_KEY"] == "file-test-secret"
    assert "volumes" not in overlay["services"]["gateway"]
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600


def test_missing_credentials_files_produce_actionable_error(tmp_path):
    auth = resolve_auth(tmp_path, profile="work", environ={"AWS_HOME": str(tmp_path / "missing")})
    with pytest.raises(ValueError, match="No AWS credentials"):
        compose_auth(auth, environ={})


def test_explicit_profile_wins_over_auto_and_conflicting_flags_are_rejected(tmp_path):
    env = {"AWS_ACCESS_KEY_ID": "env-test-key", "AWS_SECRET_ACCESS_KEY": "env-test-secret"}
    assert resolve_auth(tmp_path, profile="work", environ=env).mode == "profile"
    with pytest.raises(ValueError, match="not both"):
        resolve_auth(tmp_path, mode="env", profile="work", environ=env)


def test_explicit_discovery_choice_is_retained_for_the_next_gateway_start(tmp_path):
    (tmp_path / ".env").write_text("GATEWAY_AWS_AUTH=auto\nGATEWAY_AWS_PROFILE=default\n")
    env = {"AWS_PROFILE": "another-profile", "AWS_ACCESS_KEY_ID": "unwanted-env-key", "AWS_SECRET_ACCESS_KEY": "unwanted-env-secret"}
    auth = resolve_auth(tmp_path, profile="work", environ=env)
    save_selection(tmp_path, auth)
    next_auth = resolve_auth(tmp_path, environ=env)
    assert next_auth.mode == "profile"
    assert next_auth.profile == "work"
    assert "unwanted" not in (tmp_path / ".env").read_text()


@pytest.mark.parametrize("engine", ["docker", "podman"])
def test_compose_forwards_keys_only_through_process_environment(monkeypatch, tmp_path, engine):
    monkeypatch.setenv("GATEWAY_CONTAINER_ENGINE", engine)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "env-test-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "env-test-secret")
    monkeypatch.setattr("shutil.which", lambda command: command if command in {engine, "podman-compose"} else None)
    calls = []
    def run(command, **kwargs):
        if command[-1] == "version":
            return SimpleNamespace(returncode=0, stdout="Compose test version")
        if command[0] != engine:
            return SimpleNamespace(returncode=1, stdout="", stderr="not available in this mock")
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr("subprocess.run", run)
    run_compose(tmp_path, ["up", "-d", "gateway"])
    command, kwargs = calls[0]
    assert kwargs["env"]["AWS_SECRET_ACCESS_KEY"] == "env-test-secret"
    assert "env-test" not in " ".join(command)
    assert "env-test" not in (tmp_path / "state" / "compose.aws.yaml").read_text()
    if engine == "podman":
        assert str(tmp_path / "compose.podman.yaml") in command
        assert kwargs["env"]["PODMAN_COMPOSE_PROVIDER"] == "podman-compose"
    monkeypatch.delenv("AWS_ACCESS_KEY_ID")
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY")
    run_compose(tmp_path, ["down"])
    assert calls[1][0][-1] == "down"


def test_initialization_preserves_gateway_secrets_and_migrates_old_profile_setting(tmp_path):
    from bedrock_gateway.config import read_env, write_config
    from bedrock_gateway.demo import demo_config
    write_config(tmp_path / "projects.toml", demo_config())
    (tmp_path / ".env").write_text("LITELLM_MASTER_KEY=sk-local-test\nAWS_PROFILE=work\n")
    initialize(tmp_path, aws_auth="auto")
    env = read_env(tmp_path / ".env")
    assert env["LITELLM_MASTER_KEY"] == "sk-local-test"
    assert env["GATEWAY_AWS_PROFILE"] == "work"
    assert "AWS_PROFILE" not in env
    assert "AWS_ACCESS_KEY_ID" not in env
    if os.name != "nt":
        assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600
