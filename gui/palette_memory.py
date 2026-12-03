"""Memory for the command bar: what this user actually types.

Recent and frequent commands, ordered so a click is faster than typing.
Persisted in data/palette_recents.json; a corrupted file is reset rather
than trusted. Pure functions, no UI, so the palette and tests both use it.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

_MAX_ENTRIES = 12
_MAX_LISTED = 6
_lock = threading.Lock()
_path_override = None


def _store_path() -> Path:
    if _path_override:
        return Path(_path_override)
    from assistant.config import get_setting
    data_dir = os.environ.get("VAVE_DATA_DIR") or get_setting("vave_data_dir", "")
    if data_dir:
        base = Path(data_dir)
    else:
        from assistant import paths
        base = paths.data_root()
    base.mkdir(parents=True, exist_ok=True)
    return base / "palette_recents.json"


def set_store_path(path) -> None:
    """Redirect the store (tests)."""
    global _path_override
    _path_override = path


def record(command: str) -> None:
    """Note one executed command: bumps its count and moves it to front."""
    command = str(command or "").strip()
    if not command:
        return
    with _lock:
        entries = _load()
        now = time.time()
        for entry in entries:
            if entry["text"].lower() == command.lower():
                entry["count"] = entry.get("count", 1) + 1
                entry["last"] = now
                break
        else:
            entries.append({"text": command, "count": 1, "last": now})
        entries.sort(key=lambda e: (-e.get("count", 1), -e.get("last", 0)))
        entries = entries[:_MAX_ENTRIES]
        _save(entries)


def suggest(prefix: str = "") -> list:
    """Recorded commands worth showing, newest/frequent first.

    With a prefix, only matches; without, the most useful few. Never
    suggests the exact text being typed.
    """
    prefix = str(prefix or "").strip().lower()
    with _lock:
        entries = _load()
    now = time.time()
    scored = []
    for entry in entries:
        text = entry["text"]
        if prefix and prefix not in text.lower():
            continue
        if not prefix and text.lower() == prefix:
            continue
        # Frequency decays with age, so an old favourite cannot crowd out
        # what the user is doing now.
        age_days = max(0.0, (now - entry.get("last", 0)) / 86400)
        score = entry.get("count", 1) / (1.0 + age_days)
        scored.append((score, text))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [text for _, text in scored[:_MAX_LISTED]]


def _load() -> list:
    try:
        raw = json.loads(_store_path().read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [e for e in raw if isinstance(e, dict) and e.get("text")]
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    return []


def _save(entries: list) -> None:
    path = _store_path()
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
