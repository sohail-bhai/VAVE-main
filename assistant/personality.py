"""Bounded presentation preferences. Never interpret model output as a preference."""
import re
import threading
import time

from assistant import call_context, paths
from assistant.config import get_setting

STYLES = {
    "friend": "Warm and conversational. Match user-led Hinglish naturally.",
    "focus": "Give the shortest useful answer. No distractions.",
    "professional": "Formal, precise, structured for the intended audience.",
    "mentor": "Under 45 words. Give one small example and ask a check question.",
    "engineer": "Test assumptions, explain tradeoffs and suggest a verification step.",
    "quiet": "Text only. One brief answer.",
}
_SWITCH = {
    "let's focus": "focus", "keep it short": "focus", "be professional": "professional",
    "go quiet": "quiet", "be brutally honest": "engineer", "teach me this": "mentor",
    "explain this like a friend": "friend", "talk normally": "reset",
    "stop joking": "serious", "stop teasing": "serious", "stop joking for a while": "serious",
    "no jokes": "serious",
}
_lock = threading.Lock()
_sessions = {}


def _key():
    return (str(paths.data_dir()), call_context.get_origin() or "voice")


def switch(request):
    choice = _SWITCH.get(request.casefold().strip(" .!?").replace("’", "'"))
    if not choice or call_context.get_origin() not in ("", "voice", "desktop"):
        return None
    key = _key()
    with _lock:
        if choice == "reset":
            _sessions.pop(key, None)
            return "Back to your usual style."
        mode, serious, expiry = _sessions.get(key, (None, False, 0))
        if expiry <= time.monotonic():
            mode, serious = None, False
        if choice != "serious":
            mode = choice
        _sessions[key] = mode, serious or choice == "serious", time.monotonic() + 1800
    return "I'll skip the jokes." if choice == "serious" else f"{choice.capitalize()} mode for now."


def preferences():
    key = _key()
    with _lock:
        mode, serious, expiry = _sessions.get(key, (None, False, 0))
    if expiry <= time.monotonic():
        mode, serious = None, False
    mode = mode or get_setting("conversation_style", "friend")
    return mode if mode in STYLES else "friend", serious


def guidance(request):
    mode, serious = preferences()
    if re.search(r"\b(urgent|emergency|security|password|money|financial|bank|distress|frustrated|tired|annoying|no jokes|stop joking|stop teasing|safety|grief|scared)\b", request, re.I):
        serious = True
    if mode == "friend":
        for pattern, style in [(r"keep it short|briefly", "focus"),
                               (r"formal email|professional", "professional"),
                               (r"teach me|quiz me", "mentor"),
                               (r"debug|code review|architecture", "engineer")]:
            if re.search(pattern, request, re.I):
                mode = style
                break
    if mode == "friend" and not serious and re.fullmatch(
            r"(?:hi|hello|hey|good morning)(?:[ ,]+alina)?[!. ]*", request, re.I):
        return "Greet warmly in one line."
    playful = mode == "friend" and not serious and get_setting("humour_enabled", True)
    tone = ("Occasional wit only in relaxed chat."
            if playful else "Calm, direct, no jokes or sarcasm.")
    return ("Final reply: " + STYLES[mode] + " " + tone +
            " Sound like a sharp friend, not customer support. Match Hinglish only when the user leads with it. "
            "Skip corporate filler, forced praise and repeating the user's name. "
            "Disagree kindly with reasons. Admit uncertainty. Never invent memories, experiences or results.")
