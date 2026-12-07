"""Saying what the pointer found, in every channel the person might be using.

The dashboard's arrow is pixels, and pixels are no answer for someone who
cannot see the screen. So a point is announced three ways at once:

- the text goes to the system log, which is what the dashboard shows;
- it is spoken, because VAVE is a voice assistant and its owner is often
  listening rather than looking;
- on Windows, ``NotifyWinEvent(EVENT_SYSTEM_ALERT)`` is raised on the VAVE
  window, which is the notification real screen readers (Narrator, NVDA,
  JAWS) listen for. It carries no payload of its own: the reader announces
  the window's name, so the spoken sentence stays the precise channel and
  this one is the "something happened" tap.

Nothing here is required for the pointer to work. Every channel is
best-effort, and a machine without speakers or without a window handle just
keeps the log line.
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading

logger = logging.getLogger(__name__)

# winuser.h
EVENT_SYSTEM_ALERT = 0x0002
OBJID_WINDOW = 0
CHILDID_SELF = 0

_sink = None
_hwnd = None
_lock = threading.Lock()


def set_sink(sink) -> None:
    """Where announcement text is written (the dashboard's system log)."""
    global _sink
    with _lock:
        _sink = sink


def set_window(provider) -> None:
    """A callable returning VAVE's own window handle, for the OS alert."""
    global _hwnd
    with _lock:
        _hwnd = provider


def _current_hwnd():
    with _lock:
        provider = _hwnd
    if provider is None:
        return None
    try:
        return int(provider() or 0) or None
    except Exception:
        return None


def _setting(name, default):
    try:
        from assistant.config import get_setting
        return get_setting(name, default)
    except Exception:
        return default


def _write(text, sink) -> None:
    target = sink
    if target is None:
        with _lock:
            target = _sink
    if target is None:
        return
    try:
        target(text)
    except Exception:
        logger.debug("[Announce] Could not write the announcement",
                     exc_info=True)


def _quiet() -> bool:
    """A test run has nobody listening, and must not use the speakers."""
    return bool(os.environ.get("VAVE_TEST_QUIET"))


def _say(text) -> None:
    try:
        from assistant.speech import speak
        speak(text)
    except Exception:
        logger.debug("[Announce] Could not speak the announcement",
                     exc_info=True)


def _alert(hwnd) -> bool:
    """Raise the system alert real screen readers listen for."""
    if not hwnd:
        return False
    try:
        ctypes.windll.user32.NotifyWinEvent(
            EVENT_SYSTEM_ALERT, ctypes.c_void_p(int(hwnd)),
            OBJID_WINDOW, CHILDID_SELF)
        return True
    except Exception:
        logger.debug("[Announce] No system alert on this platform",
                     exc_info=True)
        return False


def announce(text, *, spoken=None, sink=None) -> bool:
    """Say `text` in every channel that is available and wanted."""
    message = " ".join(str(text or "").split())
    if not message:
        return False
    _write(message, sink)
    if spoken is None:
        spoken = bool(_setting("point_announce_spoken", True))
    if spoken and not _quiet():
        _say(message)
    if _setting("point_announce_events", True) and not _quiet():
        _alert(_current_hwnd())
    return True


def point_at(label, point, *, sink=None) -> str:
    """The sentence for a successful point, announced."""
    try:
        x, y = int(point[0]), int(point[1])
    except (TypeError, ValueError, IndexError):
        x = y = None
    where = f" ({x}, {y})" if x is not None else ""
    text = (f"Pointing at '{label}'{where}. Say 'click it' to press it, "
            "or 'okay' when you have seen it.")
    announce(text, sink=sink)
    return text


def missing(label, names=(), *, sink=None) -> str:
    """The sentence for a label that was not found, announced."""
    label = str(label or "").strip()
    names = [str(name).strip() for name in (names or []) if str(name).strip()]
    if names:
        options = ", ".join(f"'{name}'" for name in names)
        text = (f"I could not find '{label}' in the active window. I can see "
                f"{options}. Say /point with one of those, or /point 1 to "
                "point at the first.")
    else:
        text = f"I could not find '{label}' in the active window."
    announce(text, sink=sink)
    return text


def reset() -> None:
    """Forget the sink and the window provider (tests)."""
    global _sink, _hwnd
    with _lock:
        _sink = None
        _hwnd = None
