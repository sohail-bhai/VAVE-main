"""The doctor's checks for this machine: Python, packages, files, the phone.

Moved out of doctor.py as-is: the interpreter and environment checks, and the
checks for what sits around the assistant - the speech engine, the pending
approvals, the phone port, the knowledge folders, the update channel. They
reach for the shared verdicts through doctor_common; doctor re-exports every
name here so its callers and tests do not change at all.
"""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List
import logging
logger = logging.getLogger(__name__)

from assistant.doctor_common import (
    CORE_PACKAGES,
    MIN_PYTHON,
    OK,
    OPTIONAL_PACKAGES,
    PROJECT_ROOT,
    WARN,
    FAIL,
    _result,
)

def check_python() -> Dict[str, str]:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PYTHON:
        return _result("Python version", OK, version)
    return _result(
        "Python version", FAIL, f"{version} is older than "
        f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
        "Install a newer Python and recreate the venv.")


def check_venv() -> Dict[str, str]:
    if getattr(sys, "frozen", False):
        # A packaged install bundles its runtime; there is no venv to activate.
        return _result("Virtual environment", OK, "bundled runtime (packaged app)")
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    if in_venv:
        return _result("Virtual environment", OK, sys.prefix)
    return _result(
        "Virtual environment", WARN,
        "Running on the system Python, not the project venv",
        "Activate it first: venv\\Scripts\\activate")


def _package_check(module: str, purpose: str, fix: str) -> Dict[str, str]:
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        found = False
    if found:
        return _result(f"{module}", OK, f"installed ({purpose})")
    return _result(f"{module}", WARN, f"missing ({purpose})", fix)


def check_packages() -> List[Dict[str, str]]:
    results = []
    for module, purpose in CORE_PACKAGES:
        results.append(_package_check(module, purpose, "pip install -r requirements.txt"))
    for module, purpose, fix in OPTIONAL_PACKAGES:
        results.append(_package_check(module, purpose, fix))
    return results


def check_config(path: Path | None = None) -> Dict[str, str]:
    if path is None:
        from assistant.config import CONFIG_FILE
        path = CONFIG_FILE
    else:
        path = Path(path)
    if not path.exists():
        return _result(
            "config.json", WARN, f"not found at {path}; defaults are used",
            "Create config.json next to main.py (or copy the one from your "
            "working setup) to keep your settings.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return _result("config.json", FAIL, f"cannot be read: {error}",
                       "Fix the JSON, or delete the file to fall back to defaults.")
    if not isinstance(data, dict):
        return _result("config.json", FAIL, "top level is not an object",
                       "Make the file a JSON object of settings.")
    return _result("config.json", OK, f"{len(data)} settings, valid JSON")


def check_data_dir() -> Dict[str, str]:
    """Read-only: an existing folder gets a probe write; a missing one is
    reported, not created. A checkup must not change the thing it inspects."""
    from assistant import paths

    data_dir = paths.data_dir()
    if not data_dir.exists():
        return _result("Data folder", OK,
                       f"{data_dir} not created yet (first run makes it)")
    probe = data_dir / ".vave_write_probe"
    try:
        probe.write_text("ok", encoding="utf-8")
    except OSError as error:
        return _result("Data folder", FAIL, f"{data_dir} is not writable: {error}",
                       "Check folder permissions, or set VAVE_DATA_DIR elsewhere.")
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    return _result("Data folder", OK, str(data_dir))


def check_control_db() -> Dict[str, str]:
    from assistant.control.store import get_default_db_path

    path = get_default_db_path()
    if not path.exists():
        return _result("Control database", OK,
                       f"{path} not created yet (first launch makes it)")
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            row = connection.execute("PRAGMA quick_check").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        return _result("Control database", FAIL, f"{path} is unreadable: {error}",
                       "Back it up, then delete it to start a fresh database.")
    verdict = (row or ["unknown"])[0]
    if verdict == "ok":
        return _result("Control database", OK, str(path))
    return _result("Control database", WARN, f"integrity check says: {verdict}",
                   "Back it up, then delete it to start a fresh database.")


def check_secret_key() -> Dict[str, str]:
    from assistant import paths

    key_path = paths.data_dir() / "secret.key"
    if key_path.exists():
        return _result("Credential key", OK, str(key_path))
    return _result(
        "Credential key", WARN, "not created yet (made on first stored credential)",
        "Nothing to do until you save a credential; back this file up afterwards.")




def check_speech_engine() -> Dict[str, str]:
    """Which recogniser will actually be used, and does it stay offline?

    The answer comes from `speech.active_engine()`, the same function the
    microphone path reads, so the doctor cannot claim offline recognition
    while `auto` quietly sends audio to Google.
    """
    from assistant.config import get_setting

    engine = str(get_setting("stt_engine", "auto") or "auto").lower()
    try:
        from assistant import speech
        active = speech.active_engine()
    except Exception:
        active = "google"
    if engine == "google":
        if active == "google":
            return _result("Speech recognition", WARN,
                           "Google online recogniser only (online_stt_allowed=True)",
                           "Set stt_engine to auto and install faster-whisper for "
                           "offline recognition.")
        return _result("Speech recognition", WARN,
                       "Google STT configured but disabled (online_stt_allowed=False or local_only)",
                       "Install faster-whisper for offline recognition or enable online_stt_allowed explicitly.")
    if active == "whisper":
        return _result("Speech recognition", OK,
                       f"offline faster-whisper ({engine})")
    if active == "google":
        return _result("Speech recognition", WARN,
                       "no offline recogniser; Google is used (online_stt_allowed=True), so audio leaves "
                       "this machine",
                       "pip install faster-whisper so speech stays local. Until "
                       "then the status line says Google, online.")
    return _result("Speech recognition", WARN,
                   "unavailable offline; online STT disabled (nothing sent)",
                   "Install faster-whisper for offline recognition, or enable online_stt_allowed in Settings.")


