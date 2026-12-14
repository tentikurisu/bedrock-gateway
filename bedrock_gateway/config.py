from __future__ import annotations

import json
import math
import os
import re
import tempfile
import tomllib
from pathlib import Path


class ConfigError(ValueError):
    pass


def read_config(path: Path) -> dict:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    region = data.get("region", "")
    if not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-\d+", region):
        raise ConfigError("Set one explicit AWS region, for example eu-west-2.")
    if not data.get("projects"):
        raise ConfigError("Configure at least one project.")
    for name, project in data["projects"].items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name):
            raise ConfigError("Project IDs must be lowercase letters, numbers and hyphens.")
        for field in ("approved_model_ids", "profile_arns"):
            if not isinstance(project.get(field, []), list) or not all(
                isinstance(value, str) and value for value in project.get(field, [])
            ):
                raise ConfigError(f"{name}.{field} must be a list of strings.")
        if not project.get("profile_arns") and not (
            project.get("tag_key") and project.get("tag_value")
        ):
            raise ConfigError(f"{name}: use an exact tag selector or explicit profile_arns.")
        for model in project.get("approved_model_ids", []):
            if any(char in model for char in "*?[]") or "/" in model:
                raise ConfigError(f"{name}: approve exact foundation model IDs, without wildcards.")
        for field in ("max_estimated_input_tokens", "max_output_tokens", "max_input_bytes", "rpm_limit"):
            value = project.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ConfigError(f"{name}.{field} must be a positive integer.")
        budget = project.get("budget_usd")
        if isinstance(budget, bool) or not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget <= 0:
            raise ConfigError(f"{name}.budget_usd must be a positive finite number.")
        if not re.fullmatch(r"[1-9]\d*(?:s|m|h|d|mo)", project.get("budget_duration", "")):
            raise ConfigError(f"{name}.budget_duration must look like 30d.")
    for field, default, maximum in (("profile_recheck_seconds", 60, 300), ("catalog_max_age_hours", 24, 24)):
        value = data.get(field, default)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            raise ConfigError(f"{field} must be between 1 and {maximum}.")
    return data


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(value, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
        temporary = handle.name
    os.replace(temporary, path)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_config(path: Path, data: dict) -> None:
    """Serialize this tool's deliberately small TOML configuration schema."""
    lines = []
    for name, value in data.items():
        if name != "projects":
            lines.append(f"{name} = {json.dumps(value)}")
    for name, project in data["projects"].items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name):
            raise ConfigError("Invalid project ID")
        lines.extend(["", f"[projects.{name}]"])
        lines.extend(f"{field} = {json.dumps(value)}" for field, value in project.items())
    candidate = path.with_suffix(".toml.tmp")
    candidate.write_text("\n".join(lines) + "\n", encoding="utf-8")
    read_config(candidate)
    os.replace(candidate, path)


def read_env(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    return dict(
        line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#") and "=" in line
    )


def write_env(path: Path, values: dict[str, str]) -> None:
    if any("\n" in value or "\r" in value for value in values.values()):
        raise ConfigError("Environment settings must each fit on one line")
    path.write_text("\n".join(f"{key}={value}" for key, value in values.items()) + "\n", encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o600)
