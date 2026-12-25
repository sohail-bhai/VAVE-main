from __future__ import annotations

import queue
import time
from dataclasses import dataclass, field
from typing import Any

EVENT_STATE_CHANGED = "state_changed"
EVENT_STATUS = "status"
EVENT_RECOGNIZED_TEXT = "recognized_text"
EVENT_ASSISTANT_RESPONSE = "assistant_response"
EVENT_AUDIO_LEVEL = "audio_level"
EVENT_ERROR = "error"

EVENT_OVERWATCH_STATE = "overwatch_state"
EVENT_OVERWATCH_CANDIDATE = "overwatch_candidate"
EVENT_OVERWATCH_ACTION = "overwatch_action"
EVENT_CONFIRM_REQUEST = "confirm_request"
EVENT_CONFIRM_RESOLVED = "confirm_resolved"
EVENT_CONFIRM_EXPIRED = "confirm_expired"
EVENT_TOOL_CALL = "tool_call"
EVENT_LOG = "log"
EVENT_GUIDANCE_STEP = "guidance_step"
EVENT_GUIDANCE_END = "guidance_end"
EVENT_SCREEN_POINT = "screen_point"

@dataclass
class AssistantEvent:
    event_type: str
    message: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

def _scrub_text(text: str) -> str:
    """Scrub secret patterns and any already-loaded vault values without DB side effects."""
    from assistant import audit
    cleaned = audit._redact_value(text)
    if not isinstance(cleaned, str):
        cleaned = str(cleaned)
    try:
        from assistant.control import secrets as _secrets
        return str(_secrets.redact_if_initialized(cleaned))
    except Exception:
        return cleaned


def _scrub_payload(value, _redact_key_re):
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        return {
            key: ("***" if _redact_key_re.search(str(key)) else _scrub_payload(item, _redact_key_re))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub_payload(item, _redact_key_re) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_payload(item, _redact_key_re) for item in value)
    return value


class EventBus:
    """Thread-safe event queue that a GUI can poll from its main thread."""
    def __init__(self, maxsize=2000):
        self._events = queue.Queue(maxsize=maxsize)
        self.dropped_events = 0

    def emit(self, event_type, message="", **payload):
        if event_type != EVENT_AUDIO_LEVEL:
            if isinstance(message, str) and message:
                message = _scrub_text(message)
            if payload:
                from assistant import audit
                payload = _scrub_payload(payload, audit._redact_key_pattern)
        event = AssistantEvent(
            event_type=event_type,
            message=message,
            payload=payload
        )
        try:
            self._events.put_nowait(event)
        except queue.Full:
            try:
                self._events.get_nowait()
            except queue.Empty:
                pass
            try:
                self._events.put_nowait(event)
            except queue.Full:
                pass
            self.dropped_events += 1
        return event

    def get_nowait(self):
        try:
            return self._events.get_nowait()
        except queue.Empty:
            return None

    def drain(self, max_events=None):
        events = []
        while max_events is None or len(events) < max_events:
            event = self.get_nowait()
            if event is None:
                break
            events.append(event)
        return events

    def poll(self, max_events=None):
        return self.drain(max_events=max_events)

    def empty(self):
        return self._events.empty()

_global_bus = None

def set_global_event_bus(bus: EventBus) -> None:
    global _global_bus
    _global_bus = bus

def get_global_event_bus() -> EventBus | None:
    return _global_bus

def emit_global(event_type, message="", **payload) -> None:
    if _global_bus:
        _global_bus.emit(event_type, message, **payload)
