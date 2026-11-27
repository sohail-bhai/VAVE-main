"""Answers "why did you do that?" from the record, not from recollection.

The task journal already holds every high-level request and how it ended, with
the tools that ran and the reason recorded at the time. This reads that ledger
back in plain language. If the ledger is empty it says so - it never invents an
action that did not happen.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, List


# Journal outcomes are internal codes; they must never be spoken raw.
_OUTCOME_TEXT = {
    "completed": "completed",
    "out_of_steps": "ran out of steps before finishing",
    "stopped_short": "stopped before it finished",
    "cancelled": "was cancelled",
    "error": "failed",
    "failed": "failed",
}


def outcome_text(outcome: str) -> str:
    """Plain words for a journal outcome code."""
    text = str(outcome or "completed")
    return _OUTCOME_TEXT.get(text, text.replace("_", " "))


def why_text(reason: Any) -> str:
    """The sentence on why a request did not finish.

    The Activity card's "Why:" row and the spoken failure answer both use this,
    so the same failure is worded the same way in both places.
    """
    text = str(reason or "").strip()
    if text:
        return f"Recorded reason: {text}."
    return "No reason was recorded for it."


def recent_actions(limit: int = 5) -> List[Dict[str, Any]]:
    """The last `limit` recorded requests, newest first. Never raises."""
    from assistant import task_journal

    try:
        raw = task_journal.recent_entries(
            max(1, int(limit)), include_backups=True)
    except Exception:
        return []

    actions: List[Dict[str, Any]] = []
    for entry in raw:
        try:
            clock = datetime.datetime.fromtimestamp(
                entry.get("ts", 0) or 0).strftime("%H:%M")
        except (OSError, OverflowError, ValueError):
            clock = "an unknown time"
        actions.append({
            "time": clock,
            "request": str(entry.get("request") or "an unnamed request"),
            "outcome": str(entry.get("outcome") or "completed"),
            "tools": [str(tool) for tool in (entry.get("tools_run") or [])],
            "reason": str(entry.get("reason") or ""),
        })
    return actions


def explain_last_failure() -> str:
    """Why the most recent unsuccessful request did not finish.

    Reads the same ledger as the general explanation, but only reports an
    entry whose outcome was not "completed". No failure on record means it
    says so; it never picks a completed task and calls it a failure.
    """
    actions = recent_actions(30)
    for action in actions:
        if action["outcome"] == "completed":
            continue
        line = (f"The last failure on record was at {action['time']}: you asked "
                f"me to {action['request']}, and it "
                f"{outcome_text(action['outcome'])}.")
        if action["tools"]:
            line += f" Tools that ran: {', '.join(action['tools'][:4])}."
        return line + " " + why_text(action["reason"])
    return ("Nothing in the recent record failed, so there is no failure to "
            "explain. If something just went wrong, tell me what you saw and "
            "I will look at that instead.")


def explain_last_actions(limit: int = 5) -> str:
    """A short spoken-style account of the most recent recorded work."""
    actions = recent_actions(limit)
    if not actions:
        return ("I have no record of doing anything on this computer yet, "
                "so there is nothing to explain.")

    lines = ["Here is what I recorded, newest first:"]
    for action in actions:
        line = (f"- At {action['time']} you asked me to {action['request']} "
                f"and it {outcome_text(action['outcome'])}.")
        if action["tools"]:
            shown = ", ".join(action["tools"][:4])
            if len(action["tools"]) > 4:
                shown += f" and {len(action['tools']) - 4} more"
            line += f" I used {shown}."
        if action["reason"]:
            line += f" The reason recorded was: {action['reason']}."
        lines.append(line)
    return "\n".join(lines)
