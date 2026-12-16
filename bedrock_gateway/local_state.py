"""Private client state and a deliberately separate, non-secret runtime view."""
from __future__ import annotations

import os
from pathlib import Path

from .config import ConfigError, atomic_json, atomic_text, read_json


def client_keys_path(root: Path) -> Path:
    """Migrate legacy credentials before provisioning, launching or mounting state."""
    canonical = root / "keys" / "client-keys.json"
    legacy = root / "state" / "client-keys.json"
    if not legacy.exists():
        return canonical
    if legacy.is_symlink() or canonical.is_symlink():
        raise ConfigError("Client key migration requires regular files; resolve the credential symlink explicitly")
    old = read_json(legacy)
    current = read_json(canonical) if canonical.exists() else {}
    for records in (old, current):
        if not isinstance(records, dict) or any(
            not isinstance(record, dict) or not isinstance(record.get("key"), str) or not record["key"]
            for record in records.values()
        ):
            raise ConfigError("Client key migration found an invalid credential file; no files were removed")
    for project in old.keys() & current.keys():
        if old[project]["key"] != current[project]["key"]:
            raise ConfigError(f"Conflicting saved credentials for project {project}; resolve/revoke the obsolete key before migration")
    merged = {**old, **current}
    canonical.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        canonical.parent.chmod(0o700)
    atomic_json(canonical, merged)
    if read_json(canonical) != merged:
        raise ConfigError("Client key migration could not verify its destination; legacy file retained")
    try:
        legacy.unlink()
    except OSError as error:
        raise ConfigError("Client keys were copied but the legacy file could not be removed; gateway startup stopped") from error
    return canonical


def write_runtime_view(state: Path, report: dict, model_config: str) -> Path:
    """Only these non-secret copies are mounted into the non-root container."""
    runtime = state / "runtime"
    if runtime.is_symlink():
        raise ConfigError("The runtime directory must not be a symlink")
    runtime.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        runtime.chmod(0o755)
    policy_fields = {
        "display_name", "budget_usd", "budget_duration", "max_estimated_input_tokens",
        "max_output_tokens", "max_input_bytes", "rpm_limit", "max_parallel_requests",
    }
    profile_fields = {"alias", "name", "profile_arn", "profile_id", "base_model", "model_arns", "region", "transport"}
    public_report = {key: report[key] for key in (
        "schema_version", "mode", "region", "discovered_at", "profile_recheck_seconds", "catalog_max_age_hours",
    ) if key in report}
    public_report["projects"] = {
        name: {
            "id": project["id"],
            "policy": {key: value for key, value in project["policy"].items() if key in policy_fields},
            "profiles": [{key: value for key, value in profile.items() if key in profile_fields} for profile in project["profiles"]],
            "excluded": [],
        }
        for name, project in report["projects"].items()
    }
    atomic_json(runtime / "catalog.json", public_report, private=False)
    atomic_text(runtime / "litellm.yaml", model_config, private=False)
    return runtime
