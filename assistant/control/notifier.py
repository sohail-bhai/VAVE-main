"""Decides which events are worth interrupting a person for, and delivers them.

The timeline records everything. A notification is different: it goes to a
phone that may be in someone's pocket, so the bar is higher. Only things a
person would want to know about while away from the computer are sent -
approvals waiting on them, work that finished or failed, an agent that went
wrong, a security event.

Channels are injectable and failures are contained: a broken channel must
never stop the work that produced the event.
"""

import logging
import queue
import threading

from assistant.control.models import EventType

logger = logging.getLogger(__name__)

# What is worth a person's attention, and how urgent each one is.
NOTIFY_ON = {
    EventType.APPROVAL_REQUESTED: "action",
    EventType.TASK_COMPLETED: "done",
    EventType.TASK_FAILED: "problem",
    EventType.TASK_CANCELLED: "done",
    EventType.CAPABILITY_DENIED: "problem",
    EventType.AGENT_OFFLINE: "problem",
    EventType.AGENT_QUARANTINED: "security",
    EventType.DEVICE_DISCONNECTED: "problem",
    EventType.EMERGENCY_STOP: "security",
    EventType.APP_WATCH_FINISHED: "done",
}

# The most recent notifications a client can catch up on after reconnecting.
HISTORY = 50


# Marker queued by Notifier.flush(); the worker sets the paired event once
# every earlier delivery has finished.
class _FlushMarker:
    pass


class Notification:
    """One thing worth telling a person, ready for any channel."""

    def __init__(self, event, urgency, read=False):
        self.event = event
        self.urgency = urgency
        self.read = bool(read)

    @property
    def needs_answer(self):
        return self.event.type == EventType.APPROVAL_REQUESTED

    def to_dict(self):
        return {
            "id": self.event.id,
            "type": self.event.type.value,
            "urgency": self.urgency,
            "message": self.event.message,
            "task_id": self.event.task_id,
            "agent_id": self.event.agent_id,
            "capability": self.event.capability,
            "risk": self.event.risk,
            "approval_id": self.event.approval_id,
            "needs_answer": self.needs_answer,
            "read": self.read,
            "timestamp": self.event.timestamp,
        }

    def as_text(self):
        """One line for a channel that can only carry words."""
        prefix = {"action": "Needs you", "problem": "Problem",
                  "security": "Security", "done": "Done"}.get(self.urgency, "ALINA")
        return f"{prefix}: {self.event.message}"


class NtfyChannel:
    """Sends lightweight HTTP push notifications to an ntfy topic for phone wakeups.

    Zero external dependencies; obeys `notify_policy.decide` and does nothing unless
    both `ntfy_enabled` (or explicit `enabled=True`) and `ntfy_topic` are set.
    """

    name = "ntfy"

    def __init__(self, send=None, topic=None, server=None, enabled=None):
        self._send = send
        self._topic = topic
        self._server = server
        self._enabled = enabled

    def _resolved_topic(self) -> str:
        from assistant.config import get_setting
        from assistant.control.secrets import resolve_setting
        raw = self._topic if self._topic is not None else get_setting("ntfy_topic", "")
        topic = str(resolve_setting(raw, capability="notify.send") or "").strip().strip("/")
        return "" if topic.startswith("secret://") else topic

    def target(self) -> str:
        """Return the configured ntfy publish URL, or empty when disabled/unconfigured."""
        from assistant.config import get_setting
        is_enabled = bool(get_setting("ntfy_enabled", False)) if self._enabled is None else bool(self._enabled)
        topic = self._resolved_topic()
        if not is_enabled or not topic:
            return ""
        server = str((self._server if self._server is not None else get_setting("ntfy_server", "https://ntfy.sh")) or "https://ntfy.sh").rstrip("/")
        return f"{server}/{topic}"

    def _send_http(self, url: str, body: str, headers: dict) -> bool:
        import urllib.parse
        import urllib.request
        from assistant.web_api import open_checked, read_bounded, sanitize_http_error
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        is_local = host in ("localhost", "127.0.0.1", "::1")
        req = urllib.request.Request(url, data=str(body).encode("utf-8"), headers=headers, method="POST")
        try:
            with open_checked(
                req,
                timeout=8,
                allow_private=is_local,
                block_downgrade=True,
                reject_cross_origin_credentials=True,
                allowed_hosts=(host,) if host else None,
            ) as resp:
                read_bounded(resp)
            return True
        except Exception as error:
            logger.warning("ntfy publish failed: %s", sanitize_http_error(error, self._resolved_topic()))
            return False

    def _publish(self, url: str, body: str, urgency: str = "done", tags: str = "") -> bool:
        priority = "4" if urgency in ("action", "problem", "security") else "3"
        headers = {
            "Title": "ALINA Alert",
            "Priority": priority,
            "Tags": tags or ("robot" if urgency == "done" else "warning"),
            "Content-Type": "text/plain; charset=utf-8",
        }
        if self._send is not None:
            res = self._send(url, body, headers)
            return True if res is None else bool(res)
        return self._send_http(url, body, headers)

    def deliver(self, notification):
        from assistant import notify_policy

        url = self.target()
        if not url:
            return None

        if notify_policy.decide(notification.urgency) != "send":
            notify_policy.digest_add(notification.as_text(), notification.urgency)
            return None

        body = notification.event.message or notification.as_text()
        return self._publish(url, body, notification.urgency)


