"""Select one AWS identity for host discovery and the Docker gateway."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .config import read_env, write_env

KEY_VARIABLES = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_SECURITY_TOKEN")


@dataclass(frozen=True)
class AwsAuth:
    mode: str
    profile: str | None = None
    aws_home: Path | None = None
    credentials_file: Path | None = None
    config_file: Path | None = None
    access_key: str | None = field(default=None, repr=False)
    secret_key: str | None = field(default=None, repr=False)
    session_token: str | None = field(default=None, repr=False)


def resolve_auth(root: Path, *, mode: str | None = None, profile: str | None = None, environ=None) -> AwsAuth:
    env = os.environ if environ is None else environ
    settings = read_env(root / ".env")
    selected_mode = mode or env.get("GATEWAY_AWS_AUTH") or settings.get("GATEWAY_AWS_AUTH", "auto")
    if profile is not None:
        if selected_mode == "env" and mode == "env":
            raise ValueError("Choose either --aws-auth env or --aws-profile, not both")
        selected_mode = "profile"
    if selected_mode not in {"auto", "env", "profile"}:
        raise ValueError("AWS authentication must be auto, env or profile")
    access, secret = env.get("AWS_ACCESS_KEY_ID"), env.get("AWS_SECRET_ACCESS_KEY")
    if selected_mode in {"auto", "env"}:
        if bool(access) != bool(secret):
            raise ValueError("Terminal AWS credentials are incomplete: set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY")
        if access and secret:
            return AwsAuth("env", access_key=access, secret_key=secret, session_token=env.get("AWS_SESSION_TOKEN") or env.get("AWS_SECURITY_TOKEN"))
        if selected_mode == "env":
            raise ValueError("Export AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY in this terminal before running Setup")
    saved_profile = settings.get("GATEWAY_AWS_PROFILE") or settings.get("AWS_PROFILE")
    fallback_profile = (saved_profile or env.get("AWS_PROFILE")) if selected_mode == "profile" else (env.get("AWS_PROFILE") or saved_profile)
    selected_profile = profile or env.get("GATEWAY_AWS_PROFILE") or fallback_profile or "default"
    home = Path(env.get("AWS_HOME") or settings.get("AWS_HOME") or Path.home() / ".aws").expanduser().resolve()
    credentials = Path(env.get("AWS_SHARED_CREDENTIALS_FILE") or home / "credentials").expanduser().resolve()
    config = Path(env.get("AWS_CONFIG_FILE") or home / "config").expanduser().resolve()
    return AwsAuth("profile", profile=selected_profile, aws_home=home, credentials_file=credentials, config_file=config)


def save_selection(root: Path, auth: AwsAuth) -> None:
    path = root / ".env"
    if not path.exists():
        raise ValueError("Run init or Configure a project before selecting AWS authentication")
    settings = read_env(path)
    settings["GATEWAY_AWS_AUTH"] = auth.mode
    if auth.profile:
        settings["GATEWAY_AWS_PROFILE"] = auth.profile
    settings.pop("AWS_PROFILE", None)
    write_env(path, settings)


def create_session(auth: AwsAuth, region: str):
    import boto3
    import botocore.session
    from botocore.configprovider import ConstantProvider

    if auth.mode == "env":
        core = botocore.session.Session()
        # A stale AWS_PROFILE must not force profile-file lookup when the user
        # deliberately supplies a complete terminal access-key pair.
        core.get_component("config_store").set_config_provider("profile", ConstantProvider(None))
        return boto3.Session(botocore_session=core, region_name=region, aws_access_key_id=auth.access_key, aws_secret_access_key=auth.secret_key, aws_session_token=auth.session_token)
    core = botocore.session.Session(profile=auth.profile)
    core.set_config_variable("credentials_file", str(auth.credentials_file))
    core.set_config_variable("config_file", str(auth.config_file))
    return boto3.Session(botocore_session=core, region_name=region)


def compose_auth(auth: AwsAuth, *, region: str = "eu-west-2", environ=None) -> tuple[dict, dict]:
    """Return a secret-free Compose overlay and the private subprocess environment."""
    runner_env = dict(os.environ if environ is None else environ)
    for variable in (*KEY_VARIABLES, "AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE"):
        runner_env.pop(variable, None)
    access, secret, token = auth.access_key, auth.secret_key, auth.session_token
    if auth.mode == "profile":
        if auth.credentials_file is None or auth.config_file is None:
            raise ValueError("The selected file profile has no credentials or config path")
        if not auth.credentials_file.is_file() and not auth.config_file.is_file():
            raise ValueError("No AWS credentials/config file found. Configure a file profile or export terminal access keys.")
        # Resolve with the host user's permissions. Only this profile's resolved
        # credentials cross into containers; source files and SSO caches stay local.
        credentials = create_session(auth, region).get_credentials()
        if credentials is None:
            raise ValueError("The selected AWS profile did not resolve any credentials")
        frozen = credentials.get_frozen_credentials()
        access, secret, token = frozen.access_key, frozen.secret_key, frozen.token
    if not access or not secret:
        raise ValueError("The selected AWS identity did not resolve a complete access-key pair")
    runner_env.update({"AWS_ACCESS_KEY_ID": access, "AWS_SECRET_ACCESS_KEY": secret})
    # An empty token prevents a stale value in a Compose .env file from filling
    # an absent terminal/session token during interpolation.
    runner_env["AWS_SESSION_TOKEN"] = token or ""
    environment = {"AWS_ACCESS_KEY_ID": None, "AWS_SECRET_ACCESS_KEY": None, "AWS_SESSION_TOKEN": None}
    return {"services": {"gateway": {"environment": environment}}}, runner_env
