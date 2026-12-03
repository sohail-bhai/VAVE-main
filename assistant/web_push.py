"""Web Push for the PWA: opt-in, quiet-policy aware, never talkative.

`web_push_enabled` is off by default; while it is off nothing is sent at
all. When on, the same quiet policy as Telegram decides whether a
notification may reach the phone right now or waits for /digest - a push
is a buzz in a pocket and obeys the same rules. Delivery needs `pywebpush`
(pip install pywebpush); without it, sends are quietly held back rather
than failing loudly.

VAPID keys are generated once on first enable and kept in the secret
store; only the public key ever leaves the machine.
"""

import json
import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# The legacy location, kept as a module attribute because callers (and tests)
# pin it. `_path()` below is what actually decides where subscriptions live.
DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data",
                         "push_subscriptions.json")
_LEGACY_DATA_PATH = DATA_PATH
SUBSCRIPTION_LIMIT = 10
_lock = threading.Lock()


def _path():
    """The subscription file, in the data folder this machine really uses.

    It used to be a fixed path relative to the package, so an installed copy
    wrote into the program folder (read-only under Program Files) and any
    profile set by VAVE_DATA_DIR or `vave_data_dir` disagreed with it. A
    pinned DATA_PATH still wins, which is how the tests isolate it.
    """
    if DATA_PATH != _LEGACY_DATA_PATH:
        return Path(DATA_PATH)
    from assistant import paths
    return paths.data_dir() / "push_subscriptions.json"


def _setting(key, default=""):
    from assistant.config import get_setting
    return get_setting(key, default) or default


def _secret(name):
    from assistant.config import get_setting
    from assistant.control.secrets import resolve_setting
    value = get_setting(name, "")
    if not value:
        return ""
    resolved = resolve_setting(value)
    return "" if str(resolved).startswith("secret://") else resolved


def enabled():
    return bool(_setting("web_push_enabled", False))


def vapid_public_key():
    return str(_setting("web_push_vapid_public", ""))


def ensure_vapid_keys():
    """Generate the VAPID key pair once. Returns (public, private) or None.

    Uses py_vapid when it is installed; otherwise the operator can set
    web_push_vapid_public / web_push_vapid_private themselves (there are
    plenty of key generators), and this returns None without complaint.
    """
    public, private = vapid_public_key(), _secret("web_push_vapid_private")
    if public and private:
        return public, private
    try:
        import base64
        from py_vapid import Vapid02
        from cryptography.hazmat.primitives.serialization import (
            Encoding, PublicFormat)
        vapid = Vapid02()
        vapid.generate_keys()
        private_pem = vapid.private_pem()
        if isinstance(private_pem, bytes):
            private_pem = private_pem.decode("utf-8")
        raw_public = vapid.public_key.public_bytes(
            Encoding.X962, PublicFormat.UncompressedPoint)
        public_b64 = base64.urlsafe_b64encode(
            raw_public).decode("ascii").rstrip("=")
    except Exception:
        logger.info("Web Push keys could not be generated (install pywebpush "
                    "and py_vapid, or set web_push_vapid_* yourself).")
        return None
    from assistant.config import update_setting
    update_setting("web_push_vapid_public", public_b64)
    update_setting("web_push_vapid_private", private_pem)
    return public_b64, private_pem


def subscribe(subscription):
    """Store one push subscription (deduped by endpoint). Returns the count."""
    subscription = subscription if isinstance(subscription, dict) else {}
    endpoint = str(subscription.get("endpoint", "")).strip()
    if not endpoint:
        return subscriptions_count()
    entry = {"endpoint": endpoint, "keys": subscription.get("keys") or {},
             "added_at": time.time()}
    with _lock:
        entries = _read()
        entries = [e for e in entries if e.get("endpoint") != endpoint]
        entries.append(entry)
        entries = entries[-SUBSCRIPTION_LIMIT:]
        _write(entries)
    return len(entries)


def unsubscribe(endpoint):
    with _lock:
        entries = _read()
        kept = [e for e in entries if e.get("endpoint") != str(endpoint or "")]
        removed = len(kept) != len(entries)
        if removed:
            _write(kept)
    return removed


def subscriptions_count():
    return len(_read())


def notify(text, title="VAVE"):
    """Push one line to every stored subscription. Returns how many went out."""
    if not enabled() or not text:
        return 0
    public, private = ensure_vapid_keys() or (None, None)
    if not private:
        return 0
    subject = _setting("web_push_vapid_subject", "mailto:vave@localhost")
    sent = 0
    for entry in list(_read()):
        result = _push_one(entry, {"title": title, "message": str(text)[:1200]},
                           private, subject)
        if result == "dead":
            unsubscribe(entry.get("endpoint", ""))
        elif result:
            sent += 1
    return sent


def _push_one(entry, data, private_pem, subject):
    """One delivery: True sent, "dead" the subscription is gone, False retryable."""
    try:
        import pywebpush
        pywebpush.webpush(
            subscription_info={"endpoint": entry.get("endpoint", ""),
                               "keys": entry.get("keys") or {}},
            data=json.dumps(data),
            vapid_private_key=private_pem,
            vapid_claims={"sub": subject})
        return True
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        if status in (404, 410):
            return "dead"
        logger.debug("Web push failed", exc_info=True)
        return False


class WebPushChannel:
    """The notifier's push channel: same quiet rules as the Telegram one."""

    name = "webpush"

    def deliver(self, notification):
        if not enabled():
            from assistant import notify_policy
            notify_policy.digest_add(notification.as_text(), notification.urgency)
            return
        from assistant import notify_policy
        if notify_policy.decide(notification.urgency) != "send":
            notify_policy.digest_add(notification.as_text(), notification.urgency)
            return
        notify(notification.as_text())


def _read():
    try:
        with open(_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return [e for e in data if isinstance(e, dict) and e.get("endpoint")]
    except Exception:
        return []


def _write(entries):
    target = _path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = f"{target}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(entries, handle, ensure_ascii=False)
        os.replace(tmp, target)
    except Exception:
        logger.debug("Could not write push subscriptions", exc_info=True)
