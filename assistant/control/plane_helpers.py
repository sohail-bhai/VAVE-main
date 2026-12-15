"""Helpers: the agents that take work - their credentials, health and selection.

One of the domain halves of `ControlPlane`; `service.py` mixes these
methods into it. Nothing here runs on its own.
"""

import logging
import secrets
from assistant.control.models import (
    DeviceStatus,
    EventType,
    Helper,
    HelperStatus,
    PermissionStatus,
    now,
)
from assistant.control.plane_limits import AGENT_STALE_SECONDS, AGENT_TOKEN_TTL_SECONDS, DEVICE_STALE_SECONDS

logger = logging.getLogger(__name__)


class HelperMethods:
    """Helpers: who can take a step, what they are allowed to do, and when they are gone."""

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

        try:
            if hasattr(self.store, "maybe_checkpoint"):
                self.store.maybe_checkpoint()
        except Exception:
            logger.debug("Best-effort WAL checkpoint skipped.", exc_info=True)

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
