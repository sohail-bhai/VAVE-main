"""One question at a time.

VAVE asks short questions that are answered with the same few words: "do it",
"yes", "no", "start it". Two of them being live at once is how the wrong one
gets answered - a pending approval and a pending point-or-do question both
take "do it", and only one of them should.

Each asker registers itself here with a probe that says whether its question
is still waiting. An asker checks `busy()` before speaking, so a new question
waits rather than stacking on top of an old one. Approval prompts are counted
too: they are a question nobody should answer by accident.
"""
from __future__ import annotations

import threading

_registry = {}
_lock = threading.Lock()


def register(owner: str, is_open) -> None:
    """Tell the registry how to tell whether `owner` is waiting for an answer."""
    with _lock:
        _registry[str(owner)] = is_open


def _confirm_waiting() -> bool:
    try:
        from assistant import confirm
        return bool(confirm.list_pending())
    except Exception:
        return False


def register_confirmations() -> None:
    register("approval", _confirm_waiting)


def is_open(owner: str) -> bool:
    with _lock:
        probe = _registry.get(str(owner))
    if probe is None:
        return False
    try:
        return bool(probe())
    except Exception:
        return False


def busy(except_owner: str = "") -> bool:
    """True when any question other than `except_owner` is waiting."""
    with _lock:
        owners = set(_registry)
    if except_owner != "approval" and _confirm_waiting():
        return True
    return any(is_open(owner) for owner in owners
               if owner not in (except_owner, "approval"))


# Approval prompts are a question too, and they are the one nobody should
# answer by accident, so they are counted even when nothing else registered.
register("approval", _confirm_waiting)


def open_owners() -> list:
    """Every asker currently waiting, for diagnostics."""
    owners = set()
    with _lock:
        owners = set(_registry)
    found = [owner for owner in sorted(owners) if is_open(owner)]
    if _confirm_waiting() and "approval" not in found:
        found.append("approval")
    return found
