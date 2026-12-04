"""Desktop window and input automation.

Moved out of system_tasks as-is (roadmap R4.4): window finding and focus,
clicks and typing, and the window organisers. App launching and closing moved
on to tasks_apps and are re-exported here. The clickable-element scans and
screen reading live in tasks_windows_uia (roadmap R4.4) and are re-exported
here too. Every call into a sibling task or a shared OS primitive goes
through the system_tasks namespace, so tests patching
assistant.system_tasks.<name> keep working - and system_tasks re-exports
every name here, so its callers do not change at all.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

import json
import os
import platform
import re
import shlex
import subprocess
import time
import urllib.parse

# assistant.system_tasks re-exports from this module at the bottom, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


system_tasks = _LazyModule("assistant.system_tasks")

# The UIA scan layer lives in its own module now (roadmap R4.4); these
# re-exports keep system_tasks and every other caller unchanged.
from assistant.tasks_windows_uia import (  # noqa: E402,F401
    _CONSOLE_ALIASES,
    _CONSOLE_WINDOW_CLASSES,
    _append_ocr_page_entries,
    _clickable_control_types,
    _is_chromium_window,
    _is_console_window,
    _is_page_content,
    _label_match_score,
    _nudge_accessibility,
    _prepare_window_for_scan,
    choose_from_list,
    click_element,
    find_and_click_text,
    get_clickable_elements,
    read_screen,
    write_to_screen_line,
)



def click_at(x, y):
    """Clicks at the specified X, Y coordinates."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.click(x=int(x), y=int(y))
    return f"Clicked at ({int(x)}, {int(y)})."

def double_click_at(x, y):
    """Double-clicks at the specified X, Y coordinates (opens files, selects a word)."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.doubleClick(x=int(x), y=int(y))
    return f"Double-clicked at ({int(x)}, {int(y)})."

def right_click_at(x, y):
    """Right-clicks at the specified X, Y coordinates to open a context menu."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.rightClick(x=int(x), y=int(y))
    return f"Right-clicked at ({int(x)}, {int(y)})."

