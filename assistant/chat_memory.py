"""What the phone chat and TEJAS said to each other, kept per chat.

The model's own short-term history is shared with the voice loop, so the
phone's context is not the voice context. This is the chat's own memory:
a small rolling log per chat, a recall answer for "what did I ask
earlier", and a compact context block handed to the model when a chat
command reaches it. Everything is conversational - remembering what was
said in a chat is not a notification.
"""

import json
import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data",
                         "chat_memory.json")

TURNS_PER_CHAT = 40
_lock = threading.Lock()

_RECALL_MARKERS = (
    "what did i ask", "what did i say", "what did i tell you",
    "what did you do", "what did we do", "what were we doing",
    "what were we talking", "what was the last", "what did we talk",
    "what did i ask earlier", "what did i ask last", "repeat that",
)


def remember(chat_id, role, text):
    """Record one line of the conversation. Empty text is not worth keeping."""
    text = str(text or "").strip()
    chat_id = str(chat_id or "")
    if not text or not chat_id:
        return
    entry = {"role": role if role in ("user", "assistant") else "user",
             "text": text[:500], "ts": time.time()}
    with _lock:
        data = _read()
        turns = data.get(chat_id, [])
        turns.append(entry)
        data[chat_id] = turns[-TURNS_PER_CHAT:]
        _write(data)


def history(chat_id, limit=8):
    with _lock:
        turns = _read().get(str(chat_id), [])
    return turns[-limit:]


def forget(chat_id):
    """Clear one chat's memory. Returns how many turns were dropped."""
    with _lock:
        data = _read()
        dropped = len(data.pop(str(chat_id), []))
        if dropped:
            _write(data)
    return dropped


def is_recall(text):
    lowered = str(text or "").strip().lower()
    return any(marker in lowered for marker in _RECALL_MARKERS)


def recall(chat_id, text):
    """Answer "what did I ask earlier" from the chat's own log, or None.

    Only direct recall questions are answered here; anything else goes on
    to the normal command routing untouched.
    """
    if not is_recall(text):
        return None
    turns = history(chat_id, limit=6)
    if not turns:
        return "We haven't talked in this chat yet."
    lines = ["Here is what we said recently:"]
    for turn in turns:
        who = "you" if turn["role"] == "user" else "I"
        lines.append(f"- {who}: {turn['text'][:160]}")
    return "\n".join(lines)


def context(chat_id):
    """Compact 'earlier in this chat' block for the model, or ''."""
    turns = history(chat_id, limit=4)
    if not turns:
        return ""
    lines = ["Earlier in this chat (for context only; do not repeat it):"]
    for turn in turns:
        who = "User" if turn["role"] == "user" else "Assistant"
        lines.append(f"{who}: {turn['text'][:200]}")
    return "\n".join(lines)


def _read():
    try:
        with open(DATA_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write(data):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(DATA_PATH)), exist_ok=True)
        tmp = f"{DATA_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, DATA_PATH)
    except Exception:
        logger.debug("Could not write chat memory", exc_info=True)
