from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .config import atomic_json, atomic_text, read_config, read_env, read_json, write_config, write_env
from .local_state import client_keys_path

DEFAULTS = {
    "budget_duration": "30d", "max_input_bytes": 1000000,
    "rpm_limit": 20, "max_parallel_requests": 2, "approved_model_ids": [],
}


def ask(prompt: str, current, cast=None):
    """Ask for a value. A blank answer keeps the current one."""
    answer = input(f"{prompt} [{current}]: ").strip()
    if not answer:
        return current
    try:
        return cast(answer) if cast else answer
    except ValueError as error:
        raise ValueError(f"{prompt} must be a number") from error


def ask_selector(old: dict, project_id: str) -> dict:
    """Ask how the project selects profiles, keeping the current selection.

    Switching a project between exact ARNs and a tag selector changes which
    profiles are eligible, so the current mode is the default and has to be
    chosen deliberately.
    """
    if old.get("profile_arns"):
        mode = input("Select profiles by arns (keep) or tag (switch) [arns]: ").strip() or "arns"
    else:
        mode = input("Select profiles by tag (keep) or arns (switch) [tag]: ").strip() or "tag"
    if mode not in {"arns", "tag"}:
        raise ValueError("Choose arns or tag")
    if mode == "arns":
        current = list(old.get("profile_arns", []))
        answer = input(f"Approved application profile ARNs, comma separated (blank keeps {len(current)}): ").strip()
        arns = [item.strip() for item in answer.split(",") if item.strip()] if answer else current
        return {"profile_arns": arns}
    tag_key = ask("Project tag key", old.get("tag_key", "Project"))
    tag_value = ask("Project tag value", old.get("tag_value", project_id))
    return {"profile_arns": [], "tag_key": tag_key, "tag_value": tag_value}


def apply_project_policy(config: dict, project_id: str, answers: dict) -> dict:
    """Apply one project's policy to a configuration.

    Only the supplied fields change. Limits and the profile selector that the
    wizard does not ask about keep the value they already had.
    """
    projects = {name: dict(policy) for name, policy in config["projects"].items()}
    current = dict(projects.get(project_id, {}))
    if not current:
        current.update(DEFAULTS)
    current.update({key: value for key, value in answers.items() if value is not None})
    projects[project_id] = current
    return {**config, "projects": projects}


def configure(root: Path):
    from .aws_auth import create_session, resolve_auth
    from .cli import initialize, print_report
    from .discovery import discover
    from .render import iam_policy, yaml_text

    settings = read_env(root / ".env")
    default_mode = settings.get("GATEWAY_AWS_AUTH", "auto")
    aws_auth = input(f"AWS authentication: auto, env (terminal keys), profile (credentials file) [{default_mode}]: ").strip() or default_mode
    if aws_auth not in {"auto", "env", "profile"}:
        raise ValueError("Choose auto, env or profile")
    using_environment = aws_auth == "env" or (aws_auth == "auto" and (os.environ.get("AWS_ACCESS_KEY_ID") or os.environ.get("AWS_SECRET_ACCESS_KEY")))
    aws_profile = None
    if not using_environment:
        default_profile = os.environ.get("AWS_PROFILE") or settings.get("GATEWAY_AWS_PROFILE") or settings.get("AWS_PROFILE") or "default"
        aws_profile = input(f"AWS credentials file profile name [{default_profile}]: ").strip() or default_profile
    initialize(root, aws_profile, aws_auth)
    auth = resolve_auth(root, mode=aws_auth, profile=aws_profile)
    config_path = root / "projects.toml"
    config = read_config(config_path)
    project_id = input("Project ID (lowercase, e.g. payments): ").strip()
    old = config["projects"].get(project_id, {})
    if old:
        print(f"Updating {project_id}. Press Enter to keep the current value.")
    display_name = ask("Display name", old.get("display_name", project_id))
    selector = ask_selector(old, project_id)
    budget = ask("Project budget in USD per 30 days", old.get("budget_usd", 10.0), float)
    output_limit = ask("Maximum output tokens per request", old.get("max_output_tokens", 4096), int)
    input_limit = ask("Estimated input token cap per request", old.get("max_estimated_input_tokens", 32000), int)
    if set(config["projects"]) == {"example"} and not config["projects"]["example"].get("approved_model_ids"):
        config["projects"].pop("example")
    config = apply_project_policy(config, project_id, {
        "display_name": display_name, **selector,
        "budget_usd": budget, "max_estimated_input_tokens": input_limit,
        "max_output_tokens": output_limit,
    })
    shutil.copyfile(config_path, root / "projects.toml.bak")
    write_config(config_path, config)
    # Keep the selected AWS profile consistent between host discovery and Docker.
    env_path = root / ".env"
    env = read_env(env_path)
    env["GATEWAY_REGION"] = config["region"]
    write_env(env_path, env)
    print(f"Reading application profiles in {config['region']} (no model calls)…")
    client = create_session(auth, config["region"]).client("bedrock")
    report = discover(config, client)
    print_report({**report, "projects": {project_id: report["projects"][project_id]}})
    candidates = sorted({
        item["base_model"] for item in report["projects"][project_id]["excluded"]
        if item.get("reason") == "Model ID needs administrator approval"
    } | set(old.get("approved_model_ids", [])))
    if not candidates:
        atomic_json(root / "state" / "catalog.json", report)
        raise ValueError("No eligible models found. Review the tag/ARN selection, IAM permissions and regional exclusions above.")
    print("\nChoose exactly which underlying models this project may use:")
    for number, model in enumerate(candidates, 1):
        print(f"{number}. {model}")
    choices = input("Approve model numbers separated by commas (blank = approve none): ").strip()
    selected = {int(item.strip()) for item in choices.split(",") if item.strip()}
    if not selected or any(number < 1 or number > len(candidates) for number in selected):
        raise ValueError("No valid approval selection. No gateway was started.")
    config["projects"][project_id]["approved_model_ids"] = [candidates[number - 1] for number in sorted(selected)]
    write_config(config_path, config)
    report = discover(config, client)
    state = root / "state"
    atomic_json(state / "catalog.json", report)
    atomic_text(state / "litellm.yaml", yaml_text(report))
    atomic_json(state / "iam-policy.json", iam_policy(report))
    print_report(report)
    print("\nConfigured. Choose Start gateway from the menu, or run: python -m bedrock_gateway up")


