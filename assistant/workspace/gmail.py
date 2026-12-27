"""Gmail Gateway Engine.

Handles searching messages, reading/summarizing emails, drafting messages,
and sending emails with safety controls.

WP-3F.1 / DEF-04 contract:
- Live API failures NEVER fall back to example data.
- Disconnected Gmail returns explicit ``not_configured``/``needs_auth``/``auth_expired``
  unless ``demo_commands_enabled`` is explicitly ``True``.
- Demo fixtures set ``live=False, demo=True, status="demo", verified=False``
  with an explicit notice.
"""

import base64
import logging
import re
import time
import uuid
from email.mime.text import MIMEText
from typing import Any, Dict, List

from assistant.workspace.auth import get_google_service
from assistant.workspace.result import (
    STATUS_LIVE,
    WorkspaceList,
    api_error_list,
    api_error_result,
    cancelled_result,
    demo_dict,
    demo_list,
    disconnected_list,
    disconnected_result,
    is_cancelled,
    is_demo_enabled,
    workspace_result,
)

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9_+-]+(?:\.[a-zA-Z0-9_+-]+)*@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$")


def validate_email_recipient(email_address: str) -> bool:
    """Validates the syntax of an email recipient."""
    if not email_address or not isinstance(email_address, str):
        return False
    return bool(_EMAIL_RE.match(email_address.strip()))


_mock_emails: List[Dict[str, Any]] = [
    {
        "id": "msg_mock_001",
        "sender": "team@hackwave.dev",
        "subject": "Hackwave 2026: Project Submission & Demo Schedule",
        "snippet": "Welcome hackers! The final judging presentations will begin at 4 PM...",
        "body": "Welcome hackers!\n\nThe final judging presentations will begin promptly at 4 PM. Ensure your repository has a comprehensive README with architecture visuals, and all automated smoke tests pass.\n\nBest of luck,\nHackwave Organizing Team",
        "unread": True
    },
    {
        "id": "msg_mock_002",
        "sender": "alerts@cloud.google.com",
        "subject": "Google Cloud Run: Service Health Status Healthy",
        "snippet": "All services in region us-central1 are currently operating at normal latency...",
        "body": "Your Cloud Run instances have passed all automatic health probes. CPU utilization: 14%. No anomalies detected.",
        "unread": True
    },
    {
        "id": "msg_mock_003",
        "sender": "alex@collab.ai",
        "subject": "Invoice & Deliverables for Review",
        "snippet": "Attached is the invoice for project infrastructure...",
        "body": "Hi Sohail,\n\nAttached is the invoice for the cloud server tier. Payment is due on March 15. Let me know if you have any questions.\n\nCheers,\nAlex",
        "unread": False
    }
]


def search_emails(query: str = "is:unread", max_results: int = 5) -> WorkspaceList:
    """Searches Gmail messages using standard Gmail query syntax."""
    if is_cancelled():
        env = cancelled_result("Gmail", "search")
        return WorkspaceList((), live=False, demo=False, ok=False, status=env["status"], notice=env["notice"], error=env["error"])

    limit = max(1, int(max_results))
    service = get_google_service("gmail", "v1")
    if service is not None:
        try:
            results = service.users().messages().list(userId="me", q=query, maxResults=limit).execute()
            messages = results.get("messages", [])
            output = []
            for msg_meta in messages:
                if is_cancelled():
                    env = cancelled_result("Gmail", "search")
                    return WorkspaceList((), live=True, demo=False, ok=False, status=env["status"], notice=env["notice"], error=env["error"])
                msg = service.users().messages().get(userId="me", id=msg_meta["id"], format="full").execute()
                headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
                output.append({
                    "id": msg["id"],
                    "sender": headers.get("from", "Unknown"),
                    "subject": headers.get("subject", "(No Subject)"),
                    "snippet": msg.get("snippet", ""),
                    "unread": "UNREAD" in msg.get("labelIds", []),
                })
            return WorkspaceList(output, live=True, demo=False, ok=True, status=STATUS_LIVE)
        except Exception as e:
            logger.error("Gmail search error: %s", type(e).__name__)
            return api_error_list("Gmail", e, operation="search")

    if not is_demo_enabled():
        return disconnected_list("Gmail", action="search messages")

    q_lower = str(query or "").lower().strip()
    is_unread_query = "unread" in q_lower
    matches = []
    for m in _mock_emails:
        if is_unread_query and not m.get("unread"):
            continue
        if not is_unread_query and q_lower:
            if (
                q_lower not in m["subject"].lower()
                and q_lower not in m["sender"].lower()
                and q_lower not in m.get("body", "").lower()
            ):
                continue
        matches.append(dict(m, live=False, demo=True))
    return demo_list("Gmail", matches[:limit])


