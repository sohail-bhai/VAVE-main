"""Decides whether an automatic notification may reach the phone right now.

The phone is a quiet companion. By default nothing is sent without the person
asking for it: notifications are held back in a digest buffer instead, and
the daily brief / app pulls them on demand. Opting in is explicit:

  notify_phone_policy      "off" (default) | "urgent" | "all"
  notify_quiet_hours       "" (none) or "HH:MM-HH:MM", may cross midnight

(The setting was `notify_telegram_policy` until Telegram was decommissioned
in Phase 2C.1; the legacy key is still honored as a fallback.)

  off    - nothing is sent automatically. Everything is buffered for /digest.
  urgent - only "action" (approvals) and "security" events are sent.
  all    - everything is sent, except non-urgent events during quiet hours.

"security" events (emergency stop, quarantined agent) pass even during quiet
hours when the policy is not "off": they are rare, serious, and caused by the
machine misbehaving - the one case worth a buzz. Nothing here speaks, plays
sound, or calls; every delivery is one text message.

The buffer lives in a small JSON file so the process that records events (the
API server) and the process that serves the digest can disagree about who
holds it in memory.
"""

import json
import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

POLICIES = ("off", "urgent", "all")
DEFAULT_POLICY = "off"
URGENT_URGENCIES = ("action", "security")
SECURITY_URGENCIES = ("security",)

# Bounded so a long unattended stretch can't grow the file forever.
BUFFER_LIMIT = 20

_DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
# Legacy location; `_digest_path()` decides where the buffer really lives.
DIGEST_PATH = os.path.join(_DATA_DIR, "notify_digest.json")
_LEGACY_DIGEST_PATH = DIGEST_PATH

_buffer_lock = threading.Lock()


def _digest_path():
    """The digest buffer, in the data folder this machine really uses.

    A fixed path relative to the package meant an installed copy wrote into
    the program folder, where a standard user cannot write - and every write
    failure here is swallowed by design, so the buffer silently never held
    anything and /digest answered "nothing waiting" forever. A pinned
    DIGEST_PATH still wins (tests rely on that).
    """
    if DIGEST_PATH != _LEGACY_DIGEST_PATH:
        return DIGEST_PATH
    from assistant import paths
    return str(paths.data_dir() / "notify_digest.json")


def _setting(key, default=""):
    try:
        from assistant.config import get_setting
        return get_setting(key, default) or default
    except Exception:
        return default


def _minutes(hhmm):
    """'HH:MM' -> minutes since midnight, or None if malformed."""
    try:
        hours, minutes = str(hhmm).strip().split(":")
        hours, minutes = int(hours), int(minutes)
        if not (0 <= hours <= 23 and 0 <= minutes <= 59):
            return None
        return hours * 60 + minutes
    except Exception:
        return None


def quiet_window(spec):
    """'HH:MM-HH:MM' -> (start, end) minutes, or None if unset/malformed."""
    if not spec or "-" not in str(spec):
        return None
    start_s, end_s = str(spec).split("-", 1)
    start, end = _minutes(start_s), _minutes(end_s)
    if start is None or end is None:
        return None
    return start, end


def in_quiet_hours(now=None, spec=None):
    """True when the wall clock falls inside the configured quiet window."""
    if spec is None:
        spec = _setting("notify_quiet_hours", "")
    window = quiet_window(spec)
    if window is None:
        return False
    start, end = window
    current = (now or time.localtime())
    minute = current.tm_hour * 60 + current.tm_min
    if start == end:
        return False
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end      # window crosses midnight


def current_policy():
    policy = str(_setting("notify_phone_policy", "")).strip().lower()
    if not policy:
        # Legacy key (pre-2C.1 profiles): keep honoring the person's choice.
        policy = str(_setting("notify_telegram_policy", DEFAULT_POLICY)).strip().lower()
    return policy if policy in POLICIES else DEFAULT_POLICY


def decide(urgency, now=None, policy=None, quiet_hours=None, respect_focus=True):
    """Return "send", "buffer", or "drop" for one automatic notification.

    "buffer" keeps the text for a later /digest pull; "drop" is reserved for
    entries that are neither worth sending nor worth remembering. Everything
    worth a notification is worth a digest line, so callers currently only see
    "send" and "buffer".
    """
    urgency = str(urgency or "").strip().lower()
    if policy is None:
        policy = current_policy()
    if policy not in POLICIES:
        policy = DEFAULT_POLICY

    if policy == "off":
        return "buffer"

    if urgency in SECURITY_URGENCIES:
        return "send"

    if respect_focus:
        try:
            from assistant import focus_mode
            if focus_mode.is_focus_active():
                return "buffer"
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    if policy == "urgent" and urgency not in URGENT_URGENCIES:
        return "buffer"

    if quiet_hours is None:
        quiet_hours = _setting("notify_quiet_hours", "")
    if in_quiet_hours(now, quiet_hours):
        return "buffer"

    return "send"


def digest_add(text, urgency="info", path=None):
    """Hold one notification line for a later /digest pull. Returns the count."""
    if not text:
        return digest_count(path)
    entry = {"text": str(text)[:500], "urgency": str(urgency or "info"),
             "ts": time.strftime("%Y-%m-%d %H:%M")}
    with _buffer_lock:
        entries = _read(path)
        entries.append(entry)
        entries = entries[-BUFFER_LIMIT:]
        _write(entries, path)
    return len(entries)


def digest_take(path=None):
    """Read and clear the held-back notifications."""
    with _buffer_lock:
        entries = _read(path)
        if entries:
            _write([], path)
    return entries


def digest_count(path=None):
    with _buffer_lock:
        return len(_read(path))


def digest_peek(path=None):
    """Read buffered notifications without clearing them."""
    with _buffer_lock:
        return list(_read(path))


def _read(path):
    path = path or _digest_path()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return [e for e in data if isinstance(e, dict) and e.get("text")][-BUFFER_LIMIT:]
    except Exception:
        return []


def _write(entries, path):
    path = path or _digest_path()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(entries, handle, ensure_ascii=False)
        os.replace(tmp, path)          # atomic on Windows too
    except Exception:
        logger.debug("Could not write the notification digest buffer", exc_info=True)
