"""Google Calendar Gateway Engine.

Handles retrieving schedule, creating events, detecting scheduling conflicts,
and formatting reminders.

WP-3F.1 / DEF-04 contract:
- Live API failures NEVER fall back to example data.
- Disconnected Calendar returns explicit ``not_configured``/``needs_auth``/``auth_expired``
  unless ``demo_commands_enabled`` is explicitly ``True``.
- Invalid timestamps are rejected loudly instead of silently scheduling now+1h.
"""

import datetime
import logging
import uuid
from typing import Any, Dict, List, Optional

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

_mock_events: List[Dict[str, Any]] = [
    {
        "id": "event_mock_001",
        "summary": "Hackwave Demo Presentation",
        "start": {"dateTime": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)).isoformat()},
        "end": {"dateTime": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)).isoformat()},
        "description": "Presenting VAVE Personal AI Control Plane to Judges."
    },
    {
        "id": "event_mock_002",
        "summary": "Architecture Review Sync",
        "start": {"dateTime": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1, hours=4)).isoformat()},
        "end": {"dateTime": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1, hours=5)).isoformat()},
        "description": "Reviewing Phase 2 connected infrastructure and cross-service orchestration."
    }
]


def _parse_iso(value: str) -> datetime.datetime:
    dt = datetime.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


def get_upcoming_events(max_results: int = 5) -> WorkspaceList:
    """Fetches upcoming events starting from now."""
    if is_cancelled():
        env = cancelled_result("Google Calendar", "read")
        return WorkspaceList((), live=False, demo=False, ok=False, status=env["status"], notice=env["notice"], error=env["error"])

    limit = max(1, int(max_results))
    service = get_google_service("calendar", "v3")
    if service is not None:
        try:
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            events_result = service.events().list(
                calendarId="primary",
                timeMin=now_iso,
                maxResults=limit,
                singleEvents=True,
                orderBy="startTime"
            ).execute()
            items = events_result.get("items", [])
            logger.info("Google Calendar returned %d upcoming events.", len(items))
            return WorkspaceList(items, live=True, demo=False, ok=True, status=STATUS_LIVE)
        except Exception as e:
            logger.error("Google Calendar API error: %s", type(e).__name__)
            return api_error_list("Google Calendar", e, operation="list events")

    if not is_demo_enabled():
        return disconnected_list("Google Calendar", action="read upcoming events")

    return demo_list("Google Calendar", [dict(ev, live=False, demo=True) for ev in _mock_events[:limit]])


def format_upcoming_events_summary(max_results: int = 5) -> str:
    """Returns human-readable text summarizing upcoming schedule."""
    events = get_upcoming_events(max_results=max_results)
    if not events.ok:
        return events.notice
    if not events:
        prefix = "[Demo Mode] " if events.demo else ""
        return f"{prefix}You have no upcoming events on your calendar."

    summary = (
        f"[Demo Mode] Example data only — Google is not connected.\n"
        f"You have {len(events)} example upcoming event(s):\n"
        if events.demo
        else f"You have {len(events)} upcoming event(s):\n"
    )
    for idx, event in enumerate(events, start=1):
        start_str = event["start"].get("dateTime", event["start"].get("date", "Unknown time"))
        summary += f"{idx}. {event.get('summary', 'Untitled Event')} at {start_str}\n"
    return summary


