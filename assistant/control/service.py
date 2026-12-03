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
import platform
import secrets
import socket
import threading

from assistant.control.capabilities import describe, risk_for
from assistant.control.models import (
    ActivityEvent,
    Approval,
    ApprovalStatus,
    Device,
    DeviceStatus,
    EventType,
    Helper,
    HelperStatus,
    Permission,
    PermissionStatus,
    RiskLevel,
    StepStatus,
    Task,
    TaskStatus,
    TaskStep,
    now,
)
from assistant.control.secret_broker import SecretBroker
from assistant.control.policy import PolicyEngine
from assistant.control.secrets import SecretStore
from assistant.control.store import ControlStore

logger = logging.getLogger(__name__)

# An agent credential lasts a month unless `agent_token_ttl_seconds` says
# otherwise, the same shape as a paired device's token. A remote helper that
# disappears without being revoked leaves no usable credential behind.
AGENT_TOKEN_TTL_SECONDS = 30 * 86400

# How long task-scoped access lasts unless the caller says otherwise.
DEFAULT_PERMISSION_SECONDS = 30 * 60

# An agent that has sent heartbeats and then goes quiet for this long is
# treated as gone. Silence from an agent that never sent one proves nothing.
AGENT_STALE_SECONDS = 90

# Devices report less often than agents; a phone is asleep most of the day.
DEVICE_STALE_SECONDS = 5 * 60


