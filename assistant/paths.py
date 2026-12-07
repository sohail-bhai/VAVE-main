"""Where VAVE keeps the state that must stay writable.

An installed copy lives in a folder the installer owns, and settings,
notes, the control database and logs must survive ordinary use, upgrades
and uninstalls. Resolution:

1. A dev checkout or a portable copy (nothing that will be uninstalled):
   the install folder, while it is writable. Everything stays where it
   always has.
2. An installed copy (a packaged app with the installer's ``unins*.exe``
   beside it) or a read-only folder: the per-user profile,
   ``%LOCALAPPDATA%\\VAVE`` on Windows, ``~/.local/share/VAVE``
   elsewhere. No installer touches it, so user state survives an upgrade
   or an uninstall of the program folder. A portable copy that wants its
   state beside the exe anyway sets ``VAVE_DATA_DIR``.

The desktop shortcut uses ``VAVE_STATE_ROOT`` to keep settings, data, and logs
in the original checkout while the application code comes from a cached build.

``VAVE_DATA_DIR`` stays the top override in the modules that already
honour it (tests rely on that); this module is what the *defaults*
resolve through, so the probe below is the only new behaviour.

The writability check is a real create-and-delete, not ``os.access``:
on Windows, ``os.access(..., W_OK)`` looks at the read-only flag and
says "yes" for Program Files even when a standard user cannot write.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


_install_writable_cache: bool | None = None


def _installed_copy() -> bool:
    """True for a copy the installer owns, which the uninstaller will clear.

    The installer leaves ``unins*.exe`` beside the program's exe. State
    must never live in that tree: the runbook caught an uninstall
    orphaning config, the control database and logs inside it, and a
    standard per-user install is writable, so the probe alone cannot
    tell a dev checkout from an installed copy. In a frozen app
    ``PROJECT_ROOT`` is the ``_internal`` folder one level below the
    exe, so the marker is searched beside both.
    """
    if not getattr(sys, "frozen", False):
        return False
    folders = {PROJECT_ROOT, PROJECT_ROOT.parent}
    if getattr(sys, "executable", ""):
        folders.add(Path(sys.executable).resolve().parent)
    for folder in folders:
        if any(folder.glob("unins*.exe")):
            return True
    return False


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
        probe = PROJECT_ROOT / ".vave-write-probe"
        probe.touch()
        probe.unlink()
        _install_writable_cache = True
        return True
    except OSError:
        _install_writable_cache = False
        return False


def user_profile_dir() -> Path:
    """The per-user folder VAVE falls back to on a read-only install."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(
            Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(
            Path.home() / ".local" / "share")
    folder = Path(base) / "VAVE"
    if not folder.exists():
        # A build from the brief VAVE->TEJAS naming window would have
        # left state under the old name; keep it reachable.
        renamed = Path(base) / "TEJAS"
        if renamed.exists():
            return renamed
    return folder


def state_root() -> Path:
    """The writable root for settings and state (see the module docstring)."""
    override = os.environ.get("VAVE_STATE_ROOT", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if _installed_copy():
        return user_profile_dir()
    return PROJECT_ROOT if _install_writable() else user_profile_dir()


def data_root() -> Path:
    """Where the data folder lives: notes, the control database, and so on."""
    return state_root() / "data"


def log_root() -> Path:
    """Where logs and the audit ledger live."""
    return state_root() / "logs"


def data_dir() -> Path:
    """The one answer to "where does user state live".

    Resolution is environment override, then the `vave_data_dir` setting, then
    this module's default root. `diagnostics`, `data_backup` and `doctor` each
    carried a copy of those three steps and had already drifted (the backup
    ignored a configured profile), so every reader that only needs the folder
    goes through here. Modules that build more on top (Chroma, the audit
    ledger) keep their own resolver and call this first.
    """
    override = os.environ.get("VAVE_DATA_DIR", "").strip()
    if override:
        return Path(override)
    try:
        from assistant.config import get_setting
        configured = str(get_setting("vave_data_dir", "") or "").strip()
    except Exception:
        # A half-imported config (a cycle during startup) must not turn a path
        # lookup into a crash; the default root is still the right answer.
        configured = ""
    return Path(configured) if configured else data_root()
