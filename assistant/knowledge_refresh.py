"""Keeps opted-in knowledge folders fresh without being asked.

Only runs when the user opted in twice: folders listed in ``knowledge_folders``
and ``knowledge_auto_refresh_minutes`` greater than zero. A pass is cheap when
nothing changed - it fingerprints the folders (file count, newest modification
time, total size) and only re-indexes when that fingerprint moves.

The fingerprint walk is bounded, so a folder with a million files does not turn
a background timer into a disk storm.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from assistant.config import get_setting
from assistant.folder_knowledge import (
    SKIP_DIRECTORIES,
    TEXT_SUFFIXES,
    _indexing,
    configured_folders,
    index_folder,
    _summarise,
)

logger = logging.getLogger(__name__)

INTERVAL_SETTING = "knowledge_auto_refresh_minutes"
MAX_FILES_PER_SCAN = 500

_state: Dict[str, object] = {"signature": None, "last_run": 0.0,
                            "last_message": ""}
_thread: Optional[threading.Thread] = None
_stop = threading.Event()
_lock = threading.Lock()


def folder_signature(folders: Optional[List[Path]] = None) -> Tuple:
    """A cheap fingerprint of the text files in the opted-in folders.

    Changes when a file is added, removed, renamed, or edited. Bounded so the
    walk stays quick even for large folders.
    """
    folders = configured_folders() if folders is None else folders
    parts: List[Tuple[str, int, float, int]] = []
    for folder in folders:
        count = 0
        newest = 0.0
        total = 0
        truncated = False
        try:
            for root, dirs, files in os.walk(folder):
                dirs[:] = sorted(d for d in dirs
                                 if d.lower() not in SKIP_DIRECTORIES
                                 and not d.startswith("."))
                for name in sorted(files):
                    path = Path(root) / name
                    if path.suffix.lower() not in TEXT_SUFFIXES:
                        continue
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    count += 1
                    newest = max(newest, stat.st_mtime)
                    total += stat.st_size
                    if count >= MAX_FILES_PER_SCAN:
                        truncated = True
                        break
                if truncated:
                    break
        except OSError as error:
            logger.info("[Knowledge] Could not scan %s: %s", folder, error)
            continue
        # The cap is per folder: a big first folder must not make every
        # later folder look unchanged.
        parts.append((str(folder), count, round(newest, 3), total, truncated))
    return tuple(parts)


def should_run() -> bool:
    """Auto-refresh needs both an interval and at least one opted-in folder."""
    try:
        minutes = float(get_setting(INTERVAL_SETTING, 0) or 0)
    except (TypeError, ValueError):
        return False
    return minutes > 0 and bool(configured_folders())


def check_once(say=None) -> bool:
    """Index once if the folders changed. Returns True when it did work.

    A failed or missing vector store is recorded and skipped, never raised:
    this runs in the background of a live assistant.
    """
    folders = configured_folders()
    if not folders:
        return False

    signature = folder_signature(folders)
    if signature == _state.get("signature"):
        _state["last_message"] = "Folders are already up to date."
        return False

    if _indexing.is_set():
        # A voice-triggered pass is already running. The signature stays
        # uncommitted so the next tick retries instead of dropping the change.
        _state["last_message"] = "A knowledge refresh is already running."
        return False

    _indexing.set()
    try:
        reports = [index_folder(folder) for folder in folders]
    except Exception as error:
        # Not committed either: a failed pass must be retried while the
        # folders still differ from what was last indexed successfully.
        logger.exception("[Knowledge] Auto-refresh failed")
        _state["last_message"] = f"Refresh failed: {error}"
        return False
    finally:
        _indexing.clear()

    # Only commit the signature when every folder succeeded cleanly without
    # errors or failed files, so partial/failed passes are retried next tick.
    had_failures = any(
        bool(r.get("errors") or r.get("failed"))
        for r in reports
        if isinstance(r, dict)
    )
    if not had_failures:
        _state["signature"] = signature

    try:
        message = _summarise(reports)
        logger.info("[Knowledge] Auto-refresh: %s", message)
        _state["last_run"] = time.time()
        _state["last_message"] = message
        if say is not None:
            try:
                say(message)
            except Exception as exc:
                logger.debug("[Knowledge] say() failed: %s", exc)
    except Exception:
        logger.exception("[Knowledge] Could not report the auto-refresh")
    return True


def refresh_now() -> Dict[str, object]:
    """A button-sized pass: index the configured folders right now.

    Unlike the timer, this ignores the last fingerprint, because the user
    asked for it. It never raises; a failure comes back in the message.
    """
    if not configured_folders():
        return {"ran": False,
                "message": "No knowledge folders are configured yet."}
    reset_state()
    try:
        ran = check_once()
    except Exception as error:
        logger.exception("[Knowledge] Manual refresh failed")
        _state["last_message"] = f"Refresh failed: {error}"
        return {"ran": False, "message": _state["last_message"]}
    # check_once always leaves a message now: indexed, up to date, busy or
    # failed. Falling back here would hide which of those happened.
    message = str(_state.get("last_message") or "Nothing to index right now.")
    return {"ran": bool(ran), "message": message}


def last_run() -> Dict[str, object]:
    """When the last successful pass finished, and what it said."""
    return {"at": float(_state.get("last_run") or 0.0),
            "message": str(_state.get("last_message") or "")}


def _loop(say=None) -> None:
    while not _stop.is_set():
        try:
            minutes = float(get_setting(INTERVAL_SETTING, 0) or 0)
        except (TypeError, ValueError):
            minutes = 0
        if minutes <= 0:
            # Off right now. Keep the thread alive so turning it on in
            # config.json starts working without an app restart.
            if _stop.wait(60):
                break
            continue
        # Sleep first: startup already has enough work to do.
        if _stop.wait(minutes * 60):
            break
        try:
            check_once(say)
        except Exception:
            logger.exception("[Knowledge] Auto-refresh pass failed")


def start(say=None) -> bool:
    """Start the daemon once. False when auto-refresh is off or unconfigured."""
    global _thread
    if not should_run():
        return False
    with _lock:
        if _thread is not None and _thread.is_alive():
            return True
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(say,), daemon=True,
                                   name="vave-knowledge-refresh")
        from assistant.reliability import lifecycle
        lifecycle.start_thread("knowledge_refresh", _thread, _stop.set)
    logger.info("[Knowledge] Auto-refresh every %s minutes",
                get_setting(INTERVAL_SETTING, 0))
    return True


def stop() -> None:
    """Stop the daemon (used by tests and clean shutdown)."""
    global _thread
    with _lock:
        _stop.set()
        thread = _thread
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=2)
        if not thread.is_alive():
            from assistant.reliability import lifecycle
            lifecycle.unregister("knowledge_refresh", thread)
            with _lock:
                if _thread is thread:
                    _thread = None


def reset_state() -> None:
    """Forget the last fingerprint, so the next check re-indexes once.

    The last-run report is kept: it describes what actually happened, and a
    forced refresh should not erase that record.
    """
    _state["signature"] = None
