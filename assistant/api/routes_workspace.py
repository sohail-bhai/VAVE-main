"""Google Workspace and Smart Home routes with approval gating."""
import threading

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

class HomeControlRequest(BaseModel):
    entity_id: str = Field(..., min_length=1, description="The device, e.g. 'light.bedroom'.")
    action: str = Field(..., min_length=1, description="on, off, toggle, brightness, temperature.")
    value: float | None = Field(None, description="Number for brightness or temperature.")


class DraftEmailRequest(BaseModel):
    to: str = Field(..., min_length=3, description="Who it goes to.")
    subject: str = Field("", description="Subject line.")
    body: str = Field("", description="The message.")


class SendEmailRequest(DraftEmailRequest):
    """Sending is the same shape as drafting; only the consequence differs."""


class CalendarEventRequest(BaseModel):
    summary: str = Field(..., min_length=1, description="What the event is called.")
    start_time_iso: str = Field(
        "",
        description="When it starts, ISO 8601. Empty means an hour from now.",
    )
    duration_minutes: int = Field(60, gt=0, le=24 * 60)
    description: str = Field("", description="Details shown on the event.")


class NewDocRequest(BaseModel):
    title: str = Field(..., min_length=1)
    content: str = Field("", description="Text to put in the document.")


class NewDeckRequest(BaseModel):
    title: str = Field(..., min_length=1)
    slides: list = Field(
        default_factory=list,
        description="Slide titles, or {title, bullets} entries.",
    )


class DriveUploadRequest(BaseModel):
    name: str = Field(..., min_length=1, description="The file name in Drive.")
    content: str = Field("", description="The file's text content.")
    mime_type: str = Field("text/plain")


