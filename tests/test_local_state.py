from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

from bedrock_gateway.admin import provision
from bedrock_gateway.config import ConfigError, atomic_json, read_json, restrict_windows_acl, write_config
from bedrock_gateway.demo import demo_config
from bedrock_gateway.local_state import client_keys_path, write_runtime_view
from bedrock_gateway.render import yaml_text


def test_migration_reuses_existing_key_and_does_not_generate_another(tmp_path, report):
    legacy = tmp_path / "state" / "client-keys.json"
    atomic_json(legacy, {"example": {"key": "sk-synthetic-legacy"}})
    canonical = client_keys_path(tmp_path)
    assert not legacy.exists()
    assert read_json(canonical)["example"]["key"] == "sk-synthetic-legacy"
    calls = []
    def upstream(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"team_id": "bgw-example"})
    with httpx.Client(base_url="http://offline.test", transport=httpx.MockTransport(upstream)) as transport:
        provision(report, "http://offline.test", "sk-synthetic-admin", canonical, transport)
    assert "/key/update" in calls
    assert "/key/generate" not in calls
    assert client_keys_path(tmp_path) == canonical


def test_conflicting_legacy_keys_stop_migration_without_destroying_either(tmp_path):
    legacy = tmp_path / "state" / "client-keys.json"
    canonical = tmp_path / "keys" / "client-keys.json"
    atomic_json(legacy, {"example": {"key": "sk-old"}})
    atomic_json(canonical, {"example": {"key": "sk-other"}})
    with pytest.raises(ConfigError, match="Conflicting"):
        client_keys_path(tmp_path)
    assert read_json(legacy)["example"]["key"] == "sk-old"
    assert read_json(canonical)["example"]["key"] == "sk-other"


def test_runtime_view_has_only_sanitized_model_policy_and_no_keys(tmp_path, report):
    state = tmp_path / "state"
    atomic_json(state / "client-keys.json", {"example": {"key": "sk-private"}})
    report["projects"]["example"]["policy"]["api_key"] = "never-copy-this"
    runtime = write_runtime_view(state, report, yaml_text(report))
    assert sorted(path.name for path in runtime.iterdir()) == ["catalog.json", "litellm.yaml"]
    assert "never-copy-this" not in (runtime / "catalog.json").read_text()
    assert "sk-private" not in (runtime / "catalog.json").read_text()
    public = read_json(runtime / "catalog.json")
    assert public["projects"]["example"]["profiles"] == report["projects"]["example"]["profiles"]
    compose = yaml.safe_load((Path(__file__).resolve().parent.parent / "compose.yaml").read_text())
    assert "./state/runtime:/app/state:ro" in compose["services"]["gateway"]["volumes"]
    assert "./state:/app/state:ro" not in compose["services"]["gateway"]["volumes"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions are checked by Linux CI")
def test_runtime_is_readable_by_container_with_private_umask(tmp_path, report):
    old_umask = os.umask(0o077)
    try:
        state = tmp_path / "state"
        atomic_json(state / "catalog.json", report)
        runtime = write_runtime_view(state, report, yaml_text(report))
    finally:
        os.umask(old_umask)
    assert (state / "catalog.json").stat().st_mode & 0o777 == 0o600
    assert runtime.stat().st_mode & 0o777 == 0o755
    assert all(path.stat().st_mode & 0o777 == 0o644 for path in runtime.iterdir())


def test_failed_windows_hardening_restores_the_original_acl(monkeypatch, tmp_path):
    path = tmp_path / ".env"
    path.write_text("safe-data")
    state = {"hardened": False, "restored": False}
    original_read = Path.read_text
    def read(candidate, *args, **kwargs):
        if candidate == path and state["hardened"]:
            raise PermissionError("restricted Windows token")
        return original_read(candidate, *args, **kwargs)
    def run(command, **kwargs):
        if command[0] == "whoami":
            return SimpleNamespace(returncode=0, stdout='"host\\user","S-1-5-21-123"\n')
        if "/inheritance:r" in command:
            state["hardened"] = True
        if "/restore" in command:
            state.update(hardened=False, restored=True)
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr("subprocess.run", run)
    assert "prior permissions restored" in restrict_windows_acl(path)
    assert state["restored"]
    assert path.read_text() == "safe-data"


def test_acl_backup_failure_does_not_remove_inherited_permissions(monkeypatch, tmp_path):
    path = tmp_path / ".env"
    path.write_text("safe-data")
    commands = []
    def run(command, **kwargs):
        commands.append(command)
        if command[0] == "whoami":
            return SimpleNamespace(returncode=0, stdout='"host\\user","S-1-5-21-123"\n')
        return SimpleNamespace(returncode=1, stdout="", stderr="cannot save")
    monkeypatch.setattr("subprocess.run", run)
    assert "existing permissions retained" in restrict_windows_acl(path)
    assert not any("/inheritance:r" in command for command in commands)
    assert path.read_text() == "safe-data"


def test_cli_provision_passes_migrated_credentials_to_admin(monkeypatch, tmp_path, report):
    from bedrock_gateway.cli import main
    write_config(tmp_path / "projects.toml", demo_config())
    (tmp_path / ".env").write_text("LITELLM_MASTER_KEY=sk-synthetic-admin\n")
    atomic_json(tmp_path / "state" / "catalog.json", report)
    atomic_json(tmp_path / "state" / "client-keys.json", {"example": {"key": "sk-synthetic-existing"}})
    received = []
    def provision_spy(report, url, master, key_path):
        received.append(read_json(key_path)["example"]["key"])
    monkeypatch.setattr("bedrock_gateway.admin.provision", provision_spy)
    main(["--root", str(tmp_path), "provision"])
    assert received == ["sk-synthetic-existing"]


def test_private_write_failure_keeps_the_previous_settings(monkeypatch, tmp_path):
    from bedrock_gateway.config import write_env
    path = tmp_path / ".env"
    path.write_text("ORIGINAL=preserved\n")
    def deny(candidate):
        raise ConfigError("cannot establish usable permissions")
    monkeypatch.setattr("bedrock_gateway.config.restrict_to_owner", deny)
    with pytest.raises(ConfigError, match="usable permissions"):
        write_env(path, {"REPLACEMENT": "must-not-replace"})
    assert path.read_text() == "ORIGINAL=preserved\n"


def test_up_prepares_runtime_and_migrates_keys_before_starting_containers(monkeypatch, tmp_path, report):
    from bedrock_gateway.cli import main
    write_config(tmp_path / "projects.toml", demo_config())
    atomic_json(tmp_path / "state" / "catalog.json", report)
    legacy = tmp_path / "state" / "client-keys.json"
    atomic_json(legacy, {"example": {"key": "sk-synthetic-existing"}})
    calls = []
    def compose_spy(root, args, **kwargs):
        assert not legacy.exists()
        assert read_json(root / "keys" / "client-keys.json")["example"]["key"] == "sk-synthetic-existing"
        assert read_json(root / "state" / "runtime" / "catalog.json")["region"] == "eu-west-2"
        assert (root / "state" / "runtime" / "litellm.yaml").is_file()
        calls.append(args)
    monkeypatch.setattr("bedrock_gateway.cli.run_compose", compose_spy)
    main(["--root", str(tmp_path), "up"])
    assert calls == [["up", "-d", "--force-recreate", "gateway"]]
