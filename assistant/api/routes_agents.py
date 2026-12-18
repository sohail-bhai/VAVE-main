"""Secrets, broker grants, device pairing/heartbeat, agents, approvals, and permissions routes."""
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field


class ResolveApprovalRequest(BaseModel):
    approved: bool

class GrantRequest(BaseModel):
    resource: str
    actions: list[str]
    task_id: str = ""
    seconds: int = Field(1800, gt=0, le=24 * 3600)


class RegisterHelperRequest(BaseModel):
    name: str
    capabilities: list[str]
    framework: str = Field("native", description="native, http, mcp, langgraph, crewai.")
    version: str = ""
    endpoint: str = Field("", description="Where a remote agent is reached.")
    metadata: dict = Field(default_factory=dict)


class HeartbeatRequest(BaseModel):
    status: str = Field("", description="idle, working or offline.")
    latency_ms: int | None = Field(None, ge=0, description="How long the last work took.")
    ok: bool | None = Field(None, description="Whether the last work succeeded.")


class KillAgentRequest(BaseModel):
    reason: str = ""


class RegisterDeviceRequest(BaseModel):
    name: str
    kind: str = "computer"
    platform: str = ""
    capabilities: list[str] = Field(default_factory=list)


class DeviceHeartbeatRequest(BaseModel):
    capabilities: list[str] | None = None


class SecretRequest(BaseModel):
    value: str = Field(
        ...,
        min_length=1,
        description="The credential. It is never returned again.",
    )
    description: str = Field("", description="What this is for.")
    allowed_capabilities: str = Field(
        "",
        description="Allowed capability patterns (e.g. 'google.*,email.*').",
    )


class SecretGrantRequest(BaseModel):
    secret_name: str = Field(..., min_length=1, description="Name of stored secret.")
    task_id: str = Field("", description="Active task ID bound to this request.")
    agent_id: str = Field("", description="Target agent ID when created by owner.")
    ttl_seconds: float = Field(60.0, ge=10.0, le=300.0)
    reason: str = Field("", description="Why the remote agent needs this secret.")


class SecretRedeemRequest(BaseModel):
    grant_id: str = Field(..., min_length=1)
    grant_secret: str = Field(..., min_length=1)
    agent_id: str = Field("", description="Who is spending the grant, when not an authenticated agent.")


class ImportConfigRequest(BaseModel):
    apply: bool = Field(
        False,
        description="Explicit local apply intent. Without it the call is a read-only preview.",
    )


