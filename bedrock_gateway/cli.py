from __future__ import annotations

import argparse
import os
import secrets
import shutil
import sys
import webbrowser
from pathlib import Path

from .config import ConfigError, atomic_json, atomic_text, read_config, read_env, read_json, write_env
from .containers import ENGINES, run_compose, save_engine, select_runtime
from .local_state import client_keys_path, write_runtime_view


def initialize(root: Path, aws_profile: str | None = None, aws_auth: str = "auto"):
    config_path = root / "projects.toml"
    if not config_path.exists():
        shutil.copyfile(Path(__file__).resolve().parent.parent / "projects.example.toml", config_path)
    config = read_config(config_path)
    env_path = root / ".env"
    if not env_path.exists():
        env = {
            "LITELLM_MASTER_KEY": "sk-" + secrets.token_urlsafe(32),
            "LITELLM_SALT_KEY": secrets.token_urlsafe(32),
            "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
            "UI_PASSWORD": secrets.token_urlsafe(24),
            "AWS_HOME": (Path.home() / ".aws").as_posix(),
            "GATEWAY_AWS_AUTH": aws_auth,
            "GATEWAY_AWS_PROFILE": aws_profile or os.environ.get("AWS_PROFILE", "default"),
            "GATEWAY_REGION": config["region"],
        }
        write_env(env_path, env)
    else:
        env = read_env(env_path)
        env["GATEWAY_AWS_AUTH"] = aws_auth
        env["GATEWAY_AWS_PROFILE"] = aws_profile or env.get("GATEWAY_AWS_PROFILE") or env.get("AWS_PROFILE") or os.environ.get("AWS_PROFILE", "default")
        env.pop("AWS_PROFILE", None)
        write_env(env_path, env)
    print("Prepared projects.toml and local gateway settings in .env; existing gateway secrets retained.")
    print("Next: set your project tag or profile ARNs, then run discover.")


