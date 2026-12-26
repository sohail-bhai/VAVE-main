"""The control plane itself.

This is the layer that owns coordination: it accepts a goal, records the steps,
picks a helper by capability, grants narrow time-limited access, holds
consequential actions for approval, and writes a readable trail of what
happened. VAVE owns this state - external frameworks plug into it rather than
replacing it.

Everything here is synchronous and thread-safe so it can be driven equally from
the desktop app, the HTTP API, or a background worker.
"""


import logging
import secrets
import threading
from assistant.control.models import (
    ActivityEvent,
    ApprovalStatus,
    EventType,
    HelperStatus,
    PermissionStatus,
    TaskStatus,
    now,
)
from assistant.control.capabilities import describe, risk_for
from assistant.control.secret_broker import SecretBroker
from assistant.control.policy import PolicyEngine
from assistant.control.secrets import SecretStore
from assistant.control.store import ControlStore
from assistant.control.plane_access import AccessMethods
from assistant.control.plane_devices import DeviceMethods
from assistant.control.plane_helpers import HelperMethods
from assistant.control.plane_limits import (  # noqa: F401
    AGENT_STALE_SECONDS,
    AGENT_TOKEN_TTL_SECONDS,
    DEFAULT_PERMISSION_SECONDS,
    DEVICE_STALE_SECONDS,
)
from assistant.control.plane_tasks import TaskMethods

logger = logging.getLogger(__name__)

class ControlPlane(DeviceMethods, HelperMethods, TaskMethods, AccessMethods):
    """Coordinates goals across helpers and devices, and keeps the user in control."""

    def __init__(self, store=None, event_bus=None):
        self.store = store or ControlStore()
        self.policy = PolicyEngine(self.store)
        self.secrets = SecretStore(self.store)
        self.secret_broker = SecretBroker(self)
        self.event_bus = event_bus
        self._lock = threading.RLock()
        self._cleanups = []
        self._subscribers = []
        self._stopped = False
        if callable(getattr(self.store, "on_close", None)):
            self.store.on_close(self.close)
        self.local_device = self._register_local_device()

    def register_cleanup(self, callback):
        """Register an idempotent cleanup hook to run before store closure."""
        if not callable(callback):
            return
        with self._lock:
            if callback not in self._cleanups:
                self._cleanups.append(callback)

    def close(self):
        """Release owned workers/subscribers, then close the underlying store."""
        while True:
            with self._lock:
                if not self._cleanups:
                    break
                cleanups = list(self._cleanups)
                self._cleanups.clear()
            for callback in reversed(cleanups):
                try:
                    callback()
                except Exception:
                    logger.debug("ControlPlane cleanup failed; continuing.", exc_info=True)
        with self._lock:
            if hasattr(self, "store") and self.store:
                try:
                    self.store.close()
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    # -- subscriptions ------------------------------------------------------

    def subscribe(self, callback):
        """Register a callback for activity events. Returns an unsubscribe fn."""
        with self._lock:
            self._subscribers.append(callback)

        def unsubscribe():
            with self._lock:
                if callback in self._subscribers:
                    self._subscribers.remove(callback)

        return unsubscribe

    def _publish(self, event):
        with self._lock:
            subscribers = list(self._subscribers)

        for callback in subscribers:
            try:
                callback(event)
            except Exception:
                # A broken listener must never derail the work being reported.
                logger.exception("Activity subscriber failed")

    def record(self, message, event_type=EventType.NOTE, task_id="",
               actor="VAVE", metadata=None, agent_id="", capability="",
               risk="", approval_id="", result=""):
        """Write one plain-English line to the timeline and notify listeners.

        The message is for a person; the fields beside it are what a client
        filters on - which agent, which capability, how risky, which decision,
        and how it turned out.
        """
        # Nothing should put a credential here; anything that does is caught
        # before it reaches the timeline, a log, or a phone.
        message = self.secrets.redact(message)

        def _redact_meta(value):
            if isinstance(value, dict):
                return {k: _redact_meta(v) for k, v in value.items()}
            if isinstance(value, list):
                return [_redact_meta(item) for item in value]
            if isinstance(value, str):
                return self.secrets.redact(value)
            return value

        event = ActivityEvent(task_id=task_id, type=event_type, message=message,
                              actor=actor, device_id=self.local_device.id,
                              metadata=_redact_meta(metadata or {}),
                              agent_id=agent_id, capability=capability,
                              risk=risk, approval_id=approval_id,
                              result=result)
        self.store.save_event(event)
        self._publish(event)
        return event

    def list_events(self, limit=100, task_id=None, types=None):
        return self.store.list_events(limit=limit, task_id=task_id, types=types)

    # -- emergency stop -----------------------------------------------------

    def emergency_stop(self):
        """Stop active work, revoke access, and refuse new tasks.

        This never deletes user data. It cancels what is running, invalidates
        every temporary grant, and latches until `resume()` is called.
        """
        cancelled, revoked = 0, 0

        for task in self.store.list_tasks(limit=500, active_only=True):
            self._set_task_status(task, TaskStatus.CANCELLED)
            cancelled += 1

        for permission in self.store.list_permissions(active_only=True):
            permission.status = PermissionStatus.REVOKED
            self.store.save_permission(permission)
            revoked += 1

        for approval in self.store.list_approvals(pending_only=True):
            approval.status = ApprovalStatus.DECLINED
            approval.resolved_at = now()
            self.store.save_approval(approval)

        for helper in self.store.list_helpers():
            if helper.status == HelperStatus.WORKING:
                helper.status = HelperStatus.IDLE
                helper.current_task_id = ""
                self.store.save_helper(helper)

        self._stopped = True
        self.record(
            f"Emergency stop. Stopped {cancelled} task"
            f"{'s' if cancelled != 1 else ''} and removed {revoked} temporary "
            f"permission{'s' if revoked != 1 else ''}.",
            EventType.EMERGENCY_STOP)

        return {"stopped": True, "tasks_cancelled": cancelled,
                "permissions_revoked": revoked}

    def resume(self):
        """Allow new work again after an emergency stop."""
        self._stopped = False
        self.record("ALINA is accepting new work again.", EventType.NOTE)
        return {"stopped": False}

    @property
    def is_stopped(self):
        return self._stopped

    # -- summary ------------------------------------------------------------

    def status(self):
        """A small snapshot for a home screen or security page."""
        self.expire_permissions()
        self.sweep()
        return {
            "stopped": self._stopped,
            "devices": len(self.store.list_devices()),
            "helpers": len(self.store.list_helpers()),
            "agents_offline": sum(1 for helper in self.store.list_helpers()
                                  if helper.status == HelperStatus.OFFLINE),
            "agents_quarantined": sum(1 for helper in self.store.list_helpers()
                                      if helper.status == HelperStatus.QUARANTINED),
            "active_tasks": len(self.store.list_tasks(limit=500, active_only=True)),
            "pending_approvals": len(self.store.list_approvals(pending_only=True)),
            "temporary_access": len(self.store.list_permissions(active_only=True)),
        }

_control_plane = None
_singleton_lock = threading.Lock()


def get_control_plane(event_bus=None):
    """Shared instance used by the desktop app and the API."""
    global _control_plane
    with _singleton_lock:
        if _control_plane is None:
            _control_plane = ControlPlane(event_bus=event_bus)
        return _control_plane


def reset_control_plane():
    """Drop the shared instance cleanly (drains cleanups, then closes SQLite)."""
    global _control_plane
    with _singleton_lock:
        if _control_plane is not None:
            _control_plane.close()
        _control_plane = None
