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
import uuid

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

    now_epoch = _now()
    now = time.localtime(now_epoch)
    match = _RE_IN.search(text)
    if match:
        amount = int(match.group(1))
        if amount <= 0:
            return None, text
        unit = match.group(2).lower()
        seconds = amount * (60 if unit.startswith(("min",)) else
                            3600 if unit.startswith(("h",)) else 86400)
        rest = (text[:match.start()] + text[match.end():]).strip(" ,.-")
        fire_at = now_epoch + seconds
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
            if not days_ahead and fire_at <= now_epoch:
                fire_at += 24 * 3600
            rest = (text[:match.start()] + text[match.end():]).strip(" ,.-")
            return _pack(fire_at, repeat), rest

    return None, text


def _pack(fire_at, repeat):
    return {"fire_at": fire_at, "repeat": repeat}


def add(chat_id, text, when, source="local"):
    """Store one reminder. Returns the persisted entry, or None on failure.

    `when` is the dict parse_when returns, or an epoch. Fails closed when the
    store cannot be read, uses a newer schema_version, is full of active
    reminders, or fails to persist (DEF-61, DEF-62, DEF-63).
    """
    if isinstance(when, (int, float)):
        when = {"fire_at": float(when), "repeat": ""}
    try:
        fire_at = float((when or {}).get("fire_at") or 0)
    except (TypeError, ValueError):
        return None
    text = str(text or "").strip()
    if not text or fire_at <= 0:
        return None
    now_epoch = _now()
    entry = {
        "id": f"{int(fire_at) % 100000}{uuid.uuid4().hex[:6]}",
        "chat_id": str(chat_id),
        "text": text[:300],
        "fire_at": fire_at,
        "repeat": (when or {}).get("repeat") or "",
        "source": source,
        "created_at": now_epoch,
    }
    with _lock:
        try:
            entries = _read(strict=True)
        except Exception as error:
            logger.warning("Refusing to add reminder: store unreadable (%s)", error)
            return None
        if len(entries) >= MAX_REMINDERS:
            # Prune ONLY already-fired entries; never silently discard overdue
            # or future undelivered reminders (WP-3F.3A).
            entries = [e for e in entries if not e.get("fired")]
            if len(entries) >= MAX_REMINDERS:
                logger.warning("Reminder capacity (%d undelivered) reached; refusing new reminder.", MAX_REMINDERS)
                return None
        existing_ids = {e.get("id") for e in entries}
        while entry["id"] in existing_ids:
            entry["id"] = f"{int(fire_at) % 100000}{uuid.uuid4().hex[:6]}"
        entries.append(entry)
        if not _write(entries):
            return None
    return entry


def due(now=None):
    """Reminders whose moment has come and that have not fired yet."""
    moment = now if now is not None else _now()
    with _lock:
        return [e for e in _read()
                if not e.get("fired") and float(e.get("fire_at", 0)) <= moment]


def get_due_occurrence(entry, now=None):
    """Revalidate a specific reminder occurrence against authoritative store state.

    Returns the live entry only when ``(id, chat_id, fire_at)`` still exists,
    has not been cancelled or fired, and is due at ``now``. Prevents stale
    snapshots and pre-dispatch cancellations from triggering delivery (DEF-72/73).
    """
    if not isinstance(entry, dict) or not entry.get("id"):
        return None
    target_id = str(entry.get("id"))
    target_chat = None if entry.get("chat_id") is None else str(entry.get("chat_id"))
    expected_fire_at = entry.get("fire_at")
    moment = now if now is not None else _now()
    with _lock:
        for e in _read():
            if str(e.get("id")) != target_id:
                continue
            if target_chat is not None and str(e.get("chat_id")) != target_chat:
                continue
            if e.get("fired"):
                return None
            live_fire_at = float(e.get("fire_at", 0) or 0)
            if expected_fire_at is not None and abs(live_fire_at - float(expected_fire_at)) > 1e-6:
                return None
            if live_fire_at > moment:
                return None
            return dict(e)
    return None


def fire(entry):
    """Mark one occurrence as delivered: clear it, or roll a daily one to tomorrow.

    Idempotent per occurrence: matches ``id``, ``chat_id`` (when supplied), and
    ``fire_at`` (when supplied) so concurrent or stale completions can never
    advance a newer daily occurrence (DEF-62, DEF-74). Returns the updated
    entry only when persisted; returns None if missing, stale, unreadable, or
    failed to write (DEF-61, DEF-63).
    """
    if not isinstance(entry, dict) or not entry.get("id"):
        return None
    target_id = str(entry.get("id"))
    target_chat = None if entry.get("chat_id") is None else str(entry.get("chat_id"))
    expected_fire_at = entry.get("fire_at")
    with _lock:
        try:
            entries = _read(strict=True)
        except Exception as error:
            logger.warning("Refusing to fire reminder %s: store unreadable (%s)", target_id, error)
            return None
        matched = None
        for e in entries:
            if str(e.get("id")) != target_id:
                continue
            if target_chat is not None and str(e.get("chat_id")) != target_chat:
                continue
            if e.get("fired"):
                continue
            live_fire_at = float(e.get("fire_at", 0) or 0)
            if expected_fire_at is not None and abs(live_fire_at - float(expected_fire_at)) > 1e-6:
                continue
            if e.get("repeat") == "daily":
                e["fire_at"] = live_fire_at + 24 * 3600
                while e["fire_at"] <= _now():
                    e["fire_at"] += 24 * 3600
                matched = dict(e)
            else:
                e["fired"] = True
                matched = dict(e)
            break
        if matched is None:
            return None
        if not _write([e for e in entries if not e.get("fired")]):
            return None
    return matched


def pending(chat_id=None):
    with _lock:
        entries = _read()
    if chat_id is not None:
        entries = [e for e in entries if e.get("chat_id") == str(chat_id)]
    return sorted(entries, key=lambda e: float(e.get("fire_at", 0)))


def cancel(reminder_id, chat_id=None):
    """Remove one by id. Returns it only when persisted, else None."""
    with _lock:
        try:
            entries = _read(strict=True)
        except Exception as error:
            logger.warning("Refusing to cancel reminder %s: store unreadable (%s)", reminder_id, error)
            return None
        kept, removed = [], None
        for e in entries:
            if (removed is None
                    and e.get("id") == str(reminder_id)
                    and (chat_id is None
                         or e.get("chat_id") == str(chat_id))):
                removed = e
            else:
                kept.append(e)
        if removed is None:
            return None
        if not _write(kept):
            return None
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


def _read(strict: bool = False):
    from assistant import store_recovery
    try:
        data = store_recovery.read_versioned_json(
            _path(),
            "reminders",
            expected_version=1,
            default_factory=list,
            reject_future=strict,
            raise_on_read_error=strict,
        )
        return [e for e in (data if isinstance(data, list) else []) if isinstance(e, dict) and e.get("id")]
    except (store_recovery.UnsupportedSchemaError, store_recovery.StoreReadError):
        if strict:
            raise
        return []
    except Exception:
        if strict:
            raise
        return []


def _write(entries) -> bool:
    try:
        from assistant import store_recovery
        store_recovery.write_versioned_json(_path(), "reminders", list(entries), schema_version=1)
        return True
    except Exception:
        logger.warning("Could not write reminders", exc_info=True)
        return False
