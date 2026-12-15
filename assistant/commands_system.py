"""Deterministic self-explanation, digest, undo, focus, and clipboard commands."""
from __future__ import annotations

import re
import sys

from assistant.speech import speak


def _speak(text: str) -> None:
    cmd_mod = sys.modules.get("assistant.commands")
    fn = getattr(cmd_mod, "speak", speak) if cmd_mod is not None else speak
    fn(text)


_EXPLAIN_PATTERNS = (
    "why did you do that",
    "why did you do this",
    "why did that happen",
    "what did you just do",
    "what have you been doing",
    "what have you done",
    "explain what you did",
    "explain your last action",
    "show your last actions",
)


def handle_explain_command(command):
    """Answer questions about VAVE's own actions from the audit ledger."""
    text = str(command or "").strip().lower().rstrip("?.!")
    if not any(text.startswith(pattern) for pattern in _EXPLAIN_PATTERNS):
        return False

    from assistant.explain import explain_last_actions
    _speak(explain_last_actions())
    return True


_BRIEF_PHRASES = (
    "daily brief",
    "give me the daily brief",
    "give me my daily brief",
    "day brief",
    "today's brief",
    "today brief",
    "what happened today",
    "summarize today",
    "summarise today",
    "summary of today",
    "today summary",
)


_DIGEST_PHRASES = (
    "daily digest",
    "give me the daily digest",
    "give me my daily digest",
    "day digest",
    "today's digest",
    "today digest",
    "what did you do today",
    "show daily digest",
)


def handle_brief_command(command):
    """The daily brief or enriched daily digest from today's records."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text in ("send me the daily brief", "push my daily brief",
                "send the daily brief to my phone",
                "send daily brief to telegram"):
        from assistant.brief_push import deliver_brief
        result = deliver_brief()
        channels = ", ".join(result.get("sent") or [])
        _speak(f"Daily brief sent to {channels}." if channels else
               "I could not send the daily brief: no Telegram chat or ntfy "
               "push is configured.")
        return True
    if text in _DIGEST_PHRASES or text.startswith("daily digest"):
        from assistant.daily_brief import build_digest
        _speak(build_digest())
        return True
    if text not in _BRIEF_PHRASES and not text.startswith("daily brief"):
        return False
    from assistant.daily_brief import build_brief
    _speak(build_brief())
    return True


_FAILURE_PHRASES = (
    "why did that fail",
    "why did it fail",
    "why did you fail",
    "why did that not work",
    "why didn't that work",
    "what went wrong",
    "what failed",
)


def handle_failure_command(command):
    """Explain the last failed request from the journal, not from memory."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _FAILURE_PHRASES:
        return False
    from assistant.explain import explain_last_failure
    _speak(explain_last_failure())
    return True


_UNDO_PHRASES = (
    "undo",
    "undo that",
    "undo last action",
    "undo the last action",
    "revert that",
    "revert last action",
)


def handle_undo_command(command):
    """Undo the most recent reversible action. Says so when none is left."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _UNDO_PHRASES:
        return False
    from assistant.undo import undo_last
    _speak(undo_last())
    return True


_CONNECTION_PHRASES = (
    "are you online",
    "am i online",
    "check my internet",
    "do i have internet",
    "is the internet working",
    "is my internet working",
)


def handle_connection_command(command):
    """Report connectivity from a fresh probe, not a stale card."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _CONNECTION_PHRASES:
        return False
    from assistant.network import status
    state = status(refresh=True)
    if state["online"]:
        _speak("Yes. This computer can reach the internet right now.")
    else:
        detail = f" ({state['detail']})" if state.get("detail") else ""
        _speak(f"No. This computer cannot reach the internet right now{detail}.")
    return True


def handle_schedule_command(command):
    """Read back the opted-in scheduled routines and their next turn."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in ("my routines", "scheduled routines", "list routines",
                    "what routines are scheduled", "what is scheduled"):
        return False
    from assistant.routines import next_run_text
    _speak(next_run_text())
    return True


_STUCK_PHRASES = (
    "i'm stuck",
    "i am stuck",
    "im stuck",
    "this isn't working",
    "this is not working",
    "it isn't working",
    "it is not working",
    "why isn't it working",
    "help me with this",
)


def handle_stuck_command(command):
    """Offer help when the same request kept failing."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _STUCK_PHRASES:
        return False

    from assistant.stuck import forget_unhandled, suggestion_text
    hint = suggestion_text()
    if hint:
        _speak(hint)
        # One offer per run of attempts, not the same nudge every time.
        forget_unhandled()
    else:
        _speak("Tell me what you are trying to do and what happens instead, "
              "and I will take another run at it.")
    return True



_FOCUS_ON_RE = re.compile(
    r"^(?:(?:turn\s+on|enable|start|enter)\s+(?:focus\s+mode|do\s+not\s+disturb|dnd)|"
    r"focus\s+mode)(?:\s+for\s+(\d+(?:\.\d+)?)\s*(hours?|hrs?|minutes?|mins?))?\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_FOCUS_OFF_RE = re.compile(
    r"^(?:turn\s+off|disable|stop|end|exit)\s+(?:focus\s+mode|do\s+not\s+disturb|dnd)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_FOCUS_STATUS_RE = re.compile(
    r"^(?:focus\s+mode\s+status|am\s+i\s+in\s+focus\s+mode|is\s+focus\s+mode\s+(?:on|active))\s*[.!?]?\s*$",
    re.IGNORECASE,
)


def handle_focus_command(command):
    """Enable, disable, or inspect timed Do-Not-Disturb Focus Mode."""
    raw = " ".join(str(command or "").split())
    if not raw:
        return False
    from assistant import focus_mode

    if _FOCUS_OFF_RE.match(raw):
        _speak(focus_mode.stop_focus_mode())
        return True
    if _FOCUS_STATUS_RE.match(raw):
        status = focus_mode.focus_status()
        if status.get("active"):
            mins = max(1, int(round(status.get("remaining_seconds", 0) / 60.0)))
            _speak(
                f"Focus mode is active with about {mins} minute"
                f"{'s' if mins != 1 else ''} remaining."
            )
        else:
            _speak("Focus mode is currently off.")
        return True
    match = _FOCUS_ON_RE.match(raw)
    if match:
        amount = match.group(1)
        unit = (match.group(2) or "").lower()
        minutes = 25.0
        if amount is not None:
            minutes = float(amount) * (60.0 if unit.startswith("h") else 1.0)
        _speak(focus_mode.start_focus_mode(minutes=minutes))
        return True
    return False


_CLIPBOARD_PHRASES = (
    "clipboard history",
    "show clipboard history",
    "list clipboard history",
    "recent clipboard",
    "what did i copy",
    "what did i copy earlier",
    "what's in my clipboard history",
    "whats in my clipboard history",
)


def handle_clipboard_history_command(command):
    """Recall or clear recent non-secret clipboard entries."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if not text:
        return False
    from assistant import clipboard_history

    if text in ("clear clipboard history", "forget clipboard history"):
        clipboard_history.clear_clipboard_history()
        _speak("Clipboard history cleared.")
        return True
    if text in _CLIPBOARD_PHRASES:
        _speak(clipboard_history.format_clipboard_recall())
        return True
    for prefix in ("recall clipboard ", "find in clipboard ", "search clipboard for "):
        if text.startswith(prefix):
            query = text[len(prefix):].strip()
            _speak(clipboard_history.format_clipboard_recall(query=query))
            return True
    return False
