"""WhatsApp Cloud API adapter. Opt-in: off means it never touches the network.

Config keys: whatsapp_enabled, whatsapp_access_token (secret://),
whatsapp_phone_number_id, whatsapp_verify_token (secret://),
whatsapp_api_version. The webhook lives at /api/webhooks/whatsapp and only
answers Meta's subscribe handshake when the verify token matches.
"""

import json
import logging
import queue
import threading
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

GRAPH_URL = "https://graph.facebook.com"
MAX_INBOUND_QUEUE = 128

_inbound_queue: "queue.Queue[tuple]" = queue.Queue(maxsize=MAX_INBOUND_QUEUE)
_worker_lock = threading.Lock()
_worker_thread: threading.Thread | None = None
_worker_stop = threading.Event()
_stats_lock = threading.Lock()
_inbound_stats = {"processed": 0, "failed": 0, "dropped": 0, "outbound_failed": 0}


def inbound_stats() -> dict:
    with _stats_lock:
        return dict(_inbound_stats)


def record_outbound_failure() -> None:
    with _stats_lock:
        _inbound_stats["outbound_failed"] += 1


def _config():
    from assistant.config import get_setting
    from assistant.control.secrets import resolve_setting
    return {
        "enabled": bool(get_setting("whatsapp_enabled", False)),
        "token": resolve_setting(get_setting("whatsapp_access_token", ""), capability="channels.whatsapp.send"),
        "phone_id": str(get_setting("whatsapp_phone_number_id", "")),
        "verify": resolve_setting(get_setting("whatsapp_verify_token", ""), capability="channels.whatsapp.verify"),
        "version": str(get_setting("whatsapp_api_version", "v20.0")),
    }


def send(chat_id, text):
    """One text to one WhatsApp number. True when it went out."""
    cfg = _config()
    if not cfg["enabled"] or not cfg["token"] or not cfg["phone_id"]:
        return False
    if str(cfg["token"]).startswith("secret://"):
        return False
    url = f"{GRAPH_URL}/{cfg['version']}/{cfg['phone_id']}/messages"
    body = json.dumps({
        "messaging_product": "whatsapp",
        "to": str(chat_id),
        "type": "text",
        "text": {"preview_url": False, "body": str(text)[:4000]},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Bearer {cfg['token']}",
        "Content-Type": "application/json",
    })
    try:
        from assistant.web_api import open_checked, sanitize_http_error
        with open_checked(
            req,
            timeout=15,
            allow_private=False,
            block_downgrade=True,
            reject_cross_origin_credentials=True,
            allowed_hosts=(urllib.parse.urlparse(GRAPH_URL).hostname or "graph.facebook.com",),
        ) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return bool(data.get("messages"))
    except Exception as error:
        from assistant.web_api import sanitize_http_error
        logger.info("WhatsApp send failed: %s", sanitize_http_error(error, cfg["token"]))
        return False


def parse_inbound_events(payload):
    """[(message_id, sender, text)] from a Cloud API webhook payload."""
    out = []
    for entry in (payload or {}).get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for message in value.get("messages", []) or []:
                if message.get("type") != "text":
                    continue
                msg_id = str(message.get("id", "")).strip()
                sender = str(message.get("from", "")).strip()
                body = str((message.get("text") or {}).get("body", "")).strip()
                if sender and body:
                    out.append((msg_id, sender, body))
    return out


def parse_inbound(payload):
    """[(sender, text)] from a Cloud API webhook payload."""
    return [(sender, body) for _msg_id, sender, body in parse_inbound_events(payload)]


def _inbound_worker_loop():
    while not _worker_stop.is_set():
        try:
            handler, sender, text, on_error = _inbound_queue.get(timeout=0.25)
        except queue.Empty:
            continue
        try:
            handler(sender, text)
            with _stats_lock:
                _inbound_stats["processed"] += 1
        except Exception:
            with _stats_lock:
                _inbound_stats["failed"] += 1
            logger.exception("Async WhatsApp inbound handler failed")
            if callable(on_error):
                try:
                    on_error()
                except Exception:
                    logger.warning("WhatsApp inbound on_error callback failed", exc_info=True)
        finally:
            _inbound_queue.task_done()


def _ensure_inbound_worker():
    global _worker_thread
    with _worker_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return
        _worker_stop.clear()
        _worker_thread = threading.Thread(
            target=_inbound_worker_loop, daemon=True, name="vave-whatsapp-inbound"
        )
        _worker_thread.start()


def enqueue_inbound(sender: str, text: str, handler, on_error=None) -> bool:
    """Queue inbound WhatsApp work so webhooks return immediately (2H-14)."""
    _ensure_inbound_worker()
    try:
        _inbound_queue.put_nowait((handler, sender, text, on_error))
        return True
    except queue.Full:
        with _stats_lock:
            _inbound_stats["dropped"] += 1
        logger.warning("WhatsApp inbound queue full (%d); dropping excess message.", MAX_INBOUND_QUEUE)
        return False