def create_calendar_event(
    summary: str,
    start_time_iso: Optional[str] = None,
    duration_minutes: int = 60,
    description: Optional[str] = None
) -> Dict[str, Any]:
    """Creates a new event on the user's primary calendar."""
    clean_summary = str(summary or "").strip()
    if not clean_summary:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="Event summary is required.", error="Event summary is required.",
        )

    try:
        duration_int = int(duration_minutes) if duration_minutes is not None else 60
    except (TypeError, ValueError):
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice=f"Invalid duration_minutes: {duration_minutes!r}.",
            error=f"Invalid duration_minutes: {duration_minutes!r}.",
        )
    if duration_int <= 0 or duration_int > 24 * 60:
        return workspace_result(
            live=False, demo=False, ok=False, status="error",
            notice="duration_minutes must be between 1 and 1440.",
            error="duration_minutes must be between 1 and 1440.",
        )

    if not start_time_iso or not str(start_time_iso).strip():
        start_dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
    else:
        try:
            start_dt = _parse_iso(start_time_iso)
        except Exception:
            return workspace_result(
                live=False, demo=False, ok=False, status="error",
                notice=f"Invalid start_time_iso '{start_time_iso}'. Use ISO 8601 format.",
                error=f"Invalid start_time_iso '{start_time_iso}'.",
            )

    if is_cancelled():
        return cancelled_result("Google Calendar", "create event")

    end_dt = start_dt + datetime.timedelta(minutes=duration_int)
    event_body = {
        "summary": clean_summary,
        "description": description or "Created autonomously via ALINA Control Plane.",
        "start": {"dateTime": start_dt.isoformat()},
        "end": {"dateTime": end_dt.isoformat()}
    }

    service = get_google_service("calendar", "v3")
    if service is not None:
        try:
            created = service.events().insert(calendarId="primary", body=event_body).execute()
            logger.info("Created Calendar event: %s (ID: %s)", clean_summary, created.get("id"))
            return workspace_result(
                live=True,
                demo=False,
                ok=True,
                status="created",
                notice=f"Created calendar event '{clean_summary}' (ID: {created.get('id')}).",
                **dict(created),
            )
        except Exception as e:
            logger.error("Failed to create Calendar event: %s", type(e).__name__)
            return api_error_result("Google Calendar", e, operation="create event", uncertain=isinstance(e, TimeoutError))

    if not is_demo_enabled():
        return disconnected_result("Google Calendar", action="create calendar events")

    new_event = {
        "id": f"event_{uuid.uuid4().hex[:8]}",
        "summary": clean_summary,
        "description": event_body["description"],
        "start": event_body["start"],
        "end": event_body["end"],
        "verified": False,
    }
    _mock_events.append(new_event)
    logger.info("[Demo Mode] Simulated Calendar event '%s'", clean_summary)
    return demo_dict(
        "Google Calendar",
        f"Simulated event '{clean_summary}' ({start_dt.isoformat()} to {end_dt.isoformat()}); nothing added to Google Calendar.",
        **dict(new_event),
    )


def detect_scheduling_conflicts(start_iso: str, end_iso: str) -> WorkspaceList:
    """Checks whether the requested window overlaps with any scheduled events."""
    try:
        req_start = _parse_iso(start_iso)
        req_end = _parse_iso(end_iso)
    except Exception as e:
        logger.error("Invalid timestamp format: %s", e)
        return WorkspaceList(
            (), live=False, demo=False, ok=False, status="error",
            notice=f"Invalid timestamp format for conflict check: {e}",
            error=str(e),
        )
    if req_end <= req_start:
        return WorkspaceList(
            (), live=False, demo=False, ok=False, status="error",
            notice="End time must be after start time for conflict check.",
            error="End time must be after start time.",
        )

    events = get_upcoming_events(max_results=20)
    if not events.ok:
        return events

    conflicts = []
    for ev in events:
        s_raw = ev.get("start", {}).get("dateTime")
        e_raw = ev.get("end", {}).get("dateTime")
        if not s_raw or not e_raw:
            continue
        try:
            ev_start = _parse_iso(s_raw)
            ev_end = _parse_iso(e_raw)
            if req_start < ev_end and req_end > ev_start:
                conflicts.append(ev)
        except Exception:
            continue
    return WorkspaceList(
        conflicts,
        live=events.live,
        demo=events.demo,
        ok=True,
        status=events.status,
        notice=events.notice,
    )
