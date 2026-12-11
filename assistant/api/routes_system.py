"""Remote host inspection and quick-control endpoints for authenticated owners."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import json
import logging
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

_OVERVIEW_CACHE_TTL = 8.0
_CPU_PRIMED = False
_CPU_LOCK = threading.Lock()

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field

from assistant import focus_mode, guard
from assistant.config import get_setting
from assistant.control.models import EventType

logger = logging.getLogger(__name__)


class WatchRequest(BaseModel):
    target: str = Field(..., min_length=1, max_length=120)
    note: str = Field("", max_length=160)


class FocusToggleRequest(BaseModel):
    active: Optional[bool] = Field(
        None,
        description="True to turn Focus Mode on, False to stop it, None to toggle.",
    )
    minutes: float = Field(25.0, ge=1.0, le=1440.0)
    reason: str = Field("", max_length=160)


def _probe_ollama(timeout: float = 0.5) -> dict:
    base = str(get_setting("ollama_url", "http://127.0.0.1:11434") or "http://127.0.0.1:11434").rstrip("/")
    tiers = {"simple": "", "standard": "", "complex": ""}
    try:
        from assistant import model_selection

        simple, standard, complex_model = model_selection._tier_models()
        tiers = {"simple": simple, "standard": standard, "complex": complex_model}
    except Exception:
        logger.debug("Model tier lookup failed.", exc_info=True)
    result = {"online": False, "models": [], "loaded_models": [], "tiers": tiers}
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=timeout) as res:
            payload = json.loads(res.read().decode("utf-8"))
        models = [m.get("name") for m in (payload.get("models") or []) if m.get("name")]
        result["online"] = True
        result["models"] = models
    except Exception:
        return result

    try:
        with urllib.request.urlopen(f"{base}/api/ps", timeout=timeout) as ps_res:
            ps_payload = json.loads(ps_res.read().decode("utf-8"))
        result["loaded_models"] = [m.get("name") for m in (ps_payload.get("models") or []) if m.get("name")]
    except Exception:
        logger.debug("Ollama /api/ps probe failed.", exc_info=True)
    return result


def _probe_google() -> dict:
    """Read-only Google Workspace OAuth status (never starts a browser flow)."""
    try:
        from assistant.workspace import auth as workspace_auth

        state = workspace_auth.connection_state()
        if isinstance(state, dict):
            return dict(state)
    except Exception as error:
        logger.debug("Google OAuth state probe failed.", exc_info=True)
        return {"state": "unknown", "revoked": False, "detail": str(error)}
    return {"state": "unknown", "revoked": False, "detail": "Google status unavailable."}


def _find_tailscale_exe() -> Optional[str]:
    for candidate in (
        Path(r"E:\programs\Tailscale\tailscale.exe"),
        Path(r"C:\Program Files\Tailscale\tailscale.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    return shutil.which("tailscale")


def _probe_tailscale(timeout: float = 0.9) -> dict:
    exe = _find_tailscale_exe()
    if not exe:
        return {"installed": False, "connected": False, "ip": "", "dns_name": ""}
    try:
        proc = subprocess.run(
            [exe, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {"installed": True, "connected": False, "ip": "", "dns_name": ""}
        data = json.loads(proc.stdout)
        self_node = data.get("Self") or {}
        ips = [str(ip) for ip in (self_node.get("TailscaleIPs") or []) if ip]
        ipv4 = next((ip for ip in ips if "." in ip), ips[0] if ips else "")
        dns_name = str(self_node.get("DNSName") or "").rstrip(".")
        state = str(data.get("BackendState") or "")
        connected = bool(ipv4) and state.lower() in ("running", "connected", "")
        return {
            "installed": True,
            "connected": connected,
            "ip": ipv4,
            "dns_name": dns_name,
            "backend_state": state,
        }
    except Exception:
        return {"installed": True, "connected": False, "ip": "", "dns_name": ""}


def _host_metrics() -> dict:
    info = {
        "hostname": socket.gethostname(),
        "uptime_seconds": None,
        "cpu_percent": None,
        "memory": None,
        "battery": None,
        "disk": None,
    }
    try:
        import psutil

        global _CPU_PRIMED
        with _CPU_LOCK:
            if not _CPU_PRIMED:
                cpu_val = psutil.cpu_percent(interval=0.1)
                _CPU_PRIMED = True
            else:
                cpu_val = psutil.cpu_percent(interval=None)
        info["cpu_percent"] = round(float(cpu_val), 1)
        mem = psutil.virtual_memory()
        gb = 1024 ** 3
        info["memory"] = {
            "used_gb": round((mem.total - mem.available) / gb, 2),
            "available_gb": round(mem.available / gb, 2),
            "total_gb": round(mem.total / gb, 2),
            "percent": round(float(mem.percent), 1),
        }
        try:
            info["uptime_seconds"] = max(0, int(time.time() - psutil.boot_time()))
        except Exception:
            logger.debug("Host boot_time unavailable.", exc_info=True)
        try:
            bat = psutil.sensors_battery()
            if bat is not None:
                info["battery"] = {
                    "percent": round(float(bat.percent), 1),
                    "plugged": bool(bat.power_plugged),
                }
        except Exception:
            logger.debug("Battery sensor unavailable.", exc_info=True)
    except Exception:
        logger.debug("psutil host metrics unavailable.", exc_info=True)

    try:
        anchor = Path(__file__).resolve().anchor or str(Path.cwd())
        usage = shutil.disk_usage(anchor)
        gb = 1024 ** 3
        info["disk"] = {
            "drive": anchor,
            "free_gb": round(usage.free / gb, 1),
            "total_gb": round(usage.total / gb, 1),
        }
    except Exception:
        logger.debug("Disk usage probe failed.", exc_info=True)
    return info


def _capture_screen_image(max_width: int = 1600):
    """Grab primary desktop display and optionally downscale for mobile."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
        if hdesk:
            user32.SetThreadDesktop(hdesk)
    except Exception:
        logger.debug("Desktop switch helper skipped.", exc_info=True)

    from PIL import Image, ImageGrab

    image = ImageGrab.grab(all_screens=False)
    if max_width and image.width > max_width:
        ratio = max_width / float(image.width)
        new_height = max(1, int(round(image.height * ratio)))
        resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
        image = image.resize((max_width, new_height), resampling)
    return image


