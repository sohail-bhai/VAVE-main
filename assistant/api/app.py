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
from assistant.api.routes_events import ShutdownSignal, make_ticket_store  # noqa: E402
from assistant.control.capabilities import catalog
from assistant.control.models import EventType
from assistant.control.notifier import Notifier, NtfyChannel
from assistant.web_push import WebPushChannel
from assistant.config import get_setting
from assistant.control.executor import get_executor
from assistant.control.service import get_control_plane

logger = logging.getLogger(__name__)

API_VERSION = "1"


# -- request bodies ---------------------------------------------------------





from assistant.api.routes_tasks import (  # noqa: E402, F401
    CreateTaskRequest,
    DelegateRequest,
    PlannedStep,
    StepUpdateRequest,
)
from assistant.api.routes_policy import (  # noqa: E402, F401
    CapabilityRequest,
    PolicyRuleRequest,
)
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

    from assistant.app_watcher import AppWatchManager, get_app_watcher

    is_shared_plane = control is None
    plane = control or get_control_plane()
    runner = executor or get_executor(plane=plane)
    guard = security if security is not None else ApiSecurity(plane.store)
    alerts = notifier if notifier is not None else Notifier(
        plane, channels=[WebPushChannel(), NtfyChannel()])
    app_watcher = get_app_watcher(plane) if is_shared_plane else AppWatchManager(plane=plane)
    shutdown_signal = ShutdownSignal()
    if callable(getattr(plane, "register_cleanup", None)):
        plane.register_cleanup(shutdown_signal.signal)
        # The channels are always attached so held-back notifications reach
        # the digest the app pulls. Whether anything is ever *pushed* is
        # decided inside each channel (enable switch + notify policy).

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        resume_thread = None
        if get_setting("auto_resume_tasks", True):
            def _auto_resume():
                try:
                    recovered_wa = plane.store.recover_stale_inbound_jobs("whatsapp", force=True)
                    if recovered_wa:
                        logger.info(f"[API] Recovered {recovered_wa} interrupted WhatsApp inbound job(s).")
                except Exception as error:
                    logger.debug(f"[API] WhatsApp inbound recovery skipped: {error}")
                try:
                    resumed = runner.resume_interrupted()
                    if resumed:
                        logger.info(f"[API] Automatically resumed {len(resumed)} interrupted task(s).")
                except Exception as error:
                    logger.debug(f"[API] Task auto-resume skipped: {error}")

            resume_thread = threading.Thread(target=_auto_resume, daemon=True, name="api-task-auto-resume")
            resume_thread.start()
        try:
            yield
        finally:
            try:
                shutdown_signal.signal()
            finally:
                try:
                    if resume_thread is not None and resume_thread.is_alive():
                        resume_thread.join(timeout=2.0)
                finally:
                    try:
                        app_watcher.stop_all()
                    finally:
                        try:
                            if notifier is None:
                                alerts.close()
                        finally:
                            if executor is None and hasattr(runner, "shutdown"):
                                runner.shutdown(timeout=5.0)

    app = FastAPI(
        title="ALINA Control Plane",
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
    app.state.app_watcher = app_watcher
    app.state.shutdown_signal = shutdown_signal
    app.state.signal_shutdown = shutdown_signal.signal

    install_error_handlers(app)

    # One ticket store per app instance: minted by POST /api/events/ticket,
    # spent by the middleware below and the stream it guards. Two create_app()
    # calls get two stores, so a ticket minted on one server can never be
    # spent on another.
    mint_ticket, redeem_ticket = make_ticket_store()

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
                plane.record(
                    f"Verified a signed request from agent {agent_id}.",
                    EventType.NOTE, agent_id=agent_id, result="verified")
            except Exception:
                logger.debug("Could not record the verified agent request",
                             exc_info=True)
        return None, agent_id

    def _rate_limit_error(caller: str) -> Optional[JSONResponse]:
        try:
            guard.check_rate(caller)
        except RateLimited as error:
            return JSONResponse(
                status_code=429,
                content=error_body(429, "Too many requests. Slow down."),
                headers={"Retry-After": str(error.retry_after)})
        return None

    @app.middleware("http")
    async def authenticate_and_limit(request: Request, call_next):
        """Every call names a device, and no device may flood the API."""
        path = request.url.path
        client_host = request.client.host if request.client else ""
        host_caller = client_host or "local"

        # Who says they are asking, proved by signature if they claim an
        # agent identity. Checked before anything else believes the request.
        signature_error, signed_agent = await _check_signature(request)
        if signature_error is not None:
            limited = _rate_limit_error(host_caller)
            if limited is not None:
                return limited
            return JSONResponse(status_code=401,
                                content=error_body(401, signature_error))
        request.state.signed_agent = signed_agent

        # Pairing endpoints mint trust: a cross-origin web page must not reach
        # them even blind (CORS blocks the read, this blocks the side effect).
        if path in ("/api/pair", "/api/pair/code"):
            try:
                guard.check_same_origin(request)
            except PermissionError as error:
                limited = _rate_limit_error(host_caller)
                if limited is not None:
                    return limited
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
                    limited = _rate_limit_error(host_caller)
                    if limited is not None:
                        return limited
                    return JSONResponse(status_code=403,
                                        content=error_body(403, str(error)))

        # EventSource cannot set headers, so the stream needs a credential in
        # the URL. A device token there reaches browser history, proxy logs and
        # Referer headers, so the browser is given a single-use ticket instead
        # (POST /api/events/ticket): 30 seconds, one connection, and useless on
        # any other path. `api_sse_query_token` keeps the old `?token=` form
        # working for a client that cannot be updated yet. Rate-limit before
        # ticket redemption so brute-force or connection floods are capped.
        if path == "/api/events/stream" and request.query_params.get("ticket"):
            limited = _rate_limit_error(host_caller)
            if limited is not None:
                return limited
            if not redeem_ticket(request.query_params["ticket"]):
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
        # API docs expose the full route and schema surface. Keep them
        # reachable from trusted loopback callers when api_docs_enabled is
        # true (the default), require a device token from non-loopback
        # callers, and allow disabling them entirely (DEF-17).
        is_docs_path = (path in ("/docs", "/redoc", "/openapi.json")
                        or path.startswith("/docs/"))
        if is_docs_path:
            if not get_setting("api_docs_enabled", True):
                return JSONResponse(
                    status_code=404,
                    content=error_body(404, "API documentation is disabled."))
            if (guard.require_auth
                    and not (guard.trust_local and guard.is_local(client_host))):
                try:
                    device = guard.authenticate(token, client_host)
                except PermissionError as error:
                    limited = _rate_limit_error(host_caller)
                    if limited is not None:
                        return limited
                    return JSONResponse(status_code=401,
                                        content=error_body(401, str(error)))
                if device is None:
                    limited = _rate_limit_error(host_caller)
                    if limited is not None:
                        return limited
                    return JSONResponse(
                        status_code=401,
                        content=error_body(
                            401, "API documentation requires authentication "
                                 "from non-loopback callers."))
                agent = None
            else:
                device = guard.device_for_token(token)
        elif (path in OPEN_PATHS or path.startswith("/static")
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
                    limited = _rate_limit_error(host_caller)
                    if limited is not None:
                        return limited
                    return JSONResponse(status_code=401,
                                        content=error_body(401, str(error)))
                device = None

        # An agent's own credential names that agent, and reaches only the
        # endpoints a helper has business calling: the capability catalog, its
        # own heartbeat, and asking for a capability. Everything else is the
        # owner's, and stays behind a device token.
        if agent is not None and not _agent_path_allowed(path, request.method):
            limited = _rate_limit_error(agent["agent_id"])
            if limited is not None:
                return limited
            return JSONResponse(
                status_code=403,
                content=error_body(
                    403, "An agent token reaches agent endpoints only."))

        caller = (device.id if device is not None
                  else agent["agent_id"] if agent else host_caller)
        limited = _rate_limit_error(caller)
        if limited is not None:
            return limited

        request.state.device = device
        request.state.agent = agent
        return await call_next(request)

    # -- health and status -------------------------------------------------

    @app.get("/", tags=["system"])
    def root():
        """Point a browser at something useful instead of a bare 404."""
        return {
            "name": "ALINA Control Plane",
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
            # The cheap, read-only probes: a monitoring poll must not start a
            # microphone probe or wait on a model. (This used to import
            # `run_checks` from diagnostics - a name that has never existed
            # there - and the except below turned the ImportError into a
            # permanent "ok: False" that no test ever saw.)
            from assistant.reliability.diagnostics import run_runtime_diagnostics
            checks = run_runtime_diagnostics().to_dict()["checks"]
            return {
                "ok": all(c.get("status") != "failed" for c in checks),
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

    async def _twilio_form(request):
        items = list((await request.form()).multi_items())
        if len(items) != len({key for key, _ in items}):
            raise HTTPException(status_code=400, detail="Duplicate form parameters.")
        return dict(items)

    def _check_twilio_signature(request, form):
        """Verify a Twilio webhook. Fail closed (Phase 2G L7): without a
        resolvable auth token the inbound route is disabled, never open."""
        auth = get_setting("twilio_auth_token", "")
        auth = plane.secrets.resolve_setting(auth, capability="channels.sms.verify")
        if not auth or str(auth).startswith("secret://"):
            raise HTTPException(
                status_code=503,
                detail="Inbound channel is not configured (no Twilio auth token).")
        from assistant.channels import sms_twilio
        signature = request.headers.get("x-twilio-signature", "")
        if not sms_twilio.validate_signature(auth, str(request.url),
                                            form, signature):
            raise HTTPException(status_code=403, detail="Bad signature.")

    def _check_whatsapp_signature(request, raw_body):
        """Verify Meta's X-Hub-Signature-256 over the raw body (Phase 2G L7).

        Fail closed: no resolvable app secret means inbound WhatsApp is
        disabled. The GET verify-token handshake is separate and never
        authenticates a POST.
        """
        import hashlib
        import hmac as _hmac
        secret = get_setting("whatsapp_app_secret", "")
        secret = plane.secrets.resolve_setting(secret, capability="channels.whatsapp.verify")
        if not secret or str(secret).startswith("secret://"):
            raise HTTPException(
                status_code=503,
                detail="Inbound WhatsApp is not configured (no app secret).")
        expected = "sha256=" + _hmac.new(
            str(secret).encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        supplied = request.headers.get("x-hub-signature-256", "")
        if not _hmac.compare_digest(expected, supplied):
            raise HTTPException(status_code=403, detail="Bad signature.")

    @app.post("/api/webhooks/voice", tags=["channels"])
    async def voice_incoming(request: Request):
        """An incoming Twilio call: answer with one question and listen."""
        from assistant.channels import voice_twilio
        if not voice_twilio.enabled():
            raise HTTPException(status_code=403, detail="Voice calls are off.")
        form = await _twilio_form(request)
        _check_twilio_signature(request, form)
        return Response(content=voice_twilio.gather_twiml(),
                        media_type="application/xml")

    @app.post("/api/webhooks/voice/answer", tags=["channels"])
    async def voice_answer(request: Request):
        """The spoken instruction: through the router, spoken back."""
        from assistant.channels import voice_twilio
        if not voice_twilio.enabled():
            raise HTTPException(status_code=403, detail="Voice calls are off.")
        form = await _twilio_form(request)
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
        """One inbound WhatsApp message -> durable SQLite queue -> fast 200 ack (WP-3F.3B)."""
        from assistant.channels import route_text, whatsapp
        if not get_setting("whatsapp_enabled", False):
            raise HTTPException(status_code=403, detail="WhatsApp is off.")
        raw_body = await request.body()
        _check_whatsapp_signature(request, raw_body)
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=400, detail="Expected JSON.")

        def _process_one(sender, text):
            # Let route_text() exceptions bubble so the durable job transitions
            # to retry_pending/dead_letter. Outbound send failures return
            # "outbound_failed" so route_text() side effects are NEVER re-run.
            reply = route_text("whatsapp", sender, text)
            if reply and not whatsapp.send(sender, reply):
                logger.warning("WhatsApp outbound reply failed for %s (job marked outbound_failed).", sender)
                return "outbound_failed"
            return "completed"

        queued = 0
        duplicates = 0
        dropped = 0
        for msg_id, sender, text in whatsapp.parse_inbound_events(payload):
            outcome = plane.store.enqueue_inbound_job(
                "whatsapp",
                msg_id,
                sender,
                text,
                max_queue=whatsapp.MAX_INBOUND_QUEUE,
            )
            if outcome == "queued":
                queued += 1
            elif outcome == "duplicate":
                duplicates += 1
            else:
                dropped += 1
        if queued > 0:
            whatsapp.ensure_durable_worker(plane.store, _process_one, provider="whatsapp")
        return {"ok": dropped == 0, "queued": queued, "duplicates": duplicates, "dropped": dropped}

    @app.post("/api/webhooks/sms", tags=["channels"])
    async def sms_inbound(request: Request):
        """One inbound Twilio SMS -> the shared chat router -> a TwiML reply.

        When an auth token is configured, posts whose X-Twilio-Signature
        does not verify are refused. The signature is computed over the URL
        Twilio was given, so a proxy must preserve it.
        """
        from html import escape
        from assistant.channels import route_text, sms_twilio
        if not get_setting("sms_enabled", False):
            raise HTTPException(status_code=403, detail="SMS is off.")
        form = await _twilio_form(request)
        _check_twilio_signature(request, form)
        msg_sid = str(form.get("MessageSid") or form.get("SmsMessageSid") or "").strip()
        if msg_sid and not plane.store.claim_webhook_event("sms", msg_sid):
            return Response(content='<?xml version="1.0" encoding="UTF-8"?><Response/>',
                            media_type="application/xml")
        reply = ""
        try:
            for sender, text in sms_twilio.parse_inbound(form):
                reply = route_text("sms", sender, text) or reply
        except Exception:
            if msg_sid:
                plane.store.release_webhook_event("sms", msg_sid)
            raise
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

    # -- modular domain route groups -------------------------------------
    from assistant.api.routes_files import register_file_routes
    from assistant.api.routes_workspace import register_workspace_routes
    from assistant.api.routes_tasks import register_task_routes
    from assistant.api.routes_policy import register_policy_routes
    from assistant.api.routes_activity import register_activity_routes
    from assistant.api.routes_events import register_event_routes
    from assistant.api.routes_agents import register_agent_routes
    from assistant.api.routes_system import register_system_routes

    # Registered in the order the routes were written: FastAPI matches in
    # registration order, and a wide pattern must not shadow a narrow one.
    register_task_routes(app, plane, runner)
    register_policy_routes(app, plane)
    register_file_routes(app, plane, lambda k, d=None: get_setting(k, d))
    register_workspace_routes(app, plane)
    register_agent_routes(app, plane)
    register_activity_routes(app, plane, alerts)
    register_system_routes(app, plane, get_setting_fn=get_setting, local_addresses_fn=local_addresses, app_watcher=app_watcher)
    register_event_routes(app, plane, alerts, guard, mint_ticket, redeem_ticket,
                          shutdown_signal=shutdown_signal)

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
                "ALINA pairing API.\n"
                "Stop that process, then start this server again:\n\n"
                f"    python main.py --server --host 0.0.0.0 --port {port}"
            )
            return 1
        print(f"Could not reach ALINA on port {port}. Is it running?  ({error})")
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
    print("  ALINA is listening.")
    print()
    if host in ("127.0.0.1", "localhost"):
        print(f"  This computer only:      {scheme}://127.0.0.1:{port}")
        print("  To let a phone connect, start it with --host 0.0.0.0")
    else:
        for address in local_addresses() or [host]:
            print(f"  Enter on your phone:     {scheme}://{address}:{port}/m")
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
    """uvicorn's own logging config, plus token redaction and UTF-8 rotating file logs."""
    from uvicorn.config import LOGGING_CONFIG
    from assistant import paths as _paths

    log_dir = _paths.log_root()
    log_dir.mkdir(parents=True, exist_ok=True)
    remote_log = str(log_dir / "remote-host.log")

    config = copy.deepcopy(LOGGING_CONFIG)
    config["filters"] = {"redact_token": {"()": RedactTokenFilter}}
    config["formatters"]["remote_default"] = {
        "()": "uvicorn.logging.DefaultFormatter",
        "fmt": "%(asctime)s %(levelprefix)s %(message)s",
        "use_colors": False,
    }
    config["formatters"]["remote_access"] = {
        "()": "uvicorn.logging.AccessFormatter",
        "fmt": '%(asctime)s %(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
        "use_colors": False,
    }
    config["handlers"]["remote_default_file"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "formatter": "remote_default",
        "filename": remote_log,
        "maxBytes": 2_000_000,
        "backupCount": 3,
        "encoding": "utf-8",
        "delay": True,
    }
    config["handlers"]["remote_file"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "formatter": "remote_access",
        "filename": remote_log,
        "maxBytes": 2_000_000,
        "backupCount": 3,
        "encoding": "utf-8",
        "delay": True,
    }
    uvicorn_handlers = list(config["loggers"]["uvicorn"].get("handlers") or ["default"])
    if "remote_default_file" not in uvicorn_handlers:
        uvicorn_handlers.append("remote_default_file")
    config["loggers"]["uvicorn"]["handlers"] = uvicorn_handlers

    access_handlers = list(config["loggers"]["uvicorn.access"].get("handlers") or ["access"])
    if "remote_file" not in access_handlers:
        access_handlers.append("remote_file")
    config["loggers"]["uvicorn.access"]["handlers"] = access_handlers
    config["loggers"]["uvicorn.access"]["filters"] = ["redact_token"]
    return config


def main(argv=None):
    import sys
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                logger.debug("Could not reconfigure stdio stream encoding.", exc_info=True)
    parser = argparse.ArgumentParser(description="Run the ALINA control plane API.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address. Use 0.0.0.0 to allow phone access.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--pair", action="store_true",
                        help="Show a code for a new phone, then exit. "
                             "ALINA must already be running.")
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
        stop_channels = None
        stop_idle = None
        try:
            from assistant.channels import start_workers, stop_workers
            start_workers()
            stop_channels = stop_workers
        except Exception:
            logger.debug("Chat channel workers could not start", exc_info=True)
        try:
            from assistant import idle_unload
            idle_unload.start_idle_watcher()
            stop_idle = idle_unload.stop_idle_watcher
        except Exception:
            logger.debug("Idle model unloader could not start", exc_info=True)
        try:
            _print_welcome(args.host, args.port, scheme="https" if use_tls else "http")
            uvicorn.run(app, host=args.host, port=args.port, log_level="info",
                        loop="assistant.api.server:create_api_event_loop",
                        log_config=access_log_config(), **ssl_kwargs)
        finally:
            if stop_idle is not None:
                try:
                    stop_idle()
                except Exception:
                    logger.debug("Idle model unloader shutdown note", exc_info=True)
            if stop_channels is not None:
                try:
                    stop_channels()
                except Exception:
                    logger.debug("Chat channel workers shutdown note", exc_info=True)
            from assistant.bootstrap import shutdown_runtime
            shutdown_runtime()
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
