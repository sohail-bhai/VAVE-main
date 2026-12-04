"""HTTP and WebSocket boundary for the VAVE control plane.

This is the seam between the VAVE core and any client: the desktop app on
Windows, macOS or Linux, and the mobile interface. Clients hold no logic of
their own - they read state here and post user decisions back, so every client
sees the same tasks, approvals and activity.

Run it with:

    python -m assistant.api                 # localhost only
    python -m assistant.api --host 0.0.0.0  # reachable from a phone

Binding to 0.0.0.0 exposes control of this computer to the local network, so it
is opt-in and warns on startup. Remote clients must pair first and then carry a
device token; see `assistant/api/auth.py`.
"""

import argparse
import asyncio
from contextlib import asynccontextmanager
import copy
import json
import logging
import re
from pathlib import Path
import threading
import time
import uuid
from typing import Optional

from fastapi import (
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from assistant.api.auth import (
    ApiSecurity,
    PairingError,
    RateLimited,
    bearer_token,
)
from assistant.api.errors import error_body, install_error_handlers
from assistant.control.capabilities import catalog
from assistant.control.models import EventType
from assistant.control.notifier import Notifier, TelegramChannel
from assistant.web_push import WebPushChannel
from assistant.config import get_setting
from assistant.control.executor import get_executor
from assistant.control.service import get_control_plane

logger = logging.getLogger(__name__)

API_VERSION = "1"


# -- request bodies ---------------------------------------------------------

class PlannedStep(BaseModel):
    label: str = Field(..., min_length=1, description="What VAVE will do.")
    depends_on: list[int] = Field(default_factory=list,
                                  description="Positions that must finish first.")
    agent_id: str = Field("", description="Which agent should do it.")
    capability: str = Field("", description="Access this step needs.")
    fallback_label: str = Field("", description="Optional fallback step if primary fails cleanly.")
    fallback_capability: str = Field("", description="Capability needed by the fallback step.")


class CreateTaskRequest(BaseModel):
    goal: str = Field(..., min_length=1, description="What the user asked for.")
    steps: list[str] = Field(default_factory=list,
                             description="Observable steps, run in order.")
    plan: list[PlannedStep] = Field(
        default_factory=list,
        description="Steps as a graph. Steps with no dependencies run together.")
    capability: str = Field("", description="Capability needed, e.g. 'research'.")
    run: bool = Field(False,
                      description="Start working the steps immediately.")
    autoplan: bool = Field(False,
                           description="Let VAVE break the goal into steps.")


from assistant.api.routes_agents import (  # noqa: E402, F401
    DeviceHeartbeatRequest,
    GrantRequest,
    HeartbeatRequest,
    KillAgentRequest,
    RegisterDeviceRequest,
    RegisterHelperRequest,
    ResolveApprovalRequest,
    SecretGrantRequest,
    SecretRedeemRequest,
    SecretRequest,
)
from assistant.api.routes_files import MoveFileRequest, NewFolderRequest  # noqa: E402, F401
from assistant.api.routes_workspace import (  # noqa: E402, F401
    CalendarEventRequest,
    DraftEmailRequest,
    DriveUploadRequest,
    HomeControlRequest,
    NewDeckRequest,
    NewDocRequest,
    SendEmailRequest,
)
class StepUpdateRequest(BaseModel):
    position: int
    detail: str = ""
    failed: bool = False


class CapabilityRequest(BaseModel):
    capability: str = Field(..., min_length=1,
                            description="Namespaced capability, e.g. 'google.gmail.read'.")
    agent_id: str = Field("", description="Which agent is asking.")
    task_id: str = Field("", description="The task this belongs to.")
    resource: str = Field("", description="What it applies to, if narrower than the capability.")
    seconds: int = Field(1800, gt=0, le=24 * 3600)
    reason: str = Field("", description="Why this is needed, shown to the user.")


class PolicyRuleRequest(BaseModel):
    capability: str = Field(..., min_length=1,
                            description="Capability or pattern, e.g. 'google.*'.")
    decision: str = Field(..., description="allow, require_approval or deny.")
    agent_id: str = ""
    task_id: str = ""
    resource: str = ""
    reason: str = ""


class DelegateRequest(BaseModel):
    label: str = Field(..., min_length=1, description="What the other agent should do.")
    capability: str = Field("", description="Capability the work needs.")
    agent_id: str = Field("", description="A specific agent, if it matters.")
    after: list[int] | None = Field(
        None, description="Positions this must wait for. Defaults to the unfinished ones.")


class PairRequest(BaseModel):
    code: str = Field(..., min_length=4, description="The pairing code shown on the computer.")
    name: str = Field("", description="What to call this device, e.g. 'Rav's phone'.")
    kind: str = Field("phone", description="phone, computer, server, tablet.")
    platform: str = Field("", description="android, ios, windows, darwin, linux.")


# Paths that must work before a client holds a token.
OPEN_PATHS = ("/", "/health", "/docs", "/redoc", "/openapi.json",
              "/api/pair", "/api/pair/code",
              # Provider webhooks (WhatsApp, Twilio) come from the internet
              # with no bearer token; they authenticate themselves below
              # (verify-token handshake / signature check) and can only ever
              # reach the shared chat router.
              "/api/webhooks/whatsapp", "/api/webhooks/sms",
              "/api/webhooks/voice", "/api/webhooks/voice/answer")


# What an agent's own credential may reach. Everything else on this API is
# the owner's, and a helper has no business there: keeping the list short is
# the point, so adding an endpoint is a deliberate decision.
def _agent_path_allowed(path: str, method: str) -> bool:
    if path in ("/", "/health", "/api/health", "/api/capabilities"):
        return method == "GET"
    if path == "/api/capabilities/request":
        return method == "POST"
    if path == "/api/tasks":
        return method == "POST"
    if path in ("/api/secrets/grants", "/api/secrets/redeem"):
        return method == "POST"
    if path.startswith("/api/agents/") and path.endswith("/heartbeat"):
        return method == "POST"
    return False


def create_app(control=None, executor=None, security=None, notifier=None):
    """Build the API.

    Accepts a control plane, an executor, a security policy and a notifier so
    tests, and any embedding app, can inject their own instead of driving the
    shared ones.
    """
    from assistant.bootstrap import bootstrap_safety
    bootstrap_safety()

    plane = control or get_control_plane()
    runner = executor or get_executor(plane=plane)
    guard = security if security is not None else ApiSecurity(plane.store)
    alerts = notifier if notifier is not None else Notifier(
        plane, channels=[TelegramChannel(), WebPushChannel()])
        # The channel is always attached so held-back notifications reach the
        # phone's /digest pull. Whether anything is ever *pushed* is decided
        # inside the channel (notify_telegram master switch + policy).

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        if get_setting("auto_resume_tasks", True):
            def _auto_resume():
                try:
                    resumed = runner.resume_interrupted()
                    if resumed:
                        logger.info(f"[API] Automatically resumed {len(resumed)} interrupted task(s).")
                except Exception as error:
                    logger.debug(f"[API] Task auto-resume skipped: {error}")

            threading.Thread(target=_auto_resume, daemon=True, name="api-task-auto-resume").start()
        yield

    app = FastAPI(
        title="VAVE Control Plane",
        version=API_VERSION,
        description="Goals, helpers, devices, permissions and activity.",
        lifespan=lifespan,
    )

    # The desktop and mobile clients are separate origins. Cross-origin reads
    # default to OFF: the served PWA and docs UI are same-origin (they need no
    # CORS at all), native apps do not do CORS, and a wildcard would let any
    # web page read loopback-trusted responses such as pairing codes.
    # Extra origins are opt-in via the api_cors_origins setting.
    _cors_origins = [o for o in (get_setting("api_cors_origins", []) or [])
                     if isinstance(o, str) and o]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.control = plane
    app.state.executor = runner
    app.state.security = guard
    app.state.notifier = alerts

    # -- stream tickets ------------------------------------------------------
    # A ticket is the narrow credential for one EventSource connection: minted
    # by an authenticated request, valid for 30 seconds, spent on first use,
    # and only accepted on the event stream.
    SSE_TICKET_TTL = 30
    _tickets = {}
    _ticket_lock = threading.Lock()

    def _mint_ticket():
        ticket = uuid.uuid4().hex
        current = time.time()
        with _ticket_lock:
            for key in [k for k, expiry in _tickets.items() if expiry <= current]:
                _tickets.pop(key, None)
            _tickets[ticket] = current + SSE_TICKET_TTL
        return ticket

    def _redeem_ticket(ticket):
        """Spend a ticket. Returns False for an unknown, used or stale one."""
        with _ticket_lock:
            expiry = _tickets.pop(str(ticket or ""), 0.0)
        return bool(expiry) and expiry > time.time()

    install_error_handlers(app)

    async def _check_signature(request):
        """``(error, agent_id)`` for a signed request; ``(None, None)`` when none.

        A signature proves which agent sent the request: it covers the
        timestamp and the body, and both are inside a replay window. It says
        who asked, never what they may do - the bearer token still decides
        that, as it always has. An unsigned request is not refused here;
        `require_agent_signature` makes signing mandatory for anything that
        names an agent.
        """
        signature = request.headers.get("x-vave-signature", "")
        agent_id = request.headers.get("x-vave-agent-id", "")
        if not signature:
            if agent_id and get_setting("require_agent_signature", False):
                return ("This server requires signed agent requests.", None)
            return None, None

        from assistant.control import agent_auth
        helper = plane.get_helper(agent_id) if agent_id else None
        metadata = getattr(helper, "metadata", None) or {}
        reference = str(metadata.get("signing_secret") or "")
        secret = reference
        if reference.startswith("secret://"):
            try:
                secret = str(plane.secrets.reveal(
                    reference[len("secret://"):], capability="*") or "")
            except Exception:
                secret = ""
        if not secret:
            return (f"There is no key on this server to verify "
                    f"'{agent_id or 'an unnamed agent'}' with.", None)

        body = await request.body()
        try:
            agent_auth.verify(secret, request.headers.get("x-vave-timestamp", ""),
                              body, signature)
        except agent_auth.AgentAuthError as error:
            return (str(error), None)
        if agent_id:
            try:
                from assistant.control.models import EventType
                plane.record(
                    f"Verified a signed request from agent {agent_id}.",
                    EventType.NOTE, agent_id=agent_id, result="verified")
            except Exception:
                logger.debug("Could not record the verified agent request",
                             exc_info=True)
        return None, agent_id

    @app.middleware("http")
    async def authenticate_and_limit(request: Request, call_next):
        """Every call names a device, and no device may flood the API."""
        path = request.url.path
        client_host = request.client.host if request.client else ""

        # Who says they are asking, proved by signature if they claim an
        # agent identity. Checked before anything else believes the request.
        signature_error, signed_agent = await _check_signature(request)
        if signature_error is not None:
            return JSONResponse(status_code=401,
                                content=error_body(401, signature_error))
        request.state.signed_agent = signed_agent

        # Pairing endpoints mint trust: a cross-origin web page must not reach
        # them even blind (CORS blocks the read, this blocks the side effect).
        if path in ("/api/pair", "/api/pair/code"):
            try:
                guard.check_same_origin(request)
            except PermissionError as error:
                return JSONResponse(status_code=403,
                                    content=error_body(403, str(error)))

        # Any other state change without a bearer token gets the same bar: a
        # loopback-trusted browser tab on evil.com must not create tasks,
        # resolve approvals, upload files or flip home devices.
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if not bearer_token(request.headers.get("authorization")):
                try:
                    guard.check_same_origin(request)
                except PermissionError as error:
                    return JSONResponse(status_code=403,
                                        content=error_body(403, str(error)))

        # EventSource cannot set headers, so the stream needs a credential in
        # the URL. A device token there reaches browser history, proxy logs and
        # Referer headers, so the browser is given a single-use ticket instead
        # (POST /api/events/ticket): 30 seconds, one connection, and useless on
        # any other path. `api_sse_query_token` keeps the old `?token=` form
        # working for a client that cannot be updated yet.
        if path == "/api/events/stream" and request.query_params.get("ticket"):
            if not _redeem_ticket(request.query_params["ticket"]):
                return JSONResponse(
                    status_code=401,
                    content=error_body(
                        401, "That stream ticket is not valid or was already "
                             "used. Ask for a new one."))
            request.state.device = None
            request.state.agent = None
            return await call_next(request)

        url_token = ""
        if (path == "/api/events/stream"
                and get_setting("api_sse_query_token", False)):
            url_token = request.query_params.get("token", "")
        token = bearer_token(request.headers.get("authorization")) or url_token
        agent = None
        if (path in OPEN_PATHS or path.startswith("/docs") or path.startswith("/static")
                or path.startswith("/m/") or path == "/m"
                or path.startswith("/handoff/")):
            # Open to everyone, but a token still names the caller: pairing a
            # second device from a phone depends on knowing who is asking.
            device = guard.device_for_token(token)
            if device is None and token:
                agent = plane.authenticate_agent(token)
        else:
            try:
                device = guard.authenticate(token, client_host)
            except PermissionError as error:
                # An unrecognized bearer token (not a known or expired device)
                # may be a helper agent's scoped credential.
                if token and guard.device_for_token(token) is None:
                    agent = plane.authenticate_agent(token)
                if agent is None:
                    return JSONResponse(status_code=401,
                                        content=error_body(401, str(error)))
                device = None

        # An agent's own credential names that agent, and reaches only the
        # endpoints a helper has business calling: the capability catalog, its
        # own heartbeat, and asking for a capability. Everything else is the
        # owner's, and stays behind a device token.
        if agent is not None and not _agent_path_allowed(path, request.method):
            return JSONResponse(
                status_code=403,
                content=error_body(
                    403, "An agent token reaches agent endpoints only."))

        try:
            caller = (device.id if device is not None
                      else agent["agent_id"] if agent else client_host or "local")
            guard.check_rate(caller)
        except RateLimited as error:
            return JSONResponse(
                status_code=429,
                content=error_body(429, "Too many requests. Slow down."),
                headers={"Retry-After": str(error.retry_after)})

        request.state.device = device
        request.state.agent = agent
        return await call_next(request)

    # -- health and status -------------------------------------------------

    @app.get("/", tags=["system"])
    def root():
        """Point a browser at something useful instead of a bare 404."""
        return {
            "name": "VAVE Control Plane",
            "version": API_VERSION,
            "documentation": "/docs",
            "endpoints": {
                "status": "/api/status",
                "tasks": "/api/tasks",
                "devices": "/api/devices",
                "helpers": "/api/helpers",
                "approvals": "/api/approvals",
                "permissions": "/api/permissions",
                "activity": "/api/activity",
                "live_activity": "/ws/activity",
            },
        }

    @app.get("/health", tags=["system"])
    def health():
        return {"ok": True, "version": API_VERSION}

    @app.get("/api/health", tags=["system"])
    def health_detail():
        """Aggregated read-only health checks for monitoring and the PWA."""
        try:
            from assistant.reliability.diagnostics import run_checks
            checks = run_checks()
            return {
                "ok": all(c.get("status") != "fail" for c in checks),
                "version": API_VERSION,
                "checks": checks,
            }
        except Exception as error:
            return {"ok": False, "version": API_VERSION,
                    "error": str(error), "checks": []}

    @app.get("/api/status", tags=["system"])
    def status():
        return plane.status()

    # -- pairing -----------------------------------------------------------

    @app.post("/api/pair/code", tags=["security"])
    def pairing_code(request: Request):
        """Mint a short-lived code for a new device to claim.

        Only this computer, or an already paired device, may do this - it is
        the step that decides who gets to control the machine.
        """
        if not guard.may_pair(getattr(request.state, "device", None),
                              request.client.host if request.client else ""):
            raise HTTPException(status_code=403,
                                detail="Ask for a pairing code on the computer itself.")
        return guard.issue_pairing_code()

    @app.post("/api/pair", status_code=201, tags=["security"])
    def pair_device(request: PairRequest):
        """Trade a pairing code for a device token. The token is shown once."""
        try:
            device, token = guard.pair(request.code, request.name,
                                       kind=request.kind, platform=request.platform)
        except PairingError as error:
            raise HTTPException(status_code=403, detail=str(error))

        plane.record(f"Paired a new device: {device.name}.")
        return {"device": device.to_dict(), "token": token,
                "expires_at": device.token_expires_at,
                "note": "Store this token now. It is not shown again."}

    @app.post("/api/auth/rotate", tags=["security"])
    def rotate_token(request: Request):
        """Rotate the token for an active device before it expires."""
        token = bearer_token(request.headers.get("authorization", ""))
        if not token:
            raise HTTPException(status_code=401, detail="Bearer token required for rotation.")
        client_ip = request.client.host if request.client else ""
        try:
            device, new_token = guard.rotate(token, reason="api_request", ip_address=client_ip)
        except PermissionError as error:
            raise HTTPException(status_code=403, detail=str(error))

        plane.record(f"Rotated token for device: {device.name}.")
        return {
            "device": device.to_dict(),
            "token": new_token,
            "expires_at": device.token_expires_at,
            "note": "Store this new token now. The old token is invalidated."
        }

    @app.get("/api/auth/audit/rotations", tags=["security"])
    def list_rotation_audit(request: Request, device_id: Optional[str] = None, limit: int = 50):
        """View token rotation audit history (requires paired device or local host)."""
        token = bearer_token(request.headers.get("authorization", ""))
        client_host = request.client.host if request.client else ""
        device = guard.authenticate(token, client_host=client_host)
        effective_device_id = device_id
        if device and not guard.is_local(client_host):
            effective_device_id = device.id
        rotations = plane.store.list_token_rotations(device_id=effective_device_id, limit=limit)
        return {"rotations": rotations, "count": len(rotations)}

    @app.delete("/api/devices/{device_id}/token", tags=["security"])
    def unpair_device(device_id: str):
        """Revoke one device's access without touching any other device."""
        device = guard.unpair(device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="No such device.")
        plane.record(f"Revoked access for {device.name}.")
        return device.to_dict()

    # -- tasks -------------------------------------------------------------

    # -- channel webhooks (opt-in; assistant/channels/) --------------------

    def _check_twilio_signature(request, form):
        """Refuse a forged Twilio webhook when an auth token is configured."""
        auth = get_setting("twilio_auth_token", "")
        if not auth or str(auth).startswith("secret://"):
            from assistant.control.secrets import resolve_setting
            auth = resolve_setting(auth)
        if not auth or str(auth).startswith("secret://"):
            return
        from assistant.channels import sms_twilio
        signature = request.headers.get("x-twilio-signature", "")
        if not sms_twilio.validate_signature(auth, str(request.url),
                                            form, signature):
            raise HTTPException(status_code=403, detail="Bad signature.")

    @app.post("/api/webhooks/voice", tags=["channels"])
    async def voice_incoming(request: Request):
        """An incoming Twilio call: answer with one question and listen."""
        from assistant.channels import voice_twilio
        if not voice_twilio.enabled():
            raise HTTPException(status_code=403, detail="Voice calls are off.")
        form = dict((await request.form()).items())
        _check_twilio_signature(request, form)
        return Response(content=voice_twilio.gather_twiml(),
                        media_type="application/xml")

    @app.post("/api/webhooks/voice/answer", tags=["channels"])
    async def voice_answer(request: Request):
        """The spoken instruction: through the router, spoken back."""
        from assistant.channels import voice_twilio
        if not voice_twilio.enabled():
            raise HTTPException(status_code=403, detail="Voice calls are off.")
        form = dict((await request.form()).items())
        _check_twilio_signature(request, form)
        reply = voice_twilio.handle_speech(form.get("From", ""),
                                          form.get("SpeechResult", ""))
        return Response(content=voice_twilio.answer_twiml(reply),
                        media_type="application/xml")

    @app.get("/api/webhooks/whatsapp", tags=["channels"])
    def whatsapp_verify(request: Request):
        """Meta's subscribe handshake: the challenge only comes back on a
        matching verify token. Query params carry hub.mode/hub.challenge."""
        from assistant.channels import whatsapp
        challenge = whatsapp.check_verify_token(
            request.query_params.get("hub.mode", ""),
            request.query_params.get("hub.verify_token", ""),
            request.query_params.get("hub.challenge", ""))
        if challenge is None:
            raise HTTPException(
                status_code=403, detail="Verify token mismatch.")
        return Response(content=challenge, media_type="text/plain")

    @app.post("/api/webhooks/whatsapp", tags=["channels"])
    async def whatsapp_inbound(request: Request):
        """One inbound WhatsApp message -> the shared chat router -> a reply."""
        from assistant.channels import route_text, whatsapp
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Expected JSON.")
        for sender, text in whatsapp.parse_inbound(payload):
            reply = route_text("whatsapp", sender, text)
            if reply:
                whatsapp.send(sender, reply)
        return {"ok": True}

    @app.post("/api/webhooks/sms", tags=["channels"])
    async def sms_inbound(request: Request):
        """One inbound Twilio SMS -> the shared chat router -> a TwiML reply.

        When an auth token is configured, posts whose X-Twilio-Signature
        does not verify are refused. The signature is computed over the URL
        Twilio was given, so a proxy must preserve it.
        """
        from html import escape
        from assistant.channels import route_text, sms_twilio
        form = dict((await request.form()).items())
        _check_twilio_signature(request, form)
        reply = ""
        for sender, text in sms_twilio.parse_inbound(form):
            reply = route_text("sms", sender, text) or reply
        if reply:
            xml = (f'<?xml version="1.0" encoding="UTF-8"?>'
                   f"<Response><Message>{escape(reply)}</Message></Response>")
        else:
            xml = '<?xml version="1.0" encoding="UTF-8"?><Response/>'
        return Response(content=xml, media_type="application/xml")

    # -- web push (opt-in; assistant/web_push.py) ---------------------------

    @app.get("/api/push/vapid-public-key", tags=["push"])
    def push_public_key():
        """The public VAPID key, or empty when push is not set up."""
        from assistant import web_push
        return {"publicKey": web_push.vapid_public_key()}

    @app.post("/api/push/subscribe", tags=["push"])
    async def push_subscribe(request: Request):
        """Store one browser push subscription. Authenticated like all API."""
        from assistant import web_push
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Expected JSON.")
        if not isinstance(payload, dict) or not payload.get("endpoint"):
            raise HTTPException(status_code=400, detail="No endpoint.")
        try:
            count = web_push.subscribe(payload)
        except ValueError as error:
            # The server is the one making the request, so the endpoint is
            # refused here rather than at the first notification.
            raise HTTPException(status_code=400, detail=str(error))
        return {"ok": True, "subscriptions": count}

    @app.post("/api/push/unsubscribe", tags=["push"])
    async def push_unsubscribe(request: Request):
        from assistant import web_push
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Expected JSON.")
        removed = web_push.unsubscribe(str((payload or {}).get("endpoint", "")))
        return {"ok": bool(removed)}

    @app.get("/api/tasks", tags=["tasks"])
    def list_tasks(limit: int = 50, active_only: bool = False):
        return [task.to_dict()
                for task in plane.list_tasks(limit=limit, active_only=active_only)]

    @app.post("/api/tasks", status_code=201, tags=["tasks"])
    def create_task(body: CreateTaskRequest, request: Request):
        steps = [step.model_dump() for step in body.plan] or body.steps
        if not steps and body.autoplan:
            steps = runner.planner.plan(body.goal)

        try:
            caller = getattr(getattr(request, "state", None), "device", None)
            authenticated_agent = getattr(getattr(request, "state", None), "agent", None)
            if authenticated_agent is not None:
                from assistant.control.models import matches_pattern

                agent_caps = list(authenticated_agent.get("capabilities") or [])
                requested_caps = []
                if body.capability.strip():
                    requested_caps.append(body.capability.strip())
                for step in steps or []:
                    if isinstance(step, dict):
                        for key in ("capability", "fallback_capability"):
                            cap = str(step.get(key) or "").strip()
                            if cap:
                                requested_caps.append(cap)
                for cap in requested_caps:
                    if not any(matches_pattern(pat, cap) for pat in agent_caps):
                        raise HTTPException(
                            status_code=403,
                            detail=f"Agent credential does not authorize capability '{cap}'.",
                        )
            caller_id = (
                getattr(caller, "id", "")
                or (f"agent:{authenticated_agent['agent_id']}" if authenticated_agent else "")
            )
            task = plane.create_task(
                body.goal, steps=steps,
                capability=body.capability or None,
                device_id=caller_id)
        except RuntimeError as error:
            # Raised while an emergency stop is latched.
            raise HTTPException(status_code=409, detail=str(error))
        except ValueError as error:
            # A blank goal or a step graph that could never run: rejected
            # before anything is persisted, and answered with 422.
            raise HTTPException(status_code=422, detail=str(error))

        if body.run:
            runner.submit(task.id)

        return plane.task_detail(task.id)

    @app.get("/api/tasks/{task_id}", tags=["tasks"])
    def get_task(task_id: str):
        detail = plane.task_detail(task_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="No such task.")
        return detail

    @app.post("/api/tasks/{task_id}/run", status_code=202, tags=["tasks"])
    def run_task(task_id: str):
        """Hand the task's steps to the AI brain and work them in order.

        This returns as soon as the work starts. Progress arrives over
        /ws/activity, or by polling the task.
        """
        if plane.is_stopped:
            raise HTTPException(status_code=409,
                                detail="VAVE is stopped. Resume before starting work.")

        task = plane.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="No such task.")
        if task.status.is_terminal:
            raise HTTPException(status_code=409, detail="This task already finished.")

        runner.submit(task_id)
        return plane.task_detail(task_id)

    @app.post("/api/tasks/{task_id}/steps/start", tags=["tasks"])
    def start_step(task_id: str, request: StepUpdateRequest):
        step = plane.start_step(task_id, request.position)
        if step is None:
            raise HTTPException(status_code=404, detail="No such step.")
        return step.to_dict()

    @app.post("/api/tasks/{task_id}/steps/finish", tags=["tasks"])
    def finish_step(task_id: str, request: StepUpdateRequest):
        step = plane.finish_step(task_id, request.position,
                                 detail=request.detail, failed=request.failed)
        if step is None:
            raise HTTPException(status_code=404, detail="No such step.")
        return step.to_dict()

    @app.post("/api/tasks/{task_id}/complete", tags=["tasks"])
    def complete_task(task_id: str, summary: str = ""):
        task = plane.complete_task(task_id, summary=summary)
        if task is None:
            raise HTTPException(status_code=404, detail="No such task.")
        return plane.task_detail(task_id)

    @app.post("/api/tasks/{task_id}/cancel", tags=["tasks"])
    def cancel_task(task_id: str):
        """Stop a task. A step already running is interrupted, not waited on."""
        if plane.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="No such task.")
        runner.stop(task_id)
        return plane.task_detail(task_id)

    @app.post("/api/tasks/{task_id}/delegate", status_code=201, tags=["tasks"])
    def delegate_step(task_id: str, request: DelegateRequest):
        """Hand part of this task to another agent, under the same task."""
        if plane.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="No such task.")

        step = plane.delegate(task_id, request.label, capability=request.capability,
                              agent_id=request.agent_id, after=request.after)
        if step is None:
            raise HTTPException(
                status_code=409,
                detail="No agent is available with that capability.")
        return step.to_dict()

    @app.post("/api/tasks/resume", tags=["tasks"])
    def resume_interrupted():
        """Pick up tasks that were running when VAVE last stopped."""
        return [task.to_dict() for task in runner.resume_interrupted()]

    @app.post("/api/tasks/plan", tags=["tasks"])
    def plan_goal(request: CreateTaskRequest):
        """Break a goal into steps without committing to running them."""
        if not request.goal.strip():
            raise HTTPException(status_code=422,
                                detail="A task needs a goal.")
        return {"goal": request.goal, "steps": runner.planner.plan(request.goal)}

    # -- capabilities and policy -------------------------------------------

    @app.get("/api/capabilities", tags=["security"])
    def list_capabilities(prefix: str = ""):
        """Everything an agent may ask for, with the risk each one carries."""
        return catalog(prefix)

    @app.post("/api/capabilities/request", tags=["security"])
    def request_capability(request: CapabilityRequest, http_request: Request):
        """Ask for access. Answers granted, waiting on you, or denied.

        An agent token pins the asker: the body cannot name a different agent,
        because otherwise one helper's credential would let it act as another.
        """
        authenticated = getattr(http_request.state, "agent", None)
        agent_id = (authenticated or {}).get("agent_id") or request.agent_id
        try:
            return plane.request_capability(
                request.capability, agent_id=agent_id,
                task_id=request.task_id, resource=request.resource,
                seconds=request.seconds, reason=request.reason)
        except RuntimeError as error:
            raise HTTPException(status_code=409, detail=str(error))

    @app.get("/api/policies", tags=["security"])
    def list_policies():
        return [rule.to_dict() for rule in plane.list_policy_rules()]

    @app.post("/api/policies", status_code=201, tags=["security"])
    def add_policy(request: PolicyRuleRequest):
        try:
            rule = plane.add_policy_rule(
                request.capability, request.decision, agent_id=request.agent_id,
                task_id=request.task_id, resource=request.resource,
                reason=request.reason)
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail="Decision must be allow, require_approval or deny.")
        return rule.to_dict()

    @app.delete("/api/policies/{rule_id}", tags=["security"])
    def remove_policy(rule_id: str):
        rule = plane.remove_policy_rule(rule_id)
        if rule is None:
            raise HTTPException(status_code=404, detail="No such policy rule.")
        return rule.to_dict()


    # -- modular domain route groups -------------------------------------
    from assistant.api.routes_files import register_file_routes
    from assistant.api.routes_workspace import register_workspace_routes
    from assistant.api.routes_agents import register_agent_routes

    register_file_routes(app, plane, lambda k, d=None: get_setting(k, d))
    register_workspace_routes(app, plane)
    register_agent_routes(app, plane)

    # -- activity ----------------------------------------------------------

    @app.get("/api/activity", tags=["activity"])
    def list_activity(limit: int = 100, task_id: str = "", types: str = ""):
        """The timeline, newest first. `types` filters, comma separated."""
        wanted = [item.strip() for item in types.split(",") if item.strip()]
        for item in wanted:
            if item not in {event.value for event in EventType}:
                raise HTTPException(status_code=422,
                                    detail=f"There is no event type called '{item}'.")

        return [event.to_dict()
                for event in plane.list_events(limit=limit, task_id=task_id or None,
                                               types=wanted or None)]

    @app.get("/api/event-types", tags=["activity"])
    def list_event_types():
        """Every event a client can filter or subscribe to."""
        return sorted(event.value for event in EventType)

    @app.get("/api/notifications", tags=["activity"])
    def list_notifications(limit: int = 20, unread_only: bool = False):
        """What VAVE would have sent to your phone, newest first."""
        return alerts.recent(limit=limit, unread_only=unread_only)

    @app.post("/api/notifications/{notification_id}/read", tags=["activity"])
    def mark_notification_read(notification_id: str):
        """Mark a notification as read."""
        result = alerts.mark_read(notification_id)
        if result is None:
            raise HTTPException(status_code=404, detail="No such notification.")
        return result

    # -- command intelligence ----------------------------------------------

    @app.get("/api/commands/frequent", tags=["commands"])
    def frequent_commands(limit: int = 10):
        """Most-used command patterns, for personalization and suggestions."""
        return {"commands": plane.store.get_frequent_commands(limit=limit)}

    @app.get("/api/commands/shortcuts", tags=["commands"])
    def list_shortcuts():
        """All personal shortcuts, newest first."""
        return {"shortcuts": plane.store.list_command_shortcuts()}

    @app.post("/api/commands/shortcuts", tags=["commands"])
    def create_shortcut(body: dict):
        """Create or replace a shortcut: {"trigger": ..., "expansion": ...}."""
        trigger = str(body.get("trigger", "") or "").strip().lower()
        expansion = str(body.get("expansion", "") or "").strip()
        if not trigger or not expansion:
            raise HTTPException(status_code=400, detail="trigger and expansion are required.")
        if trigger == expansion:
            raise HTTPException(status_code=400, detail="A shortcut must expand to something different.")
        if plane.store.get_command_shortcut(expansion) is not None:
            raise HTTPException(status_code=400, detail="That expansion is itself a shortcut; chaining is not allowed.")
        if not plane.store.save_command_shortcut(trigger, expansion):
            raise HTTPException(status_code=400, detail="Could not save the shortcut.")
        return plane.store.get_command_shortcut(trigger)

    @app.delete("/api/commands/shortcuts/{trigger}", tags=["commands"])
    def delete_shortcut(trigger: str):
        """Remove one personal shortcut."""
        if not plane.store.delete_command_shortcut(trigger):
            raise HTTPException(status_code=404, detail="No such shortcut.")
        return {"deleted": trigger.lower().strip()}

    # -- emergency stop ----------------------------------------------------

    @app.post("/api/emergency-stop", tags=["security"])
    def emergency_stop():
        from assistant.safety_stop import hard_stop
        hard_stop(source="api")
        return plane.emergency_stop()

    @app.post("/api/resume", tags=["security"])
    def resume():
        from assistant.safety_stop import reset_hard_stop
        reset_hard_stop()
        return plane.resume()

    # -- live activity stream ----------------------------------------------

    @app.post("/api/events/ticket", tags=["activity"])
    def mint_stream_ticket():
        """A short-lived, single-use credential for the event stream.

        The caller must already be authenticated (the middleware decides).
        EventSource cannot set an Authorization header, so this replaces a
        device token in the URL rather than opening the stream to anyone.
        """
        return {"ticket": _mint_ticket(), "expires_in": SSE_TICKET_TTL}

    @app.get("/api/events/stream", tags=["activity"])
    async def sse_activity_stream(request: Request, limit: int = 0):
        """Stream real-time control plane activity events using Server-Sent Events (SSE).

        The middleware already proved who is asking: a bearer token, a caller
        on this machine, or a single-use stream ticket. Nothing is checked a
        second time here, so a ticket cannot be spent twice by this route.
        """
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)

        def on_event(event):
            loop.call_soon_threadsafe(_offer, event)

        def _offer(event):
            try:
                queue.put_nowait(event.to_dict())
            except asyncio.QueueFull:
                pass

        unsubscribe = plane.subscribe(on_event)

        async def event_generator():
            sent = 0
            try:
                yield f"event: connected\ndata: {json.dumps({'status': 'connected'})}\n\n"
                sent += 1
                if limit and sent >= limit:
                    return

                for item in reversed(plane.list_events(limit=5)):
                    yield f"event: activity\ndata: {json.dumps(item.to_dict())}\n\n"
                    sent += 1
                    if limit and sent >= limit:
                        return

                while True:
                    if limit and sent >= limit:
                        break
                    if await request.is_disconnected():
                        break
                    # A caller that asked for N events wants them now, not
                    # one every fifteen seconds: a keepalive counts toward the
                    # limit and the wait is short when a limit is set.
                    try:
                        data = await asyncio.wait_for(
                            queue.get(), timeout=1.0 if limit else 15.0)
                        yield f"event: activity\ndata: {json.dumps(data)}\n\n"
                        sent += 1
                    except asyncio.TimeoutError:
                        yield f"event: ping\ndata: {json.dumps({'time': time.time()})}\n\n"
                        sent += 1
            except asyncio.CancelledError:
                pass
            finally:
                unsubscribe()

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.websocket("/ws/events")
    async def event_stream(websocket: WebSocket, token: str = "", types: str = "",
                           task_id: str = ""):
        """Every event as it happens, optionally filtered.

        /ws/activity carries the same events for older clients; this one adds
        filtering and the fields a client groups on.
        """
        wanted = {item.strip() for item in types.split(",") if item.strip()}
        await _stream(websocket, token,
                      keep=lambda event: ((not wanted or event.type.value in wanted)
                                          and (not task_id or event.task_id == task_id)))

    @app.websocket("/ws/notifications")
    async def notification_stream(websocket: WebSocket, token: str = ""):
        """Only what is worth interrupting a person for."""
        try:
            guard.check_websocket_origin(websocket, token)
        except PermissionError:
            await websocket.close(code=1008)
            return
        try:
            guard.authenticate(
                token or bearer_token(websocket.headers.get("authorization")),
                websocket.client.host if websocket.client else "")
        except PermissionError:
            await websocket.close(code=1008)
            return

        await websocket.accept()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)

        class SocketChannel:
            name = "websocket"

            def deliver(self, notification):
                loop.call_soon_threadsafe(_offer, notification.to_dict())

        def _offer(payload):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass        # a slow phone must not stall the control plane

        channel = alerts.add_channel(SocketChannel())
        try:
            for item in reversed(alerts.recent(limit=10)):
                await websocket.send_json(item)
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=25.0)
                    await websocket.send_json(payload)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping", "time": time.time()})
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.exception("Notification stream failed")
        finally:
            alerts.remove_channel(channel)

    @app.websocket("/ws/activity")
    async def activity_stream(websocket: WebSocket, token: str = ""):
        """Pushes activity events to a client as they happen.

        A socket carries the same authority as the REST API, so it is
        authenticated the same way - by token, or by being local.
        """
        try:
            guard.check_websocket_origin(websocket, token)
        except PermissionError:
            await websocket.close(code=1008)
            return
        try:
            guard.authenticate(
                token or bearer_token(websocket.headers.get("authorization")),
                websocket.client.host if websocket.client else "")
        except PermissionError:
            await websocket.close(code=1008)
            return

        await websocket.accept()

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)

        def on_event(event):
            # Called from worker threads, so hop back onto the event loop.
            loop.call_soon_threadsafe(_offer, event)

        def _offer(event):
            try:
                queue.put_nowait(event.to_dict())
            except asyncio.QueueFull:
                pass  # A slow client must not stall the control plane.

        unsubscribe = plane.subscribe(on_event)

        try:
            # Send recent history first so a client opens with context.
            for event in reversed(plane.list_events(limit=25)):
                await websocket.send_json(event.to_dict())

            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=25.0)
                    await websocket.send_json(payload)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping", "time": time.time()})
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.exception("Activity stream failed")
        finally:
            unsubscribe()

    async def _stream(websocket, token, keep):
        """Shared plumbing for the event sockets."""
        try:
            guard.check_websocket_origin(websocket, token)
        except PermissionError:
            await websocket.close(code=1008)
            return
        try:
            guard.authenticate(
                token or bearer_token(websocket.headers.get("authorization")),
                websocket.client.host if websocket.client else "")
        except PermissionError:
            await websocket.close(code=1008)
            return

        await websocket.accept()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)

        def on_event(event):
            if keep(event):
                loop.call_soon_threadsafe(_offer, event.to_dict())

        def _offer(payload):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

        unsubscribe = plane.subscribe(on_event)
        try:
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=25.0)
                    await websocket.send_json(payload)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping", "time": time.time()})
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.exception("Event stream failed")
        finally:
            unsubscribe()

    # -- mobile PWA client ---------------------------------------------------
    # Mounted last so /m never shadows an API route. The pages are public;
    # every data call from the JS carries the device token itself.
    # Only mobile/pwa is served: the sibling Expo project in mobile/ is
    # source code, not web content.
    mobile_dir = Path(__file__).resolve().parent.parent.parent / "mobile" / "pwa"
    if mobile_dir.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount("/m", StaticFiles(directory=str(mobile_dir), html=True), name="mobile")

    return app