def check_pending_approvals() -> Dict[str, str]:
    """Destructive steps a headless run left for a person to answer."""
    from assistant import approvals

    problem = approvals.load_error()
    if problem:
        return _result("Pending approvals", WARN, problem,
                       "Delete or repair data/pending_approvals.json; a "
                       "corrupt store hides every waiting question.")
    waiting = approvals.entries()
    if not waiting:
        return _result("Pending approvals", OK, "none waiting")
    ids = ", ".join(str(entry.get("id", "?")) for entry in waiting[:5])
    more = "" if len(waiting) <= 5 else f" (+{len(waiting) - 5} more)"
    return _result("Pending approvals", WARN,
                   f"{len(waiting)} waiting: {ids}{more}",
                   "python main.py --approvals, then --approve <id> or --deny <id>")


def check_openclaw() -> Dict[str, str]:
    """Is the optional OpenClaw worker installed, and does it run?

    Optional by design: a missing worker is a warning, never a failure.
    """
    from assistant import openclaw

    cli = openclaw.find_cli()
    if cli is None:
        return _result("OpenClaw worker", WARN,
                       "not installed (optional worker)",
                       openclaw.INSTALL_HINT)
    version = openclaw.version()
    if version:
        return _result("OpenClaw worker", OK, f"{version} at {cli}")
    return _result("OpenClaw worker", WARN, f"found at {cli}, but did not answer",
                   f"Run \"{cli} --version\" to see the error.")


def check_phone_port(host: str = "127.0.0.1", port: int = 8765) -> Dict[str, str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(0.5)
        free = sock.connect_ex((host, port)) != 0
    except OSError as error:
        return _result("Phone port", WARN, f"could not be checked: {error}")
    finally:
        sock.close()
    if free:
        return _result("Phone port", OK, f"{host}:{port} is free")
    return _result("Phone port", OK, f"{host}:{port} is in use (ALINA server may be running)")


def check_tailscale() -> Dict[str, str]:
    """Read-only Tailscale mesh & DERP relay diagnostic (never blocks if absent)."""
    from assistant.api.routes_system import _probe_tailscale

    info = _probe_tailscale()
    if not info.get("installed"):
        return _result("Tailscale", OK, "not installed (optional for remote 5G access)")
    if not info.get("connected"):
        state = info.get("backend_state") or "disconnected"
        return _result(
            "Tailscale",
            WARN,
            f"installed, {state}",
            "Open Tailscale and sign in to reach ALINA over 5G/remote networks.",
        )

    ip = info.get("ip") or "no IP"
    peers_online = int(info.get("peers_online") or 0)
    relay_only = int(info.get("relay_only_peers") or 0)
    relays = [str(r) for r in (info.get("relays") or []) if r]
    if peers_online > 0 and relay_only == peers_online and relays:
        return _result(
            "Tailscale",
            OK,
            f"connected ({ip}), {peers_online} peer(s) online via DERP relay {', '.join(relays)}",
        )
    if peers_online > 0:
        return _result(
            "Tailscale",
            OK,
            f"connected ({ip}), P2P direct ({peers_online} peer(s) online)",
        )
    suffix = f" (relay {', '.join(relays)})" if relays else ""
    return _result("Tailscale", OK, f"connected ({ip}), no peers online{suffix}")


def check_knowledge_folders() -> Dict[str, str]:
    from assistant.config import get_setting

    folders = get_setting("knowledge_folders", []) or []
    if not folders:
        return _result("Knowledge folders", OK, "none configured (folder indexing off)")
    missing = [str(folder) for folder in folders if not Path(folder).expanduser().is_dir()]
    if missing:
        return _result("Knowledge folders", WARN,
                       f"{len(missing)} of {len(folders)} do not exist: {', '.join(missing[:3])}",
                       "Edit knowledge_folders in config.json.")
    return _result("Knowledge folders", OK, f"{len(folders)} folders indexed on demand")


def check_update() -> Dict[str, str]:
    """Read-only update check against the configured feed, if any.

    Unconfigured is fine and stated plainly: VAVE never calls home
    unprompted, so this check only fetches when the user set a URL.
    """
    from assistant.update_check import check_for_update
    outcome = check_for_update()
    status = {"ok": OK, "outdated": WARN, "unconfigured": OK,
              "error": WARN}.get(outcome["status"], WARN)
    return _result("Update check", status, outcome["detail"],
                   "" if outcome["status"] in ("ok", "unconfigured")
                   else "Download the newer release from the release page.")
