"""The download must never carry local state or secrets."""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.package import package


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    destination = tmp_path_factory.mktemp("dist") / "inferencehub.zip"
    package(ROOT, destination)
    return destination


def names(archive):
    with zipfile.ZipFile(archive) as bundle:
        return bundle.namelist()


def test_the_bundle_carries_the_source_a_pilot_needs(archive):
    present = names(archive)
    for expected in (
        "README.md", "DEVELOPMENT.md", "AGENTS.md", "ACCEPTANCE.md", "PILOT.md", "VERIFICATION.md", "LICENSE",
        "pyproject.toml", "compose.yaml", "gateway_hook.py", "bootstrap.py",
        "Setup.cmd", "setup.sh", "projects.example.toml",
        "bedrock_gateway/cli.py", "bedrock_gateway/preflight.py", "bedrock_gateway/static/index.html",
    ):
        assert f"inferencehub/{expected}" in present, expected


def test_the_bundle_carries_no_local_state_or_secrets(archive):
    present = names(archive)
    forbidden = (".env", "state/", "keys/", "projects.toml", ".bak", ".venv/", "__pycache__", ".pytest_cache", "dist/")
    for name in present:
        for marker in forbidden:
            assert marker not in name, f"{name} carries {marker}"


def test_the_bundle_never_carries_a_real_projects_file(archive):
    """projects.example.toml is shipped; the real projects.toml is not."""
    present = names(archive)
    assert "inferencehub/projects.example.toml" in present
    assert "inferencehub/projects.toml" not in present