def local_addresses():
    """The addresses a phone or another computer could use to reach this one.

    A machine has several and only some of them are useful, so this returns
    what someone could actually type rather than the whole interface list.
    """
    import socket

    found = []
    try:
        # Nothing is sent; this only asks the routing table which address this
        # machine would use to reach the outside, which is the one on the LAN.
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))
        found.append(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if not address.startswith("127.") and address not in found:
                found.append(address)
    except OSError:
        pass

    return found


def request_pairing_code(port):
    """Ask the running API for a code, and print it for someone to type in.

    The codes live in the running process, so this has to go through it. The
    request comes from this machine, which is what the server trusts.
    """
    import requests

    try:
        response = requests.post(f"http://127.0.0.1:{port}/api/pair/code", timeout=5)
        response.raise_for_status()
    except requests.RequestException as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        if status == 404:
            print(
                f"Something is listening on port {port}, but it is not the current "
                "VAVE pairing API.\n"
                "Stop that process, then start this server again:\n\n"
                f"    python main.py --server --host 0.0.0.0 --port {port}"
            )
            return 1
        print(f"Could not reach VAVE on port {port}. Is it running?  ({error})")
        return 1

    body = response.json()
    minutes = body.get("expires_in", 600) // 60
    print()
    print("  Enter this code on your phone:")
    print(f"\n      {body['code']}\n")
    print(f"  It stops working in {minutes} minutes.")
    print()
    return 0


def _print_welcome(host, port, scheme="http"):
    """Tell the user what to type on the phone, since only they can see this."""
    print()
    print("  VAVE is listening.")
    print()
    if host in ("127.0.0.1", "localhost"):
        print(f"  This computer only:      {scheme}://127.0.0.1:{port}")
        print("  To let a phone connect, start it with --host 0.0.0.0")
    else:
        for address in local_addresses() or [host]:
            print(f"  Enter on your phone:     {scheme}://{address}:{port}")
    print(f"  To connect a phone:      python -m assistant.api --pair --port {port}")
    print()


def _port_available(host, port):
    """Return False when another process already owns this bind address."""
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind((host, port))
        return True
    except PermissionError:
        return True
    except OSError:
        return False
    finally:
        probe.close()


_TOKEN_IN_URL = re.compile(r"token=[^&\s\"']+")


class RedactTokenFilter(logging.Filter):
    """Blank ?token= values in access-log lines.

    EventSource cannot send headers, so the event stream takes the device token
    in its URL, and uvicorn's access log prints that URL. Redacting here keeps
    the bearer out of stdout and any log file that captures it.
    """

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(
                _TOKEN_IN_URL.sub("token=REDACTED", a) if isinstance(a, str) else a
                for a in record.args)
        return True


def access_log_config():
    """uvicorn's own logging config, plus the token redaction on its access log."""
    from uvicorn.config import LOGGING_CONFIG
    config = copy.deepcopy(LOGGING_CONFIG)
    config["filters"] = {"redact_token": {"()": RedactTokenFilter}}
    config["loggers"]["uvicorn.access"]["filters"] = ["redact_token"]
    return config


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the VAVE control plane API.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address. Use 0.0.0.0 to allow phone access.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--pair", action="store_true",
                        help="Show a code for a new phone, then exit. "
                             "VAVE must already be running.")
    parser.add_argument("--tls", action="store_true",
                        help="Enable self-signed local HTTPS (or use api_tls_enabled).")
    args = parser.parse_args(argv)

    if args.pair:
        return request_pairing_code(args.port)

    import uvicorn

    from assistant import instance_guard
    from assistant.bootstrap import warm_start

    with instance_guard.startup_lease("server") as lease:
        if not lease.acquired:
            print(f"An API server is already running ({lease.holder}).")
            return 1

        if args.host not in ("127.0.0.1", "localhost"):
            logger.warning(
                "Listening on %s. Anything on your network can control this computer. "
                "Only do this on a network you trust.", args.host)

        if not _port_available(args.host, args.port):
            print(
                f"Port {args.port} is already in use. Stop the existing process or choose "
                f"another port:\n\n"
                f"    python main.py --server --host {args.host} --port {args.port + 1}"
            )
            return 1

        use_tls = bool(args.tls or get_setting("api_tls_enabled", False))
        ssl_kwargs = {}
        if use_tls:
            from assistant.api.tls import ensure_local_tls_cert
            cert_path, key_path = ensure_local_tls_cert()
            ssl_kwargs = {"ssl_certfile": str(cert_path), "ssl_keyfile": str(key_path)}

        app = create_app()
        warm_start()
        _print_welcome(args.host, args.port, scheme="https" if use_tls else "http")
        uvicorn.run(app, host=args.host, port=args.port, log_level="info",
                    log_config=access_log_config(), **ssl_kwargs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "API_VERSION",
    "CalendarEventRequest",
    "CapabilityRequest",
    "CreateTaskRequest",
    "DelegateRequest",
    "DeviceHeartbeatRequest",
    "DraftEmailRequest",
    "DriveUploadRequest",
    "GrantRequest",
    "HeartbeatRequest",
    "HomeControlRequest",
    "KillAgentRequest",
    "MoveFileRequest",
    "NewDeckRequest",
    "NewDocRequest",
    "NewFolderRequest",
    "OPEN_PATHS",
    "PairRequest",
    "PlannedStep",
    "PolicyRuleRequest",
    "RedactTokenFilter",
    "RegisterDeviceRequest",
    "RegisterHelperRequest",
    "ResolveApprovalRequest",
    "SecretGrantRequest",
    "SecretRedeemRequest",
    "SecretRequest",
    "SendEmailRequest",
    "StepUpdateRequest",
    "_agent_path_allowed",
    "access_log_config",
    "create_app",
    "get_setting",
    "main",
]
