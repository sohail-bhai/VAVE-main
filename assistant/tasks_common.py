"""Shared OS primitives for the task modules.

Moved out of system_tasks as-is (roadmap R4.4): the lazy GUI imports,
the OS detector, the tool probe, the process runner and the COM
initialiser every desktop task leans on. Calls between these helpers go
through the system_tasks namespace, so tests patching
assistant.system_tasks.<name> keep working.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

import platform

# The functions below are reached through the system_tasks facade so that
# existing patches (assistant.system_tasks._ensure_com and friends) apply.
import assistant.system_tasks as system_tasks




def _get_pyautogui():
    import pyautogui
    pyautogui.FAILSAFE = False
    return pyautogui


def _get_psutil():
    import psutil
    return psutil

def get_os():
    return platform.system().lower()

def clamp_number(value, minimum=0, maximum=100):
    return max(minimum, min(maximum, int(value)))

# Cache for helper-binary detection so every call does not stat the disk.
_TOOL_CACHE = {}


def _have_tool(name):
    """Whether a helper binary exists on PATH. Results are cached."""
    if name not in _TOOL_CACHE:
        try:
            import shutil
            _TOOL_CACHE[name] = shutil.which(name) is not None
        except Exception:
            _TOOL_CACHE[name] = False
    return _TOOL_CACHE[name]


def _run_capture(cmd, timeout=15):
    """Run a helper and return (returncode, stdout). Never raises.

    127 means the binary is missing. All platform backends below go through
    here so a missing xdotool or osascript becomes a message, not a crash.
    """
    import subprocess
    try:
        completed = subprocess.run(cmd, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace",
                                   timeout=timeout)
        return completed.returncode, (completed.stdout or "")
    except FileNotFoundError:
        return 127, ""
    except Exception as error:
        logger.debug(f"Helper {cmd[0] if cmd else '?'} failed: {error}")
        return 1, ""


def _as_quote(text):
    """Escape a string for AppleScript double quotes."""
    return str(text or "").replace("\\", "\\\\").replace('"', '\\"')


def _osascript(script, timeout=15):
    """Run AppleScript, returning (returncode, stripped stdout)."""
    rc, out = system_tasks._run_capture(["osascript", "-e", script], timeout=timeout)
    return rc, out.strip()


def _ensure_com():
    """Join the COM apartment and active desktop for this thread before touching UI Automation.

    Every UIA call needs it, and the assistant's tools run on worker threads
    that have not called it yet. Attaching to the interactive user desktop ("default")
    ensures background threads and subshells can see all application windows.
    """
    if system_tasks.get_os() == "windows":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            cur_desk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
            cur_name = ""
            if cur_desk:
                buf = ctypes.create_unicode_buffer(256)
                needed = ctypes.c_ulong()
                if user32.GetUserObjectInformationW(cur_desk, 2, buf, 512, ctypes.byref(needed)):
                    cur_name = str(buf.value or "").strip()
            # Keep any already-attached interactive/sandbox desktop intact so worker
            # or sandboxed processes stay on the same desktop as windows they launch.
            if not cur_name or cur_name.lower() in ("winlogon", "disconnect"):
                hdesk = user32.OpenInputDesktop(0, False, 0x01FF) or user32.OpenDesktopW("default", 0, False, 0x01FF)
                if hdesk:
                    try:
                        user32.SetThreadDesktop(hdesk)
                    finally:
                        user32.CloseDesktop(hdesk)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        # Not fatal on its own: uiautomation may already hold the apartment.
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