def read_email(message_id: str) -> Dict[str, Any]:
    """Reads full content of a message."""
    clean_id = str(message_id or "").strip()
    if not clean_id:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="Message ID is required.", error="Message ID is required.",
        )
    if is_cancelled():
        return cancelled_result("Gmail", "read")

    service = get_google_service("gmail", "v1")
    if service is not None:
        try:
            msg = service.users().messages().get(userId="me", id=clean_id, format="full").execute()
            headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
            body = ""
            payload = msg.get("payload", {})
            parts = payload.get("parts", [])
            if not parts and "body" in payload and "data" in payload["body"]:
                body = base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", errors="replace")
            else:
                for part in parts:
                    if part.get("mimeType") == "text/plain" and "data" in part.get("body", {}):
                        body += base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="replace")
                if not body:
                    for part in parts:
                        if part.get("mimeType") == "text/html" and "data" in part.get("body", {}):
                            raw_html = base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="replace")
                            body += re.sub(r"<[^>]+>", " ", raw_html).strip()
            return workspace_result(
                live=True,
                demo=False,
                ok=True,
                status=STATUS_LIVE,
                id=clean_id,
                sender=headers.get("from", ""),
                subject=headers.get("subject", ""),
                snippet=msg.get("snippet", ""),
                body=body or msg.get("snippet", ""),
            )
        except Exception as e:
            logger.error("Failed to read email %s: %s", clean_id, type(e).__name__)
            return api_error_result("Gmail", e, operation="read")

    if not is_demo_enabled():
        return disconnected_result("Gmail", action="read messages")

    for m in _mock_emails:
        if m["id"] == clean_id:
            return demo_dict("Gmail", f"Example email '{m['subject']}'.", **dict(m))
    return workspace_result(
        live=False,
        demo=True,
        ok=False,
        status="not_found",
        notice=f"[Demo Mode] Message '{clean_id}' not found in demo fixtures.",
        error=f"Message '{clean_id}' not found in demo fixtures.",
        id=clean_id,
        subject="",
        body="",
    )


def summarize_emails(limit: int = 5) -> str:
    """Retrieves recent unread emails and formats a concise executive summary."""
    emails = search_emails("is:unread", max_results=limit)
    if not emails.ok:
        return emails.notice
    if not emails:
        prefix = "[Demo Mode] " if emails.demo else ""
        return f"{prefix}You have no unread emails."

    header = (
        f"[Demo Mode] Example data only — Google is not connected.\n"
        f"You have {len(emails)} example unread email(s):\n"
        if emails.demo
        else f"You have {len(emails)} unread email(s):\n"
    )
    summary = header
    for idx, em in enumerate(emails, start=1):
        summary += f"\n{idx}. From: {em['sender']}\n   Subject: {em['subject']}\n   Summary: {em['snippet']}\n"
    return summary


