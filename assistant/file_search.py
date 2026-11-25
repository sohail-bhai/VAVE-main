"""Find files by name in the folders the user actually opted into.

The My Files page had no data source: it filtered an always-empty list. This
searches the two places the user has already said TEJAS may look - ``file_shares``
and ``knowledge_folders`` - and nothing else. A fresh install has neither, and
the page says so instead of pretending to search the whole drive.

The walk is bounded (files visited, results) and skips dependency/build folders
and hidden names, so typing in the search box cannot turn into a disk storm.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List

from assistant.config import get_setting

MAX_RESULTS = 60
MAX_VISITED = 20_000

SKIP_DIRECTORIES = frozenset({
    "node_modules", ".git", ".svn", "venv", ".venv", "__pycache__",
    "dist", "build", "chroma_db", ".idea", ".vs",
})

# Never offer these by name, even inside an opted-in folder.
HIDDEN_NAMES = frozenset({
    ".env", "secret.key", "control.db", "id_rsa", "id_ed25519",
})


def roots() -> List[Path]:
    """Every folder the user opted into, expanded and de-duplicated."""
    configured: List[str] = []
    for key in ("file_shares", "knowledge_folders"):
        raw = get_setting(key, []) or []
        if isinstance(raw, str):
            raw = [raw]
        if isinstance(raw, list):
            configured.extend(str(item) for item in raw if str(item or "").strip())

    found: List[Path] = []
    seen = set()
    for entry in configured:
        try:
            path = Path(os.path.expandvars(os.path.expanduser(entry))).resolve()
        except (OSError, RuntimeError):
            continue
        if not path.is_dir():
            continue
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(path)
    return found


def _readable_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _modified(stamp: float) -> str:
    import datetime
    try:
        return datetime.datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return "unknown"


def describe(path: Path) -> Dict[str, object]:
    """One file in the shape the Files page renders."""
    try:
        info = path.stat()
    except OSError:
        return {}
    is_dir = path.is_dir()
    return {
        "name": path.name,
        "path": str(path),
        "source": "Computer",
        "folder": str(path.parent),
        "size": "folder" if is_dir else _readable_size(info.st_size),
        "modified": _modified(info.st_mtime),
        "icon": "folder" if is_dir else "file",
        "is_dir": is_dir,
    }


def _allowed(path: Path) -> bool:
    """Hidden directories are pruned by the walk; this guards the file name."""
    name = path.name
    return not name.startswith(".") and name.lower() not in HIDDEN_NAMES


def search(query: str, limit: int = MAX_RESULTS) -> List[Dict[str, object]]:
    """Files whose name contains ``query``, best matches first.

    An empty query returns nothing: the page asks the user to type rather than
    walking every configured folder on open.
    """
    wanted = " ".join(str(query or "").lower().split())
    if not wanted:
        return []

    results: List[Dict[str, object]] = []
    visited = 0
    for root in roots():
        for folder, directories, files in os.walk(root):
            directories[:] = sorted(
                name for name in directories
                if not name.startswith(".") and name.lower() not in SKIP_DIRECTORIES)
            for name in sorted(files):
                visited += 1
                if visited > MAX_VISITED:
                    break
                if wanted not in name.lower():
                    continue
                described = describe(Path(folder) / name)
                if described and _allowed(Path(folder) / name):
                    results.append(described)
                if len(results) >= max(1, int(limit)):
                    break
            if visited > MAX_VISITED or len(results) >= max(1, int(limit)):
                break
        if visited > MAX_VISITED or len(results) >= max(1, int(limit)):
            break

    # A name that starts with what was typed is what the user means far more
    # often than one that merely contains it.
    results.sort(key=lambda item: (
        not str(item["name"]).lower().startswith(wanted),
        str(item["name"]).lower()))
    return results
