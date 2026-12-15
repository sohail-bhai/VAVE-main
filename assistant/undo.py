"""Undo for the few actions that can honestly be undone.

Not every action is reversible: a forgotten device lost its token and cannot
get it back, and a sent email is gone. So tools register an undo only when
they can reverse themselves, and ``undo_last`` says plainly when nothing is
registered instead of pretending.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, List
import logging

logger = logging.getLogger(__name__)

MAX_ENTRIES = 20
_lock = threading.Lock()
_stack: List[Dict[str, object]] = []
_listeners: List[Callable[[str], object]] = []


def add_listener(listener: Callable[[str], object]) -> None:
    """Tell `listener` whenever an undoable action is recorded (UI toasts)."""
    with _lock:
        if listener not in _listeners:
            _listeners.append(listener)


def remove_listener(listener: Callable[[str], object]) -> None:
    with _lock:
        try:
            _listeners.remove(listener)
        except ValueError:
            pass


def announce(description: str) -> None:
    """Notify listeners of an undoable action. A broken listener never breaks
    the action that was already taken."""
    with _lock:
        listeners = list(_listeners)
    for listener in listeners:
        try:
            listener(str(description or "last action"))
        except Exception:
            logger.debug("Undo listener failed", exc_info=True)


def register(description: str, undo: Callable[[], bool]) -> None:
    """Record an action and the callable that reverses it."""
    text = str(description or "last action")
    with _lock:
        _stack.append({
            "description": text,
            "at": time.time(),
            "undo": undo,
        })
        del _stack[:-MAX_ENTRIES]
    announce(text)


def last_description() -> str:
    with _lock:
        return str(_stack[-1]["description"]) if _stack else ""


def available() -> bool:
    with _lock:
        return bool(_stack)


def undo_last() -> str:
    """Reverse the most recent undoable action. Returns a plain sentence.

    A durable receipt outlives the process that took the action, so it is
    tried when nothing is registered in memory - the notes that were cleared
    before a restart are exactly when this matters most.
    """
    with _lock:
        entry = _stack.pop() if _stack else None
    if entry is None:
        from assistant import receipts

        ok, detail = receipts.undo_last()
        if not detail:
            # A note in a relocated profile kept its receipt beside the
            # notes file, so that folder is the second place to look.
            try:
                from assistant import notes
                ok, detail = receipts.undo_last(
                    directory=notes._notes_path().parent)
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        if detail:
            return (f"Undid {detail}." if ok
                    else f"I could not undo {detail}.")
        return ("There is nothing I can undo right now. Only actions that "
                "can be reversed are offered here.")
    try:
        ok = entry["undo"]()
    except Exception:
        ok = False
    if ok:
        return f"Undid {entry['description']}."
    return f"I could not undo {entry['description']}."


def clear() -> None:
    """Tests only."""
    with _lock:
        _stack.clear()
