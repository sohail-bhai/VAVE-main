"""Headless startup launcher for VAVE remote access (Ollama + API + Telegram)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODELS_DIR = r"E:\ollama\models"
DEFAULT_PLAYWRIGHT_DIR = r"E:\programs\ms-playwright"
SHORTCUT_NAME = "VAVE Remote Host.lnk"


def is_port_open(host: str, port: int, timeout: float = 0.6) -> bool:
    """Return True when a TCP service is already accepting connections."""
    target_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(timeout)
    try:
        return probe.connect_ex((target_host, int(port))) == 0
    except OSError:
        return False
    finally:
        probe.close()


def find_ollama_exe() -> Optional[Path]:
    """Locate the Ollama server executable without assuming C: install."""
    candidates = [
        Path(r"E:\ollama\app\ollama.exe"),
        Path(r"D:\ollama\app\ollama.exe"),
    ]
    which = shutil.which("ollama")
    if which:
        candidates.append(Path(which))
    for path in candidates:
        if path.is_file():
            return path
    return None


def _detached_flags() -> int:
    flags = 0
    for attr in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= getattr(subprocess, attr, 0)
    return flags


def _open_log_handles(log_path: Path):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    return open(log_path, "ab")


def ensure_ollama_serving(
    host: str = "127.0.0.1",
    port: int = 11434,
    models_dir: str = DEFAULT_MODELS_DIR,
    log_path: Optional[Path] = None,
) -> dict:
    """Start Ollama headless with models pinned off C: if it is not listening."""
    if is_port_open(host, port):
        return {"status": "already_running", "host": host, "port": port}

    exe = find_ollama_exe()
    if exe is None:
        return {"status": "missing_executable", "host": host, "port": port}

    env = dict(os.environ)
    env.setdefault("OLLAMA_MODELS", models_dir)
    target_log = Path(log_path) if log_path else (REPO_ROOT / "logs" / "ollama-host.log")
    handle = _open_log_handles(target_log)
    try:
        proc = subprocess.Popen(
            [str(exe), "serve"],
            cwd=str(exe.parent),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=handle,
            creationflags=_detached_flags(),
        )
    finally:
        handle.close()
    return {"status": "started", "pid": getattr(proc, "pid", None), "exe": str(exe)}


def _pick_python(repo_root: Path) -> Path:
    scripts_dir = repo_root / "venv" / "Scripts"
    for name in ("pythonw.exe", "python.exe"):
        candidate = scripts_dir / name
        if candidate.is_file():
            return candidate
    return Path(sys.executable)


def ensure_vave_server(
    repo_root: Path = REPO_ROOT,
    host: str = "0.0.0.0",
    port: int = 8765,
    models_dir: str = DEFAULT_MODELS_DIR,
    playwright_dir: str = DEFAULT_PLAYWRIGHT_DIR,
    log_path: Optional[Path] = None,
) -> dict:
    """Start VAVE's API + PWA + Telegram server detached if not already up."""
    if is_port_open("127.0.0.1", port):
        return {"status": "already_running", "host": host, "port": port}

    repo = Path(repo_root)
    python_exe = _pick_python(repo)
    main_py = repo / "main.py"
    if not main_py.is_file():
        return {"status": "missing_entrypoint", "path": str(main_py)}

    env = dict(os.environ)
    env.setdefault("OLLAMA_MODELS", models_dir)
    env.setdefault("PLAYWRIGHT_BROWSERS_PATH", playwright_dir)
    target_log = Path(log_path) if log_path else (repo / "logs" / "remote-host.console.log")
    handle = _open_log_handles(target_log)
    try:
        proc = subprocess.Popen(
            [str(python_exe), str(main_py), "--server", "--host", str(host), "--port", str(port)],
            cwd=str(repo),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=handle,
            creationflags=_detached_flags(),
        )
    finally:
        handle.close()
    return {
        "status": "started",
        "pid": getattr(proc, "pid", None),
        "exe": str(python_exe),
        "host": host,
        "port": port,
    }


def startup_shortcut_path() -> Path:
    """Return the user's Windows Startup shortcut path for VAVE Remote Host."""
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / SHORTCUT_NAME
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / SHORTCUT_NAME


def install_startup_shortcut(
    repo_root: Path = REPO_ROOT,
    host: str = "0.0.0.0",
    port: int = 8765,
) -> Path:
    """Create a Windows Startup shortcut launching the windowless remote host."""
    from win32com.client import Dispatch

    repo = Path(repo_root).resolve()
    pythonw = _pick_python(repo)
    shortcut_path = startup_shortcut_path()
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)

    shell = Dispatch("WScript.Shell")
    shortcut = shell.CreateShortcut(str(shortcut_path))
    shortcut.TargetPath = str(pythonw)
    shortcut.Arguments = subprocess.list2cmdline(
        [str(Path(__file__).resolve()), "--host", str(host), "--port", str(port)]
    )
    shortcut.WorkingDirectory = str(repo)
    shortcut.Description = "Start VAVE Remote Host (Telegram + Mobile API + Ollama) at Windows logon"
    shortcut.Save()
    return shortcut_path


def uninstall_startup_shortcut() -> bool:
    """Remove the Windows Startup shortcut if present."""
    path = startup_shortcut_path()
    if path.exists():
        path.unlink()
        return True
    return False


def collect_status(repo_root: Path = REPO_ROOT, port: int = 8765) -> dict:
    """Return current listener and startup-registration state."""
    return {
        "ollama_listening": is_port_open("127.0.0.1", 11434),
        "vave_listening": is_port_open("127.0.0.1", port),
        "startup_installed": startup_shortcut_path().is_file(),
        "startup_path": str(startup_shortcut_path()),
        "repo_root": str(Path(repo_root)),
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--install-startup", action="store_true")
    parser.add_argument("--uninstall-startup", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)

    if args.install_startup:
        path = install_startup_shortcut(REPO_ROOT, host=args.host, port=args.port)
        print(json.dumps({"installed": str(path)}, indent=2))
        return 0
    if args.uninstall_startup:
        removed = uninstall_startup_shortcut()
        print(json.dumps({"removed": removed}, indent=2))
        return 0
    if args.status:
        print(json.dumps(collect_status(REPO_ROOT, port=args.port), indent=2))
        return 0

    ollama_res = ensure_ollama_serving()
    vave_res = ensure_vave_server(REPO_ROOT, host=args.host, port=args.port)
    print(json.dumps({"ollama": ollama_res, "vave": vave_res}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
