"""Build a source ZIP; exclude local state and private development notes."""
import zipfile
from pathlib import Path


def package(root: Path, destination: Path):
    include = [
        "README.md", "LICENSE", "pyproject.toml", ".gitignore", "projects.example.toml",
        "compose.yaml", "compose.podman.yaml", "gateway_hook.py", "bootstrap.py", "Setup.cmd", "setup.sh",
    ]
    local_notes = {"AGENTS.MD", "DEVELOPMENT.MD", "ACCEPTANCE.MD", "PILOT.MD", "VERIFICATION.MD"}
    files = [root / name for name in include]
    for folder in ("bedrock_gateway", "tests", "scripts", ".github"):
        files.extend(path for path in (root / folder).rglob("*") if path.is_file() and path.name.upper() not in local_notes and "__pycache__" not in path.parts and path.suffix not in (".pyc", ".pyo"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(files)):
            archive.write(path, Path("inferencehub") / path.relative_to(root))
    return destination


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    print(package(root, root / "dist" / "inferencehub.zip"))