def move_mouse(x, y):
    """Moves the mouse pointer without clicking (triggers hover menus and tooltips)."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.moveTo(int(x), int(y), duration=0.15)
    return f"Moved mouse to ({int(x)}, {int(y)})."

def type_text(text, window_title=None):
    """Types the given text automatically into the active window (or specified window_title)."""
    system_tasks._ensure_com()
    target_win = window_title or _LAST_OPENED_APP
    if target_win:
        system_tasks.focus_window(target_win)
        time.sleep(0.2)
    pyautogui = system_tasks._get_pyautogui()
    body = str(text)

    # A small model reaches for the tool it knows. Asked to select all and
    # delete, it has been observed calling this with "Ctrl+A\nCtrl+Delete" as
    # the text, which would type those characters into the user's document
    # instead of pressing the shortcuts. When the argument is nothing but key
    # combinations, do the thing that was obviously meant.
    chords = system_tasks._shortcut_sequence(body)
    if chords:
        return " ".join(system_tasks.press_key(chord) for chord in chords)

    # If text contains non-ASCII characters, emojis, or symbols, use clipboard paste for 100% fidelity
    needs_clipboard = any(ord(c) > 127 for c in body) or any(c in body for c in "@#%&~`|<>^")
    if needs_clipboard:
        try:
            import pyperclip
            pyperclip.copy(body)
            pyautogui.hotkey("ctrl", "v")
            return f"Typed {len(body)} characters."
        except Exception:
            logger.debug("best-effort step failed (line 722)", exc_info=True)

    pyautogui.write(body, interval=0.01)
    return f"Typed {len(body)} characters."


# Modifiers that make a keystroke a shortcut rather than something typeable.
_MODIFIER_KEYS = frozenset({"ctrl", "alt", "shift", "win", "command"})

# The keys a shortcut can end on, spelled out rather than guessed at by length,
# so "ctrl+delete" is a chord while "sales+marketing" stays two words.
_NAMED_KEYS = frozenset({
    "enter", "esc", "tab", "space", "backspace", "delete", "insert",
    "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
    "capslock", "printscreen", "pause",
})


def _shortcut_sequence(text):
    """The chords in `text` if it is only key combinations, otherwise empty.

    One per line, so "Ctrl+A\\nCtrl+Delete" presses both in order. Any line
    that is ordinary text disqualifies the whole argument, which then gets
    typed exactly as given.
    """
    lines = [line for line in str(text).splitlines() if line.strip()]
    if not lines or len(lines) > 4:
        return []
    if all(system_tasks._looks_like_shortcut(line) for line in lines):
        return [line.strip() for line in lines]
    return []


def _looks_like_shortcut(text):
    """True when the text is only a key combination, e.g. "ctrl+s", "Alt + F4".

    Deliberately narrow. Real prose to type never consists solely of a
    modifier joined to one short key, so this cannot swallow a genuine
    sentence: "Ctrl+A then type this" keeps its words and gets typed.
    """
    candidate = str(text).strip()
    if not candidate or len(candidate) > 24 or "+" not in candidate:
        return False
    # Spaces are allowed only as padding around the joiner. Anything left over
    # means there are separate words here, which makes this text, not a chord.
    if re.search(r"\s", re.sub(r"\s*\+\s*", "+", candidate)):
        return False
    keys = system_tasks._normalise_keys(candidate)
    if not 2 <= len(keys) <= 4:
        return False
    # At least one modifier, so "2+2" is still typed as written.
    if not any(key in _MODIFIER_KEYS for key in keys):
        return False
    return all(key in _MODIFIER_KEYS
               or key in _NAMED_KEYS
               or len(key) == 1
               or re.fullmatch(r"f\d{1,2}", key)
               for key in keys)

# pyautogui expects the modifier spelling used by the OS, but a language model
# will happily say "control", "win" or "cmd". Normalise before pressing.
_KEY_ALIASES = {
    "control": "ctrl", "ctl": "ctrl",
    "windows": "win", "super": "win", "meta": "win",
    "cmd": "command" if platform.system() == "Darwin" else "win",
    "option": "alt", "return": "enter", "escape": "esc",
    "del": "delete", "pgup": "pageup", "pgdn": "pagedown",
    "spacebar": "space", "capslock": "capslock",
}


def _normalise_keys(raw):
    """Turn 'Ctrl + S', 'control-s' or ['ctrl','s'] into ['ctrl', 's']."""
    if isinstance(raw, (list, tuple)):
        parts = [str(p) for p in raw]
    else:
        parts = re.split(r"[+\-\s]+", str(raw))
    keys = []
    for part in parts:
        clean = part.strip().lower()
        if clean:
            keys.append(_KEY_ALIASES.get(clean, clean))
    return keys


def press_key(key):
    """Presses a key, or a combination like 'ctrl+s' / 'alt+f4' / 'win+r'."""
    pyautogui = system_tasks._get_pyautogui()
    keys = system_tasks._normalise_keys(key)

    if not keys:
        return "No key was given."

    if len(keys) == 1:
        pyautogui.press(keys[0])
    else:
        # hotkey holds the modifiers down for the final key, which is what
        # shortcuts such as ctrl+shift+esc actually require.
        pyautogui.hotkey(*keys)

    return f"Pressed {'+'.join(keys)}."


def press_hotkey(keys):
    """Presses a keyboard shortcut such as 'ctrl+s', 'alt+tab' or 'win+r'."""
    return system_tasks.press_key(keys)


def wait(seconds=1.0):
    """Pauses briefly so the interface can catch up before the next step."""
    import time
    try:
        duration = float(seconds)
    except (TypeError, ValueError):
        duration = 1.0
    # A tool call should never be able to stall the assistant for minutes.
    duration = max(0.0, min(30.0, duration))
    time.sleep(duration)
    return f"Waited {duration:g} seconds."

def _foreground_window_bounds():
    """Bounds of the window in focus, or None when they cannot be read.

    Used to keep an OCR fallback click inside the window the user is working
    in. Scanning the whole desktop is how the word "Horror" got clicked in an
    unrelated window while a Netflix task was running.
    """
    try:
        import uiautomation as auto
        control = auto.GetForegroundControl()
        rect = control.BoundingRectangle
        values = (rect.left, rect.top, rect.right, rect.bottom)
        if not all(isinstance(value, (int, float)) for value in values):
            return None
        left, top, right, bottom = (int(value) for value in values)
        if right <= left or bottom <= top:
            return None
        return left, top, right, bottom
    except Exception:
        return None
def scroll(clicks):
    """Scrolls the mouse wheel up (positive) or down (negative)."""
    import pyautogui
    try:
        pyautogui.scroll(clicks)
        return f"Scrolled {clicks} units."
    except Exception as e:
        return f"Scroll failed: {e}"

def drag_and_drop(start_x, start_y, end_x, end_y):
    """Drags the mouse from a start coordinate to an end coordinate."""
    import pyautogui
    try:
        pyautogui.moveTo(start_x, start_y)
        pyautogui.dragTo(end_x, end_y, duration=0.5)
        return f"Dragged from ({start_x},{start_y}) to ({end_x},{end_y})."
    except Exception as e:
        return f"Drag and drop failed: {e}"




def _list_windows_macos():
    """Window titles via AppleScript System Events."""
    rc, out = system_tasks._osascript(
        'tell application "System Events" to get name of every window of '
        "(every process whose background only is false)")
    if rc != 0:
        return ("Could not list windows. macOS automation needs permission: "
                "System Settings > Privacy & Security > Accessibility.")
    names = [part.strip() for part in out.split(",") if part.strip()]
    if not names:
        return "No open application windows were found."
    rc_fg, front = system_tasks._osascript(
        'tell application "System Events" to get name of first window of '
        "(first process whose frontmost is true)")
    rows = []
    for name in names:
        mark = "  <- currently in focus" if (rc_fg == 0 and name == front) else ""
        rows.append(f"- '{name}'{mark}")
    return "Open windows:\n" + "\n".join(rows)


def _list_windows_linux():
    """Window titles via wmctrl, falling back to xdotool."""
    if system_tasks._have_tool("wmctrl"):
        rc, out = system_tasks._run_capture(["wmctrl", "-l"])
        if rc == 0:
            rows = []
            for line in out.splitlines():
                parts = line.split(None, 3)
                if len(parts) == 4 and parts[3].strip():
                    rows.append(f"- '{parts[3].strip()}'")
            if rows:
                return "Open windows:\n" + "\n".join(rows)
            return "No open application windows were found."
    if system_tasks._have_tool("xdotool"):
        rc, out = system_tasks._run_capture(
            ["xdotool", "search", "--onlyvisible", "--name", ""])
        if rc == 0:
            rows = []
            for wid in out.split()[:50]:
                _, name = system_tasks._run_capture(["xdotool", "getwindowname", wid])
                if name.strip():
                    rows.append(f"- '{name.strip()}'")
            if rows:
                return "Open windows:\n" + "\n".join(rows)
            return "No open application windows were found."
    return ("Could not list windows. Install a window tool: "
            "`sudo apt install wmctrl` or `sudo apt install xdotool`.")


def list_windows():
    """Lists the open application windows so a task can be pointed at the right one."""
    if system_tasks.get_os() == "darwin":
        return system_tasks._list_windows_macos()
    if system_tasks.get_os() == "linux":
        return system_tasks._list_windows_linux()
    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    try:
        current_pid = os.getpid()
        rows = []
        try:
            foreground = auto.GetForegroundControl()
            foreground_name = foreground.Name if foreground else ""
        except Exception:
            foreground_name = ""

        for w in auto.GetRootControl().GetChildren():
            if w.ControlType != auto.ControlType.WindowControl:
                continue
            name = (w.Name or "").strip()
            if not name or w.ProcessId == current_pid:
                continue
            rect = w.BoundingRectangle
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            marker = "  <- currently in focus" if name == foreground_name else ""
            rows.append(f"- '{name}'{marker}")

        if not rows:
            return "No open application windows were found."
        return "Open windows:\n" + "\n".join(rows)
    except Exception as e:
        return f"Failed to list windows: {e}"


def _find_window(title):
    """Best-effort lookup of a top-level window by (partial) title or app alias."""
    system_tasks._ensure_com()
    import uiautomation as auto

    wanted = str(title).strip().lower()
    current_pid = os.getpid()
    windows = []
    for w in auto.GetRootControl().GetChildren():
        if w.ControlType == auto.ControlType.WindowControl and w.ProcessId != current_pid:
            windows.append(w)

    # A terminal's title is its command line, which can contain any word - a
    # probe run as `python probe.py Netflix` made `_find_window("Netflix")`
    # match the console itself. Terminals only answer to terminal names.
    def eligible(w):
        return wanted in _CONSOLE_ALIASES or not system_tasks._is_console_window(w)

    # 1. Exact title match
    for w in windows:
        if (w.Name or "").strip().lower() == wanted and eligible(w):
            return w

    # 2. Substring title match
    for w in windows:
        name_lower = (w.Name or "").strip().lower()
        if name_lower and wanted in name_lower and eligible(w):
            return w

    # 3. Known app aliases (terminal/cmd, notepad, calc, etc.)
    if wanted in ("cmd", "terminal", "command prompt"):
        for w in windows:
            name_lower = (w.Name or "").lower()
            if "cmd" in name_lower or "command prompt" in name_lower or "terminal" in name_lower or w.ClassName == "CASCADIA_HOSTING_WINDOW_CLASS":
                return w

    if wanted in ("calc", "calculator"):
        for w in windows:
            if "calc" in (w.Name or "").lower():
                return w

    if wanted in ("notepad",):
        for w in windows:
            if "notepad" in (w.Name or "").lower() or w.ClassName == "Notepad":
                return w

    return None


def _focus_window_macos(title):
    """Bring the first window whose title contains the text to the front."""
    wanted = system_tasks._as_quote(title)
    script = ('tell application "System Events" to set frontmost of '
              f'(first process whose name of its windows contains "{wanted}")'
              " to true")
    rc, _out = system_tasks._osascript(script)
    if rc != 0:
        return (f"No open window matches '{title}'. Use list_windows to see "
                f"what is available. (macOS automation also needs Accessibility "
                f"permission: System Settings > Privacy & Security.)")
    import time
    time.sleep(0.4)
    _rc, front = system_tasks._osascript(
        'tell application "System Events" to get name of first window of '
        "(first process whose frontmost is true)")
    shown = front if front else title
    return f"Focused the window '{shown}'."


def _focus_window_linux(title):
    """Bring a window to the front by (partial) title."""
    if system_tasks._have_tool("wmctrl"):
        rc, _out = system_tasks._run_capture(["wmctrl", "-a", str(title)])
        if rc == 0:
            return f"Focused the window matching '{title}'."
    if system_tasks._have_tool("xdotool"):
        rc, _out = system_tasks._run_capture(
            ["xdotool", "search", "--onlyvisible", "--name", str(title),
             "windowactivate"])
        if rc == 0:
            return f"Focused the window matching '{title}'."
        return (f"No open window matches '{title}'. Use list_windows to see "
                f"what is available.")
    return ("Could not focus windows. Install a window tool: "
            "`sudo apt install wmctrl` or `sudo apt install xdotool`.")


def _close_window_macos(title=None):
    """Close a window via Cmd+W after focusing it (no title = frontmost)."""
    if title:
        focused = system_tasks._focus_window_macos(title)
        if focused.startswith("No open window matches"):
            return focused
    rc, _out = system_tasks._osascript(
        'tell application "System Events" to keystroke "w" using command down')
    if rc != 0:
        return ("Could not close the window. macOS automation needs "
                "Accessibility permission: System Settings > Privacy & Security.")
    if title:
        return f"Closed the window '{title}'."
    return "Closed the front window."


def _close_window_linux(title=None):
    """Close a window by (partial) title, or the active one."""
    if title:
        if system_tasks._have_tool("wmctrl"):
            rc, _out = system_tasks._run_capture(["wmctrl", "-c", str(title)])
            if rc == 0:
                return f"Closed the window '{title}'."
        if system_tasks._have_tool("xdotool"):
            rc, _out = system_tasks._run_capture(
                ["xdotool", "search", "--onlyvisible", "--name", str(title),
                 "windowclose"])
            if rc == 0:
                return f"Closed the window '{title}'."
            return (f"No open window matches '{title}'. Use list_windows to "
                    f"see what is available.")
        return ("Could not close windows. Install a window tool: "
                "`sudo apt install wmctrl` or `sudo apt install xdotool`.")
    if system_tasks._have_tool("xdotool"):
        rc, _out = system_tasks._run_capture(["xdotool", "getactivewindow", "windowclose"])
        if rc == 0:
            return "Closed the front window."
    return ("Could not close the front window. Install xdotool: "
            "`sudo apt install xdotool`.")


def focus_window(title):
    """Brings a window to the front by title, so clicks and typing land in the right app."""
    if system_tasks.get_os() == "darwin":
        return system_tasks._focus_window_macos(title)
    if system_tasks.get_os() == "linux":
        return system_tasks._focus_window_linux(title)
    system_tasks._ensure_com()
    try:
        import uiautomation as auto  # noqa: F401
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    import time
    try:
        win = system_tasks._find_window(title)
        if not win:
            return f"No open window matches '{title}'. Use list_windows to see what is available."

        # If window is minimized, restore it first so coordinates and clicks become valid
        try:
            pattern = win.GetWindowPattern()
            if pattern and hasattr(pattern, "WindowVisualState"):
                if pattern.WindowVisualState == auto.WindowVisualState.Minimized:
                    pattern.SetWindowVisualState(auto.WindowVisualState.Normal)
            elif hasattr(win, "ShowWindow"):
                win.ShowWindow(auto.SW.Restore)
        except Exception:
            logger.debug("ignored failure", exc_info=True)

        if getattr(win, "NativeWindowHandle", None):
            system_tasks.activate_window(win.NativeWindowHandle)
        win.SetActive()
        try:
            win.SetTopmost(False)
        except Exception:
            logger.debug("ignored failure", exc_info=True)
        time.sleep(0.4)
        return f"Focused the window '{win.Name}'."
    except Exception as e:
        return f"Failed to focus window: {e}"



def close_window(title=None):
    """Closes a window by title, or the window in focus when no title is given."""
    if system_tasks.get_os() == "darwin":
        return system_tasks._close_window_macos(title)
    if system_tasks.get_os() == "linux":
        return system_tasks._close_window_linux(title)
    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    try:
        current_pid = os.getpid()
        if title:
            win = system_tasks._find_window(title)
            if not win:
                return f"No open window matches '{title}'. Use list_windows to see what is available."
        else:
            win = auto.GetForegroundControl()
            # Never let a "close the window" instruction close the assistant.
            if not win or win.ProcessId == current_pid:
                return "The window in focus belongs to VAVE, so it was left alone. Name the window to close instead."

        name = win.Name
        try:
            win.GetWindowPattern().Close()
        except Exception:
            win.SetActive()
            system_tasks.press_key("alt+f4")
        return f"Closed the window '{name}'."
    except Exception as e:
        return f"Failed to close window: {e}"


def snap_window(app_name, position="left"):
    """
    Snaps or repositions an application window to an organized desktop layout.
    Supported positions:
      - 'left': snap to left half of screen
      - 'right': snap to right half of screen
      - 'top': snap to top half of screen
      - 'bottom': snap to bottom half of screen
      - 'maximize', 'full', 'max': maximize window
      - 'minimize', 'min': minimize window
      - 'restore': restore window to normal size
      - 'center': position window centered taking ~75% screen
    """
    pos = str(position or "left").lower().strip()
    system = system_tasks.get_os()

    if system != "windows":
        return f"Window snapping is currently only supported on Windows (detected {system})."

    system_tasks._ensure_com()
    import uiautomation as auto
    import ctypes
    from ctypes import wintypes

    clean_target = str(app_name or "").strip()
    if not clean_target:
        return "Please specify an application name or window title to snap."

    # Find the target window
    window = None
    if clean_target.lower() in ("current", "active", "this", "foreground"):
        try:
            window = auto.GetForegroundControl()
        except Exception:
            window = None
    else:
        window = system_tasks._find_window(clean_target)

    if not window:
        return f"Could not find open window matching '{clean_target}'. Use list_windows to see active windows."

    hwnd = getattr(window, "NativeWindowHandle", None)
    if not hwnd or hwnd == 0:
        return f"Window '{window.Name}' does not have a valid native window handle."

    user32 = ctypes.windll.user32

    # Window ShowWindow constants
    SW_RESTORE = 9
    SW_MAXIMIZE = 3
    SW_MINIMIZE = 6
    HWND_TOP = 0
    SWP_SHOWWINDOW = 0x0040

    if pos in ("maximize", "max", "full"):
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
        system_tasks.activate_window(hwnd)
        return f"Maximized '{window.Name}'."

    if pos in ("minimize", "min"):
        user32.ShowWindow(hwnd, SW_MINIMIZE)
        return f"Minimized '{window.Name}'."

    if pos in ("restore", "normal"):
        user32.ShowWindow(hwnd, SW_RESTORE)
        system_tasks.activate_window(hwnd)
        return f"Restored '{window.Name}' to normal size."

    # Query work area for the monitor where the window currently resides
    screen_x, screen_y, screen_w, screen_h = 0, 0, 0, 0
    try:
        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        MONITOR_DEFAULTTONEAREST = 2
        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            screen_x = mi.rcWork.left
            screen_y = mi.rcWork.top
            screen_w = mi.rcWork.right - mi.rcWork.left
            screen_h = mi.rcWork.bottom - mi.rcWork.top
    except Exception:
        logger.debug("ignored failure", exc_info=True)

    if screen_w <= 0 or screen_h <= 0:
        # Fallback to primary work area
        SPI_GETWORKAREA = 0x0030
        rect = wintypes.RECT()
        if not user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            rect.left = 0
            rect.top = 0
            rect.right = user32.GetSystemMetrics(0)  # SM_CXSCREEN
            rect.bottom = user32.GetSystemMetrics(1)  # SM_CYSCREEN
        screen_x = rect.left
        screen_y = rect.top
        screen_w = rect.right - rect.left
        screen_h = rect.bottom - rect.top

    # Ensure window is restored before moving (maximized windows cannot be repositioned with SetWindowPos)
    user32.ShowWindow(hwnd, SW_RESTORE)

    if pos in ("left", "half_left"):
        target_x = screen_x
        target_y = screen_y
        target_w = screen_w // 2
        target_h = screen_h
        desc = "left half"
    elif pos in ("right", "half_right"):
        target_x = screen_x + (screen_w // 2)
        target_y = screen_y
        target_w = screen_w - (screen_w // 2)
        target_h = screen_h
        desc = "right half"
    elif pos in ("top", "half_top"):
        target_x = screen_x
        target_y = screen_y
        target_w = screen_w
        target_h = screen_h // 2
        desc = "top half"
    elif pos in ("bottom", "half_bottom"):
        target_x = screen_x
        target_y = screen_y + (screen_h // 2)
        target_w = screen_w
        target_h = screen_h - (screen_h // 2)
        desc = "bottom half"
    elif pos in ("center", "middle"):
        target_w = int(screen_w * 0.75)
        target_h = int(screen_h * 0.75)
        target_x = screen_x + (screen_w - target_w) // 2
        target_y = screen_y + (screen_h - target_h) // 2
        desc = "center"
    else:
        return f"Unknown position '{position}'. Use 'left', 'right', 'top', 'bottom', 'maximize', 'minimize', or 'center'."

    # Apply placement
    user32.SetWindowPos(hwnd, HWND_TOP, target_x, target_y, target_w, target_h, SWP_SHOWWINDOW)
    system_tasks.activate_window(hwnd)
    return f"Snapped '{window.Name}' to {desc} ({target_w}x{target_h} at {target_x},{target_y})."


def organize_workspace(left_app, right_app):
    """
    Organizes the desktop into a side-by-side split workspace.
    Ensures both applications are running (launches them if necessary),
    snaps left_app to the left half of the display, and snaps right_app to the right half.
    """
    system = system_tasks.get_os()
    if system != "windows":
        return f"Workspace organization is currently only supported on Windows (detected {system})."

    clean_left = str(left_app or "").strip()
    clean_right = str(right_app or "").strip()
    if not clean_left or not clean_right:
        return "Please specify both left and right applications (e.g. organize_workspace('code', 'cmd'))."

    import time

    # 1. Ensure left app is open
    left_win = system_tasks._find_window(clean_left)
    if not left_win:
        system_tasks.open_app(clean_left)
        for _ in range(6):
            time.sleep(0.5)
            left_win = system_tasks._find_window(clean_left)
            if left_win:
                break

    # 2. Ensure right app is open
    right_win = system_tasks._find_window(clean_right)
    if not right_win:
        system_tasks.open_app(clean_right)
        for _ in range(6):
            time.sleep(0.5)
            right_win = system_tasks._find_window(clean_right)
            if right_win:
                break

    # 3. Snap left app to left half
    res_left = system_tasks.snap_window(clean_left, "left")
    time.sleep(0.3)

    # 4. Snap right app to right half
    res_right = system_tasks.snap_window(clean_right, "right")
    time.sleep(0.3)

    left_name = getattr(left_win, "Name", clean_left) if left_win else clean_left
    right_name = getattr(right_win, "Name", clean_right) if right_win else clean_right

    # Honest report: a snap can fail (window closed itself, position
    # unsupported) - claiming both landed would be a lie the desktop shows.
    failed = [f"'{name}' did not snap: {detail}"
              for name, detail in ((left_name, res_left), (right_name, res_right))
              if isinstance(detail, str) and detail.startswith(("Could not", "Please", "Window snapping"))]
    if failed:
        return f"Workspace partly organized: {'; '.join(failed)}"
    return f"Workspace organized: '{left_name}' snapped to left half, '{right_name}' snapped to right half."


# --- Re-exports ----------------------------------------------------------
# App launching lives in its own module now (moved out as-is); every name
# below still resolves from here, and system_tasks re-exports from this
# module, so nothing above either layer changes at all.
from assistant.tasks_apps import (  # noqa: E402,F401
    COMMON_APP_STOPWORDS, _LAST_OPENED_APP, _STARTAPPS_CACHE,
    _STARTAPPS_CACHE_TIME, _find_installed_app, _find_store_app_aumid,
    _get_windows_start_apps, _launch_store_app, activate_window, close_app,
    get_active_window_title, open_app, warm_app_index,
)
