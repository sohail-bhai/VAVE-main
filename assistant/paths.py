"""Where TEJAS keeps the state that must stay writable.

An installed copy lives under Program Files, which a standard Windows
user cannot write to - yet settings, notes, the control database and
logs must survive ordinary use, upgrades and uninstalls. Resolution:

1. The install folder, while it is writable (a dev checkout or a
   portable install). Everything stays where it always has.
2. Otherwise the per-user profile: ``%LOCALAPPDATA%\\TEJAS`` on Windows,
   ``~/.local/share/TEJAS`` elsewhere. No installer touches it, so user
   state survives an upgrade or an uninstall of the program folder.

``TEJAS_DATA_DIR`` stays the top override in the modules that already
honour it (tests rely on that); this module is what the *defaults*
resolve through, so the probe below is the only new behaviour.

The writability check is a real create-and-delete, not ``os.access``:
on Windows, ``os.access(..., W_OK)`` looks at the read-only flag and
says "yes" for Program Files even when a standard user cannot write.
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


_install_writable_cache: bool | None = None


def _install_writable() -> bool:
    """True when a file can really be created in the install folder.

    Probed once per process: writability of the install folder does not
    change mid-run, and callers resolve paths often enough that a probe
    file flashing in the folder on every call would be visible noise.
    """
    global _install_writable_cache
    if _install_writable_cache is not None:
        return _install_writable_cache
    try:
        probe = PROJECT_ROOT / ".tejas-write-probe"
        probe.touch()
        probe.unlink()
        _install_writable_cache = True
        return True
    except OSError:
        _install_writable_cache = False
        return False


def user_profile_dir() -> Path:
    """The per-user folder TEJAS falls back to on a read-only install."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(
            Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(
            Path.home() / ".local" / "share")
    return Path(base) / "TEJAS"


def state_root() -> Path:
    """The writable root for settings and state (see the module docstring)."""
    return PROJECT_ROOT if _install_writable() else user_profile_dir()


def data_root() -> Path:
    """Where the data folder lives: notes, the control database, and so on."""
    return state_root() / "data"


def log_root() -> Path:
    """Where logs and the audit ledger live."""
    return state_root() / "logs"
