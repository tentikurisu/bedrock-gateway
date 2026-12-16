import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from bedrock_gateway.containers import run_compose, save_engine, select_runtime


@pytest.fixture
def engines(monkeypatch):
    calls = []
    monkeypatch.delenv("GATEWAY_CONTAINER_ENGINE", raising=False)
    monkeypatch.delenv("PODMAN_COMPOSE_PROVIDER", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: f"/bin/{name}")

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="podman-compose version 1.6.0")

    monkeypatch.setattr("subprocess.run", run)
    return calls


def test_auto_prefers_working_docker_compose(tmp_path, engines):
    assert select_runtime(tmp_path).engine == "docker"
    assert engines[0][0] == ["docker", "compose", "version"]


def test_auto_uses_podman_when_docker_compose_is_unavailable(monkeypatch, tmp_path, engines):
    def run(command, **kwargs):
        return SimpleNamespace(returncode=1 if command[0] == "docker" else 0, stdout="1.6.0")

    monkeypatch.setattr("subprocess.run", run)
    runtime = select_runtime(tmp_path)
    assert runtime.engine == "podman"
    assert runtime.environment()["PODMAN_COMPOSE_PROVIDER"] == "/bin/podman-compose"


def test_terminal_selection_overrides_saved_engine_and_keeps_explicit_provider(monkeypatch, tmp_path, engines):
    (tmp_path / ".env").write_text("GATEWAY_CONTAINER_ENGINE=docker\n")
    monkeypatch.setenv("GATEWAY_CONTAINER_ENGINE", "podman")
    monkeypatch.setenv("PODMAN_COMPOSE_PROVIDER", "/approved/provider")
    runtime = select_runtime(tmp_path)
    assert runtime.engine == "podman"
    assert engines[0][1]["env"]["PODMAN_COMPOSE_PROVIDER"] == "/approved/provider"


def test_saved_podman_selection_pins_the_available_podman_compose(monkeypatch, tmp_path, engines):
    (tmp_path / ".env").write_text("GATEWAY_CONTAINER_ENGINE=podman\n")
    runtime = select_runtime(tmp_path)
    assert runtime.engine == "podman"
    assert engines[0][0] == ["podman", "compose", "version"]
    assert engines[0][1]["env"]["PODMAN_COMPOSE_PROVIDER"] == "/bin/podman-compose"


def test_configured_podman_wrapper_provider_works_without_standalone_on_path(monkeypatch, tmp_path, engines):
    monkeypatch.setattr("shutil.which", lambda name: "/bin/podman" if name == "podman" else None)
    assert select_runtime(tmp_path).engine == "podman"


def test_explicit_engine_failure_does_not_switch_engines(monkeypatch, tmp_path, engines):
    monkeypatch.setenv("GATEWAY_CONTAINER_ENGINE", "podman")
    monkeypatch.setattr("subprocess.run", lambda *a, **k: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match="No working Compose provider for podman"):
        select_runtime(tmp_path)


def test_invalid_selection_is_rejected_before_running_commands(monkeypatch, tmp_path, engines):
    monkeypatch.setenv("GATEWAY_CONTAINER_ENGINE", "other;command")
    with pytest.raises(ValueError, match="must be auto, docker or podman"):
        select_runtime(tmp_path)
    assert engines == []


def test_provider_timeout_is_actionable(monkeypatch, tmp_path, engines):
    def run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr("subprocess.run", run)
    with pytest.raises(ValueError, match="Check PATH"):
        select_runtime(tmp_path)


def test_saving_engine_preserves_local_secrets(tmp_path, engines):
    path = tmp_path / ".env"
    path.write_text("LITELLM_MASTER_KEY=sk-synthetic\nGATEWAY_AWS_AUTH=env\n")
    save_engine(tmp_path, "podman")
    assert "LITELLM_MASTER_KEY=sk-synthetic" in path.read_text()
    assert "GATEWAY_AWS_AUTH=env" in path.read_text()
    assert "GATEWAY_CONTAINER_ENGINE=podman" in path.read_text()
    assert select_runtime(tmp_path).engine == "podman"


