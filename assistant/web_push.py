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
    resolved = resolve_setting(value, capability="push.send")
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
    if public or _setting("web_push_vapid_private", ""):
        logger.warning("Existing Web Push key pair is incomplete or unavailable.")
        return None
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
    # DEF-13: store generated VAPID private key in the encrypted vault when available.
    try:
        from assistant.control.service import get_control_plane
        plane = get_control_plane()
        plane.secrets.put(
            "web_push_vapid_private",
            private_pem,
            description="Web Push VAPID private key.",
            allowed_capabilities="push.*",
        )
        update_setting("web_push_vapid_private", "secret://web_push_vapid_private")
    except Exception:
        logger.warning("Vault unavailable while saving VAPID private key; falling back to setting.")
        update_setting("web_push_vapid_private", private_pem)
    return public_b64, private_pem


# Hosts a browser never uses for push, and never a destination this machine
# may POST to on a client's behalf.
_LOCAL_HOST_SUFFIXES = (".local", ".localhost", ".internal", ".home", ".lan",
                        ".intranet", ".corp")


def _endpoint_error(endpoint):
    """Why this subscription endpoint is not one we may POST to, or "".

    A subscription is a URL the *server* calls, not the browser. Accepting
    any string let a paired client aim a notification at an internal service
    and have this machine make the request. Push endpoints are always public
    HTTPS URLs, so anything else is refused when it arrives.
    """
    try:
        from urllib.parse import urlparse
        parsed = urlparse(str(endpoint or "").strip())
    except ValueError:
        return "That push endpoint is not a URL."
    if parsed.scheme != "https" or not parsed.hostname:
        return "A push endpoint must be an https URL."
    if parsed.username or parsed.password:
        return "A push endpoint must not carry credentials."
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(_LOCAL_HOST_SUFFIXES):
        return "That push endpoint is on this machine or this network."
    if "." not in host:
        return "That push endpoint is not on the internet."
    try:
        import ipaddress
        ipaddress.ip_address(host)
    except ValueError:
        return ""
    # Push services are named, never addressed: a literal is a way to reach a
    # host this machine knows that the name rules above cannot see.
    return "That push endpoint is an IP address, not a public name."


def _check_address(url):
    """The DNS-level check, a seam so tests need no network."""
    from assistant import web_api
    web_api.check_address(url)


def subscribe(subscription):
    """Store one push subscription (deduped by endpoint). Returns the count."""
    subscription = subscription if isinstance(subscription, dict) else {}
    endpoint = str(subscription.get("endpoint", "")).strip()
    if not endpoint:
        return subscriptions_count()
    problem = _endpoint_error(endpoint)
    if problem:
        raise ValueError(problem)
    entry = {"endpoint": endpoint, "keys": subscription.get("keys") or {},
             "added_at": time.time()}
    with _lock:
        entries = _read(strict=True)
        entries = [e for e in entries if e.get("endpoint") != endpoint]
        entries.append(entry)
        entries = entries[-SUBSCRIPTION_LIMIT:]
        _write(entries, raise_on_error=True)
    return len(entries)


def unsubscribe(endpoint):
    with _lock:
        try:
            entries = _read(strict=True)
        except Exception as error:
            logger.warning("Refusing to unsubscribe push endpoint: store unreadable (%s)", error)
            return False
        kept = [e for e in entries if e.get("endpoint") != str(endpoint or "")]
        removed = len(kept) != len(entries)
        if not removed:
            return False
        if not _write(kept):
            return False
    return True


def subscriptions_count():
    return len(_read())


def notify(text, title="ALINA"):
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
    endpoint = str(entry.get("endpoint", ""))
    if _endpoint_error(endpoint):
        logger.warning("Dropping a push subscription: %s",
                       _endpoint_error(endpoint))
        return "dead"
    try:
        # The name can resolve to a private address even when it looks public.
        _check_address(endpoint)
    except PermissionError:
        logger.warning("Dropping a push subscription: it resolves to this "
                       "machine or network.")
        return "dead"
    except Exception as error:
        if type(error).__name__ == "BlockedAddress":
            logger.warning("Dropping a push subscription: blocked private/metadata address.")
            return "dead"
        return False                      # DNS is down; try again later
    try:
        import pywebpush
        pywebpush.webpush(
            subscription_info={"endpoint": endpoint,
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


def _read(strict: bool = False):
    from assistant import store_recovery
    try:
        data = store_recovery.read_versioned_json(
            _path(),
            "subscriptions",
            expected_version=1,
            default_factory=list,
            reject_future=strict,
            raise_on_read_error=strict,
        )
        return [e for e in (data if isinstance(data, list) else []) if isinstance(e, dict) and e.get("endpoint")]
    except (store_recovery.UnsupportedSchemaError, store_recovery.StoreReadError):
        if strict:
            raise
        return []
    except Exception:
        if strict:
            raise
        return []


def _write(entries, *, raise_on_error: bool = False) -> bool:
    try:
        from assistant import store_recovery
        store_recovery.write_versioned_json(_path(), "subscriptions", list(entries), schema_version=1)
        return True
    except Exception:
        logger.warning("Could not write push subscriptions", exc_info=True)
        if raise_on_error:
            raise
        return False
