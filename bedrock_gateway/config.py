from __future__ import annotations

import csv
import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path


class ConfigError(ValueError):
    pass


def read_config(path: Path) -> dict:
    # Imported here so the module stays loadable on interpreters without
    # tomllib. The gateway hook runs inside the LiteLLM container.
    import tomllib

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
        parallel = project.get("max_parallel_requests", 2)
        if isinstance(parallel, bool) or not isinstance(parallel, int) or not 1 <= parallel <= 64:
            raise ConfigError(f"{name}.max_parallel_requests must be between 1 and 64.")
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


def atomic_text(path: Path, value: str, *, private: bool = True) -> None:
    """Replace a file atomically with permissions appropriate to its purpose."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        handle.write(value)
        temporary = Path(handle.name)
    try:
        if private:
            warning = restrict_to_owner(temporary)
            if warning:
                print(f"Warning: {warning}")
        elif os.name != "nt":
            temporary.chmod(0o644)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path: Path, value: object, *, private: bool = True) -> None:
    atomic_text(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n", private=private)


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


def windows_account() -> str:
    """The executing account's SID, rather than spoofable account variables."""
    result = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=False)
    if result.returncode == 0:
        for row in csv.reader(result.stdout.splitlines()):
            if len(row) >= 2 and re.fullmatch(r"S-1-[0-9-]+", row[1]):
                return "*" + row[1]
    return ""


def restrict_windows_acl(path: Path) -> str | None:
    """Restore the prior ACL if owner-only access fails under a restricted token."""
    account = windows_account()
    if not account:
        return "Could not identify the executing Windows account; existing permissions retained."
    with tempfile.TemporaryDirectory(prefix="inferencehub-acl-", dir=path.parent) as temporary:
        snapshot = Path(temporary) / "permissions.acl"
        saved = subprocess.run(["icacls", str(path), "/save", str(snapshot)], capture_output=True, text=True, check=False)
        if saved.returncode:
            return "Could not back up Windows permissions; existing permissions retained."
        changed = subprocess.run(
            # Atomic replacement and temporary-secret cleanup require DELETE
            # on the file when the parent does not grant delete-child access.
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{account}:(R,W,D)"],
            capture_output=True, text=True, check=False,
        )
        readable = False
        if changed.returncode == 0:
            try:
                path.read_text(encoding="utf-8")
                readable = True
            except OSError:
                pass
        if readable:
            return None
        restored = subprocess.run(["icacls", str(path.parent), "/restore", str(snapshot)], capture_output=True, text=True, check=False)
        if restored.returncode:
            raise ConfigError("Windows ACL verification and recovery failed; the original settings file has not been replaced")
        try:
            path.read_text(encoding="utf-8")
        except OSError as error:
            raise ConfigError("Windows ACL recovery did not restore access; the original settings file has not been replaced") from error
        return "Owner-only Windows permissions could not be verified; prior permissions restored. Check the parent folder's access policy."


def restrict_to_owner(path: Path) -> str | None:
    """Restrict a secrets file to the current user. Returns a warning, if any.

    POSIX uses the file mode. Windows saves and restores the prior ACL when
    the executing token cannot access an owner-only file.
    """
    if os.name != "nt":
        path.chmod(0o600)
        return None
    return restrict_windows_acl(path)


def write_env(path: Path, values: dict[str, str]) -> None:
    if any("\n" in value or "\r" in value for value in values.values()):
        raise ConfigError("Environment settings must each fit on one line")
    atomic_text(path, "\n".join(f"{key}={value}" for key, value in values.items()) + "\n")