class ControlPlane:
    """Coordinates goals across helpers and devices, and keeps the user in control."""

    def __init__(self, store=None, event_bus=None):
        self.store = store or ControlStore()
        self.policy = PolicyEngine(self.store)
        self.secrets = SecretStore(self.store)
        self.secret_broker = SecretBroker(self)
        self.event_bus = event_bus
        self._lock = threading.RLock()
        self._subscribers = []
        self._stopped = False
        self.local_device = self._register_local_device()

    def close(self):
        """Release underlying store and resources."""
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

    # -- devices ------------------------------------------------------------

    def _register_local_device(self):
        """Make sure the machine VAVE runs on is always a known device."""
        name = socket.gethostname() or "This computer"
        for device in self.store.list_devices():
            if device.name == name and device.kind == "computer":
                device.status = DeviceStatus.ONLINE
                device.last_seen = now()
                return self.store.save_device(device)

        device = Device(name=name, kind="computer",
                        platform=platform.system().lower(),
                        status=DeviceStatus.ONLINE)
        return self.store.save_device(device)

    def register_device(self, name, kind="computer", platform_name="",
                        capabilities=None):
        device = Device(name=name, kind=kind, platform=platform_name,
                        capabilities=list(capabilities or []))
        self.store.save_device(device)
        self.record(f"{device.name} connected.", EventType.DEVICE_CONNECTED,
                    metadata={"device_id": device.id})
        return device

    def device_heartbeat(self, device_id, capabilities=None):
        """A device says it is still here, and what it can do."""
        device = self.store.get_device(device_id)
        if device is None:
            return None

        was_offline = device.status == DeviceStatus.OFFLINE
        device.last_seen = now()
        device.status = DeviceStatus.ONLINE
        if capabilities is not None:
            device.capabilities = list(capabilities)
        self.store.save_device(device)

        if was_offline:
            self.record(f"{device.name} is back.", EventType.DEVICE_CONNECTED,
                        metadata={"device_id": device.id})
        return device

    def list_devices(self):
        self.sweep()
        return self.store.list_devices()

    def forget_device(self, device_id):
        """Remove a device and its stored token. Returns False if unknown."""
        device = self.store.get_device(device_id)
        if device is None:
            return False
        if device.id == self.local_device.id:
            return False
        self.store.delete_device(device_id)
        self.record(f"{device.name} was forgotten.",
                    EventType.DEVICE_DISCONNECTED,
                    metadata={"device_id": device_id})
        return True

    def forget_offline_devices(self):
        """Remove every offline device except this computer. Returns the count."""
        local_id = self.local_device.id
        removed = 0
        for device in self.store.list_devices():
            if device.id == local_id or device.status != DeviceStatus.OFFLINE:
                continue
            if self.store.delete_device(device.id):
                removed += 1
        if removed:
            self.record(f"Forgot {removed} offline device"
                        + ("s." if removed != 1 else "."))
        return removed

    def rename_device(self, device_id, name):
        """Give a device a name the user recognises. False if unknown/blank."""
        clean = (name or "").strip()[:60]
        if not clean:
            return False
        device = self.store.get_device(device_id)
        if device is None:
            return False
        previous = device.name or "device"
        if previous == clean:
            return True
        device.name = clean
        self.store.save_device(device)
        self.record(f"{previous} was renamed to {clean}.",
                    metadata={"device_id": device_id})
        return True

    # -- helpers ------------------------------------------------------------

    def register_helper(self, name, capabilities, framework="native", device_id=None,
                        version="", endpoint="", metadata=None):
        """Add an AI agent and advertise what it can do."""
        helper = Helper(name=name, framework=framework,
                        device_id=device_id or self.local_device.id,
                        capabilities=list(capabilities), version=version,
                        endpoint=endpoint, metadata=dict(metadata or {}),
                        last_heartbeat=now())
        self.store.save_helper(helper)
        self.record(f"{helper.name} is available"
                    + (f" ({version})." if version else "."),
                    EventType.AGENT_REGISTERED, metadata={"agent_id": helper.id})
        return helper

    def list_helpers(self):
        self.sweep()
        return self.store.list_helpers()

    def get_helper(self, helper_id):
        return self.store.get_helper(helper_id)

    # -- agent credentials --------------------------------------------------

    def issue_agent_token(self, helper_id, ttl_seconds=None):
        """Mint a credential for one agent. Returned once; only its hash is kept.

        A helper used to borrow a paired device's token, which made every remote
        worker indistinguishable from the owner. The returned token is scoped to
        that agent's identity; the API refuses it on anything but agent paths,
        and it expires - a credential that outlives the agent it was made for
        is an owner's token nobody remembers issuing.
        """
        helper = self.get_helper(helper_id)
        if helper is None:
            return None
        from assistant.api.auth import hash_token
        from assistant.config import get_setting

        if ttl_seconds is None:
            try:
                ttl_seconds = int(get_setting("agent_token_ttl_seconds",
                                             AGENT_TOKEN_TTL_SECONDS))
            except (TypeError, ValueError):
                ttl_seconds = AGENT_TOKEN_TTL_SECONDS
        expires_at = (now() + ttl_seconds) if ttl_seconds and ttl_seconds > 0 else 0.0

        token = secrets.token_urlsafe(32)
        self.store.add_agent_token(
            helper.id, helper.name, hash_token(token),
            ",".join(helper.capabilities or []), expires_at=expires_at)
        self.record(f"Minted a credential for {helper.name}",
                    EventType.AGENT_REGISTERED,
                    metadata={"agent_id": helper.id, "expires_at": expires_at})
        return token

    def authenticate_agent(self, token):
        """The agent a token names, or None. Never raises on a bad token.

        An expired credential is revoked the moment it is presented and the
        revocation is recorded, so the owner has one line explaining why an
        agent that used to work stopped working.
        """
        if not token:
            return None
        from assistant.api.auth import hash_token

        agent = self.store.agent_for_token(hash_token(token))
        if agent is None:
            return None
        if agent.get("expired"):
            self.revoke_agent_tokens(agent["agent_id"])
            self.record(
                f"Credential for {agent.get('name') or agent['agent_id']} expired; "
                "access removed",
                metadata={"agent_id": agent["agent_id"],
                          "expired_at": agent.get("expires_at")})
            return None
        return agent

    def agent_token_status(self, helper_id):
        """When an agent's credential was made, last used and when it expires."""
        return self.store.agent_token_status(helper_id)

    def revoke_agent_tokens(self, helper_id):
        self.store.revoke_agent_tokens(helper_id)
        self.record(f"Revoked the credential for {helper_id}",
                    metadata={"agent_id": helper_id})

    def heartbeat(self, helper_id, latency_ms=None, ok=None, status=None):
        """An agent reports that it is alive, and how its last work went."""
        helper = self.store.get_helper(helper_id)
        if helper is None:
            return None

        was_offline = helper.status == HelperStatus.OFFLINE
        helper.last_heartbeat = now()
        helper.last_active = now()

        if ok is not None:
            helper.record_result(ok, latency_ms)

        if helper.status != HelperStatus.QUARANTINED:
            if status is not None:
                helper.status = HelperStatus(status)
            elif was_offline:
                helper.status = HelperStatus.IDLE

        self.store.save_helper(helper)

        if was_offline and helper.status != HelperStatus.OFFLINE:
            self.record(f"{helper.name} is back.", EventType.AGENT_REGISTERED,
                        metadata={"agent_id": helper.id})
        return helper

    def set_helper_enabled(self, helper_id, enabled):
        """Switch an agent off without forgetting it or losing its history."""
        helper = self.store.get_helper(helper_id)
        if helper is None:
            return None

        helper.enabled = bool(enabled)
        self.store.save_helper(helper)
        self.record(f"{helper.name} was turned {'on' if enabled else 'off'}.",
                    EventType.NOTE, metadata={"agent_id": helper.id})
        return helper

    def set_helper_working(self, helper_id, task_id=""):
        helper = self.store.get_helper(helper_id)
        if helper is None:
            return None
        helper.status = HelperStatus.WORKING
        helper.current_task_id = task_id
        self.store.save_helper(helper)
        return helper

    def set_helper_idle(self, helper_id):
        helper = self.store.get_helper(helper_id)
        if helper is None:
            return None
        if helper.status == HelperStatus.WORKING:
            helper.status = HelperStatus.IDLE
            helper.current_task_id = ""
            self.store.save_helper(helper)
        return helper

    def sweep(self, at=None):
        """Mark agents and devices offline once they have gone quiet.

        Health is observed, not assumed: this only acts on things that used to
        report and then stopped.
        """
        at = at if at is not None else now()
        gone = []

        for helper in self.store.list_helpers():
            if helper.status in (HelperStatus.OFFLINE, HelperStatus.QUARANTINED):
                continue
            if helper.is_stale(AGENT_STALE_SECONDS, at=at):
                helper.status = HelperStatus.OFFLINE
                helper.current_task_id = ""
                self.store.save_helper(helper)
                self.record(f"{helper.name} stopped responding.",
                            EventType.AGENT_OFFLINE, agent_id=helper.id)
                gone.append(helper)

        for device in self.store.list_devices():
            if device.status == DeviceStatus.OFFLINE:
                continue
            if device.id == self.local_device.id:
                continue
            if device.is_stale(DEVICE_STALE_SECONDS, at=at):
                device.status = DeviceStatus.OFFLINE
                self.store.save_device(device)
                self.record(f"{device.name} went offline.",
                            EventType.DEVICE_DISCONNECTED,
                            metadata={"device_id": device.id})
                gone.append(device)

        return gone

    def agent_health(self):
        """One row per agent for a monitoring screen."""
        self.sweep()
        return [helper.health() for helper in self.store.list_helpers()]

    def kill_helper(self, helper_id, reason=""):
        """Stop an agent now: its work, its access, and any future request.

        Quarantine is deliberate rather than automatic. Nothing is deleted, so
        the timeline still shows what the agent did before it was stopped.
        """
        helper = self.store.get_helper(helper_id)
        if helper is None:
            return None

        cancelled = ""
        if helper.current_task_id:
            task = self.store.get_task(helper.current_task_id)
            if task is not None and not task.status.is_terminal:
                self.cancel_task(task.id, f"{helper.name} was stopped.")
                cancelled = task.id

        revoked = self._revoke_agent_permissions(helper_id, "the agent was stopped")

        helper.status = HelperStatus.QUARANTINED
        helper.enabled = False
        helper.current_task_id = ""
        self.store.save_helper(helper)

        self.record(f"Stopped {helper.name} and removed its access."
                    + (f" {reason}" if reason else ""),
                    EventType.AGENT_QUARANTINED,
                    metadata={"agent_id": helper.id, "cancelled_task": cancelled,
                              "permissions_revoked": revoked})
        return helper

    def _revoke_agent_permissions(self, agent_id, reason):
        revoked = 0
        for permission in self.store.list_permissions(active_only=True,
                                                      agent_id=agent_id):
            permission.status = PermissionStatus.REVOKED
            self.store.save_permission(permission)
            revoked += 1
        if revoked:
            self.record(f"Removed {revoked} temporary permission"
                        f"{'s' if revoked != 1 else ''} because {reason}.",
                        EventType.PERMISSION_REVOKED, metadata={"agent_id": agent_id})
        return revoked

    def _active_task_counts(self):
        counts = {}
        for task in self.store.list_tasks(limit=200, active_only=True):
            if task.helper_id:
                counts[task.helper_id] = counts.get(task.helper_id, 0) + 1
        return counts

    @staticmethod
    def _helper_cost_weight(helper):
        meta = helper.metadata if isinstance(helper.metadata, dict) else {}
        try:
            if "cost_weight" in meta:
                return float(meta["cost_weight"])
        except (TypeError, ValueError):
            pass
        return 0.5 if helper.framework == "native" else 1.0

    def find_helper_for(self, capability):
        """Pick the best available helper for `capability` using load, cost, and health.

        Quarantined, offline, and disabled helpers are never selected.
        """
        self.sweep()
        candidates = [
            helper for helper in self.store.list_helpers()
            if helper.can(capability) and helper.is_available
        ]
        if not candidates:
            return None
        active_counts = self._active_task_counts()
        candidates.sort(
            key=lambda h: (
                h.status != HelperStatus.IDLE,
                active_counts.get(h.id, 0),
                self._helper_cost_weight(h),
                h.error_rate,
                h.p95_latency_ms or 0,
                h.last_active,
            )
        )
        return candidates[0]

    def select_agent(self, capability):
        """Alias for load- and cost-aware capability selection."""
        return self.find_helper_for(capability)

    def quarantine_helper(self, helper_id, reason=""):
        """Isolate a misbehaving helper while keeping it visible."""
        helper = self.store.get_helper(helper_id)
        if helper is None:
            return None
        helper.status = HelperStatus.QUARANTINED
        self.store.save_helper(helper)
        self.record(f"Stopped using {helper.name}." + (f" {reason}" if reason else ""),
                    EventType.NOTE)
        return helper

    # -- tasks --------------------------------------------------------------

    def create_task(self, goal, steps=None, capability=None, device_id="",
                    origin=""):
        """Accept a goal and lay out the steps the user will see.

        ``origin`` is the channel that asked - "desktop" for the dashboard,
        empty for the API/phone. The executor reads it back when it decides
        which safety policy a step runs under.
        """
        if self._stopped:
            raise RuntimeError("VAVE is stopped. Reset before starting new work.")

        goal = str(goal or "").strip()
        if not goal:
            raise ValueError("A task needs a goal.")
        self._validate_steps(steps)

        task = Task(goal=goal, status=TaskStatus.PENDING,
                    device_id=device_id or self.local_device.id,
                    origin=str(origin or ""))

        helper = self.find_helper_for(capability) if capability else None
        if helper is not None:
            task.helper_id = helper.id

        self.store.save_task(task)

        for position, entry in enumerate(steps or []):
            self.store.save_step(self._build_step(task.id, position, entry))

        self.record(f"Started working on: {goal}", EventType.TASK_CREATED, task_id=task.id)

        if helper is not None:
            self.record(f"Asked {helper.name} to help.", EventType.HELPER_SELECTED,
                        task_id=task.id)

        return task

    @staticmethod
    def _validate_steps(steps):
        """Reject a step graph that could never run, before saving anything.

        A dependency must name an earlier step. That one rule makes a cycle
        unrepresentable: what used to return 201 and then die hours later in
        the runner with 'depend on work that never finished' is refused up
        front, and so is a forward or unknown reference.
        """
        for position, entry in enumerate(steps or []):
            if isinstance(entry, str):
                continue
            if not isinstance(entry, dict):
                raise ValueError(
                    f"Step {position} is not a step description.")
            for value in entry.get("depends_on", []) or []:
                try:
                    dependency = int(value)
                except (TypeError, ValueError):
                    raise ValueError(
                        f"Step {position} depends on {value!r}, which is not "
                        "a step number.")
                if not 0 <= dependency < position:
                    raise ValueError(
                        f"Step {position} depends on step {dependency}, which "
                        "does not run before it. Steps may only depend on "
                        "earlier steps.")

    @staticmethod
    def _build_step(task_id, position, entry):
        """A step is either a label or a dict describing the graph node.

        A plain list of labels is a sequence, which is what a caller listing
        steps means. Only a caller (or the planner) that says `depends_on`
        opts into steps running at the same time.
        """
        if isinstance(entry, str):
            return TaskStep(task_id=task_id, position=position, label=entry,
                            depends_on=[position - 1] if position else [])

        fallback = entry.get("fallback_label") or entry.get("fallback_step") or ""
        return TaskStep(task_id=task_id, position=position,
                        label=entry.get("label", ""),
                        depends_on=[int(value) for value in
                                    entry.get("depends_on", []) or []],
                        agent_id=entry.get("agent_id", ""),
                        capability=entry.get("capability", ""),
                        fallback_label=str(fallback or ""),
                        fallback_capability=str(entry.get("fallback_capability", "") or ""))

    def get_task(self, task_id):
        return self.store.get_task(task_id)

    def list_tasks(self, limit=50, active_only=False):
        return self.store.list_tasks(limit=limit, active_only=active_only)

    def task_detail(self, task_id):
        """A task with its steps and progress, ready for a client to render."""
        task = self.store.get_task(task_id)
        if task is None:
            return None

        steps = self.store.list_steps(task_id)
        done = sum(1 for step in steps if step.status == StepStatus.DONE)

        detail = task.to_dict()
        detail["steps"] = [step.to_dict() for step in steps]
        detail["progress"] = round(done / len(steps), 2) if steps else 0.0
        detail["current_step"] = next(
            (step.label for step in steps if step.status == StepStatus.ACTIVE), "")
        return detail

    def start_step(self, task_id, position, exclusive=True):
        """Mark a step as the one being worked on now.

        `exclusive` closes out any other active step first. Parallel steps pass
        False: a step still running must not be recorded as done.
        """
        steps = self.store.list_steps(task_id)
        target = next((step for step in steps if step.position == position), None)
        if target is None:
            return None

        task = self.store.get_task(task_id)
        if task is not None and task.status.is_terminal:
            # The task already ended (a cancellation may have just landed):
            # no step may start after that.
            return None

        for step in steps:
            if exclusive and step.status == StepStatus.ACTIVE:
                step.status = StepStatus.DONE
                self.store.save_step(step)

        target.status = StepStatus.ACTIVE
        self.store.save_step(target)

        if task and task.status == TaskStatus.PENDING:
            self._set_task_status(task, TaskStatus.RUNNING)
            self.record(f"Started: {task.goal}", EventType.TASK_STARTED,
                        task_id=task_id, agent_id=task.helper_id)

        self.record(target.label, EventType.STEP_STARTED, task_id=task_id,
                    agent_id=target.agent_id, capability=target.capability,
                    metadata={"position": target.position})
        return target

    def delegate(self, task_id, label, capability="", agent_id="", after=None):
        """Hand part of a task to another agent, under the same task.

        The new step joins the graph rather than starting a second task, so
        one goal keeps one timeline, one set of approvals and one summary.
        """
        task = self.store.get_task(task_id)
        if task is None:
            return None

        steps = self.store.list_steps(task_id)
        position = max((step.position for step in steps), default=-1) + 1

        if agent_id and capability:
            explicit = self.store.get_helper(agent_id)
            if explicit is None or not explicit.is_available or not explicit.can(capability):
                self.record(
                    f"Agent is not authorised for '{capability}'.",
                    EventType.CAPABILITY_DENIED,
                    task_id=task_id,
                    agent_id=agent_id,
                    capability=capability,
                    result="denied",
                )
                return None

        if not agent_id and capability:
            helper = self.find_helper_for(capability)
            if helper is None:
                self.record(f"Nobody available to {label.lower()}.", EventType.NOTE,
                            task_id=task_id)
                return None
            agent_id = helper.id

        depends_on = ([int(value) for value in after] if after is not None
                      else [step.position for step in steps if not step.is_finished])

        step = TaskStep(task_id=task_id, position=position, label=label,
                        depends_on=depends_on, agent_id=agent_id,
                        capability=capability)
        self.store.save_step(step)

        helper = self.store.get_helper(agent_id) if agent_id else None
        self.record(f"Asked {helper.name if helper else 'another agent'} to {label.lower()}.",
                    EventType.HELPER_SELECTED, task_id=task_id,
                    metadata={"agent_id": agent_id, "position": position})
        return step

    def record_attempt(self, task_id, position):
        """Count one try at a step, so retries are visible rather than hidden."""
        steps = self.store.list_steps(task_id)
        target = next((step for step in steps if step.position == position), None)
        if target is None:
            return None
        target.attempts += 1
        self.store.save_step(target)
        return target

    def finish_step(self, task_id, position, detail="", failed=False,
                    artifacts=None):
        steps = self.store.list_steps(task_id)
        target = next((step for step in steps if step.position == position), None)
        if target is None:
            return None

        target.status = StepStatus.FAILED if failed else StepStatus.DONE
        target.detail = detail
        if artifacts:
            target.artifacts = list(artifacts)
        self.store.save_step(target)

        self.record(detail or f"Finished: {target.label}",
                    EventType.STEP_FINISHED, task_id=task_id,
                    agent_id=target.agent_id, capability=target.capability,
                    result="failed" if failed else "ok",
                    metadata={"position": target.position,
                              "attempts": target.attempts})
        return target

    def complete_task(self, task_id, summary=""):
        task = self.store.get_task(task_id)
        if task is None:
            return None

        if not self._set_task_status(task, TaskStatus.COMPLETED, summary):
            # A cancellation or failure already ended this task. Its status,
            # summary and its one terminal event stand: the losing writer
            # must not replace them or tidy the steps behind them.
            return self.store.get_task(task_id)

        for step in self.store.list_steps(task_id):
            if step.status in (StepStatus.PENDING, StepStatus.ACTIVE):
                step.status = StepStatus.DONE
                self.store.save_step(step)

        self._release_task_permissions(task_id, "the task finished")
        if task.helper_id:
            self.set_helper_idle(task.helper_id)
        self.record(summary or "Done.", EventType.TASK_COMPLETED, task_id=task_id,
                    agent_id=task.helper_id, result="ok")
        return task

    def fail_task(self, task_id, reason=""):
        """Record an honest failure. Never dress this up as success."""
        task = self.store.get_task(task_id)
        if task is None:
            return None

        if not self._set_task_status(task, TaskStatus.FAILED, reason):
            return self.store.get_task(task_id)

        self._release_task_permissions(task_id, "the task stopped")
        if task.helper_id:
            self.set_helper_idle(task.helper_id)
        self.record(reason or "Couldn't finish this step.",
                    EventType.TASK_FAILED, task_id=task_id,
                    agent_id=task.helper_id, result="failed")
        return task

    def cancel_task(self, task_id, reason="You stopped this."):
        task = self.store.get_task(task_id)
        if task is None:
            return task

        if not self._set_task_status(task, TaskStatus.CANCELLED):
            # Already ended: completed or failed is the recorded truth.
            return self.store.get_task(task_id)

        self._release_task_permissions(task_id, "the task was stopped")
        if task.helper_id:
            self.set_helper_idle(task.helper_id)
        self.record(reason, EventType.TASK_CANCELLED, task_id=task_id,
                    agent_id=task.helper_id, result="cancelled")
        return task

    def interrupted_tasks(self):
        """Tasks that were still running when the process last stopped.

        Nothing marks these as failed on the way down - the process may have
        been killed - so they are found on the way back up instead. Tasks
        waiting on an approval count too: the user may answer it this time.
        """
        return [task for task in self.store.list_tasks(limit=500, active_only=True)
                if task.status in (TaskStatus.RUNNING, TaskStatus.PENDING,
                                   TaskStatus.WAITING_APPROVAL)]

    # -- task claims ----------------------------------------------------------

    def claim_task(self, task_id, owner, lease_seconds):
        """Become the one process working this task. False if another holds it."""
        return self.store.claim_task(task_id, owner, now() + lease_seconds, now())

    def renew_claim(self, task_id, owner, lease_seconds):
        return self.store.renew_task_claim(task_id, owner, now() + lease_seconds)

    def release_claim(self, task_id, owner):
        self.store.release_task_claim(task_id, owner)

    def save_checkpoint(self, task_id, checkpoint):
        """Persist enough state to resume this task after an interruption."""
        task = self.store.get_task(task_id)
        if task is None:
            return None
        task.checkpoint = checkpoint
        task.updated_at = now()
        # Status is never part of a checkpoint write: a worker busy in one
        # process must not resurrect a task another connection cancelled.
        self.store.save_task_checkpoint(task_id, checkpoint)
        return task

    def _set_task_status(self, task, status, summary=None):
        """Move a task's status. False when it already reached an ending."""
        if not self.store.transition_task(task.id, status, summary):
            return False
        task.status = status
        if summary is not None:
            task.summary = summary
        task.updated_at = now()
        return True

    # -- permissions --------------------------------------------------------

    def grant(self, resource, actions, task_id="", seconds=DEFAULT_PERMISSION_SECONDS,
              device_id="", agent_id=""):
        """Grant narrow, time-limited access for one task."""
        permission = Permission(
            task_id=task_id, resource=resource, actions=list(actions),
            device_id=device_id or self.local_device.id, agent_id=agent_id,
            expires_at=now() + seconds,
        )
        self.store.save_permission(permission)

        minutes = max(1, int(seconds // 60))
        self.record(
            f"Allowed {' and '.join(actions)} access to {resource} for {minutes} minutes.",
            EventType.PERMISSION_GRANTED, task_id=task_id, agent_id=agent_id,
            capability=actions[0] if actions else "", result="granted")
        return permission

    def check(self, resource, action, task_id=""):
        """Is this action allowed on this resource right now?"""
        moment = now()
        for permission in self.store.list_permissions(active_only=True):
            if permission.resource != resource:
                continue
            if task_id and permission.task_id and permission.task_id != task_id:
                continue
            if permission.allows(action, moment):
                return True
        return False

    def revoke(self, permission_id, reason=""):
        permission = self.store.get_permission(permission_id)
        if permission is None:
            return None

        permission.status = PermissionStatus.REVOKED
        self.store.save_permission(permission)
        self.record(f"Removed access to {permission.resource}."
                    + (f" {reason}" if reason else ""),
                    EventType.PERMISSION_REVOKED, task_id=permission.task_id)
        return permission

    def expire_permissions(self):
        """Mark lapsed grants expired. Safe to call repeatedly."""
        moment = now()
        expired = []
        for permission in self.store.list_permissions(active_only=True):
            if moment >= permission.expires_at:
                permission.status = PermissionStatus.EXPIRED
                self.store.save_permission(permission)
                expired.append(permission)
        return expired

    def list_permissions(self, active_only=True):
        self.expire_permissions()
        return self.store.list_permissions(active_only=active_only)

    def _release_task_permissions(self, task_id, reason):
        for permission in self.store.list_permissions(active_only=True, task_id=task_id):
            permission.status = PermissionStatus.REVOKED
            self.store.save_permission(permission)

    # -- capabilities -------------------------------------------------------

    def request_capability(self, capability, agent_id="", task_id="", resource="",
                           seconds=DEFAULT_PERMISSION_SECONDS, reason=""):
        """Ask for one named capability. This is how an agent gets access.

        Returns a dict describing what happened: `granted` with a permission,
        `waiting` with the approval the user must answer, or `denied`. The
        caller never gets access as a side effect of asking - it holds a
        permission or it holds nothing.
        """
        if self._stopped:
            raise RuntimeError("VAVE is stopped. Reset before starting new work.")

        judgement = self.policy.evaluate(capability, agent_id=agent_id,
                                         task_id=task_id, resource=resource)
        target = resource or capability

        self.record(f"Asked to {describe(capability).lower()}.",
                    EventType.CAPABILITY_REQUESTED, task_id=task_id,
                    agent_id=agent_id, capability=capability,
                    risk=judgement.risk.value,
                    metadata={"decision": judgement.decision.value})

        if judgement.denied:
            self.record(f"Refused: {describe(capability).lower()}. {judgement.reason}",
                        EventType.CAPABILITY_DENIED, task_id=task_id,
                        agent_id=agent_id, capability=capability,
                        risk=judgement.risk.value, result="denied")
            return {"status": "denied", "judgement": judgement.to_dict(),
                    "permission": None, "approval": None}

        if judgement.needs_approval:
            approval = self.request_approval(
                action=describe(capability),
                question=f"Can I {describe(capability).lower()}?",
                reason=reason or judgement.reason,
                impact=f"This grants {capability} on {target} for "
                       f"{max(1, int(seconds // 60))} minutes.",
                task_id=task_id, capability=capability, resource=target,
                risk=judgement.risk, agent_id=agent_id, seconds=seconds)
            return {"status": "waiting", "judgement": judgement.to_dict(),
                    "permission": None, "approval": approval.to_dict()}

        permission = self.grant(target, [capability], task_id=task_id,
                                seconds=seconds, agent_id=agent_id)
        return {"status": "granted", "judgement": judgement.to_dict(),
                "permission": permission.to_dict(), "approval": None}

    def has_capability(self, capability, task_id="", resource=""):
        """Whether a live grant currently authorises this capability."""
        return self.check(resource or capability, capability, task_id=task_id)

    def capability_risk(self, capability):
        return risk_for(capability)

    def add_policy_rule(self, capability, decision, agent_id="", task_id="",
                        resource="", reason=""):
        rule = self.policy.add_rule(capability, decision, agent_id=agent_id,
                                    task_id=task_id, resource=resource, reason=reason)
        self.record(f"Policy: {rule.decision.value} {rule.capability}.",
                    EventType.POLICY_CHANGED, metadata={"rule_id": rule.id})
        return rule

    def list_policy_rules(self):
        return self.policy.list_rules()

    def remove_policy_rule(self, rule_id):
        rule = self.policy.remove_rule(rule_id)
        if rule is not None:
            self.record(f"Policy rule removed: {rule.capability}.",
                        EventType.POLICY_CHANGED, metadata={"rule_id": rule_id})
        return rule

    # -- approvals ----------------------------------------------------------

    def request_approval(self, action, question, reason="", impact="", task_id="",
                         capability="", resource="", risk=RiskLevel.MEDIUM,
                         agent_id="", seconds=DEFAULT_PERMISSION_SECONDS):
        """Hold a consequential action until the user decides.

        An approval that carries a capability is a held grant: approving it
        releases exactly that access, so the decision and the permission are
        the same event rather than two things that can drift apart.
        """
        approval = Approval(task_id=task_id, action=action, question=question,
                            reason=reason, impact=impact, capability=capability,
                            resource=resource, risk=risk, agent_id=agent_id,
                            seconds=seconds)
        self.store.save_approval(approval)

        if task_id:
            task = self.store.get_task(task_id)
            if task is not None and not task.status.is_terminal:
                self._set_task_status(task, TaskStatus.WAITING_APPROVAL)

        self.record(f"Waiting for your approval: {question}",
                    EventType.APPROVAL_REQUESTED, task_id=task_id,
                    agent_id=agent_id, capability=capability, risk=risk.value,
                    approval_id=approval.id)
        return approval

    def _has_pending_approvals(self, task_id, exclude=""):
        """Whether this task still has open approvals besides one."""
        try:
            outstanding = self.store.list_approvals(pending_only=True)
        except Exception:
            return False
        return any(getattr(item, "task_id", "") == task_id
                   and getattr(item, "id", "") != exclude
                   for item in outstanding)

    def resolve_approval(self, approval_id, approved):
        approval = self.store.get_approval(approval_id)
        if approval is None or approval.status != ApprovalStatus.PENDING:
            return None

        approval.status = ApprovalStatus.APPROVED if approved else ApprovalStatus.DECLINED
        approval.resolved_at = now()
        self.store.save_approval(approval)

        # Approving a held capability is what releases it. Nothing else does.
        if approved and approval.capability:
            self.grant(approval.resource or approval.capability,
                       [approval.capability], task_id=approval.task_id,
                       seconds=approval.seconds or DEFAULT_PERMISSION_SECONDS,
                       agent_id=approval.agent_id)

        if approval.task_id:
            task = self.store.get_task(approval.task_id)
            if task is not None and task.status == TaskStatus.WAITING_APPROVAL:
                if not approved:
                    self._set_task_status(task, TaskStatus.CANCELLED)
                elif not self._has_pending_approvals(approval.task_id,
                                                     exclude=approval.id):
                    self._set_task_status(task, TaskStatus.RUNNING)
                # else: more approvals are still open, so the task stays
                # waiting until the last one resolves. Resuming early would
                # release steps whose own approval never came.

        linked_grant = self.store.get_secret_grant_by_approval(approval.id)
        if linked_grant is not None and linked_grant["status"] == "pending":
            self.store.set_secret_grant_status(
                linked_grant["id"], "pending", "approved" if approved else "denied"
            )

        self.record(
            f"You approved: {approval.action}" if approved
            else f"You declined: {approval.action}",
            EventType.APPROVAL_RESOLVED, task_id=approval.task_id,
            agent_id=approval.agent_id, capability=approval.capability,
            risk=approval.risk.value, approval_id=approval.id,
            result="approved" if approved else "declined",
            metadata={"approved": approved})
        return approval

    def list_approvals(self, pending_only=True):
        return self.store.list_approvals(pending_only=pending_only)

    # -- activity -----------------------------------------------------------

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

        event = ActivityEvent(task_id=task_id, type=event_type, message=message,
                              actor=actor, device_id=self.local_device.id,
                              metadata=metadata or {}, agent_id=agent_id,
                              capability=capability, risk=risk,
                              approval_id=approval_id, result=result)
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
        self.record("VAVE is accepting new work again.", EventType.NOTE)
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
    """Drop the shared instance. Used by tests."""
    global _control_plane
    with _singleton_lock:
        if _control_plane is not None:
            _control_plane.store.close()
        _control_plane = None
