"""Unified result envelope and honesty helpers for Google Workspace.

WP-3F.1 / DEF-04 contract:
Every Workspace call carries:
- ``live``: ``True`` only when Google's API was actually called.
- ``demo``: ``True`` only when explicit opt-in demo fixtures were used
  (``demo_commands_enabled=True``).
- ``status``: canonical machine status (``live``, ``demo``, ``not_configured``,
  ``needs_auth``, ``auth_expired``, ``permission_denied``, ``quota_exceeded``,
  ``timeout``, ``error``, ``partial``, ``cancelled``, ``dry_run``,
  ``unavailable``, or domain verb when live such as ``sent`` / ``drafted`` /
  ``created`` / ``appended`` / ``success``).
- ``notice``: concise human-readable explanation of mode or failure, never
  claiming live work happened when disconnected or simulated.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, Optional, Tuple

logger = logging.getLogger(__name__)

STATUS_LIVE = "live"
STATUS_DEMO = "demo"
STATUS_NEEDS_AUTH = "needs_auth"
STATUS_NOT_CONFIGURED = "not_configured"
STATUS_UNAVAILABLE = "unavailable"
STATUS_AUTH_EXPIRED = "auth_expired"
STATUS_PERMISSION_DENIED = "permission_denied"
STATUS_QUOTA_EXCEEDED = "quota_exceeded"
STATUS_TIMEOUT = "timeout"
STATUS_ERROR = "error"
STATUS_PARTIAL = "partial"
STATUS_CANCELLED = "cancelled"
STATUS_DRY_RUN = "dry_run"

_SECRET_RE = re.compile(
    r"(?i)\b(?:bearer\s+[A-Za-z0-9._\-]+|"
    r"(?:access[_ -]?token|refresh[_ -]?token|api[_ -]?key|client[_ -]?secret|authorization|password)"
    r"\s*[:=]\s*[^\s,;'\"]+)"
)


def sanitize_error_text(value: Any, limit: int = 240) -> str:
    """Redact credential-shaped substrings from API error text."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    cleaned = _SECRET_RE.sub("[redacted]", raw)
    return cleaned[:limit]


def is_demo_enabled() -> bool:
    """Strict opt-in gate for mock Google Workspace fixtures (default False)."""
    try:
        from assistant.config import get_setting

        return get_setting("demo_commands_enabled", False) is True
    except Exception:
        logger.debug("Could not read demo_commands_enabled; defaulting to False.", exc_info=True)
        return False


def is_cancelled() -> bool:
    """Return True if the active request/task has been cancelled."""
    try:
        from assistant import call_context

        return bool(call_context.is_cancelled())
    except Exception:
        return False


def classify_api_error(exc: Exception) -> Tuple[str, str]:
    """Classify a Google API exception without leaking secrets."""
    msg = sanitize_error_text(exc)
    lowered = msg.lower()
    http_status = getattr(getattr(exc, "resp", None), "status", None)
    try:
        http_code = int(http_status) if http_status is not None else None
    except (TypeError, ValueError):
        http_code = None

    if isinstance(exc, TimeoutError) or "timed out" in lowered or "timeout" in lowered:
        return STATUS_TIMEOUT, msg or "Request timed out."
    if http_code == 401 or "invalid_grant" in lowered or "unauthenticated" in lowered or "token has been expired" in lowered:
        return STATUS_AUTH_EXPIRED, msg or "Google authorization expired."
    if http_code == 403 and any(k in lowered for k in ("quota", "rate limit", "ratelimit", "userRateLimitExceeded".lower())):
        return STATUS_QUOTA_EXCEEDED, msg or "Google API quota exceeded."
    if http_code == 403 or "insufficientpermissions" in lowered or "insufficient authentication scopes" in lowered or "permission denied" in lowered:
        return STATUS_PERMISSION_DENIED, msg or "Google API permission denied."
    if http_code == 429 or "quotaexceeded" in lowered or "ratelimitexceeded" in lowered or "rate limit" in lowered:
        return STATUS_QUOTA_EXCEEDED, msg or "Google API rate limit exceeded."
    return STATUS_ERROR, msg or type(exc).__name__


def workspace_result(
    *,
    live: bool,
    demo: bool,
    status: str,
    notice: str = "",
    ok: Optional[bool] = None,
    error: str = "",
    **extra: Any,
) -> Dict[str, Any]:
    """Construct the canonical Google Workspace result dictionary."""
    out: Dict[str, Any] = {
        "live": bool(live),
        "demo": bool(demo),
        "status": str(status),
        "notice": str(notice or ""),
    }
    if ok is not None:
        out["ok"] = bool(ok)
    if error:
        out["error"] = sanitize_error_text(error)
    out.update(extra)
    return out


