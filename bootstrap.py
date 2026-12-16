"""Create a project-local environment, install this checkout, and open its menu."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import venv
from pathlib import Path


def main():
    # The check stays even though the package declares 3.11 as its minimum:
    # it turns an old interpreter into a clear message.
    if sys.version_info < (3, 11):  # noqa: UP036
        raise SystemExit("Install Python 3.11 or newer, then run Setup again.")
    root = Path(__file__).resolve().parent
    environment = root / ".venv"
    executable = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not executable.exists():
        print("Creating a Python environment inside this project…", flush=True)
        venv.create(environment, with_pip=True)
    fingerprint = hashlib.sha256((root / "pyproject.toml").read_bytes()).hexdigest()
    marker = environment / "gateway-installed"
    if not marker.exists() or marker.read_text() != fingerprint:
        print("Installing gateway tools into the project environment…", flush=True)
        subprocess.run([str(executable), "-m", "pip", "install", "-e", str(root)], check=True)
        marker.write_text(fingerprint)
    command = sys.argv[1:] or ["menu"]
    return subprocess.call([str(executable), "-m", "bedrock_gateway", "--root", str(root), *command], cwd=root)


if __name__ == "__main__":
    raise SystemExit(main())
