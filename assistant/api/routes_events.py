"""The live event stream: single-use SSE tickets and the websocket channels.

Moved out of app.py's create_app as-is. The ticket machinery sits at module
level here because it is one piece of state shared by the ticket endpoint and
every stream; the handlers close over the control plane, the notifier and the
API guard through register_event_routes' parameters.
"""
from __future__ import annotations

import asyncio
import json
import logging
logger = logging.getLogger(__name__)

import threading
import time
import uuid

from fastapi import Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from assistant.api.auth import bearer_token


# A ticket is the narrow credential for one EventSource connection: minted
# by an authenticated request, valid for 30 seconds, spent on first use,
# and only accepted on the event stream. The store belongs to one app
# instance - make_ticket_store is called once per create_app - so a ticket
# minted by one server can never be spent by another.
SSE_TICKET_TTL = 30


class ShutdownSignal:
    """Thread-safe wake-up broadcast for active SSE and WebSocket streams."""

    def __init__(self):
        self.closed = threading.Event()
        self._lock = threading.Lock()
        self._waiters = {}

    def register(self, loop: asyncio.AbstractEventLoop) -> asyncio.Event:
        evt = asyncio.Event()
        with self._lock:
            if self.closed.is_set():
                evt.set()
                return evt
            self._waiters[id(evt)] = (loop, evt)
        return evt

    def unregister(self, evt: asyncio.Event) -> None:
        with self._lock:
            self._waiters.pop(id(evt), None)

    def signal(self) -> None:
        self.closed.set()
        with self._lock:
            waiters = list(self._waiters.values())
        for loop, evt in waiters:
            try:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(evt.set)
            except RuntimeError:
                logger.debug("Shutdown signal skipped closed event loop.", exc_info=True)


async def _receive_or_disconnect(websocket, queue, stop_evt=None):
    """A silent stream still needs to observe a peer closing its socket."""
    async def disconnected():
        while True:
            if (await websocket.receive())["type"] == "websocket.disconnect":
                raise WebSocketDisconnect()

    receive = asyncio.create_task(disconnected())
    message = asyncio.create_task(queue.get())
    stop_task = asyncio.create_task(stop_evt.wait()) if stop_evt is not None else None
    tasks = (receive, message, stop_task) if stop_task is not None else (receive, message)
    try:
        done, _ = await asyncio.wait(tasks, timeout=25,
                                     return_when=asyncio.FIRST_COMPLETED)
        if stop_task is not None and (stop_task in done or stop_evt.is_set()):
            raise WebSocketDisconnect()
        if receive in done:
            receive.result()
        if message in done:
            return message.result()
        raise asyncio.TimeoutError
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def make_ticket_store():
    """``(mint, redeem)`` over one app instance's live tickets.

    Kept together because the two halves share one dictionary: a mint that
    writes one store and a redeem that reads another is exactly the bug this
    shape rules out.
    """
    tickets = {}
    lock = threading.Lock()

    def mint():
        ticket = uuid.uuid4().hex
        current = time.time()
        with lock:
            for key in [k for k, expiry in tickets.items() if expiry <= current]:
                tickets.pop(key, None)
            tickets[ticket] = current + SSE_TICKET_TTL
        return ticket

    def redeem(ticket):
        """Spend a ticket. Returns False for an unknown, used or stale one."""
        with lock:
            expiry = tickets.pop(str(ticket or ""), 0.0)
        return bool(expiry) and expiry > time.time()

    return mint, redeem


