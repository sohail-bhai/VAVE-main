"""The first five minutes: a small set of real commands to try.

A new profile shows a "Try it" card on the Home page with commands that work
without a microphone and without a model. It stays until the person has run a
few commands or hides it, so it teaches while it is useful and then gets out
of the way.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

TRY_IT = (
    ("What time is it?", "time"),
    ("Take a screenshot", "screenshot"),
    ("What is the battery level?", "battery"),
    ("Daily brief", "brief"),
)

HIDE_AFTER_COMMANDS = 3


def used_commands() -> int:
    """How many commands the control plane has recorded for this profile."""
    try:
        from assistant.control.service import get_control_plane
        store = get_control_plane().store
        rows = store.get_frequent_commands(limit=50) or []
    except Exception:
        return 0
    total = 0
    for row in rows:
        try:
            total += int(row.get("count", 0) or 0)
        except (AttributeError, TypeError, ValueError):
            continue
    return total


def should_show() -> bool:
    """True until the person has run a few commands or hidden the card."""
    try:
        from assistant.config import get_setting
        if get_setting("try_it_dismissed", False):
            return False
    except Exception:
        logger.debug("Could not read the try-it dismissal setting; "
                     "falling back to the command count.", exc_info=True)
    return used_commands() < HIDE_AFTER_COMMANDS


def dismiss() -> None:
    from assistant.config import update_setting
    update_setting("try_it_dismissed", True)