def capture_screen_png(max_width: int = 1600) -> bytes:
    """Capture the primary desktop display as a compact PNG image."""
    image = _capture_screen_image(max_width=max_width)
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def capture_screen_jpeg(max_width: int = 1280, quality: int = 78) -> bytes:
    """Capture the primary desktop display as a lightweight JPEG image."""
    image = _capture_screen_image(max_width=max_width)
    if image.mode != "RGB":
        image = image.convert("RGB")
    buf = io.BytesIO()
    clamped = max(30, min(95, int(quality)))
    image.save(buf, format="JPEG", quality=clamped, optimize=True)
    return buf.getvalue()


def _is_system_stopped(plane) -> bool:
    return bool(guard.is_killed() or plane.is_stopped)


def _guard_not_stopped(plane) -> None:
    if _is_system_stopped(plane):
        raise HTTPException(
            status_code=409,
            detail="VAVE is stopped. Tap Resume before accessing the screen or changing modes.",
        )


def register_system_routes(app, plane, get_setting_fn=get_setting, local_addresses_fn=None, app_watcher=None):
    """Mount read-only host overview, remote screenshot, Focus Mode, and App Watchers."""
    from assistant.app_watcher import AppWatchManager, get_app_watcher

    watcher = app_watcher or getattr(app.state, "app_watcher", None)
    if watcher is None:
        watcher = get_app_watcher(plane)
        app.state.app_watcher = watcher
    cache_lock = threading.Lock()
    overview_cache = {"expires_at": 0.0, "payload": None}

    def _collect_slow_probes() -> dict:
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="sysprobe") as pool:
            f_metrics = pool.submit(_host_metrics)
            f_ollama = pool.submit(_probe_ollama)
            f_tailscale = pool.submit(_probe_tailscale)
            f_google = pool.submit(_probe_google)
            metrics = f_metrics.result()
            ollama = f_ollama.result()
            tailscale = f_tailscale.result()
            google = f_google.result()

        addresses = list(local_addresses_fn() or []) if callable(local_addresses_fn) else []
        ts_ip = tailscale.get("ip") or ""
        if ts_ip and ts_ip not in addresses:
            addresses.insert(0, ts_ip)
        return {
            **metrics,
            "ollama": ollama,
            "tailscale": tailscale,
            "google": google,
            "addresses": addresses,
        }

    @app.get("/api/system/overview", tags=["system"])
    def system_overview(refresh: bool = False):
        now = time.monotonic()
        with cache_lock:
            cached = overview_cache["payload"]
            fresh = cached is not None and not refresh and now < overview_cache["expires_at"]
        if not fresh:
            cached = _collect_slow_probes()
            with cache_lock:
                overview_cache["payload"] = cached
                overview_cache["expires_at"] = time.monotonic() + _OVERVIEW_CACHE_TTL

        google_state = cached.get("google") or {"state": "unknown", "revoked": False, "detail": ""}
        return {
            **cached,
            "stopped": _is_system_stopped(plane),
            "focus": focus_mode.focus_status(),
            "telegram": {
                "configured": bool(get_setting_fn("telegram_bot_token", "")),
            },
            "integrations": {
                "home_assistant": bool(get_setting_fn("home_assistant_url", "")),
                "telegram": bool(get_setting_fn("telegram_bot_token", "")),
                "google": google_state.get("state") == "live",
            },
        }

    @app.get("/api/system/screenshot", tags=["system"])
    def system_screenshot(
        request: Request,
        format: str = "png",
        max_width: int = 1600,
        quality: int = 78,
    ):
        _guard_not_stopped(plane)
        if not get_setting_fn("remote_screen_enabled", True):
            raise HTTPException(
                status_code=403,
                detail="Remote screen viewing is disabled on this computer.",
            )
        want_jpeg = str(format or "").strip().lower() in ("jpg", "jpeg")
        width = max(320, min(3840, int(max_width or (1280 if want_jpeg else 1600))))
        try:
            if want_jpeg:
                img_bytes = capture_screen_jpeg(max_width=width, quality=quality)
                media_type = "image/jpeg"
            else:
                img_bytes = capture_screen_png() if width == 1600 else capture_screen_png(max_width=width)
                media_type = "image/png"
        except Exception as error:
            raise HTTPException(
                status_code=503,
                detail=f"Could not capture desktop screen: {error}",
            )
        device = getattr(request.state, "device", None)
        plane.record(
            f"Shared screen snapshot with {device.name if device else 'this computer'}."
        )
        return Response(
            content=img_bytes,
            media_type=media_type,
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/system/focus", tags=["system"])
    def system_focus(body: FocusToggleRequest):
        _guard_not_stopped(plane)
        want_active = (not focus_mode.is_focus_active()) if body.active is None else bool(body.active)
        if want_active:
            status = focus_mode.start_focus(minutes=body.minutes, reason=body.reason)
            plane.record(f"Turned Focus Mode on for {int(round(body.minutes))}m.")
        else:
            status = focus_mode.stop_focus()
            plane.record("Turned Focus Mode off.")
        return status

    @app.get("/api/system/watchers", tags=["system"])
    def list_watchers():
        return watcher.list_watches()

    @app.post("/api/system/watchers", status_code=201, tags=["system"])
    def create_watcher(body: WatchRequest):
        _guard_not_stopped(plane)
        try:
            return watcher.start_watch(body.target, note=body.note)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error))

    @app.delete("/api/system/watchers/{watch_id}", tags=["system"])
    def cancel_watcher(watch_id: str):
        cancelled = watcher.cancel_watch(watch_id)
        if cancelled is None:
            raise HTTPException(status_code=404, detail="No such watcher.")
        return cancelled

    @app.post("/api/system/notify-test", tags=["system"])
    def send_test_notification(request: Request):
        device = getattr(request.state, "device", None)
        who = device.name if device else "your phone"
        event = plane.record(
            f"Test alert delivered to {who} — VAVE notifications are working.",
            event_type=EventType.APP_WATCH_FINISHED,
            actor="VAVE",
        )
        return {"sent": True, "id": event.id, "message": event.message}