def test_failed_engine_selection_keeps_previous_settings(monkeypatch, tmp_path, engines):
    path = tmp_path / ".env"
    original = "GATEWAY_CONTAINER_ENGINE=docker\nLITELLM_MASTER_KEY=sk-synthetic\n"
    path.write_text(original)
    monkeypatch.setattr("subprocess.run", lambda *a, **k: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match="No working Compose provider"):
        save_engine(tmp_path, "podman")
    assert path.read_text() == original


def test_engine_can_be_saved_from_the_cli(tmp_path, engines, capsys):
    from bedrock_gateway.cli import main

    (tmp_path / ".env").write_text("LITELLM_MASTER_KEY=sk-synthetic\n")
    main(["--root", str(tmp_path), "engine", "podman"])
    assert "GATEWAY_CONTAINER_ENGINE=podman" in (tmp_path / ".env").read_text()
    output = capsys.readouterr().out
    assert "Selected engine: podman" in output
    assert "sk-synthetic" not in output


def test_menu_saves_engine_selection(monkeypatch, tmp_path, engines):
    from bedrock_gateway.onboarding import menu

    (tmp_path / ".env").write_text("LITELLM_MASTER_KEY=sk-synthetic\n")
    answers = iter(["9", "podman", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    menu(tmp_path)
    assert "GATEWAY_CONTAINER_ENGINE=podman" in (tmp_path / ".env").read_text()


@pytest.mark.parametrize("command", [["down"], ["ps"], ["logs", "--tail", "100", "gateway"]])
def test_podman_operations_after_credentials_expire_need_no_aws_identity(monkeypatch, tmp_path, engines, command):
    monkeypatch.setenv("GATEWAY_CONTAINER_ENGINE", "podman")
    monkeypatch.setattr("bedrock_gateway.aws_auth.resolve_auth", lambda *a, **k: pytest.fail("Must not resolve AWS credentials"))
    run_compose(tmp_path, command)
    args, options = engines[-1]
    assert args[:2] == ["podman", "compose"]
    assert str(tmp_path / "compose.podman.yaml") in args
    assert args[-len(command):] == command
    assert options["shell"] is False
    assert options["env"]["PODMAN_COMPOSE_PROVIDER"] == "/bin/podman-compose"
    assert not (tmp_path / "state" / "compose.aws.yaml").exists()


def test_failed_start_does_not_fall_back_to_another_database(monkeypatch, tmp_path, engines):
    def run(command, **kwargs):
        engines.append((command, kwargs))
        return SimpleNamespace(returncode=0 if command[-1] == "version" else 125, stdout="test")

    monkeypatch.setattr("subprocess.run", run)
    with pytest.raises(ValueError, match="docker compose failed with exit code 125"):
        run_compose(tmp_path, ["ps"])
    assert all(args[0] == "docker" for args, _ in engines)


def test_status_cli_does_not_require_discovery_or_credentials(monkeypatch, tmp_path):
    from bedrock_gateway.cli import main

    calls = []
    monkeypatch.setattr("bedrock_gateway.cli.run_compose", lambda root, args: calls.append(args))
    for command in ("ps", "logs", "down"):
        main(["--root", str(tmp_path), command])
    assert calls == [["ps"], ["logs", "--tail", "100", "gateway"], ["down"]]


def test_podman_override_only_relabels_approved_read_only_mounts():
    import yaml

    root = Path(__file__).resolve().parent.parent
    base = yaml.safe_load((root / "compose.yaml").read_text())
    override = yaml.safe_load((root / "compose.podman.yaml").read_text())
    mounts = override["services"]["gateway"]["volumes"]
    assert {mount.removesuffix(",z") for mount in mounts} == set(base["services"]["gateway"]["volumes"])
    assert all(mount.endswith(":ro,z") for mount in mounts)
    assert base["services"]["postgres"]["image"].startswith("docker.io/library/postgres:")
