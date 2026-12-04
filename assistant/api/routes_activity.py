"""Activity, notifications, command shortcuts and the emergency stop.

Moved out of app.py's create_app as-is. The handlers close over the control
plane and the notifier, now parameters of register_activity_routes rather
than the factory frame.
"""
from __future__ import annotations

from fastapi import HTTPException

from assistant.control.models import EventType


def register_activity_routes(app, plane, alerts):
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
