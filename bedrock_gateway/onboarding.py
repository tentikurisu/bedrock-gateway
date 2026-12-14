from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .config import atomic_json, read_config, read_env, read_json, write_config, write_env


def configure(root: Path):
    from .cli import initialize, print_report
    from .discovery import discover
    from .render import iam_policy, yaml_text
    from .aws_auth import create_session, resolve_auth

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
    display_name = input(f"Display name [{project_id}]: ").strip() or project_id
    explicit = input("Approved application profile ARNs, comma separated (blank = select by tag): ").strip()
    if explicit:
        selector = {"profile_arns": [item.strip() for item in explicit.split(",") if item.strip()]}
    else:
        selector = {
            "profile_arns": [], "tag_key": input("Project tag key [Project]: ").strip() or "Project",
            "tag_value": input(f"Project tag value [{project_id}]: ").strip() or project_id,
        }
    budget = float(input("Project budget in USD per 30 days [10]: ").strip() or "10")
    output_limit = int(input("Maximum output tokens per request [4096]: ").strip() or "4096")
    input_limit = int(input("Estimated input token cap per request [32000]: ").strip() or "32000")
    old = config["projects"].get(project_id, {})
    if set(config["projects"]) == {"example"} and not config["projects"]["example"].get("approved_model_ids"):
        config["projects"].pop("example")
    config["projects"][project_id] = {
        "display_name": display_name, **selector,
        "approved_model_ids": old.get("approved_model_ids", []),
        "budget_usd": budget, "budget_duration": "30d",
        "max_estimated_input_tokens": input_limit, "max_output_tokens": output_limit,
        "max_input_bytes": 1000000, "rpm_limit": 20,
    }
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
    (state / "litellm.yaml").write_text(yaml_text(report), encoding="utf-8")
    atomic_json(state / "iam-policy.json", iam_policy(report))
    print_report(report)
    print("\nConfigured. Choose Start gateway from the menu, or run: python -m bedrock_gateway up")


def menu(root: Path):
    while True:
        print("\nBEDROCK PROJECT GATEWAY\n1  Try demo (no AWS required)\n2  Configure a project\n3  Start gateway + open project screen\n4  Launch Claude Code\n5  Check prerequisites\n6  Stop gateway (keep usage database)\nQ  Exit")
        choice = input("Choose: ").strip().lower()
        if choice == "q":
            return
        try:
            if choice == "2":
                configure(root)
                continue
            if choice == "4":
                projects = read_json(root / "state" / "client-keys.json")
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
                command = {"1": ["demo"], "3": ["up"], "5": ["doctor"], "6": ["down"]}.get(choice)
            if not command:
                continue
            result = subprocess.run([sys.executable, "-m", "bedrock_gateway", "--root", str(root), *command], check=False)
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
                    raise ValueError("Gateway did not become ready. Check: docker compose logs gateway")
                result = subprocess.run([sys.executable, "-m", "bedrock_gateway", "--root", str(root), "provision"], check=False)
                if result.returncode == 0:
                    print("Project key is in state/client-keys.json. Paste only your project's key into the screen.")
                    subprocess.run([sys.executable, "-m", "bedrock_gateway", "--root", str(root), "portal"], check=False)
        except KeyboardInterrupt:
            print("\nReturned to the menu.")
        except (ValueError, OSError, KeyError) as error:
            print(f"Error: {error}")
