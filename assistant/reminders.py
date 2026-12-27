"""Reminders the person asked for from the chat, fired back to the chat.

Quiet-safe by construction: a reminder is only ever sent because someone
typed "/remind" or "remind me". Nothing here subscribes to events or sends
anything the person did not request. Reminders survive a restart (they live
in data/reminders.json) and repeat at most once a day when asked with
"every day".
"""

import json
import logging
import os
import re
import threading
import time

logger = logging.getLogger(__name__)

DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data",
                         "reminders.json")
# The legacy location, kept as a module attribute because callers (and tests)
# pin it. `_path()` below is what actually decides where they live.
_LEGACY_DATA_PATH = DATA_PATH

MAX_REMINDERS = 200
_lock = threading.Lock()

_REPEAT_WORDS = ("every day", "daily")

_RE_IN = re.compile(
    r"\bin\s+(\d+)\s*(minutes?|mins?|hours?|hrs?|h|days?|d)\b", re.IGNORECASE)
_RE_TOMORROW = re.compile(r"\btomorrow\b", re.IGNORECASE)
_RE_AT = re.compile(
    r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", re.IGNORECASE)


def _now():
    return time.time()


def parse_when(text):
    """Split "(when) (what)" into (fire_at epoch, the rest of the sentence).

    Understands "in 20 minutes", "in 2 hours", "at 18:30", "at 6:30pm",
    "tomorrow 9am", and an optional "every day" suffix for a daily repeat.
    Returns (None, text) when no time was recognised - the caller then
    treats the whole text as the "what" and asks when.

    A bare clock time fires today when that moment is still ahead,
    otherwise tomorrow: "remind me at 7" said at 8pm means tomorrow 7.
    """
    text = str(text or "").strip()
    if not text:
        return None, ""

    repeat = ""
    for word in _REPEAT_WORDS:
        if word in text.lower():
            repeat = "daily"
            text = re.sub(re.escape(word), "", text, flags=re.IGNORECASE)
            break

    now = time.localtime()
    match = _RE_IN.search(text)
    if match:
        amount = int(match.group(1))
        unit = match.group(2).lower()
        seconds = amount * (60 if unit.startswith(("min",)) else
                            3600 if unit.startswith(("h",)) else 86400)
        rest = (text[:match.start()] + text[match.end():]).strip(" ,.-")
        fire_at = _now() + seconds
        return _pack(fire_at, repeat), rest

    days_ahead = 1 if _RE_TOMORROW.search(text) else 0
    if days_ahead:
        text = _RE_TOMORROW.sub("", text)

    match = _RE_AT.search(text)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        meridiem = (match.group(3) or "").lower()
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            fire_at = time.mktime((
                now.tm_year, now.tm_mon, now.tm_mday + days_ahead,
                hour, minute, 0, 0, 0, -1))
            if not days_ahead and fire_at <= _now():
                fire_at += 24 * 3600
            rest = (text[:match.start()] + text[match.end():]).strip(" ,.-")
            return _pack(fire_at, repeat), rest

    return None, text


def _pack(fire_at, repeat):
    return {"fire_at": fire_at, "repeat": repeat}


def add(chat_id, text, when, source="local"):
    """Store one reminder. `when` is the dict parse_when returns, or an epoch."""
    if isinstance(when, (int, float)):
        when = {"fire_at": float(when), "repeat": ""}
    fire_at = float((when or {}).get("fire_at") or 0)
    text = str(text or "").strip()
    if not text or fire_at <= 0:
        return None
    entry = {
        "id": f"{int(fire_at) % 100000}{int(_now() * 1000) % 1000:03d}",
        "chat_id": str(chat_id),
        "text": text[:300],
        "fire_at": fire_at,
        "repeat": (when or {}).get("repeat") or "",
        "source": source,
        "created_at": _now(),
    }
    with _lock:
        entries = _read()
        if len(entries) >= MAX_REMINDERS:
            entries = [e for e in entries
                       if e.get("fire_at", 0) > _now()][-MAX_REMINDERS + 1:]
        entries.append(entry)
        _write(entries)
    return entry


def due(now=None):
    """Reminders whose moment has come and that have not fired yet."""
    moment = now if now is not None else _now()
    with _lock:
        return [e for e in _read()
                if not e.get("fired") and float(e.get("fire_at", 0)) <= moment]


def fire(entry):
    """Mark one as delivered: clear it, or roll a daily one to tomorrow."""
    with _lock:
        entries = _read()
        for e in entries:
            if e.get("id") != entry.get("id"):
                continue
            if e.get("repeat") == "daily":
                e["fire_at"] = float(e.get("fire_at", 0)) + 24 * 3600
                while e["fire_at"] <= _now():
                    e["fire_at"] += 24 * 3600
            else:
                e["fired"] = True
        _write([e for e in entries if not e.get("fired")])
    return entry


def pending(chat_id=None):
    with _lock:
        entries = _read()
    if chat_id is not None:
        entries = [e for e in entries if e.get("chat_id") == str(chat_id)]
    return sorted(entries, key=lambda e: float(e.get("fire_at", 0)))


def cancel(reminder_id, chat_id=None):
    """Remove one by id. Returns it, or None when it is not there."""
    with _lock:
        entries = _read()
        kept, removed = [], None
        for e in entries:
            if (e.get("id") == str(reminder_id)
                    and (chat_id is None
                         or e.get("chat_id") == str(chat_id))):
                removed = e
            else:
                kept.append(e)
        if removed is not None:
            _write(kept)
    return removed


def _path():
    """The reminder store, in the data folder this machine really uses.

    It used to be a fixed path relative to the package, so an installed copy
    wrote into the program folder and a profile set by VAVE_DATA_DIR or
    `vave_data_dir` kept its reminders somewhere else. A pinned DATA_PATH
    still wins, which is how the tests isolate it.
    """
    if DATA_PATH != _LEGACY_DATA_PATH:
        return DATA_PATH
    from assistant import paths
    return str(paths.data_dir() / "reminders.json")


def _read():
    try:
        from pathlib import Path
        from assistant import store_recovery
        raw = store_recovery.read_json(Path(_path()), None)
        if isinstance(raw, dict) and "reminders" in raw:
            data = raw.get("reminders")
        elif isinstance(raw, list):
            data = raw  # legacy flat list migrated transparently on next write
        else:
            return []
        return [e for e in (data or []) if isinstance(e, dict) and e.get("id")]
    except Exception:
        return []


def _write(entries):
    try:
        path = _path()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        payload = {"schema_version": 1, "reminders": list(entries)}
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                logger.debug("fsync unsupported for reminders", exc_info=True)
        os.replace(tmp, path)
    except Exception:
        logger.debug("Could not write reminders", exc_info=True)
