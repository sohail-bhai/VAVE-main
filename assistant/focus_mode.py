"""Timed Focus Mode (Do Not Disturb) state management (R2.3).

When active, proactive non-critical notifications buffer into the notification
digest instead of interrupting via chat push or desktop popups. Security
alerts still surface immediately so machine misbehavior is never masked.
"""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

_lock = threading.RLock()
MAX_FOCUS_MINUTES = 24 * 60.0


def _state_path(path: Optional[Path] = None) -> Path:
    if path is not None:
        return Path(path)
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override) / "focus_mode.json"
    try:
        from assistant.config import get_setting
        cfg_dir = str(get_setting("vave_data_dir", "") or "")
        if cfg_dir:
            return Path(cfg_dir) / "focus_mode.json"
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    from assistant import paths
    return paths.data_root() / "focus_mode.json"


def _read_raw(path: Optional[Path] = None) -> Dict[str, object]:
    target = _state_path(path)
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        logger.warning("Focus mode state unreadable at %s; treating as inactive.", target)
        return {}


def _write_raw(payload: Dict[str, object], path: Optional[Path] = None) -> None:
    target = _state_path(path)
    tmp_name = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=str(target.parent),
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            from assistant.tasks_files import _fsync_file
            _fsync_file(handle)
        os.replace(tmp_name, target)
        tmp_name = None
    except OSError:
        logger.debug("Could not persist focus mode state", exc_info=True)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                logger.debug("Focus temp cleanup skipped for %s", tmp_name, exc_info=True)


def start_focus(
    minutes: float = 25.0,
    reason: str = "",
    now: Optional[float] = None,
    path: Optional[Path] = None,
) -> Dict[str, object]:
    """Activate timed Focus Mode for `minutes` (clamped 1..1440)."""
    try:
        duration_min = float(minutes)
    except (TypeError, ValueError) as err:
        raise ValueError("Focus duration must be a number of minutes.") from err
    if not math.isfinite(duration_min) or duration_min <= 0:
        raise ValueError("Focus duration must be a positive finite number.")
    duration_min = min(duration_min, MAX_FOCUS_MINUTES)

    ts = time.time() if now is None else float(now)
    until = ts + duration_min * 60.0
    state = {
        "active": True,
        "started_at": ts,
        "until": until,
        "minutes": round(duration_min, 2),
        "reason": str(reason or "").strip()[:160],
    }
    with _lock:
        _write_raw(state, path)
    return focus_status(now=ts, path=path)


def stop_focus(path: Optional[Path] = None) -> Dict[str, object]:
    """Turn off Focus Mode immediately."""
    with _lock:
        _write_raw({"active": False, "until": 0.0, "reason": ""}, path)
    return focus_status(path=path)


def focus_status(
    now: Optional[float] = None,
    path: Optional[Path] = None,
) -> Dict[str, object]:
    """Return normalized focus snapshot, auto-expiring elapsed windows cleanly."""
    ts = time.time() if now is None else float(now)
    with _lock:
        raw = _read_raw(path)
        active_flag = bool(raw.get("active"))
        try:
            until = float(raw.get("until") or 0.0)
        except (TypeError, ValueError):
            until = 0.0
        remaining = max(0, int(round(until - ts)))
        if active_flag and until > ts:
            return {
                "active": True,
                "remaining_seconds": remaining,
                "until": until,
                "reason": str(raw.get("reason") or ""),
            }
        return {
            "active": False,
            "remaining_seconds": 0,
            "until": 0.0,
            "reason": "",
        }


def is_focus_active(
    now: Optional[float] = None,
    path: Optional[Path] = None,
) -> bool:
    """True while a non-expired Focus Mode window is active."""
    return bool(focus_status(now=now, path=path)["active"])


def focus_remaining_seconds(
    now: Optional[float] = None,
    path: Optional[Path] = None,
) -> int:
    """Whole seconds remaining in the current focus window, or 0."""
    return int(focus_status(now=now, path=path)["remaining_seconds"])


def start_focus_mode(minutes: float = 25.0, reason: str = "") -> str:
    """Tool/voice helper enabling timed Focus Mode."""
    try:
        status = start_focus(minutes=minutes, reason=reason)
    except ValueError as err:
        return f"Failed: {err}"
    mins = max(1, int(round(status["remaining_seconds"] / 60.0)))
    suffix = f" ({status['reason']})" if status.get("reason") else ""
    return f"Focus mode enabled for {mins} minute{'s' if mins != 1 else ''}{suffix}."


def stop_focus_mode() -> str:
    """Tool/voice helper ending Focus Mode."""
    was_active = is_focus_active()
    stop_focus()
    return "Focus mode turned off." if was_active else "Focus mode is already off."
