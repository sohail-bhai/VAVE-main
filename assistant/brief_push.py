"""Push the daily brief to the phone once a day, only when opted in.

Off by default (`daily_brief_push_enabled`). At or after
`daily_brief_push_hour` (local time, default 18) VAVE sends today's digest
through Telegram when token and chat id are configured, and through ntfy when
push is enabled. The date of the last send is stored in `data/brief_state.json`
so a restart does not send the same brief twice.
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
TICK_SECONDS = 300


def _state_path() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "brief_state.json"


def _load_state() -> Dict[str, Any]:
    from assistant import store_recovery
    data = store_recovery.read_json(_state_path(), {})
    return data if isinstance(data, dict) else {}


def _save_state(state: Dict[str, Any]) -> None:
    path = _state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        logger.warning("Could not save brief push state", exc_info=True)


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
    return _load_state().get("last_date") != now.date().isoformat()


def deliver_brief(
    now: Optional[datetime.datetime] = None,
    telegram_send: Optional[Callable[[str], Any]] = None,
    ntfy_send: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    """Send today's digest to the configured phone channels.

    Returns the digest text and the channel names that were attempted, so an
    empty list is an honest "no phone channel is configured".
    """
    from assistant import daily_brief

    text = daily_brief.build_digest(now=now)
    sent = []

    if telegram_send is not None:
        telegram_send(text)
        sent.append("telegram")
    else:
        try:
            from assistant.config import get_setting
            from assistant.control.secrets import resolve_setting
            token = resolve_setting(str(get_setting("telegram_bot_token", "") or ""))
            chat_id = str(get_setting("telegram_chat_id", "") or "")
        except Exception:
            token, chat_id = "", ""
        if token and chat_id:
            try:
                from assistant.telegram_sync import send_telegram_message
                send_telegram_message(token, chat_id, text)
                sent.append("telegram")
            except Exception:
                logger.debug("Telegram brief send failed", exc_info=True)

    if ntfy_send is not None:
        ntfy_send(text)
        sent.append("ntfy")
    else:
        try:
            from assistant.control.notifier import NtfyChannel
            channel = NtfyChannel()
            url = channel.target()
            if url:
                channel._publish(url, text, "done", "")
                sent.append("ntfy")
        except Exception:
            logger.debug("ntfy brief send failed", exc_info=True)

    return {"text": text, "sent": sent}


def maybe_push(
    now: Optional[datetime.datetime] = None,
    deliver: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Push once when due. Returns the delivery result (empty when not due)."""
    now = now or datetime.datetime.now()
    if not due(now):
        return {"sent": [], "skipped": True}
    result = (deliver or deliver_brief)(now=now)
    if result.get("sent"):
        state = _load_state()
        state["last_date"] = now.date().isoformat()
        state["sent_at"] = time.time()
        state["channels"] = list(result.get("sent") or [])
        _save_state(state)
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
        _thread.start()
    return True


def stop() -> None:
    """Tests and clean shutdown."""
    global _thread
    _stop.set()
    with _lock:
        _thread = None
