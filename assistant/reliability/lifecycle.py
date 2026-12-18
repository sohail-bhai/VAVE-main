"""Registry for long-lived threads and their deterministic shutdown hooks."""

from __future__ import annotations

import logging
import functools
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional

logger = logging.getLogger(__name__)


@dataclass
class ManagedThread:
    name: str
    thread: threading.Thread
    stop: Optional[Callable[[], None]] = None
    registered_at: float = 0.0
    state: str = "starting"


_resources: Dict[str, ManagedThread] = {}
_lock = threading.RLock()


_closing = False
_shutdown_lock = threading.RLock()


def serialized(function):
    """Serialize concurrent starts without holding the registry during I/O."""
    lock = threading.RLock()

    @functools.wraps(function)
    def invoke(*args, **kwargs):
        with lock:
            return function(*args, **kwargs)
    return invoke


def start_thread(name, thread, stop):
    """Reserve the name and start atomically. Failed starts release the slot."""
    with _lock:
        if _closing:
            raise RuntimeError("runtime is stopping")
        existing = _resources.get(name)
        if existing and existing.thread.is_alive():
            raise RuntimeError(f"{name} is still running")
        register_thread(name, thread, stop)
        try:
            thread.start()
        except BaseException:
            _resources.pop(name, None)
            raise
    return thread


def register_thread(name, thread, stop=None):
    resource = ManagedThread(
        name=str(name),
        thread=thread,
        stop=stop,
        registered_at=time.time(),
    )
    with _lock:
        previous = _resources.get(resource.name)
        if previous and previous.thread is not thread and previous.thread.is_alive():
            raise RuntimeError(f"{name} already has a live worker")
        _resources[resource.name] = resource
    return thread


def unregister(name, thread=None):
    with _lock:
        item = _resources.get(str(name))
        if thread is not None and (item is None or item.thread is not thread):
            return False
        return _resources.pop(str(name), None) is not None


def _state(item):
    if item.thread.is_alive():
        return "running" if item.state == "starting" else item.state
    if item.thread.ident is None:
        return "not_started"
    return "stopped" if item.state == "stopping" else "failed"


def snapshot():
    with _lock:
        resources = list(_resources.values())
    return [
        {
            "name": item.name,
            "alive": item.thread.is_alive(),
            "state": _state(item),
            "daemon": item.thread.daemon,
            "thread_name": item.thread.name,
            "registered_at": item.registered_at,
        }
        for item in resources
    ]


def active_names() -> list[str]:
    """Names of managed resources whose worker thread is still alive."""
    return sorted(item["name"] for item in snapshot() if item.get("alive"))


def shutdown_all(join_timeout=5.0):
    """Ask every managed service to stop, then join its worker thread."""
    global _closing
    with _shutdown_lock:
        with _lock:
            _closing = True
        try:
            return _shutdown(join_timeout)
        finally:
            with _lock:
                _closing = False


def _shutdown(join_timeout):
    with _lock:
        resources = list(reversed(list(_resources.values())))
    for item in resources:
        item.state = "stopping"
        if item.stop is None:
            continue
        try:
            item.stop()
        except Exception:
            item.state = "degraded"
            logger.warning("Could not stop managed resource %s", item.name, exc_info=True)
    current = threading.current_thread()
    for item in resources:
        if item.thread is current or not item.thread.is_alive():
            continue
        try:
            item.thread.join(timeout=max(0.0, float(join_timeout)))
        except Exception:
            logger.debug("Could not join managed resource %s", item.name, exc_info=True)
    with _lock:
        for item in resources:
            if not item.thread.is_alive():
                unregister(item.name, item.thread)
            else:
                item.state = "degraded"
                logger.warning("Worker still alive after shutdown: %s", item.name)
    return snapshot()


def clear_for_tests():
    with _lock:
        _resources.clear()