class Notifier:
    """Watches the control plane and pushes what matters to every channel."""

    def __init__(self, plane, channels=None, rules=None, history=HISTORY):
        self.plane = plane
        self.rules = dict(rules or NOTIFY_ON)
        self.channels = list(channels or [])
        self._history = []
        self._history_limit = history
        self._seen_event_ids = set()
        self._seen_event_order = []
        self._lock = threading.RLock()
        self._queue = queue.Queue(maxsize=256)
        self._closing = threading.Event()
        self.delivery_overflow = 0
        self.delivery_stats = {"delivered": 0, "failed": 0, "deduped": 0, "overflow": 0}
        self._worker = threading.Thread(target=self._deliver_loop,
                                        daemon=True, name="vave-notifier")
        from assistant.reliability import lifecycle
        self._resource = f"notifier:{id(self)}"
        self._unsubscribe = plane.subscribe(self._on_event)
        try:
            lifecycle.start_thread(self._resource, self._worker, self._signal_close)
        except BaseException:
            self._unsubscribe()
            raise
        if callable(getattr(plane, "register_cleanup", None)):
            plane.register_cleanup(self.close)

    def _signal_close(self):
        with self._lock:
            if self._closing.is_set():
                return
            self._closing.set()
            unsubscribe, self._unsubscribe = self._unsubscribe, None
        if unsubscribe is not None:
            unsubscribe()

    def close(self):
        self._signal_close()
        if self._worker is not threading.current_thread():
            self._worker.join(timeout=5)
        if not self._worker.is_alive():
            from assistant.reliability import lifecycle
            lifecycle.unregister(self._resource, self._worker)
            return True
        logger.warning("Notification delivery still draining")
        return False

    def flush(self, timeout=10.0):
        """Wait until everything queued so far is delivered. True if so.

        Tests use this to assert delivery deterministically; production code
        never needs it (delivery is fire-and-forget by design).
        """
        done = threading.Event()
        with self._lock:
            if self._closing.is_set():
                return False
            try:
                self._queue.put_nowait((_FlushMarker, done))
            except queue.Full:
                return False
        return done.wait(timeout)

    def add_channel(self, channel):
        with self._lock:
            self.channels.append(channel)
        return channel

    def remove_channel(self, channel):
        with self._lock:
            if channel in self.channels:
                self.channels.remove(channel)

    def recent(self, limit=20, unread_only=False):
        effective_limit = min(limit, self._history_limit) if self._history_limit else limit
        if hasattr(self.plane, "store") and self.plane.store:
            try:
                return self.plane.store.list_notifications(limit=effective_limit, unread_only=unread_only)
            except Exception as e:
                logger.debug("Failed reading notifications from store: %s", e)
        with self._lock:
            items = [item.to_dict() for item in self._history]
            if unread_only:
                items = [item for item in items if not item.get("read")]
            return items[-effective_limit:][::-1]

    def mark_read(self, notification_id):
        with self._lock:
            for item in self._history:
                if getattr(item.event, "id", None) == notification_id:
                    item.read = True
        if hasattr(self.plane, "store") and self.plane.store:
            return self.plane.store.mark_notification_read(notification_id)
        return None

    def _on_event(self, event):
        urgency = self.rules.get(event.type)
        if urgency is None:
            return          # on the timeline, not worth a buzz

        ev_id = str(getattr(event, "id", "") or "")
        with self._lock:
            if ev_id and ev_id in self._seen_event_ids:
                self.delivery_stats["deduped"] += 1
                return
            if ev_id:
                self._seen_event_ids.add(ev_id)
                self._seen_event_order.append(ev_id)
                cap = max(64, self._history_limit * 4)
                while len(self._seen_event_order) > cap:
                    old = self._seen_event_order.pop(0)
                    self._seen_event_ids.discard(old)

        notification = Notification(event, urgency)
        if hasattr(self.plane, "store") and self.plane.store:
            try:
                self.plane.store.save_notification(notification.to_dict())
            except Exception as e:
                logger.debug("Failed saving notification to store: %s", e)

        with self._lock:
            self._history.append(notification)
            self._history = self._history[-self._history_limit:]
            channels = list(self.channels)

        # Delivery runs on the worker thread: a slow channel (an ntfy server
        # with no network takes the full request timeout) must never stall the
        # thread that recorded the event. Order is preserved; failures contained.
        for channel in channels:
            with self._lock:
                if self._closing.is_set():
                    return
                try:
                    self._queue.put_nowait((channel, notification))
                except queue.Full:
                    self.delivery_overflow += 1
                    self.delivery_stats["overflow"] += 1
                    if self.delivery_overflow == 1:
                        logger.warning("Push queue saturated; consult notification history")

    def _deliver_loop(self):
        while True:
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                if self._closing.is_set() and self._queue.empty():
                    return
                continue
            if isinstance(item, tuple) and item and item[0] is _FlushMarker:
                item[1].set()
                continue
            channel, notification = item
            try:
                outcome = channel.deliver(notification)
                with self._lock:
                    if outcome is False:
                        self.delivery_stats["failed"] += 1
                    else:
                        self.delivery_stats["delivered"] += 1
            except Exception:
                # A channel that is down must never stop the work or claim delivered.
                with self._lock:
                    self.delivery_stats["failed"] += 1
                logger.exception("Notification channel %s failed",
                                 getattr(channel, "name", channel))