def print_report(report):
    print(f"Region: {report['region']} | catalogue: {report['mode']}")
    for name, project in report["projects"].items():
        print(f"\n{name}: {len(project['profiles'])} approved profile(s)")
        for profile in project["profiles"]:
            print(f"  {profile['alias']}\n    {profile['base_model']}\n    {profile['profile_arn']}")
        for excluded in project["excluded"]:
            print(f"  EXCLUDED: {excluded['profile_arn']}")
            if excluded.get("base_model"):
                print(f"    base_model: {excluded['base_model']}")
            print(f"    {excluded['reason']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="InferenceHub: a local, project-scoped Bedrock gateway for Claude Code")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Directory containing compose.yaml and projects.toml")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Create editable project settings and random local credentials")
    init.add_argument("--aws-profile", help="Named profile in the AWS credentials/config files")
    init.add_argument("--aws-auth", choices=("auto", "env", "profile"), default="auto")
    sub.add_parser("doctor", help="Check prerequisites without invoking a model")
    sub.add_parser("menu", help="Open the interactive all-in-one menu")
    sub.add_parser("configure", help="Configure a project and approve its discovered models interactively")
    discovery = sub.add_parser("discover", help="Read AWS application inference profiles and verify destinations")
    discovery.add_argument("--aws-profile")
    discovery.add_argument("--aws-auth", choices=("auto", "env", "profile"))
    sub.add_parser("render", help="Generate LiteLLM config and a scoped IAM policy template")
    preflight = sub.add_parser("preflight", help="Audit the approved models against the pinned LiteLLM")
    preflight.add_argument("--catalog", type=Path, default=None, help="Catalogue to audit; defaults to state/catalog.json")
    engine = sub.add_parser("engine", help="Show or save the Docker/Podman Compose selection")
    engine.add_argument("selection", nargs="?", choices=ENGINES)
    sub.add_parser("up", help="Start the gateway and persistent database with Docker or Podman Compose")
    sub.add_parser("down", help="Stop containers; keep the database volume")
    sub.add_parser("ps", help="Show the selected engine's Compose services")
    sub.add_parser("logs", help="Show the last 100 gateway log lines using the selected engine")
    sub.add_parser("provision", help="Create/update project teams and restricted virtual keys")
    models = sub.add_parser("models", help="List the selected project's approved aliases")
    models.add_argument("--project", required=True)
    launch = sub.add_parser("claude", help="Launch Claude Code through a project-scoped key")
    launch.add_argument("--project", required=True)
    launch.add_argument("--model", help="Approved model alias; defaults to an interactive selection")
    launch.add_argument("--cwd", type=Path, help="Code repository/folder to open in Claude Code")
    launch.add_argument("extra", nargs=argparse.REMAINDER)
    for command in ("portal", "demo"):
        serve = sub.add_parser(command, help="Open the project screen" if command == "portal" else "Try the project screen without AWS or containers")
        serve.add_argument("--port", type=int, default=8080)
        serve.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    state = root / "state"
    key_path = root / "keys" / "client-keys.json"
    try:
        if args.command in {"up", "provision", "claude"}:
            key_path = client_keys_path(root)
        if args.command in ("menu", "configure"):
            from .onboarding import configure, menu
            (menu if args.command == "menu" else configure)(root)
            return
        if args.command == "init":
            if args.aws_auth == "env" and args.aws_profile:
                raise ValueError("Choose either --aws-auth env or --aws-profile, not both")
            mode = "profile" if args.aws_profile and args.aws_auth == "auto" else args.aws_auth
            initialize(root, args.aws_profile, mode)
            return
        if args.command == "doctor":
            print(f"Python: {sys.version.split()[0]}")
            for command in ("docker", "podman", "podman-compose", "aws", "claude", "git"):
                print(f"{command}: {'available' if shutil.which(command) else 'not found'}")
            try:
                runtime = select_runtime(root)
                print(f"Selected engine: {runtime.engine} | Compose: {runtime.version}")
                if runtime.provider:
                    print(f"Podman Compose provider: {runtime.provider}")
            except ValueError as error:
                print(f"Containers: {error}")
            print(f"Project config: {'present' if (root / 'projects.toml').exists() else 'run init'}")
            print("No AWS credentials or model calls were tested.")
            return
        if args.command == "engine":
            if args.selection:
                save_engine(root, args.selection)
                print(f"Saved container engine: {args.selection}")
            runtime = select_runtime(root)
            print(f"Selected engine: {runtime.engine} | Compose: {runtime.version}")
            return
        if args.command in {"down", "ps", "logs"}:
            commands = {"down": ["down"], "ps": ["ps"], "logs": ["logs", "--tail", "100", "gateway"]}
            run_compose(root, commands[args.command])
            return
        if args.command == "preflight":
            from .preflight import main as preflight_main
            catalogue = args.catalog or (state / "catalog.json")
            raise SystemExit(preflight_main(["--catalog", str(catalogue)]))
        if args.command == "demo":
            from .demo import demo_report
            report = demo_report()
            gateway_url = "http://127.0.0.1:4000"
        else:
            config = read_config(root / "projects.toml")
            gateway_url = config.get("gateway_url", "http://127.0.0.1:4000")
            if args.command == "discover":
                from .aws_auth import create_session, resolve_auth, save_selection
                from .discovery import discover
                auth = resolve_auth(root, mode=args.aws_auth, profile=args.aws_profile)
                if args.aws_auth is not None or args.aws_profile is not None:
                    save_selection(root, auth)
                session = create_session(auth, config["region"])
                client = session.client("bedrock", region_name=config["region"])
                report = discover(config, client)
                atomic_json(state / "catalog.json", report)
                print_report(report)
                return
            report = read_json(state / "catalog.json")
            if args.command in ("render", "up"):
                from .admission import check_catalog_fresh
                from .render import iam_policy, yaml_text
                check_catalog_fresh(report)
                # Prevent a changed admin policy being mistaken for the discovered one.
                for name, project in config["projects"].items():
                    if report["projects"].get(name, {}).get("policy") != project:
                        raise ValueError("Project policy changed; run discover again before render/up")
                if set(config["projects"]) != set(report["projects"]) or config["region"] != report["region"]:
                    raise ValueError("Projects/region changed; run discover again")
                state.mkdir(exist_ok=True)
                rendered = yaml_text(report)
                atomic_text(state / "litellm.yaml", rendered)
                atomic_json(state / "iam-policy.json", iam_policy(report))
                write_runtime_view(state, report, rendered)
                print("Generated state/litellm.yaml and state/iam-policy.json.")
                if args.command == "up":
                    run_compose(root, ["up", "-d", "--force-recreate", "gateway"], region=config["region"])
                    print("Gateway: http://127.0.0.1:4000 | Admin: http://127.0.0.1:4000/ui")
                    print("Wait for startup, then run provision. UI password is in .env.")
                return
            if args.command == "provision":
                from .admin import provision
                master = read_env(root / ".env").get("LITELLM_MASTER_KEY") or os.environ.get("LITELLM_MASTER_KEY")
                if not master:
                    raise ValueError("Run init first; no administrator credential found")
                provision(report, gateway_url, master, key_path)
                print("Project teams and keys saved in keys/client-keys.json. Keys were not printed.")
                return
            if args.command == "models":
                project = report["projects"].get(args.project)
                if not project:
                    raise ValueError("Unknown project")
                print_report({**report, "projects": {args.project: project}})
                return
            if args.command == "claude":
                from .admin import launch_claude
                project = read_json(key_path).get(args.project)
                if not project:
                    raise ValueError("Project credential missing. Run provision first, or install your administrator-provided client file.")
                if not project["models"]:
                    raise ValueError("This project has no approved models")
                model = args.model
                if not model:
                    for number, alias in enumerate(project["models"], 1):
                        print(f"{number}. {alias}")
                    if len(project["models"]) == 1:
                        model = project["models"][0]
                    else:
                        choice = int(input("Choose a model number: "))
                        if not 1 <= choice <= len(project["models"]):
                            raise ValueError("Invalid model number")
                        model = project["models"][choice - 1]
                extra = args.extra[1:] if args.extra[:1] == ["--"] else args.extra
                raise SystemExit(launch_claude(project, model, extra, cwd=args.cwd))
        import uvicorn

        from .portal import create_app
        print(f"{'DEMO: synthetic profiles, no LLM calls. ' if args.command == 'demo' else ''}Project screen: http://127.0.0.1:{args.port}")
        if not args.no_browser:
            webbrowser.open(f"http://127.0.0.1:{args.port}")
        uvicorn.run(create_app(report, gateway_url), host="127.0.0.1", port=args.port, access_log=False)
    except (ConfigError, ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Error: {error}\n")
    except Exception as error:
        parser.exit(1, f"Error ({type(error).__name__}): {error}\n")
