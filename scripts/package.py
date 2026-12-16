"""Build a source ZIP using an allowlist; never include generated local state."""
import zipfile
from pathlib import Path


def package(root: Path, destination: Path):
    include = [
        "README.md", "DEVELOPMENT.md", "AGENTS.md", "ACCEPTANCE.md", "PILOT.md", "VERIFICATION.md", "LICENSE", "pyproject.toml", ".gitignore", "projects.example.toml",
        "compose.yaml", "gateway_hook.py", "bootstrap.py", "Setup.cmd", "setup.sh",
    ]
    files = [root / name for name in include]
    for folder in ("bedrock_gateway", "tests", "scripts", ".github"):
        files.extend(path for path in (root / folder).rglob("*") if path.is_file() and "__pycache__" not in path.parts and path.suffix not in (".pyc", ".pyo"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(files)):
            archive.write(path, Path("inferencehub") / path.relative_to(root))
    return destination


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    print(package(root, root / "dist" / "inferencehub.zip"))