def register_agent_routes(app, plane):
    """Mount secrets, devices, agents, approvals, confirmations, and permissions endpoints."""
    @app.get("/api/secrets", tags=["security"])
    def list_secrets():
        """What VAVE holds, by name. Never the values."""
        return plane.secrets.list()

    @app.put("/api/secrets/{name}", status_code=201, tags=["security"])
    def put_secret(name: str, request: SecretRequest):
        """Store or replace a credential. Use secret://<name> to refer to it."""
        try:
            return plane.secrets.put(name, request.value,
                                     description=request.description,
                                     allowed_capabilities=request.allowed_capabilities)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))

    @app.delete("/api/secrets/{name}", tags=["security"])
    def delete_secret(name: str):
        if plane.secrets.delete(name) is None:
            raise HTTPException(status_code=404, detail="No such secret.")
        return {"name": name, "deleted": True}

    @app.post("/api/secrets/import-config", tags=["security"])
    def import_config_secrets(body: ImportConfigRequest | None = None):
        """Preview legacy credentials; move them only on explicit apply intent (Phase 2G L8).

        A bare call is a read-only preview with an empty ``moved`` list. Files
        and vault rows change only when the caller sends ``{"apply": true}``.
        """
        if body is None or not body.apply:
            preview = plane.secrets.preview_config_secrets()
            return {"moved": [], "preview": preview}
        moved = plane.secrets.import_from_config()
        if moved:
            plane.record(f"Moved {len(moved)} credential"
                         f"{'s' if len(moved) != 1 else ''} into the secret store.")
        return {"moved": moved}

    @app.post("/api/secrets/grants", status_code=202, tags=["security"])
    def request_secret_grant(body: SecretGrantRequest, request: Request):
        """Request an approval-gated, single-use secret grant for an agent."""
        authenticated_agent = getattr(getattr(request, "state", None), "agent", None)
        agent_id = (authenticated_agent or {}).get("agent_id") or body.agent_id
        try:
            return plane.secret_broker.request_grant(
                agent_id=agent_id,
                secret_name=body.secret_name,
                task_id=body.task_id,
                ttl_seconds=body.ttl_seconds,
                reason=body.reason,
            )
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error))
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))

    @app.post("/api/secrets/grants/{grant_id}/approve", tags=["security"])
    def approve_secret_grant(grant_id: str):
        """Approve a pending secret grant (owner credential only)."""
        grant = plane.secret_broker.approve_grant(grant_id)
        if grant is None:
            raise HTTPException(status_code=404, detail="Pending secret grant not found.")
        return grant

    @app.post("/api/secrets/grants/{grant_id}/deny", tags=["security"])
    def deny_secret_grant(grant_id: str):
        """Deny a pending secret grant (owner credential only)."""
        grant = plane.secret_broker.deny_grant(grant_id)
        if grant is None:
            raise HTTPException(status_code=404, detail="Pending secret grant not found.")
        return grant

    @app.post("/api/secrets/redeem", tags=["security"])
    def redeem_secret_grant(body: SecretRedeemRequest, request: Request):
        """Exchange an approved single-use grant token for the secret value.

        The grant pair is the credential: it was approved for exactly this
        and it is spent on use. An authenticated agent redeems the same way
        and then the ledger records which agent did it; an agent that was
        handed the grants in a request says who it is in `agent_id`.
        """
        authenticated_agent = getattr(getattr(request, "state", None), "agent", None)
        agent_id = ((authenticated_agent or {}).get("agent_id", "")
                    or str(body.agent_id or ""))
        if not agent_id:
            raise HTTPException(
                status_code=403,
                detail="Say who is spending this grant: an authenticated "
                       "agent credential, or an agent_id in the request.",
            )
        try:
            return plane.secret_broker.redeem_grant(
                grant_id=body.grant_id,
                grant_secret=body.grant_secret,
                agent_id=agent_id,
            )
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error))

    # -- devices and helpers ----------------------------------------------

    @app.get("/api/devices", tags=["devices"])
    def list_devices():
        return [device.to_dict() for device in plane.list_devices()]

    @app.post("/api/devices", status_code=201, tags=["devices"])
    def register_device(request: RegisterDeviceRequest):
        device = plane.register_device(request.name, kind=request.kind,
                                       platform_name=request.platform,
                                       capabilities=request.capabilities)
        return device.to_dict()

    @app.post("/api/devices/{device_id}/heartbeat", tags=["devices"])
    def device_heartbeat(device_id: str, request: DeviceHeartbeatRequest):
        """A device says it is still here, and what it can do."""
        device = plane.device_heartbeat(device_id, capabilities=request.capabilities)
        if device is None:
            raise HTTPException(status_code=404, detail="No such device.")
        return device.to_dict()

    # -- agents -------------------------------------------------------------
    # /api/helpers is the older name for the same thing and still works.

    @app.get("/api/agents", tags=["agents"])
    @app.get("/api/helpers", tags=["helpers"])
    def list_agents():
        return [helper.to_dict() for helper in plane.list_helpers()]

    @app.post("/api/agents/{agent_id}/token", status_code=201,
              tags=["security"])
    def mint_agent_token(agent_id: str):
        """Give one agent its own credential. Shown once; only a hash is kept."""
        token = plane.issue_agent_token(agent_id)
        if token is None:
            raise HTTPException(status_code=404, detail="No such agent.")
        status = plane.agent_token_status(agent_id) or {}
        return {"agent_id": agent_id, "token": token,
                "expires_at": status.get("expires_at", 0.0),
                "note": "Store this where the agent runs; it is not shown again."}

    @app.get("/api/agents/{agent_id}/token", tags=["security"])
    def agent_token_status(agent_id: str):
        """What the owner can audit about a credential, without its value."""
        status = plane.agent_token_status(agent_id)
        if status is None:
            raise HTTPException(status_code=404, detail="No credential for that agent.")
        return status

    @app.delete("/api/agents/{agent_id}/token", tags=["security"])
    def revoke_agent_token(agent_id: str):
        plane.revoke_agent_tokens(agent_id)
        return {"agent_id": agent_id, "revoked": True}

    @app.post("/api/agents", status_code=201, tags=["agents"])
    @app.post("/api/helpers", status_code=201, tags=["helpers"])
    def register_agent(request: RegisterHelperRequest):
        helper = plane.register_helper(request.name, request.capabilities,
                                       framework=request.framework,
                                       version=request.version,
                                       endpoint=request.endpoint,
                                       metadata=request.metadata)
        return helper.to_dict()

    @app.get("/api/agents/health", tags=["agents"])
    def agent_health():
        """One row per agent: status, error rate and slow-end latency."""
        return plane.agent_health()

    @app.get("/api/agents/{agent_id}", tags=["agents"])
    def get_agent(agent_id: str):
        helper = plane.get_helper(agent_id)
        if helper is None:
            raise HTTPException(status_code=404, detail="No such agent.")
        return helper.to_dict()

    @app.post("/api/agents/{agent_id}/heartbeat", tags=["agents"])
    def agent_heartbeat(agent_id: str, request: HeartbeatRequest, http_request: Request):
        """An agent reports that it is alive, and how its last work went."""
        authenticated = getattr(http_request.state, "agent", None)
        if authenticated is not None and authenticated.get("agent_id") != agent_id:
            raise HTTPException(
                status_code=403,
                detail="An agent may heartbeat only itself.")
        try:
            helper = plane.heartbeat(agent_id, latency_ms=request.latency_ms,
                                     ok=request.ok, status=request.status or None)
        except ValueError:
            raise HTTPException(status_code=422,
                                detail="Status must be idle, working or offline.")
        if helper is None:
            raise HTTPException(status_code=404, detail="No such agent.")
        return helper.to_dict()

    @app.post("/api/agents/{agent_id}/enable", tags=["agents"])
    def enable_agent(agent_id: str):
        helper = plane.set_helper_enabled(agent_id, True)
        if helper is None:
            raise HTTPException(status_code=404, detail="No such agent.")
        return helper.to_dict()

    @app.post("/api/agents/{agent_id}/disable", tags=["agents"])
    def disable_agent(agent_id: str):
        """Stop giving this agent work, without forgetting what it did."""
        helper = plane.set_helper_enabled(agent_id, False)
        if helper is None:
            raise HTTPException(status_code=404, detail="No such agent.")
        return helper.to_dict()

    @app.post("/api/agents/{agent_id}/kill", tags=["security"])
    def kill_agent(agent_id: str, request: KillAgentRequest):
        """Stop an agent now: its work, its access, and any future request."""
        helper = plane.kill_helper(agent_id, reason=request.reason)
        if helper is None:
            raise HTTPException(status_code=404, detail="No such agent.")
        return helper.to_dict()

    # -- approvals ---------------------------------------------------------

    @app.get("/api/approvals", tags=["approvals"])
    def list_approvals(pending_only: bool = True):
        return [approval.to_dict()
                for approval in plane.list_approvals(pending_only=pending_only)]

    @app.post("/api/approvals/{approval_id}", tags=["approvals"])
    def resolve_approval(approval_id: str, request: ResolveApprovalRequest):
        approval = plane.resolve_approval(approval_id, request.approved)
        if approval is None:
            raise HTTPException(status_code=404,
                                detail="No such approval, or it was already decided.")
        return approval.to_dict()
 
    # -- confirmations -----------------------------------------------------

    @app.get("/api/confirmations", tags=["confirmations"])
    def list_confirmations():
        from assistant import confirm
        return {"pending_ids": confirm.list_pending()}

    @app.post("/api/confirmations/{req_id}", tags=["confirmations"])
    def resolve_confirmation(req_id: str, request: ResolveApprovalRequest):
        from assistant import confirm
        success = confirm.resolve(req_id, request.approved)
        if not success:
            raise HTTPException(status_code=404,
                                detail="No such confirmation request, or it was already decided.")
        return {"req_id": req_id, "approved": request.approved, "resolved": True}

    # -- permissions -------------------------------------------------------

    @app.get("/api/permissions", tags=["security"])
    def list_permissions(active_only: bool = True):
        return [permission.to_dict()
                for permission in plane.list_permissions(active_only=active_only)]

    @app.post("/api/permissions", status_code=201, tags=["security"])
    def grant_permission(request: GrantRequest):
        permission = plane.grant(request.resource, request.actions,
                                 task_id=request.task_id, seconds=request.seconds)
        return permission.to_dict()

    @app.delete("/api/permissions/{permission_id}", tags=["security"])
    def revoke_permission(permission_id: str):
        permission = plane.revoke(permission_id)
        if permission is None:
            raise HTTPException(status_code=404, detail="No such permission.")
        return permission.to_dict()

