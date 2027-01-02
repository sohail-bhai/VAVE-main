"""Push the daily brief to the phone once a day, only when opted in.

Off by default (`daily_brief_push_enabled`). At or after
`daily_brief_push_hour` (local time, default 18) VAVE sends today's digest
through ntfy when push is enabled. The date of the last send is stored in
`data/brief_state.json` so a restart does not send the same brief twice.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)

_thread: Optional[threading.Thread] = None
_stop = threading.Event()
_lock = threading.Lock()
_push_lock = threading.Lock()
TICK_SECONDS = 300


def _state_path() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "brief_state.json"


def _load_state(strict: bool = False) -> Dict[str, Any]:
    from assistant import store_recovery
    try:
        data = store_recovery.read_versioned_json(
            _state_path(),
            "state",
            expected_version=1,
            default_factory=dict,
            reject_future=strict,
            raise_on_read_error=strict,
        )
        return data if isinstance(data, dict) else {}
    except (store_recovery.UnsupportedSchemaError, store_recovery.StoreReadError):
        if strict:
            raise
        return {}


def _save_state(state: Dict[str, Any]) -> bool:
    from assistant import store_recovery
    try:
        # Refuse to downgrade or overwrite a future-version/unreadable file (DEF-65).
        _load_state(strict=True)
        store_recovery.write_versioned_json(_state_path(), "state", dict(state), schema_version=1, indent=2)
        return True
    except (OSError, store_recovery.UnsupportedSchemaError, store_recovery.StoreReadError) as error:
        logger.warning("Could not save brief push state: %s", error)
        return False


def due(now: Optional[datetime.datetime] = None) -> bool:
    """True when push is enabled, the hour has come, and today is unsent."""
    from assistant.config import get_setting
    if not get_setting("daily_brief_push_enabled", False):
        return False
    now = now or datetime.datetime.now()
    try:
        hour = int(get_setting("daily_brief_push_hour", 18))
    except (TypeError, ValueError):
        hour = 18
    hour = max(0, min(23, hour))
    if now.hour < hour:
        return False
    from assistant import store_recovery
    try:
        state = _load_state(strict=True)
    except (store_recovery.UnsupportedSchemaError, store_recovery.StoreReadError) as error:
        logger.warning("Skipping daily brief push; state unavailable (%s)", error)
        return False
    return state.get("last_date") != now.date().isoformat()


def deliver_brief(
    now: Optional[datetime.datetime] = None,
    ntfy_send: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    """Send today's digest to the configured phone channels.

    Returns the digest text and the channel names that were attempted, so an
    empty list is an honest "no phone channel is configured".
    """
    from assistant import daily_brief

    text = daily_brief.build_digest(now=now)
    sent = []

    if ntfy_send is not None:
        ntfy_send(text)
        sent.append("ntfy")
    else:
        try:
            from assistant.control.notifier import NtfyChannel
            channel = NtfyChannel()
            url = channel.target()
            if url and channel._publish(url, text, "done", ""):
                sent.append("ntfy")
        except Exception:
            logger.warning("ntfy brief send failed", exc_info=True)

    return {"text": text, "sent": sent}


def maybe_push(
    now: Optional[datetime.datetime] = None,
    deliver: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Push once when due. Serialized so concurrent ticks cannot double-send (DEF-65)."""
    now = now or datetime.datetime.now()
    with _push_lock:
        if not due(now):
            return {"sent": [], "skipped": True}
        result = (deliver or deliver_brief)(now=now)
        if result.get("sent"):
            try:
                state = _load_state(strict=True)
            except Exception:
                state = {}
            state["last_date"] = now.date().isoformat()
            state["sent_at"] = time.time()
            state["channels"] = list(result.get("sent") or [])
            saved = _save_state(state)
            if not saved:
                result = dict(result)
                result["state_persisted"] = False
        return result


def _loop() -> None:
    while not _stop.wait(TICK_SECONDS):
        try:
            maybe_push()
        except Exception:
            logger.exception("[BriefPush] Tick failed")


def start() -> bool:
    """Start the once-a-day brief sender. Safe to call repeatedly."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return True
        _stop.clear()
        _thread = threading.Thread(target=_loop, daemon=True,
                                   name="vave-brief-push")
        from assistant.reliability import lifecycle
        lifecycle.start_thread("brief_push", _thread, _stop.set)
    return True


def stop() -> None:
    """Tests and clean shutdown."""
    global _thread
    with _lock:
        _stop.set()
        thread = _thread
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=2)
        if not thread.is_alive():
            from assistant.reliability import lifecycle
            lifecycle.unregister("brief_push", thread)
            with _lock:
                if _thread is thread:
                    _thread = None