def menu(root: Path):
    while True:
        print("\nINFERENCEHUB\n1  Try demo (no AWS required)\n2  Configure a project\n3  Start gateway + open project screen\n4  Launch Claude Code\n5  Check prerequisites\n6  Stop gateway (keep usage database)\n7  Refresh profiles from AWS\n8  Check approved models before starting\n9  Choose Docker or Podman\nQ  Exit")
        choice = input("Choose: ").strip().lower()
        if choice == "q":
            return
        command: list[str] | None = None
        try:
            if choice == "9":
                from .containers import save_engine
                saved = read_env(root / ".env").get("GATEWAY_CONTAINER_ENGINE", "auto")
                selected = input(f"Container engine: auto, docker, podman [{saved}]: ").strip() or saved
                save_engine(root, selected)
                print(f"Saved container engine: {selected}")
                continue
            if choice == "2":
                configure(root)
                continue
            if choice == "4":
                projects = read_json(client_keys_path(root))
                names = list(projects)
                for number, name in enumerate(names, 1):
                    print(f"{number}. {name}")
                number = int(input("Project number: "))
                if not 1 <= number <= len(names):
                    raise ValueError("Invalid project number")
                code_folder = input("Code folder to open in Claude Code [current folder]: ").strip()
                command = ["claude", "--project", names[number - 1]]
                if code_folder:
                    command.extend(["--cwd", code_folder])
            else:
                command = {"1": ["demo"], "3": ["up"], "5": ["doctor"], "6": ["down"], "7": ["discover"], "8": ["preflight"]}.get(choice)
            if not command:
                continue
            result = subprocess.run([sys.executable, "-m", "bedrock_gateway", "--root", str(root), *command], check=False)
            if choice == "7" and result.returncode == 0:
                print("Profiles refreshed. Restart the gateway to use them: choose 3.")
            if choice == "3" and result.returncode == 0:
                url = read_config(root / "projects.toml").get("gateway_url", "http://127.0.0.1:4000")
                ready = False
                print("Waiting for LiteLLM and its database…")
                for _ in range(60):
                    try:
                        if httpx.get(url + "/health/liveliness", timeout=2).is_success:
                            ready = True
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(2)
                if not ready:
                    raise ValueError("Gateway did not become ready. Run: python -m bedrock_gateway logs")
                result = subprocess.run([sys.executable, "-m", "bedrock_gateway", "--root", str(root), "provision"], check=False)
                if result.returncode == 0:
                    print("Project key is in keys/client-keys.json. Paste only your project's key into the screen.")
                    subprocess.run([sys.executable, "-m", "bedrock_gateway", "--root", str(root), "portal"], check=False)
        except KeyboardInterrupt:
            print("\nReturned to the menu.")
        except (ValueError, OSError, KeyError) as error:
            print(f"Error: {error}")
