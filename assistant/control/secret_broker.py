"""Scoped, single-use secret brokering for remote HTTP/agent workers.

Remote agents never get ambient vault access. An agent bound to a task asks for
a named secret, triggering an explicit owner approval when needed. Once
approved, the agent redeems its grant ID + one-time grant secret (plus its own
agent credential) before expiry; plaintext values are decrypted only in RAM at
redemption time and never stored inside `secret_grants` or timeline logs.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Dict, Optional

from assistant.control.models import (
    EventType,
    RiskLevel,
    matches_pattern,
    new_id,
    now,
)

MIN_TTL_SECONDS = 10.0
MAX_TTL_SECONDS = 300.0


def _hash_grant_secret(secret_value: str) -> str:
    return hashlib.sha256(str(secret_value).encode("utf-8")).hexdigest()


class SecretBroker:
    """Coordinates approval-gated, short-lived, single-use remote secret grants."""

    def __init__(self, plane):
        self.plane = plane

    def request_grant(
        self,
        agent_id: str,
        secret_name: str,
        task_id: str = "",
        ttl_seconds: float = 60.0,
        reason: str = "",
    ) -> Dict[str, object]:
        """Request temporary access to `secret_name` on behalf of `agent_id`."""
        name = str(secret_name or "").strip()
        if not name:
            raise ValueError("Secret name is required.")
        if not self.plane.secrets.has(name):
            raise ValueError(f"Unknown secret '{name}'.")

        helper = self.plane.get_helper(agent_id)
        if helper is None or not helper.is_available:
            raise PermissionError("Agent is unknown or unavailable for secret grants.")

        if task_id:
            task = self.plane.get_task(task_id)
            if task is None or task.status.is_terminal:
                raise ValueError("Task does not exist or already ended.")

        meta = self.plane.secrets.describe(name) or {}
        allowed_spec = str(meta.get("allowed_capabilities") or "").strip()
        if allowed_spec:
            patterns = [p.strip() for p in allowed_spec.split(",") if p.strip()]
            authorized = any(
                matches_pattern(pat, cap) or matches_pattern(cap, pat)
                for pat in patterns
                for cap in (helper.capabilities or [])
            )
            if not authorized:
                raise PermissionError(
                    f"Agent '{helper.name}' lacks capability matching [{allowed_spec}] "
                    f"for secret '{name}'."
                )

        bounded_ttl = max(MIN_TTL_SECONDS, min(MAX_TTL_SECONDS, float(ttl_seconds or 60.0)))
        created_at = now()
        expires_at = created_at + bounded_ttl
        grant_id = new_id()
        grant_secret = secrets.token_urlsafe(24)

        approval = self.plane.request_approval(
            action="secret.broker",
            question=f"Let {helper.name} use secret '{name}' once?",
            reason=reason or f"Remote agent '{helper.name}' requested temporary access.",
            impact=f"Single-use access to '{name}' expiring in {int(bounded_ttl)}s.",
            task_id=task_id,
            capability="secret.broker",
            resource=f"secret://{name}",
            risk=RiskLevel.HIGH,
            agent_id=helper.id,
            seconds=int(bounded_ttl),
        )
        self.plane.store.save_secret_grant(
            grant_id=grant_id,
            task_id=task_id,
            agent_id=helper.id,
            secret_name=name,
            token_hash=_hash_grant_secret(grant_secret),
            status="pending",
            capability=allowed_spec,
            approval_id=approval.id,
            created_at=created_at,
            expires_at=expires_at,
        )
        self.plane.record(
            f"{helper.name} requested a temporary grant for secret://{name}.",
            EventType.CAPABILITY_REQUESTED,
            task_id=task_id,
            agent_id=helper.id,
            approval_id=approval.id,
        )
        return {
            "grant_id": grant_id,
            "grant_secret": grant_secret,
            "secret_name": name,
            "agent_id": helper.id,
            "task_id": task_id,
            "status": "pending",
            "approval_id": approval.id,
            "expires_at": expires_at,
        }

    def approve_grant(self, grant_id: str) -> Optional[Dict[str, object]]:
        """Owner approval activating a pending grant until expiry."""
        row = self.plane.store.get_secret_grant(grant_id)
        if row is None or row["status"] != "pending":
            return None
        if now() >= float(row["expires_at"]):
            return None
        updated = self.plane.store.set_secret_grant_status(grant_id, "pending", "approved")
        if not updated:
            return None
        approval_id = str(row.get("approval_id") or "")
        if approval_id:
            app = self.plane.store.get_approval(approval_id)
            if app is not None and app.status.value == "pending":
                self.plane.resolve_approval(approval_id, True)
        self.plane.record(
            f"Approved temporary secret grant {grant_id[:8]} for secret://{row['secret_name']}.",
            EventType.PERMISSION_GRANTED,
            task_id=row.get("task_id", ""),
            agent_id=row["agent_id"],
            result="approved",
        )
        return self.describe_grant(grant_id)

    def deny_grant(self, grant_id: str) -> Optional[Dict[str, object]]:
        """Owner denial invalidating a pending grant permanently."""
        row = self.plane.store.get_secret_grant(grant_id)
        if row is None or row["status"] != "pending":
            return None
        updated = self.plane.store.set_secret_grant_status(grant_id, "pending", "denied")
        if not updated:
            return None
        approval_id = str(row.get("approval_id") or "")
        if approval_id:
            app = self.plane.store.get_approval(approval_id)
            if app is not None and app.status.value == "pending":
                self.plane.resolve_approval(approval_id, False)
        self.plane.record(
            f"Denied secret grant {grant_id[:8]} for secret://{row['secret_name']}.",
            EventType.CAPABILITY_DENIED,
            task_id=row.get("task_id", ""),
            agent_id=row["agent_id"],
            result="denied",
        )
        return self.describe_grant(grant_id)

    def describe_grant(self, grant_id: str) -> Optional[Dict[str, object]]:
        row = self.plane.store.get_secret_grant(grant_id)
        if row is None:
            return None
        return {
            "grant_id": row["id"],
            "task_id": row["task_id"],
            "agent_id": row["agent_id"],
            "secret_name": row["secret_name"],
            "status": row["status"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "redeemed_at": row["redeemed_at"],
        }

    def redeem_grant(
        self,
        grant_id: str,
        grant_secret: str,
        agent_id: str,
    ) -> Dict[str, object]:
        """Atomically consume an approved grant once and reveal plaintext in RAM."""
        if not grant_id or not grant_secret or not agent_id:
            raise PermissionError("Grant id, grant secret, and agent id are required.")

        token_hash = _hash_grant_secret(grant_secret)
        consumed = self.plane.store.consume_secret_grant(
            grant_id=grant_id,
            agent_id=agent_id,
            token_hash=token_hash,
            at=now(),
        )
        if consumed is None:
            raise PermissionError("Secret grant is invalid, unapproved, expired, or already used.")

        value = self.plane.secrets.reveal(consumed["secret_name"], capability="*")
        self.plane.record(
            f"Redeemed one-time grant for secret://{consumed['secret_name']}.",
            EventType.NOTE,
            task_id=consumed.get("task_id", ""),
            agent_id=agent_id,
            result="redeemed",
        )
        return {
            "grant_id": consumed["id"],
            "secret_name": consumed["secret_name"],
            "value": value,
            "consumed": True,
        }
