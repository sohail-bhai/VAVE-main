"""Local desktop reminder delivery channel (WP-3F.3A).

Delivers reminders created with ``chat_id="local"`` directly through ALINA's
existing local notification stack — desktop toast (``system_tasks.notify_user``),
in-app notification inbox (``gui.store``), and optional TTS obeying the owner's
speech-output preferences.

Never calls any LLM, cloud provider, external messaging adapter, or microphone.
Returns ``True`` only when at least one visible local surface accepted the
notification so failed deliveries remain pending for retry.
"""

from __future__ import annotations

import logging

from assistant.channels.base import CommandChannel

logger = logging.getLogger(__name__)


def _strip_prefix(text: str) -> str:
    clean = str(text or "").strip()
    if clean.startswith("⏰ Reminder:"):
        return clean[len("⏰ Reminder:"):].strip()
    return clean


def _speech_allowed() -> bool:
    try:
        from assistant import speech
        from assistant.config import get_setting
        if not speech.is_speech_enabled():
            return False
        if get_setting("speech_enabled", True) is False:
            return False
        return True
    except Exception:
        return False


def _deliver_desktop_toast(title: str, body: str) -> bool:
    try:
        from assistant import system_tasks
        outcome = str(system_tasks.notify_user(title, body) or "")
        return outcome.startswith("Showed ")
    except Exception:
        logger.debug("Local desktop reminder toast failed", exc_info=True)
        return False


def _deliver_gui_inbox(title: str, body: str, dedup_key: str = "") -> bool:
    try:
        from gui.store import store as gui_store
        return bool(gui_store.add_notification(title, body, unread=True, dedup_key=dedup_key))
    except Exception:
        logger.debug("Local GUI reminder inbox unavailable", exc_info=True)
        return False


def _deliver_speech(body: str) -> None:
    if not body or not _speech_allowed():
        return
    try:
        from assistant import speech
        speech.speak(f"Reminder: {body}")
    except Exception:
        logger.debug("Local reminder speech failed", exc_info=True)


class LocalChannel(CommandChannel):
    """Delivers local reminders to this computer without external integrations."""

    name = "local"

    def send(self, chat_id, text):
        return self.send_deduped(chat_id, text, dedup_key="")

    def send_deduped(self, chat_id, text, *, dedup_key: str = ""):
        body = _strip_prefix(text)
        if not body:
            return False
        title = "ALINA Reminder"
        toast_ok = _deliver_desktop_toast(title, body)
        gui_ok = _deliver_gui_inbox(title, body, dedup_key=dedup_key)
        delivered = toast_ok or gui_ok
        if delivered:
            _deliver_speech(body)
        return delivered