def drain_inbound_queue(timeout: float = 5.0) -> bool:
    """Wait until queued inbound messages (volatile & durable) finish."""
    import time as _time
    deadline = _time.monotonic() + max(0.0, float(timeout))
    while _time.monotonic() < deadline:
        volatile_done = _inbound_queue.unfinished_tasks == 0
        with _durable_lock:
            active_store = _durable_state.get("store")
            provider = _durable_state.get("provider") or "whatsapp"
        durable_done = True
        if active_store is not None:
            stats = active_store.inbound_job_stats(provider)
            durable_done = (stats["pending"] == 0 and stats["processing"] == 0)
        if volatile_done and durable_done:
            return True
        _time.sleep(0.01)
    volatile_done = _inbound_queue.unfinished_tasks == 0
    with _durable_lock:
        active_store = _durable_state.get("store")
        provider = _durable_state.get("provider") or "whatsapp"
    durable_done = True
    if active_store is not None:
        stats = active_store.inbound_job_stats(provider)
        durable_done = (stats["pending"] == 0 and stats["processing"] == 0)
    return volatile_done and durable_done


_durable_wake = threading.Event()
_durable_thread: threading.Thread | None = None
_durable_lock = threading.Lock()
_durable_stop = threading.Event()
_durable_state: dict = {"store": None, "handler": None, "provider": "whatsapp"}


def process_one_durable(
    store,
    handler,
    *,
    provider: str = "whatsapp",
    now: float | None = None,
    lease_seconds: float = 60.0,
    backoff_seconds: float = 5.0,
) -> bool:
    """Claim and process at most one durable inbound job. Returns True if a job ran.

    Does NOT hold any SQLite lock during ``handler(sender, text)``.
    - Returning ``"outbound_failed"`` marks the job ``outbound_failed`` so
      side effects are never re-run.
    - Raising an exception transitions to ``retry_pending`` (with backoff) or
      ``dead_letter`` once ``max_attempts`` is reached.
    """
    job = store.claim_next_inbound_job(provider, now=now, lease_seconds=lease_seconds)
    if job is None:
        return False
    job_id = int(job["id"])
    try:
        outcome = handler(job["sender"], job["body"])
        if outcome == "outbound_failed":
            store.complete_inbound_job(job_id, status="outbound_failed", now=now)
            with _stats_lock:
                _inbound_stats["outbound_failed"] += 1
        else:
            store.complete_inbound_job(job_id, status="completed", now=now)
            with _stats_lock:
                _inbound_stats["processed"] += 1
    except Exception as error:
        new_status = store.fail_inbound_job(
            job_id, error=str(error)[:300], backoff_seconds=backoff_seconds, now=now
        )
        with _stats_lock:
            _inbound_stats["failed"] += 1
        logger.warning(
            "Durable WhatsApp inbound job %s failed (%s); status=%s",
            job_id, type(error).__name__, new_status,
        )
    return True


def _durable_worker_loop() -> None:
    while not _durable_stop.is_set():
        with _durable_lock:
            store = _durable_state.get("store")
            handler = _durable_state.get("handler")
            provider = _durable_state.get("provider") or "whatsapp"
        ran = False
        if store is not None and handler is not None:
            try:
                ran = process_one_durable(store, handler, provider=provider)
            except Exception:
                logger.exception("Durable WhatsApp worker loop error")
        if not ran:
            _durable_wake.wait(timeout=0.5)
            _durable_wake.clear()


def ensure_durable_worker(store, handler, *, provider: str = "whatsapp") -> None:
    """Start (or update) the background worker draining the durable SQLite queue."""
    global _durable_thread
    with _durable_lock:
        _durable_state["store"] = store
        _durable_state["handler"] = handler
        _durable_state["provider"] = provider
        if _durable_thread is not None and _durable_thread.is_alive():
            _durable_wake.set()
            return
        _durable_stop.clear()
        _durable_wake.clear()
        _durable_thread = threading.Thread(
            target=_durable_worker_loop, daemon=True, name="vave-whatsapp-durable"
        )
        _durable_thread.start()


def wake_durable_worker() -> None:
    _durable_wake.set()


def drain_durable_queue(store=None, handler=None, *, provider: str = "whatsapp", timeout: float = 5.0) -> bool:
    """Drain all immediately eligible durable inbound jobs for ``provider``."""
    import time as _time
    with _durable_lock:
        active_store = store or _durable_state.get("store")
        active_handler = handler or _durable_state.get("handler")
    if active_store is None or active_handler is None:
        return True
    deadline = _time.monotonic() + max(0.0, float(timeout))
    while _time.monotonic() < deadline:
        stats = active_store.inbound_job_stats(provider)
        if stats["pending"] == 0 and stats["processing"] == 0:
            return True
        if not process_one_durable(active_store, active_handler, provider=provider):
            _time.sleep(0.02)
    stats = active_store.inbound_job_stats(provider)
    return stats["pending"] == 0 and stats["processing"] == 0


def stop_inbound_worker(timeout: float = 2.0) -> None:
    global _worker_thread, _durable_thread
    with _worker_lock:
        _worker_stop.set()
        thread = _worker_thread
        _worker_thread = None
    with _durable_lock:
        _durable_stop.set()
        _durable_wake.set()
        d_thread = _durable_thread
        _durable_thread = None
        _durable_state["store"] = None
        _durable_state["handler"] = None
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=timeout)
    if d_thread is not None and d_thread is not threading.current_thread():
        d_thread.join(timeout=timeout)


def check_verify_token(mode, token, challenge, expected=None):
    """Meta's webhook handshake: the challenge comes back only on a match."""
    if expected is None:
        expected = _config()["verify"]
    import hmac
    if (str(mode) == "subscribe" and expected and
            not str(expected).startswith("secret://") and
            hmac.compare_digest(str(token).encode(), str(expected).encode())):
        return str(challenge or "")
    return None


class WhatsAppChannel:
    name = "whatsapp"

    def send(self, chat_id, text):
        return send(chat_id, text)