def draft_email(to: str, subject: str, body: str) -> Dict[str, Any]:
    """Creates a verified draft in Gmail."""
    to_clean = (to or "").strip()
    if not validate_email_recipient(to_clean):
        raise ValueError(f"Invalid recipient email address: '{to}'")
    if is_cancelled():
        return cancelled_result("Gmail", "draft")

    service = get_google_service("gmail", "v1")
    if service is not None:
        try:
            message = MIMEText(body)
            message["to"] = to_clean
            message["subject"] = subject
            raw_msg = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
            draft = service.users().drafts().create(userId="me", body={"message": {"raw": raw_msg}}).execute()
            draft_id = draft.get("id")

            verified = False
            if draft_id:
                try:
                    verified_draft = service.users().drafts().get(userId="me", id=draft_id).execute()
                    verified = bool(verified_draft and verified_draft.get("id") == draft_id)
                except Exception as verify_err:
                    logger.warning("Could not verify draft %s: %s", draft_id, type(verify_err).__name__)

            logger.info("Created draft in Gmail (ID: %s, verified=%s)", draft_id, verified)
            notice = (
                f"Draft created in Gmail (ID: {draft_id}) and verified."
                if verified
                else f"Draft created in Gmail (ID: {draft_id}); verification could not be confirmed."
            )
            return workspace_result(
                live=True,
                demo=False,
                ok=True,
                status="drafted" if verified else "draft_submitted",
                notice=notice,
                id=draft_id,
                draft_id=draft_id,
                to=to_clean,
                subject=subject,
                body=body,
                verified=verified,
            )
        except Exception as e:
            logger.error("Failed to create draft: %s", type(e).__name__)
            return api_error_result("Gmail", e, operation="draft", uncertain=isinstance(e, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Gmail", action="draft email")

    draft_id = f"draft_{uuid.uuid4().hex[:8]}"
    logger.info("[Demo Mode] Created simulated draft (ID: %s)", draft_id)
    return demo_dict(
        "Gmail",
        f"Simulated draft (ID: {draft_id}); nothing saved in Gmail.",
        id=draft_id,
        draft_id=draft_id,
        to=to_clean,
        subject=subject,
        body=body,
        verified=False,
    )


def send_email(to: str, subject: str, body: str) -> Dict[str, Any]:
    """Sends an email via Gmail and verifies delivery confirmation."""
    to_clean = (to or "").strip()
    if not validate_email_recipient(to_clean):
        raise ValueError(f"Invalid recipient email address: '{to}'")
    if is_cancelled():
        return cancelled_result("Gmail", "send")

    service = get_google_service("gmail", "v1")
    if service is not None:
        try:
            message = MIMEText(body)
            message["to"] = to_clean
            message["subject"] = subject
            raw_msg = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
            sent = service.users().messages().send(userId="me", body={"raw": raw_msg}).execute()
            msg_id = sent.get("id")

            verified = False
            if msg_id:
                try:
                    verified_msg = service.users().messages().get(userId="me", id=msg_id, format="minimal").execute()
                    labels = verified_msg.get("labelIds", [])
                    verified = "SENT" in labels
                except Exception as verify_err:
                    logger.warning("Could not verify sent message %s: %s", msg_id, type(verify_err).__name__)

            logger.info("Sent email via Gmail (ID: %s, verified=%s)", msg_id, verified)
            notice = (
                f"Email sent and verified in Gmail (ID: {msg_id})."
                if verified
                else f"Email submitted to Gmail (ID: {msg_id}); Sent label could not be independently verified."
            )
            return workspace_result(
                live=True,
                demo=False,
                ok=True,
                status="sent" if verified else "submitted",
                notice=notice,
                id=msg_id,
                message_id=msg_id,
                to=to_clean,
                subject=subject,
                verified=verified,
                sent_at=time.time(),
            )
        except Exception as e:
            logger.error("Failed to send email: %s", type(e).__name__)
            return api_error_result("Gmail", e, operation="send", uncertain=isinstance(e, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Gmail", action="send email")

    sent_id = f"sent_{uuid.uuid4().hex[:8]}"
    logger.info("[Demo Mode] Simulated email send (ID: %s)", sent_id)
    return demo_dict(
        "Gmail",
        f"Simulated sending '{subject}' to {to_clean} (ID: {sent_id}); no email left your computer.",
        id=sent_id,
        message_id=sent_id,
        to=to_clean,
        subject=subject,
        verified=False,
        sent_at=time.time(),
    )
