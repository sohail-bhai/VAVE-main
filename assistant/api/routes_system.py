"""Remote host inspection and quick-control endpoints for authenticated owners."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import asyncio
import io
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Literal, Optional

_OVERVIEW_CACHE_TTL = 8.0
_CPU_PRIMED = False
_CPU_LOCK = threading.Lock()
_MAX_VOICE_BYTES = 15 * 1024 * 1024

from fastapi import File, HTTPException, Request, Response, UploadFile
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


_REMOTE_MODIFIERS = frozenset({"ctrl", "alt", "shift", "win"})
_REMOTE_KEYS = frozenset({
    "enter", "esc", "escape", "tab", "space", "backspace", "delete",
    "insert", "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
    *(f"f{i}" for i in range(1, 13)),
    *list("abcdefghijklmnopqrstuvwxyz0123456789"),
})


class RemoteInputRequest(BaseModel):
    action: Literal["click", "double_click", "right_click", "drag", "scroll", "key", "type"]
    x_ratio: Optional[float] = Field(None, ge=0.0, le=1.0)
    y_ratio: Optional[float] = Field(None, ge=0.0, le=1.0)
    end_x_ratio: Optional[float] = Field(None, ge=0.0, le=1.0)
    end_y_ratio: Optional[float] = Field(None, ge=0.0, le=1.0)
    clicks: Optional[int] = Field(None, ge=-20, le=20)
    key: Optional[str] = Field(None, max_length=60)
    text: Optional[str] = Field(None, max_length=500)


class ClipboardRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    paste: bool = False


def _transcribe_audio_bytes(audio_bytes: bytes, filename: str = "voice.m4a") -> tuple[str, str]:
    """Transcode mobile audio bytes to 16 kHz mono WAV via ffmpeg and run offline Whisper."""
    from assistant import speech

    ext = Path(str(filename or "voice.m4a")).suffix.lower()
    if ext not in (".wav", ".m4a", ".ogg", ".oga", ".mp3", ".webm", ".3gp", ".aac"):
        ext = ".m4a"

    src_path = ""
    wav_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as src_file:
            src_file.write(audio_bytes)
            src_path = src_file.name

        if ext == ".wav":
            wav_bytes = audio_bytes
        else:
            from assistant.shell_timeout import run as _run_cmd

            wav_path = src_path.rsplit(".", 1)[0] + ".wav"
            _run_cmd(
                ["ffmpeg", "-y", "-i", src_path, "-ac", "1", "-ar", "16000", wav_path],
                timeout=45,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            wav_bytes = Path(wav_path).read_bytes()

        if speech._local_stt_available():
            model, device = speech._load_whisper()
            try:
                text = speech._whisper_text(model, wav_bytes)
            except Exception:
                if device != "cuda":
                    raise
                model, _ = speech._load_whisper(force_cpu=True)
                text = speech._whisper_text(model, wav_bytes)
            return text.strip(), "whisper"

        import speech_recognition as sr

        recognizer = sr.Recognizer()
        with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
            audio_data = recognizer.record(source)
        return str(recognizer.recognize_google(audio_data) or "").strip(), "google"
    finally:
        for tmp_path in (src_path, wav_path):
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    logger.debug("Temp voice file cleanup skipped: %s", tmp_path, exc_info=True)


def _screen_dimensions() -> tuple[int, int]:
    """Return primary desktop width and height in physical screen pixels."""
    try:
        from assistant import system_tasks
        size = system_tasks._get_pyautogui().size()
        w, h = int(size[0]), int(size[1])
        if w > 0 and h > 0:
            return w, h
    except Exception:
        logger.debug("pyautogui screen size lookup failed.", exc_info=True)
    try:
        import ctypes
        user32 = ctypes.windll.user32
        w = int(user32.GetSystemMetrics(0))
        h = int(user32.GetSystemMetrics(1))
        if w > 0 and h > 0:
            return w, h
    except Exception:
        logger.debug("GetSystemMetrics screen size lookup failed.", exc_info=True)
    return 1920, 1080


def _validate_remote_key(raw_key: Optional[str]) -> str:
    cleaned = str(raw_key or "").strip().lower()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Key cannot be empty.")
    if not re.fullmatch(r"[a-z0-9+\s]+", cleaned):
        raise HTTPException(status_code=400, detail="Unsupported key format.")
    parts = [p for p in re.split(r"[+\s]+", cleaned) if p]
    if not parts or len(parts) > 4:
        raise HTTPException(status_code=400, detail="Key shortcut has too many parts.")
    normalized = ["esc" if p == "escape" else p for p in parts]
    if not any(p in _REMOTE_KEYS for p in normalized):
        raise HTTPException(status_code=400, detail="Unsupported key name.")
    if not all(p in _REMOTE_MODIFIERS or p in _REMOTE_KEYS for p in normalized):
        raise HTTPException(status_code=400, detail="Unsupported modifier or key token.")
    return "+".join(normalized)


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


def _probe_tailscale(timeout: float = 2.5) -> dict:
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
        peers = list((data.get("Peer") or {}).values()) if isinstance(data.get("Peer"), dict) else []
        peers_online = sum(1 for p in peers if isinstance(p, dict) and p.get("Online"))
        relay_only_peers = sum(
            1
            for p in peers
            if isinstance(p, dict)
            and p.get("Online")
            and not str(p.get("CurAddr") or "").strip()
            and str(p.get("Relay") or "").strip()
        )
        relays = sorted(
            {
                str(p.get("Relay") or "").strip()
                for p in peers
                if isinstance(p, dict) and str(p.get("Relay") or "").strip()
            }
        )
        return {
            "installed": True,
            "connected": connected,
            "ip": ipv4,
            "dns_name": dns_name,
            "backend_state": state,
            "peers_online": peers_online,
            "relay_only_peers": relay_only_peers,
            "relays": relays,
        }
    except Exception:
        return {
            "installed": True,
            "connected": False,
            "ip": "",
            "dns_name": "",
            "peers_online": 0,
            "relay_only_peers": 0,
            "relays": [],
        }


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

    @app.post("/api/system/remote-input", tags=["system"])
    def send_remote_input(request: Request, body: RemoteInputRequest):
        from assistant import tasks_windows

        _guard_not_stopped(plane)
        if not get_setting_fn("remote_screen_enabled", True):
            raise HTTPException(
                status_code=403,
                detail="Remote screen control is disabled on this computer.",
            )

        device = getattr(request.state, "device", None)
        actor_label = device.name if device else "this computer"

        if body.action in ("click", "double_click", "right_click"):
            if body.x_ratio is None or body.y_ratio is None:
                raise HTTPException(
                    status_code=400,
                    detail="x_ratio and y_ratio are required for pointer clicks.",
                )
            width, height = _screen_dimensions()
            x = max(0, min(width - 1, int(round(float(body.x_ratio) * max(1, width - 1)))))
            y = max(0, min(height - 1, int(round(float(body.y_ratio) * max(1, height - 1)))))
            if guard.dry_run_active():
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": body.action,
                    "x": x,
                    "y": y,
                    "detail": f"DRY RUN: would {body.action} at ({x}, {y}).",
                }
            try:
                fn = {
                    "click": tasks_windows.click_at,
                    "double_click": tasks_windows.double_click_at,
                    "right_click": tasks_windows.right_click_at,
                }[body.action]
                detail = fn(x, y)
            except Exception as error:
                raise HTTPException(status_code=409, detail=str(error))
            plane.record(f"Remote {body.action} at ({x}, {y}) from {actor_label}.")
            return {"ok": True, "action": body.action, "x": x, "y": y, "detail": detail}

        if body.action == "key":
            normalized_key = _validate_remote_key(body.key)
            if guard.dry_run_active():
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": "key",
                    "key": normalized_key,
                    "detail": f"DRY RUN: would press {normalized_key}.",
                }
            try:
                detail = tasks_windows.press_key(normalized_key)
            except Exception as error:
                raise HTTPException(status_code=409, detail=str(error))
            plane.record(f"Remote key '{normalized_key}' from {actor_label}.")
            return {"ok": True, "action": "key", "key": normalized_key, "detail": detail}

        if body.action == "drag":
            if None in (body.x_ratio, body.y_ratio, body.end_x_ratio, body.end_y_ratio):
                raise HTTPException(
                    status_code=400,
                    detail="x_ratio, y_ratio, end_x_ratio, and end_y_ratio are required for drag.",
                )
            width, height = _screen_dimensions()
            sx = max(0, min(width - 1, int(round(float(body.x_ratio) * max(1, width - 1)))))
            sy = max(0, min(height - 1, int(round(float(body.y_ratio) * max(1, height - 1)))))
            ex = max(0, min(width - 1, int(round(float(body.end_x_ratio) * max(1, width - 1)))))
            ey = max(0, min(height - 1, int(round(float(body.end_y_ratio) * max(1, height - 1)))))
            if guard.dry_run_active():
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": "drag",
                    "detail": f"DRY RUN: would drag ({sx}, {sy}) -> ({ex}, {ey}).",
                }
            try:
                detail = tasks_windows.drag_and_drop(sx, sy, ex, ey)
            except Exception as error:
                raise HTTPException(status_code=409, detail=str(error))
            plane.record(f"Remote drag ({sx}, {sy}) -> ({ex}, {ey}) from {actor_label}.")
            return {"ok": True, "action": "drag", "detail": detail}

        if body.action == "scroll":
            if body.clicks is None or int(body.clicks) == 0:
                raise HTTPException(status_code=400, detail="clicks (non-zero) is required for scroll.")
            clicks = int(body.clicks)
            if guard.dry_run_active():
                return {
                    "ok": True,
                    "dry_run": True,
                    "action": "scroll",
                    "clicks": clicks,
                    "detail": f"DRY RUN: would scroll {clicks}.",
                }
            try:
                detail = tasks_windows.scroll(clicks)
            except Exception as error:
                raise HTTPException(status_code=409, detail=str(error))
            plane.record(f"Remote scroll ({clicks}) from {actor_label}.")
            return {"ok": True, "action": "scroll", "clicks": clicks, "detail": detail}

        text = str(body.text or "")
        if not text:
            raise HTTPException(status_code=400, detail="text is required for type action.")
        if guard.dry_run_active():
            return {
                "ok": True,
                "dry_run": True,
                "action": "type",
                "detail": f"DRY RUN: would type {len(text)} character(s).",
            }
        try:
            detail = tasks_windows.type_text(text)
        except Exception as error:
            raise HTTPException(status_code=409, detail=str(error))
        plane.record(f"Remote typed {len(text)} character(s) from {actor_label}.")
        return {"ok": True, "action": "type", "detail": detail}

    @app.get("/api/system/clipboard", tags=["system"])
    def get_remote_clipboard():
        from assistant import clipboard_history
        import pyperclip

        _guard_not_stopped(plane)
        if not get_setting_fn("remote_screen_enabled", True):
            raise HTTPException(status_code=403, detail="Remote screen control is disabled.")
        try:
            content = str(pyperclip.paste() or "")
        except Exception as error:
            raise HTTPException(status_code=503, detail=f"Could not read clipboard: {error}")

        if clipboard_history.looks_secret(content):
            return {
                "ok": True,
                "text": "",
                "redacted": True,
                "reason": "PC clipboard contains a secret or token and was withheld.",
            }
        return {"ok": True, "text": content, "redacted": False}

    @app.post("/api/system/clipboard", tags=["system"])
    def set_remote_clipboard(request: Request, body: ClipboardRequest):
        from assistant import clipboard_history, tasks_windows
        import pyperclip

        _guard_not_stopped(plane)
        if not get_setting_fn("remote_screen_enabled", True):
            raise HTTPException(status_code=403, detail="Remote screen control is disabled.")

        device = getattr(request.state, "device", None)
        actor_label = device.name if device else "this computer"
        if guard.dry_run_active():
            return {
                "ok": True,
                "dry_run": True,
                "pasted": bool(body.paste),
                "detail": f"DRY RUN: would copy {len(body.text)} char(s) to PC clipboard.",
            }
        try:
            pyperclip.copy(body.text)
            clipboard_history.record_clipboard_entry(body.text, source="remote")
            pasted_detail = ""
            if body.paste:
                pasted_detail = tasks_windows.press_key("ctrl+v")
        except Exception as error:
            raise HTTPException(status_code=409, detail=str(error))
        plane.record(
            f"Synced {len(body.text)} character(s) to PC clipboard from {actor_label}"
            + (" and pasted." if body.paste else ".")
        )
        return {"ok": True, "pasted": bool(body.paste), "detail": pasted_detail or "Copied to PC clipboard."}

    @app.post("/api/system/voice", tags=["system"])
    async def transcribe_remote_voice(request: Request, file: UploadFile = File(...)):
        _guard_not_stopped(plane)
        audio_bytes = await file.read(_MAX_VOICE_BYTES + 1)
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Audio recording was empty.")
        if len(audio_bytes) > _MAX_VOICE_BYTES:
            raise HTTPException(status_code=413, detail="Audio recording is too large (15 MB limit).")
        try:
            text, engine = await asyncio.to_thread(
                _transcribe_audio_bytes,
                audio_bytes,
                file.filename or "voice.m4a",
            )
        except Exception as error:
            raise HTTPException(status_code=503, detail=f"Voice transcription failed: {error}")

        device = getattr(request.state, "device", None)
        plane.record(
            f"Transcribed phone voice note via {engine} for {device.name if device else 'this computer'}."
        )
        return {"ok": True, "text": text, "engine": engine}
