"""Optional Voice pack: offline speech libraries kept out of the base installer.

The base Windows build leaves out faster-whisper (offline speech recognition)
and Piper (offline text-to-speech) so the installer stays small. Those libraries
are shipped separately in `VAVE-Voice-Pack.zip`; extracting its `voice_pack`
folder beside `VAVE.exe` (or into `_internal`) lets the app import them. This
module adds that folder to sys.path before speech imports the optional
libraries, and changes nothing when the pack is not installed.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional


def candidate_dirs():
    dirs = []
    frozen = getattr(sys, "_MEIPASS", "")
    if frozen:
        dirs.append(Path(frozen) / "voice_pack")
        dirs.append(Path(frozen).parent / "voice_pack")
    dirs.append(Path(__file__).resolve().parent.parent / "voice_pack")
    return dirs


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
