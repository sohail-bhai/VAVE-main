"""The desktop step that is starting now, in the words the orb shows.

A single step - launching Netflix, scanning a window, clicking a profile -
can take a second or more, and an orb that says nothing until the whole task
ends reads as a hang. ``announce`` publishes the step as it *starts*, so the
orb can say "Opening Netflix" while the work runs.

The latest line is also kept in memory: the Activity page names the step a
task paused at, and the journal only records a step once it has ended, so at
the moment of a pause the journal has nothing to show yet.

Announcing is best effort. The orb is a display; a task must never fail (or
slow down) because the event bus is missing, as it is in tests and headless
runs, or full.
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)

# Long enough to cover a slow step, short enough that a line for work which
# never finished does not sit on the orb forever.
HOLD_SECONDS = 8.0

_LOCK = threading.Lock()
_CURRENT = {"text": "", "task": "", "at": 0.0}


def announce(text, *, task=""):
    """Publish one line about the step that is starting, and keep it.

    Returns the line that was published, so a caller can tell a test or a
    log exactly what the user saw.
    """
    line = " ".join(str(text or "").split())
    if not line:
        return ""
    with _LOCK:
        _CURRENT.update(text=line, task=str(task or _CURRENT["task"]),
                        at=time.time())
    try:
        from assistant import events

        bus = events.get_global_event_bus()
        if bus is not None:
            bus.emit(events.EVENT_STATUS, line, progress=True,
                     scope="desktop", task=str(task or ""))
    except Exception:
        logger.debug("progress announcement failed", exc_info=True)
    return line


def current():
    """The latest announced line, the task it belongs to, and when."""
    with _LOCK:
        return dict(_CURRENT)


def clear():
    """Forget the latest line once the task it described has finished."""
    with _LOCK:
        _CURRENT.update(text="", task="", at=0.0)
