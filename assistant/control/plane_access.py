"""Access: time-limited permissions, capability requests, policy rules and approvals.

One of the domain halves of `ControlPlane`; `service.py` mixes these
methods into it. Nothing here runs on its own.
"""

import logging
from assistant.control.models import (
    Approval,
    ApprovalStatus,
    EventType,
    Permission,
    PermissionStatus,
    RiskLevel,
    TaskStatus,
    now,
)
from assistant.control.capabilities import describe, risk_for
from assistant.control.plane_limits import DEFAULT_PERMISSION_SECONDS


class AccessMethods:
    """Access: what may run, for how long, and what waits for a yes."""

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
