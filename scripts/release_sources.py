"""Create the public source archive from the current working files and a narrow allowlist."""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aihub import __version__
from aihub.core import digest, reparse


PUBLIC_FILES = (
    ".gitattributes", ".gitignore", "LICENSE", "README.md", "launcher.py", "requirements.lock",
    "aihub/guide/ai-hub/SKILL.md",
    "aihub/knowledge_seed/AIHUB-MIT.txt", "aihub/knowledge_seed/published-manifest.sha256",
    "packaging/AIHub.ico", "packaging/AIHub.spec", "packaging/setup.nsi",
    "scripts/bootstrap.ps1", "scripts/build_windows.py", "scripts/public_acceptance.py",
    "scripts/release_sources.py", "showcase/AIHub.html",
)
PUBLIC_PATTERNS = ("aihub/*.py", "aihub/web/*.css", "aihub/web/*.html", "aihub/web/*.js", "tests/test_*.py")


def source_files(root):
    paths = {root/name for name in PUBLIC_FILES}
    for pattern in PUBLIC_PATTERNS:
        paths.update(root.glob(pattern))
    for path in paths:
        if not path.is_file() or any(reparse(parent) for parent in (path, *path.parents) if parent.is_relative_to(root)):
            raise ValueError(f"Invalid public source file: {path.relative_to(root)}")
    return sorted(paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"artifacts")
    args = parser.parse_args()
    output = args.output.absolute()
    output.mkdir(parents=True, exist_ok=True)
    paths = source_files(ROOT)
    archive = output/f"AIHub-{__version__}-source.zip"
    names = [f"AIHub/{path.relative_to(ROOT).as_posix()}" for path in paths]
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zip_file:
        for path, name in zip(paths, names):
            zip_file.write(path, name)
    with zipfile.ZipFile(archive) as zip_file:
        if zip_file.namelist() != names or zip_file.testzip() is not None:
            raise ValueError("Source archive verification failed")
    assets = [archive]
    setup = output/f"AIHub-{__version__}-Windows-x64-Setup.exe"
    if setup.is_file():
        assets.append(setup)
    (output/"SHA256SUMS.txt").write_text("".join(f"{digest(path)}  {path.name}\n" for path in sorted(assets)), encoding="ascii")
    print(json.dumps({"source": archive.name, "entries": len(paths), "sha256": digest(archive)}))


if __name__ == "__main__":
    main()