def disconnected_result(
    service_label: str,
    *,
    action: str = "",
    state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Honest unavailable/needs-auth response when Google is not connected."""
    from assistant.workspace import auth

    if state is None:
        try:
            state = auth.connection_state()
        except Exception as err:
            state = {"state": auth.NEEDS_AUTHORIZATION, "detail": sanitize_error_text(err)}
    raw_state = str(state.get("state") or auth.NEEDS_AUTHORIZATION)
    revoked = bool(state.get("revoked"))
    detail = str(state.get("detail") or "").strip()
    if raw_state == auth.NOT_CONFIGURED:
        status = STATUS_NOT_CONFIGURED
    elif revoked:
        status = STATUS_AUTH_EXPIRED
    else:
        status = STATUS_NEEDS_AUTH
    prefix = f"{service_label} is not connected"
    if action:
        prefix = f"{service_label} cannot {action} because Google is not connected"
    notice = f"{prefix} ({status})."
    if detail:
        notice = f"{notice} {detail}"
    return workspace_result(
        live=False,
        demo=False,
        ok=False,
        status=status,
        notice=notice,
        error=notice,
    )


def cancelled_result(service_label: str, action: str = "") -> Dict[str, Any]:
    """Honest cancelled response before issuing an outward Google call."""
    detail = f"Cancelled before {service_label} {action}." if action else f"Cancelled {service_label} operation."
    return workspace_result(
        live=False,
        demo=False,
        ok=False,
        cancelled=True,
        status=STATUS_CANCELLED,
        notice=detail,
        error=detail,
    )


def api_error_result(
    service_label: str,
    exc: Exception,
    *,
    operation: str = "",
    uncertain: bool = False,
) -> Dict[str, Any]:
    """Honest failure response for live Google API errors (never falls back to mock)."""
    status, sanitized = classify_api_error(exc)
    if uncertain or status == STATUS_TIMEOUT:
        status = STATUS_TIMEOUT
        uncertain = True
    verb = f" during {operation}" if operation else ""
    if uncertain:
        notice = f"{service_label} timed out{verb}: {sanitized}. The change may already have happened; check before retrying."
    else:
        notice = f"{service_label} error{verb} ({status}): {sanitized}"
    extra: Dict[str, Any] = {}
    if uncertain:
        extra["uncertain"] = True
        extra["timeout"] = True
    return workspace_result(
        live=True,
        demo=False,
        ok=False,
        status=status,
        notice=notice,
        error=sanitized,
        **extra,
    )


class WorkspaceList(list):
    """List subclass carrying the canonical Workspace envelope attributes.

    Preserves ``isinstance(result, list)`` compatibility for existing callers
    while never dropping ``live``, ``demo``, ``status``, ``notice``, or ``error``.
    """

    def __init__(
        self,
        items: Iterable[Any] = (),
        *,
        live: bool,
        demo: bool,
        status: str,
        notice: str = "",
        ok: bool = True,
        error: str = "",
    ):
        super().__init__(items)
        self.live = bool(live)
        self.demo = bool(demo)
        self.status = str(status)
        self.notice = str(notice or "")
        self.ok = bool(ok)
        self.error = sanitize_error_text(error)

    def to_envelope(self) -> Dict[str, Any]:
        return workspace_result(
            live=self.live,
            demo=self.demo,
            ok=self.ok,
            status=self.status,
            notice=self.notice,
            error=self.error,
            items=list(self),
        )

    def __str__(self) -> str:
        if not self.ok or (not self.live and not self.demo):
            return self.notice or f"Google Workspace unavailable ({self.status})."
        if self.demo:
            return f"{self.notice} {list.__repr__(self)}".strip()
        return list.__repr__(self)


def disconnected_list(
    service_label: str,
    *,
    action: str = "",
    state: Optional[Dict[str, Any]] = None,
) -> WorkspaceList:
    env = disconnected_result(service_label, action=action, state=state)
    return WorkspaceList(
        (),
        live=False,
        demo=False,
        ok=False,
        status=env["status"],
        notice=env["notice"],
        error=env["error"],
    )


def api_error_list(service_label: str, exc: Exception, *, operation: str = "") -> WorkspaceList:
    env = api_error_result(service_label, exc, operation=operation)
    return WorkspaceList(
        (),
        live=True,
        demo=False,
        ok=False,
        status=env["status"],
        notice=env["notice"],
        error=env["error"],
    )


def demo_list(service_label: str, items: Iterable[Any]) -> WorkspaceList:
    return WorkspaceList(
        items,
        live=False,
        demo=True,
        ok=True,
        status=STATUS_DEMO,
        notice=f"[Demo Mode] Example {service_label} data — Google is not connected.",
    )


def demo_dict(service_label: str, detail: str = "", **extra: Any) -> Dict[str, Any]:
    notice = f"[Demo Mode] {detail}" if detail else f"[Demo Mode] Example {service_label} result — Google is not connected."
    return workspace_result(
        live=False,
        demo=True,
        ok=True,
        status=STATUS_DEMO,
        notice=notice,
        **extra,
    )
