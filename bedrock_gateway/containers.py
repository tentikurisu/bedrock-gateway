"""Compose engine selection and the private environment used to start containers."""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import atomic_text, read_env, write_env

ENGINES = ("auto", "docker", "podman")


@dataclass(frozen=True)
class ComposeRuntime:
    engine: str
    provider: str | None = None
    version: str = ""

    @property
    def command(self) -> list[str]:
        return [self.engine, "compose"]

    def environment(self, environ=None) -> dict[str, str]:
        env = dict(os.environ if environ is None else environ)
        if self.engine == "podman" and self.provider:
            env["PODMAN_COMPOSE_PROVIDER"] = self.provider
        return env


def select_runtime(root: Path, *, environ=None) -> ComposeRuntime:
    env = dict(os.environ if environ is None else environ)
    selected = env.get("GATEWAY_CONTAINER_ENGINE") or read_env(root / ".env").get("GATEWAY_CONTAINER_ENGINE", "auto")
    if selected not in ENGINES:
        raise ValueError("GATEWAY_CONTAINER_ENGINE must be auto, docker or podman")
    candidates = ("docker", "podman") if selected == "auto" else (selected,)
    for engine in candidates:
        if not shutil.which(engine):
            continue
        provider = (env.get("PODMAN_COMPOSE_PROVIDER") or shutil.which("podman-compose")) if engine == "podman" else None
        runtime = ComposeRuntime(engine, provider)
        try:
            version = subprocess.run(
                [*runtime.command, "version"], env=runtime.environment(env),
                capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if version.returncode == 0:
            lines = (version.stdout or "").strip().splitlines()
            return ComposeRuntime(engine, provider, lines[0][:160] if lines else "version available")
    raise ValueError(
        f"No working Compose provider for {selected}. Install Docker with Compose v2, or Podman with podman-compose "
        "(work target: Podman 5.8.2 / podman-compose 1.6.0). Check PATH and PODMAN_COMPOSE_PROVIDER. "
        "The demo needs neither engine."
    )


def save_engine(root: Path, engine: str) -> None:
    if engine not in ENGINES:
        raise ValueError("Choose auto, docker or podman")
    path = root / ".env"
    if not path.exists():
        raise ValueError("Run init or Configure a project before saving the container engine")
    # Validate before replacing a working selection. Terminal selection takes
    # precedence at launch; it does not prevent saving a different future choice.
    select_runtime(root, environ={**os.environ, "GATEWAY_CONTAINER_ENGINE": engine})
    settings = read_env(path)
    settings["GATEWAY_CONTAINER_ENGINE"] = engine
    write_env(path, settings)


def run_compose(root: Path, args: list[str], *, region: str = "eu-west-2") -> None:
    runtime = select_runtime(root)
    command = [*runtime.command, "-f", str(root / "compose.yaml")]
    if runtime.engine == "podman":
        command.extend(["-f", str(root / "compose.podman.yaml")])
    runner_env = runtime.environment()
    if args[:1] == ["up"]:
        import yaml

        from .aws_auth import compose_auth, resolve_auth

        overlay, runner_env = compose_auth(resolve_auth(root), region=region, environ=runner_env)
        overlay_path = root / "state" / "compose.aws.yaml"
        atomic_text(overlay_path, yaml.safe_dump(overlay, sort_keys=False))
        command.extend(["-f", str(overlay_path)])
    print(f"Container engine: {runtime.engine} | Compose: {runtime.version}")
    result = subprocess.run([*command, *args], cwd=root, env=runner_env, check=False, shell=False)
    if result.returncode:
        # Do not retry another engine: it owns a different database/volume store.
        raise ValueError(f"{runtime.engine} compose failed with exit code {result.returncode}. Run the logs command to inspect startup.")
