"""Notices when the same request keeps failing, and offers a way through.

The task journal already records every request and how it ended, so this needs
no new bookkeeping: it reads the tail, spots a repeat of a request that did not
complete, and matches a curated walkthrough when one exists. It never claims to
know why something failed - it offers help, in the user's own words.
"""

from __future__ import annotations

from collections import Counter, deque
from typing import Any, Dict, Optional

# Two attempts is a pattern; one is a bad day.
MIN_REPEATS = 2

# Phrases that fell through every fast-path handler. The task journal only
# records requests the AI brain ran, so without this a command that never
# worked would never be spotted.
_unhandled: "deque[str]" = deque(maxlen=25)


def note_unhandled(command) -> None:
    """Remember a request that no local handler understood."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text:
        _unhandled.append(text)


def forget_unhandled() -> None:
    _unhandled.clear()


def _repeated_unhandled(min_repeats: int) -> Optional[Dict[str, Any]]:
    if not _unhandled:
        return None
    latest = _unhandled[-1]
    count = Counter(_unhandled)[latest]
    if count < min_repeats:
        return None
    return {"request": latest, "count": count, "source": "unhandled"}


def repeated_failure(limit: int = 10, min_repeats: int = MIN_REPEATS) -> Optional[Dict[str, Any]]:
    """The request that keeps failing, or None.

    Looks only at requests whose most recent outcome was not `completed`, and
    counts matching attempts in the journal tail. Gives up quietly on any read
    error: this runs at the end of a failed task, not in the foreground.
    """
    journal_hit = _repeated_journal(limit, min_repeats)
    if journal_hit:
        return journal_hit
    # A recent completed journal entry must not hide a request that never
    # reached the brain at all, so the unhandled history is checked too.
    return _repeated_unhandled(min_repeats)


def _repeated_journal(limit: int, min_repeats: int) -> Optional[Dict[str, Any]]:
    from assistant import task_journal

    try:
        entries = task_journal.recent_entries(max(1, limit))
    except Exception:
        return None
    if not entries:
        return None

    latest = entries[0]
    request = str(latest.get("request") or "").strip()
    if not request:
        return None
    if str(latest.get("outcome", "completed")) == "completed":
        return None

    wanted = request.lower()
    count = sum(
        1 for entry in entries
        if str(entry.get("request") or "").strip().lower() == wanted
        and str(entry.get("outcome", "completed")) != "completed"
    )
    if count < min_repeats:
        return None
    return {"request": request, "count": count}


def suggestion_text() -> str:
    """What to say after a repeat failure. Empty when there is no pattern."""
    info = repeated_failure()
    if not info:
        return ""

    try:
        from assistant.guidance import find_walkthrough
        walkthrough = find_walkthrough(info["request"])
    except Exception:
        walkthrough = None

    if walkthrough:
        title = walkthrough.get("title") or "it"
        return (f"You have asked me to {info['request']} {info['count']} times "
                f"and it has not worked. Want a walkthrough? Say: "
                f"walk me through {title}.")
    return (f"You have asked me to {info['request']} {info['count']} times "
            "and it has not worked. Tell me what you expected to happen and "
            "I will try a different approach.")
