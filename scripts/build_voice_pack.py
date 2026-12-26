#!/usr/bin/env python3
"""Package the optional Voice pack (offline Whisper + Piper) as a zip.

The base installer leaves out these libraries to stay small. Run this with the
same Python that built the app:

    venv\\Scripts\\python.exe scripts\\build_voice_pack.py

It copies the installed packages into build/voice_pack/ and zips them to
dist/VAVE-Voice-Pack.zip. Extract the zip's `voice_pack` folder beside VAVE.exe
to enable offline speech recognition and Piper speech.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = (
    "faster_whisper",
    "ctranslate2",
    "av",
    "tokenizers",
    "huggingface_hub",
    "piper",
    "piper_phonemize",
    "pathvalidate",
)


def site_packages() -> Path:
    import sysconfig
    for key in ("purelib", "platlib"):
        folder = Path(sysconfig.get_paths()[key])
        if folder.is_dir():
            return folder
    raise SystemExit("Could not find this Python's site-packages folder.")


def dist_info_names(folder: Path, package: str) -> list:
    names = []
    lowered = package.lower().replace("-", "_")
    for entry in folder.glob("*.dist-info"):
        stem = entry.name.split("-", 1)[0].lower().replace("-", "_")
        if stem == lowered:
            names.append(entry)
    return names


def copy_packages(source: Path, target: Path) -> list:
    copied = []
    for package in PACKAGES:
        path = source / package
        if not path.is_dir():
            continue
        destination = target / package
        shutil.copytree(path, destination, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.pyo"), dirs_exist_ok=True)
        for info in dist_info_names(source, package):
            shutil.copytree(info, target / info.name, dirs_exist_ok=True)
        copied.append(package)
    return copied


def write_manifest(staged: Path, copied: list[str]) -> Path:
    """Write deterministic SHA-256 manifest.json for the staged voice pack."""
    files = {}
    for path in sorted(staged.rglob("*"), key=lambda p: p.relative_to(staged).as_posix()):
        if path.is_file() and path.name != "manifest.json":
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    digest.update(chunk)
            files[path.relative_to(staged).as_posix()] = digest.hexdigest()
    manifest = {
        "schema_version": 1,
        "packages": sorted(copied),
        "files": files,
    }
    out = staged / "manifest.json"
    out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def build(output: Path | None = None) -> Path:
    staged = ROOT / "build" / "voice_pack" / "voice_pack"
    if staged.exists():
        shutil.rmtree(staged)
    staged.mkdir(parents=True, exist_ok=True)
    copied = copy_packages(site_packages(), staged)
    if not copied:
        raise SystemExit(
            "No Voice pack packages are installed here. Install faster-whisper "
            "and piper-tts in the build venv first.")
    write_manifest(staged, copied)
    output = Path(output or ROOT / "dist" / "VAVE-Voice-Pack.zip")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(staged.rglob("*"), key=lambda p: p.relative_to(staged).as_posix()):
            if path.is_file():
                bundle.write(path, "voice_pack/" + path.relative_to(staged).as_posix())
    print("Voice pack packages: " + ", ".join(copied))
    print(f"Wrote {output} ({output.stat().st_size / (1024 * 1024):.1f} MB)")
    print("Extract the zip's voice_pack folder beside VAVE.exe, then restart VAVE.")
    return output


def main() -> int:
    build()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