def register_event_routes(app, plane, alerts, guard, mint_ticket, redeem_ticket,
                          shutdown_signal=None):
    async def _authenticate_ws(websocket: WebSocket, token: str = "", ticket: str = "") -> bool:
        """Authenticate a WebSocket using a single-use stream ticket or bearer token."""
        if ticket:
            try:
                guard.check_websocket_origin(websocket, ticket)
                caller = websocket.client.host if websocket.client else "local"
                guard.check_rate(caller)
            except Exception:
                await websocket.close(code=1008)
                return False
            if not redeem_ticket(ticket):
                await websocket.close(code=1008)
                return False
            return True

        try:
            guard.check_websocket_origin(websocket, token)
        except PermissionError:
            await websocket.close(code=1008)
            return False
        try:
            guard.authenticate(
                token or bearer_token(websocket.headers.get("authorization")),
                websocket.client.host if websocket.client else "",
            )
        except PermissionError:
            await websocket.close(code=1008)
            return False
        return True

    # -- live activity stream ----------------------------------------------

    @app.post("/api/events/ticket", tags=["activity"])
    def mint_stream_ticket():
        """A short-lived, single-use credential for the event stream.

        The caller must already be authenticated (the middleware decides).
        EventSource cannot set an Authorization header, so this replaces a
        device token in the URL rather than opening the stream to anyone.
        """
        return {"ticket": mint_ticket(), "expires_in": SSE_TICKET_TTL}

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
        stop_evt = shutdown_signal.register(loop) if shutdown_signal is not None else None

        async def _next_event_or_stop():
            get_task = asyncio.create_task(queue.get())
            stop_task = asyncio.create_task(stop_evt.wait()) if stop_evt is not None else None
            tasks = (get_task, stop_task) if stop_task is not None else (get_task,)
            try:
                done, _ = await asyncio.wait(
                    tasks,
                    timeout=1.0 if limit else 15.0,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if stop_task is not None and (stop_task in done or stop_evt.is_set()):
                    return None, True
                if get_task in done:
                    return get_task.result(), False
                raise asyncio.TimeoutError
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

        async def event_generator():
            sent = 0
            try:
                if stop_evt is not None and stop_evt.is_set():
                    return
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
                    if stop_evt is not None and stop_evt.is_set():
                        break
                    if await request.is_disconnected():
                        break
                    # A caller that asked for N events wants them now, not
                    # one every fifteen seconds: a keepalive counts toward the
                    # limit and the wait is short when a limit is set.
                    try:
                        data, stopped = await _next_event_or_stop()
                        if stopped:
                            break
                        yield f"event: activity\ndata: {json.dumps(data)}\n\n"
                        sent += 1
                    except asyncio.TimeoutError:
                        if stop_evt is not None and stop_evt.is_set():
                            break
                        yield f"event: ping\ndata: {json.dumps({'time': time.time()})}\n\n"
                        sent += 1
            except asyncio.CancelledError:
                pass
            finally:
                unsubscribe()
                if shutdown_signal is not None and stop_evt is not None:
                    shutdown_signal.unregister(stop_evt)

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
    async def event_stream(websocket: WebSocket, token: str = "", ticket: str = "",
                           types: str = "", task_id: str = ""):
        """Every event as it happens, optionally filtered.

        /ws/activity carries the same events for older clients; this one adds
        filtering and the fields a client groups on.
        """
        wanted = {item.strip() for item in types.split(",") if item.strip()}
        await _stream(websocket, token, ticket,
                      keep=lambda event: ((not wanted or event.type.value in wanted)
                                          and (not task_id or event.task_id == task_id)))

    @app.websocket("/ws/notifications")
    async def notification_stream(websocket: WebSocket, token: str = "", ticket: str = ""):
        """Only what is worth interrupting a person for."""
        if not await _authenticate_ws(websocket, token, ticket):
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
        stop_evt = shutdown_signal.register(loop) if shutdown_signal is not None else None
        try:
            for item in reversed(alerts.recent(limit=10)):
                await websocket.send_json(item)
            while True:
                try:
                    payload = await _receive_or_disconnect(websocket, queue, stop_evt=stop_evt)
                    await websocket.send_json(payload)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping", "time": time.time()})
        except (WebSocketDisconnect, asyncio.CancelledError):
            return
        except Exception:
            logger.exception("Notification stream failed")
        finally:
            alerts.remove_channel(channel)
            if shutdown_signal is not None and stop_evt is not None:
                shutdown_signal.unregister(stop_evt)

    @app.websocket("/ws/activity")
    async def activity_stream(websocket: WebSocket, token: str = "", ticket: str = ""):
        """Pushes activity events to a client as they happen.

        A socket carries the same authority as the REST API, so it is
        authenticated by single-use stream ticket, bearer token, or being local.
        """
        if not await _authenticate_ws(websocket, token, ticket):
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
        stop_evt = shutdown_signal.register(loop) if shutdown_signal is not None else None

        try:
            # Send recent history first so a client opens with context.
            for event in reversed(plane.list_events(limit=25)):
                await websocket.send_json(event.to_dict())

            while True:
                try:
                    payload = await _receive_or_disconnect(websocket, queue, stop_evt=stop_evt)
                    await websocket.send_json(payload)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping", "time": time.time()})
        except (WebSocketDisconnect, asyncio.CancelledError):
            return
        except Exception:
            logger.exception("Activity stream failed")
        finally:
            unsubscribe()
            if shutdown_signal is not None and stop_evt is not None:
                shutdown_signal.unregister(stop_evt)

    async def _stream(websocket, token, ticket, keep):
        """Shared plumbing for the event sockets."""
        if not await _authenticate_ws(websocket, token, ticket):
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
        stop_evt = shutdown_signal.register(loop) if shutdown_signal is not None else None
        try:
            while True:
                try:
                    payload = await _receive_or_disconnect(websocket, queue, stop_evt=stop_evt)
                    await websocket.send_json(payload)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping", "time": time.time()})
        except (WebSocketDisconnect, asyncio.CancelledError):
            return
        except Exception:
            logger.exception("Event stream failed")
        finally:
            unsubscribe()
            if shutdown_signal is not None and stop_evt is not None:
                shutdown_signal.unregister(stop_evt)
