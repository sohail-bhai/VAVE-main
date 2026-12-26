"""Idle Ollama model unloader to reclaim VRAM/RAM automatically (R2.4)."""
from __future__ import annotations

import json
import logging
import threading
from assistant.reliability import lifecycle
import time
import urllib.parse
import urllib.request
from typing import Optional

from assistant.config import get_float_setting, get_setting

_STDLIB_URLOPEN = urllib.request.urlopen

logger = logging.getLogger(__name__)


class IdleModelUnloader:
    """Tracks local Ollama inference activity and unloads idle models."""

    def __init__(self, poll_seconds: float = 30.0):
        self._lock = threading.Lock()
        self._active_model: str = ""
        self._last_activity: Optional[float] = None
        self._unloaded: bool = False
        self._poll_seconds = max(1.0, float(poll_seconds))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def record_activity(self, model: str = "", now: Optional[float] = None) -> None:
        """Record a local Ollama inference call."""
        name = str(model or "").strip()
        if not name or name.lower().startswith("cloud:"):
            return
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._active_model = name
            self._last_activity = ts
            self._unloaded = False

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "active_model": self._active_model,
                "last_activity": self._last_activity,
                "unloaded": self._unloaded,
            }

    @staticmethod
    def unload_model(
        model: str,
        ollama_url: Optional[str] = None,
        timeout: float = 3.0,
    ) -> bool:
        """Ask Ollama to unload `model` immediately using keep_alive=0."""
        name = str(model or "").strip()
        if not name:
            return False
        base = str(ollama_url or get_setting("ollama_url", "http://localhost:11434")).rstrip("/")
        url = f"{base}/api/generate"
        scheme = urllib.parse.urlparse(url).scheme.lower()
        if scheme not in ("http", "https"):
            raise ValueError(f"Ollama URL must use http or https, not '{scheme or 'empty'}'.")
        body = json.dumps({
            "model": name,
            "prompt": "",
            "stream": False,
            "keep_alive": 0,
        }).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            parsed_url = urllib.parse.urlparse(url)
            host = (parsed_url.hostname or "").lower()
            if urllib.request.urlopen is _STDLIB_URLOPEN and host in ("localhost", "127.0.0.1", "::1"):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                ctx = opener.open(req, timeout=timeout)
            else:
                ctx = urllib.request.urlopen(req, timeout=timeout)
            with ctx:
                return True
        except Exception as err:
            logger.debug("Idle model unload skipped (%s): %s", name, err)
            return False

    def maybe_unload_if_idle(
        self,
        now: Optional[float] = None,
        timeout_minutes: Optional[float] = None,
        ollama_url: Optional[str] = None,
    ) -> bool:
        """Unload active model once elapsed idle duration meets threshold."""
        if timeout_minutes is None:
            minutes = get_float_setting("ollama_idle_unload_minutes", 0.0)
        else:
            minutes = float(timeout_minutes)
        if minutes <= 0:
            return False

        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            model = self._active_model
            last = self._last_activity
            already_unloaded = self._unloaded

        if not model or last is None or already_unloaded:
            return False
        if (ts - last) < minutes * 60.0:
            return False

        if self.unload_model(model, ollama_url=ollama_url):
            with self._lock:
                # Only mark unloaded if no new activity happened mid-request.
                if self._last_activity == last:
                    self._unloaded = True
            return True
        return False

    @lifecycle.serialized
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _runner() -> None:
            while not self._stop_event.is_set():
                try:
                    self.maybe_unload_if_idle()
                except Exception:
                    logger.debug("Idle model watcher tick error", exc_info=True)
                self._stop_event.wait(self._poll_seconds)

        self._thread = threading.Thread(
            target=_runner, daemon=True, name="vave-idle-model-unloader")
        lifecycle.start_thread(f"idle_unload:{id(self)}", self._thread, self._stop_event.set)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            if self._thread is threading.current_thread():
                return
            self._thread.join(timeout=2.0)
            if self._thread.is_alive():
                return
        self._thread = None


_default_unloader = IdleModelUnloader()


def record_activity(model: str = "", now: Optional[float] = None) -> None:
    _default_unloader.record_activity(model=model, now=now)


def maybe_unload_if_idle(
    now: Optional[float] = None,
    timeout_minutes: Optional[float] = None,
    ollama_url: Optional[str] = None,
) -> bool:
    return _default_unloader.maybe_unload_if_idle(
        now=now, timeout_minutes=timeout_minutes, ollama_url=ollama_url)


def start_idle_watcher() -> None:
    _default_unloader.start()


def stop_idle_watcher() -> None:
    _default_unloader.stop()
