"""Contract with work's Compose provider; parses real files without containers/AWS."""
import asyncio
from pathlib import Path

import pytest
import yaml

pc = pytest.importorskip("podman_compose", reason="Install podman-compose==1.6.0 for the provider contract")

from bedrock_gateway.aws_auth import compose_auth, resolve_auth


def test_work_provider_merges_mounts_healthchecks_and_private_aws_environment(monkeypatch, tmp_path):
    assert pc.__version__ == "1.6.0"
    root = Path(__file__).resolve().parent.parent
    for name in ("compose.yaml", "compose.podman.yaml"):
        (tmp_path / name).write_bytes((root / name).read_bytes())
    (tmp_path / ".env").write_text("POSTGRES_PASSWORD=synthetic-db\nLITELLM_MASTER_KEY=sk-synthetic\nLITELLM_SALT_KEY=synthetic-salt\nUI_PASSWORD=synthetic-ui\n")
    for key in ("COMPOSE_PROJECT_DIR", "COMPOSE_PROJECT_NAME", "COMPOSE_PROFILES"):
        monkeypatch.delenv(key, raising=False)
    for key, value in {"AWS_ACCESS_KEY_ID": "synthetic-access", "AWS_SECRET_ACCESS_KEY": "synthetic-secret", "AWS_SESSION_TOKEN": ""}.items():
        monkeypatch.setenv(key, value)
    overlay, _ = compose_auth(resolve_auth(tmp_path, mode="env"))
    auth_path = tmp_path / "auth.yaml"
    auth_path.write_text(yaml.safe_dump(overlay))
    # Never allow the contract test to start an engine or a subprocess.
    monkeypatch.setattr("asyncio.create_subprocess_exec", lambda *a, **k: pytest.fail("Provider attempted engine I/O"))
    compose = pc.PodmanCompose()
    compose.commands = pc.podman_compose.commands.copy()
    asyncio.run(compose.run([
        "--dry-run", "-f", str(tmp_path / "compose.yaml"),
        "-f", str(tmp_path / "compose.podman.yaml"), "-f", str(auth_path), "config", "--quiet",
    ]))
    assert compose.project_name == "inferencehub"
    gateway = compose.services["gateway"]
    assert gateway["environment"]["AWS_ACCESS_KEY_ID"] is None
    assert gateway["environment"]["AWS_SECRET_ACCESS_KEY"] is None
    mounts = [pc.parse_short_mount(mount, str(tmp_path)) if isinstance(mount, str) else mount for mount in gateway["volumes"]]
    assert len(mounts) == 3
    assert {mount["target"] for mount in mounts} == {"/app/state", "/app/gateway_hook.py", "/app/bedrock_gateway"}
    assert all(mount["read_only"] and mount["bind"]["propagation"] == "z" for mount in mounts)
    assert gateway["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert compose.services["postgres"]["healthcheck"]["test"][0] == "CMD-SHELL"
    assert "127.0.0.1:4000:4000" in gateway["ports"]
    assert "synthetic-secret" not in auth_path.read_text()
    # Check the exact startup flags with the same parser, still without running.
    args = compose._parse_args(["up", "-d", "--force-recreate", "gateway"])
    assert args.services == ["gateway"] and args.detach and args.force_recreate
