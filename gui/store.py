"""
Central state store for VAVE desktop interface.
Maintains data for pages, system log, drawer details, and the core demo flow.
Seeded values are limited to things that are true on this machine; everything
else starts empty and fills from real events.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import datetime
import logging
import threading
import time
from typing import Callable, Any, Dict, List, Optional

from gui.redaction import redact

logger = logging.getLogger(__name__)


class AppStore:
    def __init__(self):
        self._listeners: List[Callable[[str, Any], None]] = []
        
        # Navigation
        self.current_page = "home"
        self.active_drawer: Optional[Dict[str, Any]] = None  # {"type": "device"|"file"|"task"|"activity"|"approval", "data": ...}
        
        # VAVE Status
        self.vave_online = True
        self.vave_status_text = "All systems running"
        self.voice_listening = False
        
        # System Log Entries
        # Each: {"time": "3:24 PM", "text": "...", "status": "working"|"completed"|"waiting"|"approval"|"info"}
        # Starts empty: a log of things that never happened is worse than a
        # blank panel. Real events fill it from the event bus.
        self.system_logs: List[Dict[str, str]] = []
        
        # Current Task. Idle until a real task reports progress, so the home
        # card never claims work that is not running.
        self.current_task: Dict[str, Any] = {
            "id": "task-idle",
            "title": "No task running",
            "subtitle": f"Ask {PRODUCT} to do something and its progress will appear here.",
            "status": "idle",
            "steps": [],
            "helper": "",
            "details": "",
        }
        
        # Notifications start empty; approvals and completions arrive live.
        self.notifications: List[Dict[str, Any]] = []
        self.unread_notifications_count: int = 0
        
        # Devices: this computer, plus anything the local control plane
        # actually reports. No invented hardware.
        self.devices: List[Dict[str, Any]] = [self._local_device()]
        
        # Files start empty and fill from real searches. A list of files that
        # are not on this machine is a lie the user cannot click.
        self.files: List[Dict[str, Any]] = []
        
        # Web tasks are added as the user starts them; nothing is invented.
        self.web_tasks: List[Dict[str, Any]] = []
        
        # Live browser progress. Empty until a task is actually running.
        self.browser_progress = {
            "title": "No web task yet",
            "steps": [],
            "needs_review": False,
            "state": "idle",   # idle | preview | active
        }
        
        # Memory / What VAVE Remembers. Filled from the real vector store by
        # refresh_memories(); the GUI keeps no memory facts of its own.
        self.memories: List[Dict[str, str]] = []
        
        # Pending Approval State
        self.pending_approval: Optional[Dict[str, Any]] = None
        # Every approval VAVE asked for this session, newest first. The
        # Notifications popup shows the inbox; nothing here is seeded.
        self.approval_history: List[Dict[str, Any]] = []
        
        # AI Helpers, filled from the control plane by refresh_helpers().
        self.ai_helpers: List[Dict[str, str]] = []

    def subscribe(self, callback: Callable[[str, Any], None]):
        """Subscribe to store state updates."""
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[str, Any], None]):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify(self, event: str, data: Any = None):
        """Tell subscribers about a change, on the thread Tk needs.

        Subscribers are widgets, so delivering from a worker thread makes Tk
        create or destroy widgets off the main thread; that corrupts its
        state (seen as an AttributeError deep inside a later destroy). When
        this runs off the main thread the delivery is queued instead, and the
        app's existing poll runs it.
        """
        if threading.current_thread() is not threading.main_thread():
            try:
                from gui import ui_queue
                ui_queue.post(lambda: self._deliver(event, data))
            except Exception:
                # Headless use (tests, scripts) has no UI queue to post to.
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            return
        self._deliver(event, data)

    def _deliver(self, event: str, data: Any = None):
        for cb in list(self._listeners):
            try:
                cb(event, data)
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def set_page(self, page_name: str):
        self.current_page = page_name
        self._notify("page_changed", page_name)

    def notify_focus_changed(self, active: bool):
        """Broadcast an immediate Focus Mode transition to desktop listeners."""
        self._notify("focus_changed", {"active": bool(active)})

    def open_drawer(self, drawer_type: str, data: Any):
        self.active_drawer = {"type": drawer_type, "data": data}
        self._notify("drawer_opened", self.active_drawer)

    def close_drawer(self):
        if self.active_drawer is None:
            return
        self.active_drawer = None
        self._notify("drawer_closed", None)

    # A long session used to keep every line ever written, and the panel
    # rebuilt all of them on each new one. Older lines live in the Activity
    # timeline, so the live panel only needs the recent tail.
    MAX_SYSTEM_LOGS = 120

    def add_system_log(self, text: str, status: str = "working"):
        # Every log line passes through here, so this is the one place a
        # credential has to be stripped before it can reach the screen.
        now_str = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
        entry = {"time": now_str, "text": redact(text), "status": status}
        self.system_logs.append(entry)
        dropped = False
        while len(self.system_logs) > self.MAX_SYSTEM_LOGS:
            self.system_logs.pop(0)
            dropped = True
        self._notify("system_log_added", {"entry": entry, "dropped": dropped})

    MAX_NOTIFICATIONS = 50

    def add_notification(self, title: str, message: str, *, unread: bool = True, dedup_key: str = "") -> bool:
        """Append (or update in-place by ``dedup_key``) a redacted inbox notification.

        Returns True only when an active listener is attached so headless callers
        cannot mistake an unviewed in-memory append for visible delivery.
        """
        now_str = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
        clean_title = redact(str(title or "ALINA"))
        clean_msg = redact(str(message or ""))
        if dedup_key:
            for existing in self.notifications:
                if existing.get("dedup_key") == dedup_key:
                    existing["title"] = clean_title
                    existing["message"] = clean_msg
                    existing["time"] = now_str
                    has_listener = bool(self._listeners)
                    if has_listener:
                        self._notify("notifications_updated", existing)
                    return has_listener
        entry = {
            "title": clean_title,
            "message": clean_msg,
            "time": now_str,
            "unread": bool(unread),
        }
        if dedup_key:
            entry["dedup_key"] = str(dedup_key)
        self.notifications.insert(0, entry)
        del self.notifications[self.MAX_NOTIFICATIONS:]
        if unread:
            self.unread_notifications_count = getattr(self, "unread_notifications_count", 0) + 1
        has_listener = bool(self._listeners)
        if has_listener:
            self._notify("notifications_updated", entry)
        return has_listener

    def trigger_approval(self, title: str, description: str, on_approve: Callable[[], None], on_reject: Optional[Callable[[], None]] = None):
        self.pending_approval = {
            "title": title,
            "description": description,
            "on_approve": on_approve,
            "on_reject": on_reject,
        }
        self.approval_history.insert(0, {
            "title": title,
            "description": description,
            "time": datetime.datetime.now().strftime("%I:%M %p").lstrip("0"),
            "status": "Waiting",
            # Session entries survive a merge with persisted history.
            "session": True,
        })
        del self.approval_history[20:]
        self._notify("approval_requested", self.pending_approval)

    def resolve_approval(self, approved: bool):
        if not self.pending_approval:
            return
        approval = self.pending_approval
        self.pending_approval = None
        
        if self.approval_history:
            self.approval_history[0]["status"] = "Approved" if approved else "Postponed"

        if approved:
            self.add_system_log("You approved the pending action", "completed")
            if approval.get("on_approve"):
                approval["on_approve"]()
        else:
            self.add_system_log("Action postponed by user", "waiting")
            if approval.get("on_reject"):
                approval["on_reject"]()
                
        self._notify("approval_resolved", approved)

    @staticmethod
    def _local_device() -> Dict[str, Any]:
        """The computer VAVE is running on, named from the real machine."""
        import platform
        import socket

        try:
            host = socket.gethostname() or "This Computer"
        except OSError:
            host = "This Computer"

        system = " ".join(
            part for part in (platform.system(), platform.release()) if part
        ).strip()

        return {
            "id": "dev-local",
            "name": host,
            "type": "This Computer" + (f" · {system}" if system else ""),
            "status": "Online",
            "icon": "monitor",
            "capabilities": ["Access your files", "Run local tasks", "Use your browser"],
            "connected_helpers": [],
            "recent_activity": f"This is the computer {PRODUCT} runs on.",
        }

    def rename_device(self, device_id: str, name: str) -> bool:
        """Rename a paired device; blank names are refused by the plane."""
        try:
            from assistant.control.service import get_control_plane

            plane = get_control_plane()
            if not plane.rename_device(device_id, name):
                return False
            self.add_system_log(f"Renamed device to {name.strip()}", "completed")
            self.refresh_devices()
            return True
        except Exception as e:
            logger.warning(f"Failed to rename device: {e}")
            self.add_system_log(f"Could not rename the device: {e}", "waiting")
            return False

    def forget_offline_devices(self) -> int:
        """Drop every offline device except this computer. Returns the count."""
        try:
            from assistant.control.service import get_control_plane

            count = get_control_plane().forget_offline_devices()
        except Exception as e:
            logger.warning(f"Failed to forget offline devices: {e}")
            self.add_system_log(f"Could not forget offline devices: {e}", "waiting")
            return 0
        if count:
            self.add_system_log(
                f"Forgot {count} offline device" + ("s" if count != 1 else ""),
                "completed")
        self.refresh_devices()
        return count

    # -- web tasks: one source of truth --------------------------------------

    _TASK_STATUS_LABELS = {
        "pending": "Queued", "running": "Working", "active": "Working",
        "waiting_approval": "Needs you", "completed": "Completed",
        "done": "Completed", "failed": "Failed", "cancelled": "Stopped",
        "skipped": "Skipped",
    }

    @staticmethod
    def _task_clock(ts: float) -> str:
        try:
            value = float(ts)
        except (TypeError, ValueError):
            return "Unknown"
        if value <= 0:
            return "Unknown"
        try:
            return datetime.datetime.fromtimestamp(value).strftime("%I:%M %p").lstrip("0")
        except (OSError, OverflowError, ValueError):
            return "Unknown"

    def set_files(self, files: List[Dict[str, Any]]):
        """Replace the Files list with real search results."""
        self.files = list(files or [])
        self._notify("files_updated", self.files)

    def refresh_web_tasks(self):
        """Rebuild the Web page list from the control plane's real tasks.

        The page used to keep its own list, which drifted from the task the
        plane was actually running. Both the Web page and the Activity
        timeline now read this one list.
        """
        tasks: List[Dict[str, Any]] = []
        try:
            from assistant.control.service import get_control_plane
            plane = get_control_plane()
            for task in plane.list_tasks(limit=30):
                data = task.to_dict() if hasattr(task, "to_dict") else {}
                status = str(data.get("status") or "pending").lower()
                ts = float(data.get("created_at") or 0)
                tasks.append({
                    "id": task.id,
                    "query": str(getattr(task, "goal", "") or "Web task")[:120],
                    "status": self._TASK_STATUS_LABELS.get(status, status.title()),
                    "ts": ts,
                    "time": self._task_clock(ts),
                })
        except Exception as e:
            # Keep the list already on screen: a temporary database problem
            # must not look like the user's task history vanished.
            logger.debug(f"Could not read web tasks: {e}")
            return
        tasks.sort(key=lambda item: item.get("ts") or 0, reverse=True)
        self.web_tasks = tasks
        self._notify("web_tasks_updated", self.web_tasks)

    # -- devices -------------------------------------------------------------

    def test_device(self, device_id: str) -> Dict[str, Any]:
        """Check a pairing locally: token present, not expired, and when seen.

        This is not a network ping. It says exactly what it verified, so a
        green result never implies the phone is reachable when it is not.
        """
        try:
            from assistant.control.service import get_control_plane
            plane = get_control_plane()
            device = plane.store.get_device(device_id)
        except Exception as error:
            return {"ok": False, "message": f"Could not read the pairing: {error}"}
        if device is None:
            return {"ok": False, "message": "That device is not paired any more."}
        if getattr(device, "is_expired", False):
            return {"ok": False,
                    "message": f"{device.name}'s token has expired; rotate it to reconnect."}
        if not getattr(device, "token_hash", ""):
            return {"ok": False, "message": f"{device.name} has no access token."}
        return {"ok": True,
                "message": f"{device.name}'s pairing is valid (token not expired)."}

    def refresh_approvals(self):
        """Merge persisted approvals with anything asked this session.

        The inbox used to disappear on restart because it lived only in this
        object. The control plane already stores every decision, so read that
        back; session-only requests stay on top.
        """
        try:
            from assistant.control.service import get_control_plane
            records = get_control_plane().list_approvals(pending_only=False)
        except Exception as e:
            logger.debug(f"Could not read approval history: {e}")
            return

        status_labels = {"pending": "Waiting", "approved": "Approved",
                         "declined": "Declined", "expired": "Expired"}
        persisted = []
        for record in sorted(records,
                             key=lambda item: getattr(item, "created_at", 0),
                             reverse=True)[:15]:
            status = getattr(record, "status", None)
            key = status.value if hasattr(status, "value") else str(status)
            created = float(getattr(record, "created_at", 0) or 0)
            persisted.append({
                "title": str(getattr(record, "action", "")
                             or getattr(record, "question", "") or "Approval")[:80],
                "description": str(getattr(record, "question", "") or ""),
                "time": self._task_clock(created),
                "status": status_labels.get(key.lower(), key.title()),
                "session": False,
            })

        session = [entry for entry in self.approval_history
                   if entry.get("session")]
        self.approval_history = (session + persisted)[:20]
        self._notify("approvals_updated", self.approval_history)

    def refresh_devices(self):
        """Rebuild the device list: this computer plus paired devices."""
        live_list = [self._local_device()]
        try:
            from assistant.control.service import get_control_plane
            plane = get_control_plane()
            # The plane has its own row for this machine; the card above
            # already describes it, so skip the duplicate.
            local_id = getattr(getattr(plane, "local_device", None), "id", None)
            for d in plane.list_devices():
                if local_id and d.id == local_id:
                    continue
                icon = "phone" if "phone" in (d.kind or "").lower() else "monitor"
                live_list.append({
                    "id": d.id,
                    "name": d.name,
                    "type": d.kind.title(),
                    "status": d.status.value.title(),
                    "icon": icon,
                    "capabilities": d.capabilities or ["Access your files", "Run local tasks"],
                    "connected_helpers": [],
                    "recent_activity": "Paired with this computer.",
                    "token_expires_at": getattr(d, "token_expires_at", 0.0),
                    "is_expired": getattr(d, "is_expired", False),
                    "platform": d.platform,
                    "token_hash": bool(d.token_hash),
                    "last_seen": getattr(d, "last_seen", 0.0),
                    "last_seen_text": self._seen_text(getattr(d, "last_seen", 0.0)),
                })
        except Exception as e:
            logger.debug(f"Could not refresh devices from control plane: {e}")

        # Two phones with the same name are indistinguishable on screen, so
        # number the repeats instead of showing identical cards.
        seen: Dict[str, int] = {}
        for dev in live_list:
            base = dev.get("name") or "Device"
            seen[base] = seen.get(base, 0) + 1
            if seen[base] > 1:
                dev["name"] = f"{base} ({seen[base]})"

        self.devices = live_list
        self._notify("devices_updated", self.devices)

    def rotate_device_token(self, device_id: str) -> Optional[str]:
        """Rotate token for a paired device directly from GUI."""
        try:
            import secrets
            from assistant.api.auth import hash_token
            from assistant.config import get_setting
            from assistant.control.models import DeviceStatus, now
            from assistant.control.service import get_control_plane

            plane = get_control_plane()
            dev = plane.store.get_device(device_id)
            if not dev:
                return None
            if not dev.is_paired:
                return None

            ttl = get_setting("device_token_ttl_seconds", 30 * 86400)
            new_expires_at = (now() + ttl) if (ttl and ttl > 0) else 0.0
            new_token = secrets.token_urlsafe(32)
            dev.token_hash = hash_token(new_token)
            dev.token_expires_at = new_expires_at
            dev.status = DeviceStatus.ONLINE
            dev.last_seen = now()
            plane.store.save_device(dev)

            self.add_system_log(f"Rotated access token for device: {dev.name}", "completed")
            self.refresh_devices()
            return new_token
        except Exception as e:
            logger.warning(f"Failed to rotate device token: {e}")
            self.add_system_log(f"Token rotation failed: {e}", "waiting")
            return None

    def forget_device(self, device_id: str, name: str = "device") -> bool:
        """Remove a paired device and its token from the control plane."""
        try:
            from assistant.control.service import get_control_plane

            plane = get_control_plane()
            if not plane.forget_device(device_id):
                self.add_system_log(f"Could not forget {name}", "waiting")
                return False
            self.add_system_log(f"Forgot {name}. Its access token no longer works.", "completed")
            self.refresh_devices()
            return True
        except Exception as e:
            logger.warning(f"Failed to forget device: {e}")
            self.add_system_log(f"Could not forget {name}: {e}", "waiting")
            return False

    @staticmethod
    def _seen_text(ts: float) -> str:
        """How long ago a device was last seen, in plain words."""
        try:
            ts = float(ts or 0)
        except (TypeError, ValueError):
            return "Never"
        if ts <= 0:
            return "Never"
        seconds = max(0, int(datetime.datetime.now().timestamp() - ts))
        if seconds < 90:
            return "Just now"
        if seconds < 3600:
            return f"{seconds // 60} min ago"
        if seconds < 86400:
            return f"{seconds // 3600} h ago"
        return f"{seconds // 86400} d ago"

    def refresh_memories(self):
        """Load what is actually in the vector memory, not a sample list.

        A failed read keeps the list that is already on screen: a temporary
        vector-store problem must not look like the user's memories vanished.
        """
        try:
            from assistant import memory
            stored = memory.list_memories()
        except Exception as e:
            logger.debug(f"Could not read vector memory: {e}")
            return
        self.memories = [
            {"id": item["id"], "fact": item["fact"],
             "source": item.get("source") or "Saved memory"}
            for item in stored
        ]
        self._notify("memory_updated", self.memories)

    def forget_memory(self, memory_id: str):
        """Delete one fact from the vector store and the screen."""
        # Keep the fact so a change of mind can be undone.
        removed = next((m for m in self.memories if m["id"] == memory_id), None)
        try:
            from assistant import memory
            memory.forget_memory(memory_id)
        except Exception as e:
            logger.warning(f"Could not delete memory {memory_id}: {e}")
        if removed:
            def _restore(fact=removed["fact"]):
                from assistant import memory
                restored = bool(memory.remember_fact(fact, announce=False))
                if restored:
                    self.refresh_memories()
                return restored
            try:
                from assistant import undo
                undo.register(f"forgetting \"{removed['fact'][:60]}\"", _restore)
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        self.memories = [m for m in self.memories if m["id"] != memory_id]
        self._notify("memory_updated", self.memories)

    def refresh_helpers(self):
        """Load the helpers the control plane actually registered."""
        helpers: List[Dict[str, str]] = []
        try:
            from assistant.control.service import get_control_plane

            for helper in get_control_plane().list_helpers():
                capabilities = list(getattr(helper, "capabilities", []) or [])
                status = getattr(helper, "status", None)
                helpers.append({
                    "name": helper.name or "Helper",
                    "status": status.value.title() if hasattr(status, "value") else str(status).title(),
                    "description": ", ".join(capabilities[:3]) or "No advertised capabilities",
                })
        except Exception as e:
            logger.debug(f"Could not read AI helpers: {e}")
        self.ai_helpers = helpers
        self._notify("helpers_updated", self.ai_helpers)

    def run_hackwave_demo(self, on_complete: Optional[Callable[[], None]] = None):
        """
        Executes the Core Demo Flow specified in requirement #44:
        1. Updates task to 'Preparing your project'
        2. Logs each step into the System Log
        3. Prompts Approval Card
        4. When approved, completes task and updates logs
        """
        def _worker():
            # Step 1
            self.current_task["title"] = "[demo] Preparing your project"
            self.current_task["subtitle"] = f"{PRODUCT} is researching your files and the web and preparing everything for you."
            self.current_task["status"] = "working"
            self.current_task["steps"] = [
                {"id": 1, "text": "Finding relevant files", "status": "active"},
                {"id": 2, "text": "Researching on the web", "status": "pending"},
                {"id": 3, "text": "Preparing the document", "status": "pending"},
                {"id": 4, "text": "Finishing", "status": "pending"},
            ]
            self._notify("task_updated", self.current_task)
            self.add_system_log("[demo] Found your project on your computer", "working")
            time.sleep(1.2)

            # Step 2
            self.current_task["steps"][0]["status"] = "done"
            self.current_task["steps"][1]["status"] = "active"
            self._notify("task_updated", self.current_task)
            self.add_system_log("[demo] Found the latest project files", "working")
            time.sleep(1.0)
            self.add_system_log("[demo] Checking your Google Drive too", "working")
            time.sleep(1.2)

            # Step 3
            self.current_task["steps"][1]["status"] = "done"
            self.current_task["steps"][2]["status"] = "active"
            self._notify("task_updated", self.current_task)
            self.add_system_log("[demo] Researching the latest information online", "working")
            time.sleep(1.2)
            self.add_system_log("[demo] Reading and summarizing the results", "working")
            time.sleep(1.0)

            # Trigger Approval
            def _on_approved():
                self.current_task["steps"][2]["status"] = "done"
                self.current_task["steps"][3]["status"] = "done"
                self.current_task["title"] = "[demo] Project updated"
                self.current_task["subtitle"] = "Your presentation and research materials are ready."
                self.current_task["status"] = "completed"
                self._notify("task_updated", self.current_task)
                self.add_system_log("[demo] Merged. All tests passed. (scripted demo - nothing real ran)", "completed")
                self.add_system_log("[demo] Finished preparing presentation", "completed")
                if on_complete:
                    on_complete()

            self.trigger_approval(
                title=f"{PRODUCT} needs your approval",
                description="[Demo script - nothing real ran or changed.]\n\n"
                            "I'm ready to merge your project changes.\n"
                            "14 files were changed.\n"
                            "All tests passed.\n"
                            "This will make the changes live.",
                on_approve=_on_approved
            )

        t = threading.Thread(target=_worker, daemon=True)
        t.start()


# Global Singleton Store
store = AppStore()
