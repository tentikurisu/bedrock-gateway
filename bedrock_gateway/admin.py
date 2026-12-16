from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import httpx

from .config import atomic_json, read_json

# The routes a project key may use. Claude Code and the Anthropic SDK use the
# Messages shape; the claude_code_gateway variants are the same endpoints
# under a prefix LiteLLM can enable, so they are allowed too.
CLIENT_ROUTES = [
    "/v1/messages", "/v1/messages/count_tokens", "/v1/models", "/models", "/key/info",
    "/claude_code_gateway/v1/messages", "/claude_code_gateway/v1/messages/count_tokens", "/claude_code_gateway/v1/models",
]


def provision(report: dict, base_url: str, master_key: str, key_path: Path, client=None) -> dict:
    if report["mode"] != "live":
        raise ValueError("Demo catalogue cannot provision real credentials")
    saved = read_json(key_path) if key_path.exists() else {}
    own_client = client is None
    client = client or httpx.Client(base_url=base_url, timeout=30, headers={"Authorization": f"Bearer {master_key}"})
    try:
        for project_id, project in report["projects"].items():
            aliases = [p["alias"] for p in project["profiles"]]
            if not aliases:
                raise ValueError(f"{project_id} has no approved models; refusing to create an unrestricted empty allowlist")
            policy = project["policy"]
            team = {
                "team_id": f"bgw-{project_id}", "team_alias": policy.get("display_name", project_id),
                "models": aliases, "max_budget": policy["budget_usd"],
                "budget_duration": policy["budget_duration"], "rpm_limit": policy["rpm_limit"],
            }
            existing = client.get("/team/info", params={"team_id": team["team_id"]})
            if existing.status_code == 200:
                response = client.post("/team/update", json=team)
            elif existing.status_code == 404 or (existing.status_code == 400 and "not found" in existing.text.lower()):
                response = client.post("/team/new", json=team)
            else:
                existing.raise_for_status()
                raise ValueError("Unexpected team lookup result")
            response.raise_for_status()
            key_settings = {
                "models": aliases, "team_id": team["team_id"],
                "max_budget": policy["budget_usd"], "budget_duration": policy["budget_duration"],
                "rpm_limit": policy["rpm_limit"],
                "max_parallel_requests": policy.get("max_parallel_requests", 2),
                "metadata": {"gateway_project": project_id}, "allowed_routes": CLIENT_ROUTES,
            }
            if project_id in saved:
                response = client.post("/key/update", json={"key": saved[project_id]["key"], **key_settings})
                response.raise_for_status()
            else:
                response = client.post("/key/generate", json={"key_alias": f"{project_id}-local-poc", **key_settings})
                response.raise_for_status()
                saved[project_id] = {"key": response.json()["key"]}
            saved[project_id].update({"gateway_url": base_url, "models": aliases, "project": project_id, "max_output_tokens": policy["max_output_tokens"]})
            # Persist immediately after key creation, without logging the secret.
            atomic_json(key_path, saved)
    finally:
        if own_client:
            client.close()
    return saved


def _claude_connection_environment(project: dict, model: str) -> dict[str, str]:
    if model not in project["models"]:
        raise ValueError("Choose one of this project's allowed model aliases")
    # Empty strings cancel provider/auth values from ordinary settings files.
    # Omitting these keys only clears the shell; Claude would restore file values.
    return {
        "CLAUDE_CODE_USE_BEDROCK": "",
        "CLAUDE_CODE_USE_VERTEX": "",
        "CLAUDE_CODE_USE_FOUNDRY": "",
        "CLAUDE_CODE_USE_MANTLE": "",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS": "",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD": "",
        "ANTHROPIC_API_KEY": "",
        "ANTHROPIC_CUSTOM_HEADERS": "",
        "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "",
        "ANTHROPIC_BASE_URL": project["gateway_url"],
        "ANTHROPIC_AUTH_TOKEN": project["key"],
        "ANTHROPIC_MODEL": model,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
        "ANTHROPIC_SMALL_FAST_MODEL": model,
        "CLAUDE_CODE_SUBAGENT_MODEL": model,
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(project.get("max_output_tokens", 4096)),
        "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }


def claude_environment(project: dict, model: str) -> dict[str, str]:
    return {**os.environ, **_claude_connection_environment(project, model)}


def launch_claude(project: dict, model: str, extra: list[str], cwd: Path | None = None) -> int:
    for arg in extra:
        if arg == "--":
            break
        if arg.split("=", 1)[0] == "--settings":
            raise ValueError("--settings is supplied by InferenceHub for this session; use normal Claude settings files for other preferences")
    executable = shutil.which("claude")
    if not executable:
        raise ValueError("Claude Code is not on PATH. Install it using your approved method, then reopen Setup.")
    if cwd is not None:
        cwd = cwd.expanduser().resolve()
        if not cwd.is_dir():
            raise ValueError("The code folder does not exist or is not a directory")
    connection = _claude_connection_environment(project, model)
    # --settings outranks ordinary user/project settings, but remains below
    # managed organisation policy. Keep normal settings sources and permissions.
    settings = {"env": connection, "model": model, "apiKeyHelper": ""}
    with tempfile.TemporaryDirectory(prefix="inferencehub-claude-") as temporary:
        path = Path(temporary) / "settings.json"
        atomic_json(path, settings)
        return subprocess.call(
            [executable, "--settings", str(path), *extra], cwd=cwd,
            env=claude_environment(project, model), shell=False,
        )
