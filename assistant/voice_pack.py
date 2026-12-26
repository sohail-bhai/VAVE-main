"""Optional Voice pack: offline speech libraries kept out of the base installer.

The base Windows build leaves out faster-whisper (offline speech recognition)
and Piper (offline text-to-speech) so the installer stays small. Those libraries
are shipped separately in `VAVE-Voice-Pack.zip`; extracting its `voice_pack`
folder beside `VAVE.exe` (or into `_internal`) lets the app import them. This
module adds that folder to sys.path before speech imports the optional
libraries, and changes nothing when the pack is not installed.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Optional, Tuple

MANIFEST_NAME = "manifest.json"
MANIFEST_SCHEMA_VERSION = 1


def candidate_dirs():
    dirs = []
    frozen = getattr(sys, "_MEIPASS", "")
    if frozen:
        dirs.append(Path(frozen) / "voice_pack")
        dirs.append(Path(frozen).parent / "voice_pack")
    dirs.append(Path(__file__).resolve().parent.parent / "voice_pack")
    return dirs


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_status(directory: Path) -> Tuple[str, str]:
    """Classify a voice pack as ``verified``, ``legacy_unverified``, or ``invalid``."""
    root = Path(directory)
    if not root.is_dir():
        return "invalid", f"Voice pack directory missing: {root}"
    if not (root / MANIFEST_NAME).exists():
        return "legacy_unverified", "no manifest (legacy pack)"
    ok, reason = verify_manifest(root)
    return ("verified" if ok else "invalid"), reason


def verify_manifest(directory: Path) -> Tuple[bool, str]:
    """Validate optional manifest.json checksums and schema version.

    Legacy voice packs without manifest.json remain accepted with an explicit
    note; packs with a malformed manifest, unsupported schema, missing file,
    or checksum mismatch fail closed.
    """
    root = Path(directory)
    if not root.is_dir():
        return False, f"Voice pack directory missing: {root}"
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.exists():
        return True, "no manifest (legacy pack)"
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"Corrupt voice pack manifest: {exc}"
    if not isinstance(data, dict) or data.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        return False, f"Unsupported voice pack manifest schema: {data.get('schema_version') if isinstance(data, dict) else type(data).__name__}"
    files = data.get("files")
    if not isinstance(files, dict):
        return False, "Voice pack manifest missing 'files' map"
    for rel, expected_hash in sorted(files.items()):
        target = (root / rel).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            return False, f"Manifest path escapes voice pack root: {rel}"
        if not target.is_file():
            return False, f"Missing voice pack asset: {rel}"
        if _sha256_file(target) != expected_hash:
            return False, f"Checksum mismatch for voice pack asset: {rel}"
    return True, f"verified {len(files)} file(s)"


def ensure_on_path(directory: Optional[Path] = None) -> Optional[Path]:
    """Put the Voice pack folder on sys.path. Returns it, or None if absent."""
    options = [Path(directory)] if directory is not None else candidate_dirs()
    for option in options:
        try:
            if option.is_dir():
                text = str(option)
                if text not in sys.path:
                    sys.path.insert(0, text)
                return option
        except OSError:
            continue
    return None


def installed() -> bool:
    return ensure_on_path() is not None
