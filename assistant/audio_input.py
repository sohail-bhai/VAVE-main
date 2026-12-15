"""Microphone presence and the Text/Remote mode.

A computer with no microphone must still be fully usable by typing. This
module answers one cheap question - is there a default microphone input? - so
the doctor and the dashboard can say "Text/Remote mode" plainly instead of
reporting a critical failure for a voice feature the person is not using.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_cache = None


def _probe() -> dict:
    try:
        import pyaudio
    except Exception as error:
        return {"available": False, "name": "",
                "error": f"PyAudio is unavailable ({error})"[:200]}
    audio = None
    try:
        audio = pyaudio.PyAudio()
        info = audio.get_default_input_device_info()
        channels = int(info.get("maxInputChannels", 0) or 0)
        if channels < 1:
            return {"available": False, "name": "",
                    "error": "default input has no channels"}
        return {"available": True,
                "name": str(info.get("name", "default input")), "error": ""}
    except Exception as error:
        return {"available": False, "name": "", "error": str(error)[:200]}
    finally:
        if audio is not None:
            try:
                audio.terminate()
            except Exception:
                logger.debug("Microphone probe cleanup skipped", exc_info=True)


def probe_microphone(refresh: bool = False) -> dict:
    """Whether a default microphone input exists. Cached unless refresh=True."""
    global _cache
    with _lock:
        if _cache is not None and not refresh:
            return dict(_cache)
    result = _probe()
    with _lock:
        _cache = result
    return dict(result)


def microphone_available(refresh: bool = False) -> bool:
    return bool(probe_microphone(refresh).get("available"))


def voice_mode_enabled() -> bool:
    """True when the settings ask for microphone input (speech or wake word)."""
    try:
        from assistant.config import get_setting
        return (bool(get_setting("speech_enabled", True))
                or bool(get_setting("wake_word_enabled", True)))
    except Exception:
        return True


def text_remote_mode() -> bool:
    """True when there is no microphone to listen with."""
    return not microphone_available()


def listen_blocked_message(refresh: bool = True) -> str:
    """The sentence shown instead of starting a listen with no microphone.

    Empty string means a microphone is present and listening can start.
    Refreshing on each attempt keeps a newly plugged USB microphone usable
    without a restart.
    """
    if microphone_available(refresh=refresh):
        return ""
    return ("Text/Remote mode \u2014 no microphone configured. "
            "Type your command instead.")


def reset_cache() -> None:
    """Tests only."""
    global _cache
    with _lock:
        _cache = None