def register_workspace_routes(app, plane):
    """Mount Google Workspace and Smart Home endpoints onto `app`."""
    def _google():
        from assistant.workspace.gateway import gateway as workspace_gateway
        return workspace_gateway

    def _google_live():
        """Whether these answers come from Google or are examples."""
        return _google().is_connected()

    def _google_payload(items, **extra):
        """Every Google answer says which it is, so no screen has to guess."""
        has_env = hasattr(items, "live") and hasattr(items, "demo")
        live = bool(items.live) if has_env else _google_live()
        demo = bool(items.demo) if has_env else False
        status = str(getattr(items, "status", "live" if live else "unavailable"))
        notice = str(getattr(items, "notice", "") or "")
        body = {
            "live": live,
            "demo": demo,
            "status": status,
            "items": items,
        }
        if not live:
            if notice:
                body["notice"] = notice
            elif demo:
                body["notice"] = ("Google isn't connected yet. These are examples, "
                                  "not your data.")
            else:
                body["notice"] = "Google isn't connected yet."
        body.update(extra)
        return body

    def _dry_result(value):
        return isinstance(value, dict) and bool(value.get("dry_run"))

    def _demo_result(value):
        return isinstance(value, dict) and bool(value.get("demo")) and not bool(value.get("live"))

    def _failed_result(value):
        return isinstance(value, dict) and (value.get("ok") is False or (
            str(value.get("status") or "").lower() in (
                "not_configured", "needs_auth", "auth_expired", "permission_denied",
                "quota_exceeded", "timeout", "error", "partial", "cancelled", "unavailable",
                "account_changed", "account_identity_unavailable", "demo_isolated",
            )
        ))

    def _google_live_for(value):
        # A rehearsal or demo/error result must not claim live execution.
        if _dry_result(value):
            return False
        if isinstance(value, dict) and "live" in value:
            return bool(value["live"])
        return _google_live()

    def _fingerprint(action, arguments):
        """Bind an approval to one specific action.

        Approving "email Sam the budget" must not also authorise emailing
        someone else, so the resource carries a hash of the arguments.
        """
        import hashlib
        import json

        digest = hashlib.sha256(
            json.dumps(arguments, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        return f"google:{action}:{digest}"

    def _held_for_approval(capability, action, question, impact, arguments,
                           request):
        """Run a consequential Google action only once the user has said yes.

        Returns None when the action may go ahead - the grant is spent on the
        way out, so one approval is one action. Otherwise returns the pending
        approval for the client to show.
        """
        from assistant import guard
        if guard.dry_run_active():
            return None

        resource = _fingerprint(action, arguments)

        for permission in plane.list_permissions(active_only=True):
            if permission.resource == resource and permission.allows(capability):
                # Spend it. A second identical call needs a second approval.
                plane.revoke(permission.id, reason="Used once, as approved.")
                return None

        device = getattr(request.state, "device", None)
        approval = plane.request_approval(
            action=action, question=question, impact=impact,
            reason=f"Asked from {device.name}." if device else "",
            capability=capability, resource=resource,
            risk=plane.capability_risk(capability))
        return approval

    @app.get("/api/google/status", tags=["google"])
    def google_status():
        """Whether Google is connected, and what it can reach if it is."""
        return _google().get_status()

    @app.post("/api/google/connect", tags=["google"])
    def google_connect():
        """Start the Google sign-in. The browser opens on this computer.

        The consent screen can only be answered where the browser is, so this
        returns immediately and the status endpoint reports the outcome.
        """
        from assistant.workspace import auth as workspace_auth
        from assistant import guard

        if guard.dry_run_active():
            return {
                "state": workspace_auth.NEEDS_AUTHORIZATION,
                "detail": "DRY RUN: would open Google authorization; no browser or token changed.",
                "connected": False,
                "dry_run": True,
            }

        state = workspace_auth.connection_state()
        if state["state"] == workspace_auth.LIVE:
            return _google().get_status()
        if state["state"] == workspace_auth.NOT_CONFIGURED:
            raise HTTPException(status_code=409, detail=state["detail"])

        def _run():
            result = workspace_auth.authorize()
            plane.record(
                "Connected your Google account." if result["state"] == workspace_auth.LIVE
                else f"Google sign-in did not finish. {result['detail']}",
                metadata={"state": result["state"]})

        threading.Thread(target=_run, daemon=True, name="google-oauth").start()
        plane.record("Opened Google sign-in on this computer.")
        return {"state": workspace_auth.NEEDS_AUTHORIZATION,
                "detail": "Finish signing in to Google in the browser on your "
                          "computer, then check the status again.",
                "connected": False}

    @app.post("/api/google/disconnect", tags=["google"])
    def google_disconnect():
        """Forget this computer's Google token. The account is untouched."""
        from assistant.workspace import auth as workspace_auth
        from assistant import guard

        if guard.dry_run_active():
            has_token = workspace_auth.has_token()
            return {
                "connected": has_token,
                "state": workspace_auth.LIVE if has_token else workspace_auth.NEEDS_AUTHORIZATION,
                "detail": "DRY RUN: would disconnect Google; token remains unchanged.",
                "dry_run": True,
            }

        state = workspace_auth.disconnect()
        plane.record("Disconnected your Google account from this computer.")
        return {"connected": False, **state}

    @app.get("/api/google/drive", tags=["google"])
    def google_drive(limit: int = 20):
        """Recent files in Drive."""
        return _google_payload(_google().execute_capability(
            "google.drive.list", limit=limit))

    @app.get("/api/google/drive/search", tags=["google"])
    def google_drive_search(query: str, limit: int = 20):
        return _google_payload(_google().execute_capability(
            "google.drive.search", query=query, limit=limit))

    @app.get("/api/google/gmail", tags=["google"])
    def google_gmail(query: str = "is:unread", limit: int = 10):
        return _google_payload(_google().execute_capability(
            "google.gmail.search", query=query, max_results=limit),
            query=query)

    @app.get("/api/google/calendar", tags=["google"])
    def google_calendar(limit: int = 10):
        return _google_payload(_google().execute_capability(
            "google.calendar.read", max_results=limit))

    @app.post("/api/google/gmail/draft", status_code=201, tags=["google"])
    def google_draft_email(body: DraftEmailRequest):
        """A draft changes nothing until someone sends it, so it needs no approval."""
        try:
            result = _google().execute_capability(
                "google.gmail.draft", to=body.to, subject=body.subject, body=body.body)
            dry = _dry_result(result)
            demo = _demo_result(result)
            failed = _failed_result(result)
            verified = bool(result.get("verified")) if isinstance(result, dict) else False
            status = (
                "dry_run" if dry
                else ("demo" if demo
                      else (str(result.get("status")) if failed
                            else ("drafted" if verified else "draft_submitted")))
            )
            if dry:
                plane.record(f"Rehearsed drafting an email to {body.to}.", result="dry_run")
            elif demo:
                plane.record(f"[Demo Mode] Simulated drafting an email to {body.to}.", result="demo")
            elif failed:
                plane.record(f"Could not draft email to {body.to}: {result.get('notice') or status}", result=status)
            elif verified:
                plane.record(f"Drafted and verified email to {body.to}.", result="drafted")
            else:
                plane.record(f"Submitted draft to {body.to} (not independently verified).", result="draft_submitted")
            return {"live": _google_live_for(result), "demo": demo, "verified": verified, "status": status, "draft": result}
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

    @app.post("/api/google/gmail/send", tags=["google"])
    def google_send_email(body: SendEmailRequest, request: Request):
        """Send mail - held for approval, and the approval names the recipient."""
        arguments = {"to": body.to, "subject": body.subject, "body": body.body}
        approval = _held_for_approval(
            "google.gmail.send", "Send email",
            f"Send \"{body.subject}\" to {body.to}?",
            "The message leaves your account and cannot be unsent.",
            arguments, request)
        if approval is not None:
            return JSONResponse(status_code=202, content={
                "status": "waiting_approval",
                "approval": approval.to_dict(),
                "detail": "Approve this on your phone or the desktop app, then "
                          "send it again."})

        try:
            result = _google().execute_capability("google.gmail.send", **arguments)
            dry = _dry_result(result)
            demo = _demo_result(result)
            failed = _failed_result(result)
            verified = bool(result.get("verified")) if isinstance(result, dict) else False
            status = (
                "dry_run" if dry
                else ("demo" if demo
                      else (str(result.get("status")) if failed
                            else ("sent" if verified else "submitted")))
            )
            if dry:
                plane.record(f"Rehearsed sending an email to {body.to}.", result="dry_run")
            elif demo:
                plane.record(f"[Demo Mode] Simulated sending an email to {body.to}.", result="demo")
            elif failed:
                plane.record(f"Could not send email to {body.to}: {result.get('notice') or status}", result=status)
            elif verified:
                plane.record(f"Sent and verified email to {body.to}.", result="sent")
            else:
                plane.record(f"Submitted email to {body.to} (not independently verified).", result="submitted")
            return {"live": _google_live_for(result), "demo": demo, "verified": verified, "status": status, "message": result}
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

    @app.post("/api/google/calendar/events", tags=["google"])
    def google_create_event(body: CalendarEventRequest, request: Request):
        """Put an event on the calendar - other people may see it, so ask first."""
        arguments = {"summary": body.summary, "start_time_iso": body.start_time_iso,
                     "duration_minutes": body.duration_minutes,
                     "description": body.description}
        approval = _held_for_approval(
            "google.calendar.write", "Create calendar event",
            f"Put \"{body.summary}\" on your calendar?",
            "The event appears on your calendar and to anyone you invite.",
            arguments, request)
        if approval is not None:
            return JSONResponse(status_code=202, content={
                "status": "waiting_approval",
                "approval": approval.to_dict(),
                "detail": "Approve this, then create it again."})

        from assistant import guard
        conflicts = _google().execute_capability(
            "google.calendar.conflicts",
            start_iso=body.start_time_iso or "",
            end_iso=body.start_time_iso or "") if body.start_time_iso and not guard.dry_run_active() else []
        result = _google().execute_capability("google.calendar.write", **arguments)
        dry = _dry_result(result)
        demo = _demo_result(result)
        failed = _failed_result(result)
        status = "dry_run" if dry else ("demo" if demo else (str(result.get("status")) if failed else "created"))
        if dry:
            plane.record(f"Rehearsed adding \"{body.summary}\" to your calendar.", result="dry_run")
        elif demo:
            plane.record(f"[Demo Mode] Simulated adding \"{body.summary}\" to your calendar.", result="demo")
        elif failed:
            plane.record(f"Could not add \"{body.summary}\" to calendar: {result.get('notice') or status}", result=status)
        else:
            plane.record(f"Added \"{body.summary}\" to your calendar.", result="created")
        return {"live": _google_live_for(result), "demo": demo, "status": status, "event": result, "conflicts": conflicts}

    @app.post("/api/google/docs", status_code=201, tags=["google"])
    def google_create_doc(body: NewDocRequest):
        """A new document in your own Drive. Nothing is shared by creating it."""
        result = _google().execute_capability(
            "google.docs.create", title=body.title, content=body.content)
        dry = _dry_result(result)
        demo = _demo_result(result)
        failed = _failed_result(result)
        status = "dry_run" if dry else ("demo" if demo else (str(result.get("status")) if failed else "created"))
        if dry:
            plane.record(f"Rehearsed creating the document \"{body.title}\".", result="dry_run")
        elif demo:
            plane.record(f"[Demo Mode] Simulated creating the document \"{body.title}\".", result="demo")
        elif failed:
            plane.record(f"Could not create document \"{body.title}\": {result.get('notice') or status}", result=status)
        else:
            plane.record(f"Created the document \"{body.title}\".", result="created")
        return {"live": _google_live_for(result), "demo": demo, "status": status, "document": result}

    @app.post("/api/google/slides", status_code=201, tags=["google"])
    def google_create_slides(body: NewDeckRequest):
        """Turn an outline into a presentation."""
        result = _google().execute_capability(
            "google.slides.create", title=body.title, slides=body.slides)
        dry = _dry_result(result)
        demo = _demo_result(result)
        failed = _failed_result(result)
        status = "dry_run" if dry else ("demo" if demo else (str(result.get("status")) if failed else "created"))
        if dry:
            plane.record(f"Rehearsed creating the presentation \"{body.title}\".", result="dry_run")
        elif demo:
            plane.record(f"[Demo Mode] Simulated creating the presentation \"{body.title}\".", result="demo")
        elif failed:
            plane.record(f"Could not create presentation \"{body.title}\": {result.get('notice') or status}", result=status)
        else:
            plane.record(f"Created the presentation \"{body.title}\".", result="created")
        return {"live": _google_live_for(result), "demo": demo, "status": status, "presentation": result}

    @app.post("/api/google/drive/upload", status_code=201, tags=["google"])
    def google_upload(body: DriveUploadRequest, request: Request):
        """Put a file in Drive - held for approval, like anything that leaves."""
        arguments = {"name": body.name, "content": body.content,
                     "mime_type": body.mime_type}
        approval = _held_for_approval(
            "google.drive.write", "Upload to Drive",
            f"Upload \"{body.name}\" to your Google Drive?",
            "The file is stored in your Drive.",
            arguments, request)
        if approval is not None:
            return JSONResponse(status_code=202, content={
                "status": "waiting_approval",
                "approval": approval.to_dict(),
                "detail": "Approve this, then upload it again."})

        result = _google().execute_capability("google.drive.write", **arguments)
        dry = _dry_result(result)
        demo = _demo_result(result)
        failed = _failed_result(result)
        status = "dry_run" if dry else ("demo" if demo else (str(result.get("status")) if failed else "uploaded"))
        if dry:
            plane.record(f"Rehearsed uploading \"{body.name}\" to your Google Drive.", result="dry_run")
        elif demo:
            plane.record(f"[Demo Mode] Simulated uploading \"{body.name}\" to Google Drive.", result="demo")
        elif failed:
            plane.record(f"Could not upload \"{body.name}\" to Drive: {result.get('notice') or status}", result=status)
        else:
            plane.record(f"Uploaded \"{body.name}\" to your Google Drive.", result="uploaded")
        return {"live": _google_live_for(result), "demo": demo, "status": status, "file": result}

    @app.post("/api/google/drive/sync", tags=["google"])
    def google_drive_sync(request: Request, full_reindex: bool = False, limit: int = 50):
        """Synchronizes Google Drive documents with local semantic vector memory."""
        arguments = {"full_reindex": full_reindex, "limit": limit}
        judgement = plane.policy.evaluate("google.drive.sync")
        if judgement.needs_approval:
            approval = _held_for_approval(
                "google.drive.sync", "Sync Google Drive",
                "Synchronize your Google Drive files into local semantic index?",
                "Reads Drive documents and stores embeddings in local vector memory.",
                arguments, request)
            if approval is not None:
                return JSONResponse(status_code=202, content={
                    "status": "waiting_approval",
                    "approval": approval.to_dict(),
                    "detail": "Approve this, then trigger sync again."})
        elif judgement.denied:
            raise HTTPException(status_code=403, detail=judgement.reason)

        res = _google().execute_capability(
            "google.drive.sync", full_reindex=full_reindex, limit=limit)
        dry = _dry_result(res)
        demo = _demo_result(res)
        failed = _failed_result(res)
        status = (
            "dry_run" if dry
            else ("demo" if demo
                  else (str(res.get("status")) if failed
                        else ("metadata_only" if str(res.get("status") or "") == "metadata_only" else "success")))
        )
        if dry:
            plane.record("Rehearsed synchronizing Google Drive files.", result="dry_run")
        elif demo:
            plane.record("[Demo Mode] Simulated synchronizing Google Drive files.", result="demo")
        elif failed:
            plane.record(f"Could not synchronize Google Drive: {res.get('notice') or status}", result=status)
        elif status == "metadata_only":
            plane.record("Synchronized Google Drive metadata only (vector index unavailable).", result="metadata_only")
        else:
            plane.record("Synchronized Google Drive files into semantic index.", result="success")
        return {"live": _google_live_for(res), "demo": demo, "status": status, "sync": res}

    @app.get("/api/google/drive/semantic-search", tags=["google"])
    def google_drive_semantic_search(query: str, limit: int = 5, mime_type: str = None):
        """Natural language semantic search across indexed Google Drive files."""
        results = _google().execute_capability(
            "google.drive.semantic_search", query=query, limit=limit, mime_type=mime_type)
        return {"live": _google_live(), "query": query, "items": results}

    @app.post("/api/google/drive/export", status_code=201, tags=["google"])
    def google_drive_export(body: DriveUploadRequest, request: Request):
        """Uploads a file to Google Drive and immediately indexes it in vector memory."""
        arguments = {"name": body.name, "content": body.content, "mime_type": body.mime_type}
        approval = _held_for_approval(
            "google.drive.write", "Export to Google Drive",
            f"Export and index \"{body.name}\" to Google Drive?",
            "The file will be uploaded to Drive and indexed into local vector memory.",
            arguments, request)
        if approval is not None:
            return JSONResponse(status_code=202, content={
                "status": "waiting_approval",
                "approval": approval.to_dict(),
                "detail": "Approve this, then export it again."})

        res = _google().execute_capability("google.drive.export", **arguments)
        dry = _dry_result(res)
        demo = _demo_result(res)
        failed = _failed_result(res)
        status = (
            "dry_run" if dry
            else ("demo" if demo
                  else (str(res.get("status")) if failed
                        else ("metadata_only" if str(res.get("status") or "") == "metadata_only" else "success")))
        )
        if dry:
            plane.record(f"Rehearsed exporting \"{body.name}\" to Google Drive.", result="dry_run")
        elif demo:
            plane.record(f"[Demo Mode] Simulated exporting \"{body.name}\" to Google Drive.", result="demo")
        elif failed:
            plane.record(f"Could not export \"{body.name}\" to Google Drive: {res.get('notice') or status}", result=status)
        elif status == "metadata_only":
            plane.record(f"Uploaded \"{body.name}\" to Google Drive (metadata saved; vector index unavailable).", result="metadata_only")
        else:
            plane.record(f"Exported and indexed \"{body.name}\" to Google Drive.", result="success")
        return {"live": _google_live_for(res), "demo": demo, "status": status, "export": res}


    @app.get("/api/home/devices", tags=["home"])
    def home_devices(domain: str = ""):
        """Smart home device states, structured for clients."""
        from assistant import home as home_module
        try:
            client = home_module._client("home.read")
            states = client.get_states() or []
        except home_module.HomeAssistantError as error:
            raise HTTPException(status_code=400, detail=str(error))
        wanted = str(domain or "").strip().lower()
        devices = []
        for state in states:
            entity_id = str(state.get("entity_id", ""))
            if "." not in entity_id:
                continue
            state_domain = entity_id.split(".", 1)[0]
            if state_domain not in home_module.DEVICE_DOMAINS:
                continue
            if wanted and state_domain != wanted:
                continue
            attrs = state.get("attributes") or {}
            devices.append({
                "entity_id": entity_id,
                "state": state.get("state"),
                "friendly_name": attrs.get("friendly_name") or entity_id,
            })
        return {"live": True, "devices": devices}

    @app.post("/api/home/control", tags=["home"])
    def home_control(body: HomeControlRequest, request: Request):
        """Act on a home device - held for approval, then verified."""
        from assistant import home as home_module
        arguments = {"entity_id": body.entity_id.strip().lower(),
                     "action": body.action.strip().lower(),
                     "value": body.value}
        approval = _held_for_approval(
            "home.control", "Control home device",
            f"{arguments['action']} {arguments['entity_id']}?",
            "This moves something in your physical home.",
            arguments, request)
        if approval is not None:
            return JSONResponse(status_code=202, content={
                "status": "waiting_approval",
                "approval": approval.to_dict(),
                "detail": "Approve this, then send it again."})

        result = home_module.control_device(
            arguments["entity_id"], arguments["action"], arguments["value"])
        dry = result.startswith("DRY RUN:") if isinstance(result, str) else False
        plane.record(
            f"Rehearsed controlling home device {arguments['entity_id']}."
            if dry else f"Controlled home device {arguments['entity_id']}.",
            result="dry_run" if dry else result,
        )
        return {"live": not dry, "status": "dry_run" if dry else "done", "result": result}

