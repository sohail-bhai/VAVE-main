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
import sys
import time
import urllib.parse

from assistant import clipboard_guard
from assistant.desktop_execution import (
    DesktopBlocked, active_execution, check_input, desktop_window_handles,
    probe_control, record_activation, selecting_window, window_title,
)
from assistant.execution_result import ActionResult, ActionStatus, Verification


class DesktopToolText(str):
    """String return carrying canonical ``ActionResult`` metadata.

    Mirrors ``BrowserToolText`` so ``execution_result.from_legacy()`` and
    ``guard.call()`` observe exact execution status (e.g. UNCERTAIN after a
    paste error or BLOCKED on ambiguous focus) without string-prefix guessing.
    """

    def __new__(cls, text: str, action_result: ActionResult):
        obj = super().__new__(cls, text)
        obj.action_result = action_result
        return obj


def _desktop_result(text: str, status: ActionStatus, tool: str,
                    detail: str = "",
                    verification: Verification = Verification.REPORTED) -> DesktopToolText:
    return DesktopToolText(
        text,
        ActionResult(
            status,
            tool=tool,
            summary=str(text)[:300],
            detail=str(detail)[:300],
            verification=verification,
        ),
    )


def _verify_target_foreground(target_win, expected_handle=None, expected_process=None):
    """Verify the intended standalone target window still holds focus.

    Fails closed: any unreadable foreground state, missing/invalid window
    handle, ambiguous match, process mismatch (handle reuse), or lookup error
    returns False so explicitly targeted input never lands in the wrong app.
    """
    os_name = system_tasks.get_os()
    if os_name == "darwin":
        wanted = str(target_win or "").strip().lower()
        if not wanted:
            return False
        try:
            rc, front = system_tasks._osascript(
                'tell application "System Events" to get name of first window of '
                "(first process whose frontmost is true)")
            return rc == 0 and bool(front) and wanted in str(front).lower()
        except Exception:
            logger.debug("macOS foreground verification failed.", exc_info=True)
            return False
    if os_name == "linux":
        wanted = str(target_win or "").strip().lower()
        if not wanted or not system_tasks._have_tool("xdotool"):
            return False
        try:
            rc, front = system_tasks._run_capture(["xdotool", "getactivewindow", "getwindowname"])
            return rc == 0 and bool(front) and wanted in str(front).lower()
        except Exception:
            logger.debug("Linux foreground verification failed.", exc_info=True)
            return False

    from assistant import desktop_execution
    try:
        fg_handle = desktop_execution.foreground_handle()
    except Exception:
        logger.debug("Foreground handle check failed; blocking targeted input.", exc_info=True)
        return False
    try:
        fg_int = int(fg_handle)
    except (TypeError, ValueError):
        return False
    if fg_int <= 0:
        return False

    if expected_handle is not None:
        try:
            exp_int = int(expected_handle)
        except (TypeError, ValueError):
            return False
        if exp_int <= 0 or fg_int != exp_int:
            return False
        if expected_process is not None:
            try:
                fg_id = desktop_execution.window_identity(fg_int)
            except Exception:
                logger.debug("Window identity check failed; blocking targeted input.", exc_info=True)
                return False
            if fg_id is None:
                return False
            try:
                if int(fg_id.process) != int(expected_process):
                    return False
            except (TypeError, ValueError):
                return False
        return True

    try:
        win = system_tasks._find_window(target_win)
    except AmbiguousWindow:
        return False
    except Exception:
        logger.debug("Target window lookup failed; blocking targeted input.", exc_info=True)
        return False
    if not win:
        return False
    handle = getattr(win, "NativeWindowHandle", None)
    try:
        win_int = int(handle)
    except (TypeError, ValueError):
        return False
    if win_int <= 0 or fg_int != win_int:
        return False
    win_pid = getattr(win, "ProcessId", None)
    if win_pid:
        try:
            fg_id = desktop_execution.window_identity(fg_int)
            if fg_id is not None and int(fg_id.process) != int(win_pid):
                return False
        except Exception:
            logger.debug("Process identity check failed; blocking targeted input.", exc_info=True)
            return False
    return True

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
    check_input(x, y)
    pyautogui.click(x=int(x), y=int(y))
    return f"Clicked at ({int(x)}, {int(y)})."

def double_click_at(x, y):
    """Double-clicks at the specified X, Y coordinates (opens files, selects a word)."""
    pyautogui = system_tasks._get_pyautogui()
    check_input(x, y)
    pyautogui.doubleClick(x=int(x), y=int(y))
    return f"Double-clicked at ({int(x)}, {int(y)})."

def right_click_at(x, y):
    """Right-clicks at the specified X, Y coordinates to open a context menu."""
    pyautogui = system_tasks._get_pyautogui()
    check_input(x, y)
    pyautogui.rightClick(x=int(x), y=int(y))
    return f"Right-clicked at ({int(x)}, {int(y)})."

def move_mouse(x, y):
    """Moves the mouse pointer without clicking (triggers hover menus and tooltips)."""
    pyautogui = system_tasks._get_pyautogui()
    check_input(x, y)
    pyautogui.moveTo(int(x), int(y), duration=0.15)
    return f"Moved mouse to ({int(x)}, {int(y)})."

def type_text(text, window_title=None):
    """Types literal text into the active window (or specified window_title).

    Literal typing is deliberately separated from shortcut execution: strings
    like "Ctrl+A" or "Ctrl+S" are typed as characters here. Use press_key() or
    press_hotkey() to execute keyboard shortcuts.
    """
    from assistant import call_context, execution_result
    system_tasks._ensure_com()
    call_context.check_cancelled()

    target_win = window_title or _LAST_OPENED_APP
    execution = active_execution()
    expected_handle = None
    expected_process = None
    if target_win and execution and execution.window and not execution.accepts(target_win):
        return _desktop_result(
            f"Blocked: window '{target_win}' is outside the current task.",
            ActionStatus.BLOCKED,
            tool="type_text",
        )
    if target_win and not execution:
        focus_res = system_tasks.focus_window(target_win)
        focus_outcome = execution_result.from_legacy("focus_window", focus_res)
        focus_text = str(focus_res or "")
        if not focus_outcome.ok or (
            focus_outcome.status is ActionStatus.SUCCEEDED
            and not focus_text.startswith("Focused the window")
        ):
            status = (
                focus_outcome.status
                if focus_outcome.status in (ActionStatus.BLOCKED, ActionStatus.UNSUPPORTED, ActionStatus.CANCELLED)
                else (ActionStatus.BLOCKED if "match '" in focus_text and focus_text.startswith("Two windows") else ActionStatus.FAILED)
            )
            return _desktop_result(
                f"Blocked typing into '{target_win}': {focus_text}",
                status,
                tool="type_text",
                detail=focus_text,
            )
        time.sleep(0.2)
        call_context.check_cancelled()
        expected_handle = getattr(focus_res, "target_handle", None)
        expected_process = getattr(focus_res, "target_process", None)
        if not _verify_target_foreground(
            target_win,
            expected_handle=expected_handle,
            expected_process=expected_process,
        ):
            return _desktop_result(
                f"Blocked typing into '{target_win}': foreground window changed or could not be verified before input.",
                ActionStatus.BLOCKED,
                tool="type_text",
            )

    def _still_on_target():
        if not target_win or execution:
            return True
        return _verify_target_foreground(
            target_win,
            expected_handle=expected_handle,
            expected_process=expected_process,
        )

    pyautogui = system_tasks._get_pyautogui()
    body = str(text)
    if body == "":
        return _desktop_result("Typed 0 characters.", ActionStatus.SUCCEEDED, tool="type_text",
                               verification=Verification.VERIFIED)

    call_context.check_cancelled()

    # If text contains non-ASCII characters, emojis, or symbols, use clipboard
    # paste for fidelity, while preserving existing clipboard contents and
    # refusing to fall through to write() once paste dispatch has started.
    has_non_ascii = any(ord(c) > 127 for c in body)
    needs_clipboard = has_non_ascii or any(c in body for c in "@#%&~`|<>^")
    if needs_clipboard:
        snapshot = clipboard_guard.snapshot_clipboard()
        if not snapshot.is_safe_to_replace:
            if not has_non_ascii:
                # Clipboard holds images/files/rich data or is locked; fall back
                # to direct ASCII typing without mutating the clipboard.
                call_context.check_cancelled()
                check_input()
                if not _still_on_target():
                    return _desktop_result(
                        f"Blocked typing into '{target_win}': foreground window changed before input.",
                        ActionStatus.BLOCKED,
                        tool="type_text",
                    )
                pyautogui.write(body, interval=0.01)
                return _desktop_result(
                    f"Typed {len(body)} characters.",
                    ActionStatus.SUCCEEDED,
                    tool="type_text",
                )
            reason = (
                f"non-text clipboard data ({', '.join(snapshot.formats[:4])})"
                if snapshot.kind == "non_text"
                else (snapshot.error or "clipboard unavailable")
            )
            return _desktop_result(
                f"Blocked typing Unicode text because existing clipboard could not be preserved safely ({reason}).",
                ActionStatus.BLOCKED,
                tool="type_text",
                detail=reason,
            )

        copied = False
        copied_seq = None
        paste_attempted = False
        try:
            import pyperclip
            call_context.check_cancelled()
            check_input()
            if not _still_on_target():
                return _desktop_result(
                    f"Blocked typing into '{target_win}': foreground window changed before clipboard copy.",
                    ActionStatus.BLOCKED,
                    tool="type_text",
                )
            pyperclip.copy(body)
            copied = True
            copied_seq = clipboard_guard.current_sequence()
            call_context.check_cancelled()
            check_input()
            if not _still_on_target():
                return _desktop_result(
                    f"Blocked typing into '{target_win}': foreground window changed before paste.",
                    ActionStatus.BLOCKED,
                    tool="type_text",
                )
            paste_attempted = True
            _safe_hotkey(pyautogui, ("ctrl", "v"))
            return _desktop_result(
                f"Typed {len(body)} characters.",
                ActionStatus.SUCCEEDED,
                tool="type_text",
            )
        except (DesktopBlocked, call_context.Cancelled):
            raise
        except Exception as err:
            if paste_attempted:
                # Ctrl+V may already have delivered part or all of the text.
                # Never retry via pyautogui.write() and risk duplicate input.
                logger.warning("Clipboard paste failed during/after dispatch: %s", err)
                return _desktop_result(
                    f"Uncertain: clipboard paste raised an error ({err}); text may already have been pasted, so typing was not retried.",
                    ActionStatus.UNCERTAIN,
                    tool="type_text",
                    detail=str(err),
                )
            if has_non_ascii:
                return _desktop_result(
                    f"Failed: could not copy text to clipboard before paste ({err}).",
                    ActionStatus.FAILED,
                    tool="type_text",
                    detail=str(err),
                )
            logger.debug("Pre-paste clipboard copy failed for ASCII text; using write().", exc_info=True)
        finally:
            if copied:
                clipboard_guard.restore_clipboard(
                    snapshot,
                    expected_text=body,
                    expected_seq=copied_seq,
                )

    call_context.check_cancelled()
    check_input()
    if not _still_on_target():
        return _desktop_result(
            f"Blocked typing into '{target_win}': foreground window changed before input.",
            ActionStatus.BLOCKED,
            tool="type_text",
        )
    pyautogui.write(body, interval=0.01)
    return _desktop_result(f"Typed {len(body)} characters.", ActionStatus.SUCCEEDED, tool="type_text")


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


def _safe_hotkey(pyautogui, keys):
    """Run pyautogui.hotkey and release modifier keys if interrupted or raised."""
    try:
        pyautogui.hotkey(*keys)
    except BaseException:
        for mod in reversed(keys):
            if mod in _MODIFIER_KEYS:
                try:
                    pyautogui.keyUp(mod)
                except Exception:
                    logger.debug("Modifier cleanup failed for %s.", mod, exc_info=True)
        raise


def press_key(key):
    """Presses a key, or a combination like 'ctrl+s' / 'alt+f4' / 'win+r'."""
    from assistant import call_context
    call_context.check_cancelled()
    pyautogui = system_tasks._get_pyautogui()
    keys = system_tasks._normalise_keys(key)

    if not keys:
        return "No key was given."

    check_input()
    if len(keys) == 1:
        pyautogui.press(keys[0])
    else:
        # hotkey holds the modifiers down for the final key, which is what
        # shortcuts such as ctrl+shift+esc actually require.
        _safe_hotkey(pyautogui, keys)

    return f"Pressed {'+'.join(keys)}."


def press_hotkey(keys):
    """Presses a keyboard shortcut such as 'ctrl+s', 'alt+tab' or 'win+r'."""
    return system_tasks.press_key(keys)


def wait(seconds=1.0):
    """Pauses briefly so the interface can catch up before the next step."""
    import time
    from assistant import call_context
    try:
        duration = float(seconds)
    except (TypeError, ValueError):
        duration = 1.0
    # A tool call should never be able to stall the assistant for minutes.
    duration = max(0.0, min(30.0, duration))
    deadline = time.monotonic() + duration
    while True:
        call_context.check_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.1, remaining))
    return f"Waited {duration:g} seconds."

def _foreground_window_bounds():
    """Bounds of the window in focus, or None when they cannot be read.

    Used to keep an OCR fallback click inside the window the user is working
    in. Scanning the whole desktop is how the word "Horror" got clicked in an
    unrelated window while a Netflix task was running.
    """
    try:
        # The caller is often a worker thread; UIA needs COM on it.
        from assistant.tasks_common import _ensure_com
        _ensure_com()
        import uiautomation as auto
        execution = active_execution()
        control = (auto.ControlFromHandle(execution.require_foreground().handle)
                   if execution else auto.GetForegroundControl())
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
    from assistant import call_context
    try:
        call_context.check_cancelled()
        check_input(*pyautogui.position())
        pyautogui.scroll(clicks)
        return f"Scrolled {clicks} units."
    except (DesktopBlocked, call_context.Cancelled):
        raise
    except Exception as e:
        return f"Failed: Scroll failed: {e}"

def drag_and_drop(start_x, start_y, end_x, end_y):
    """Drags the mouse from a start coordinate to an end coordinate."""
    import pyautogui
    from assistant import call_context
    try:
        call_context.check_cancelled()
        check_input(start_x, start_y)
        check_input(end_x, end_y)
        pyautogui.moveTo(start_x, start_y)
        call_context.check_cancelled()
        check_input(start_x, start_y)
        check_input(end_x, end_y)
        try:
            pyautogui.dragTo(end_x, end_y, duration=0.5)
        except BaseException:
            try:
                pyautogui.mouseUp()
            except Exception:
                logger.debug("Mouse button cleanup failed after drag error.", exc_info=True)
            raise
        return f"Dragged from ({start_x},{start_y}) to ({end_x},{end_y})."
    except (DesktopBlocked, call_context.Cancelled):
        raise
    except Exception as e:
        return f"Failed: Drag and drop failed: {e}"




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


# A window's title is the easiest thing on the desktop to fake: any app can
# call its window "Netflix", and a browser tab's title is a page title that
# changes with the page. So a title alone never vouches for an identity -
# the process behind the window does. The tables below say what each known
# app runs as, and the browser rule below is why a tab cannot borrow an
# app's name.
_BROWSER_PROCESSES = frozenset({"chrome.exe", "msedge.exe", "firefox.exe",
                               "brave.exe", "opera.exe", "iexplore.exe"})
# These want browser windows, so any of them is a legitimate answer.
_BROWSER_WANTEDS = frozenset({"edge", "microsoft edge", "chrome",
                              "google chrome", "firefox", "brave", "opera"})
_TERMINAL_PROCESSES = frozenset({"cmd.exe", "powershell.exe", "pwsh.exe",
                                "windowsterminal.exe", "conhost.exe",
                                "bash.exe", "wt.exe"})
# (process image names, window classes) a window must belong to before its
# title is trusted. The sets are what this machine actually runs (checked
# against live windows): Netflix is both the Store app and its web app in
# Edge, Calculator is a Store app, Notepad is Notepad.
_CALC = (frozenset({"calculatorapp.exe", "calc.exe"}), frozenset({"calcframe"}))
_EDGE = (frozenset({"msedge.exe"}), ())
_CHROME = (frozenset({"chrome.exe"}), ())
_BRAVE = (frozenset({"brave.exe"}), ())
_EXPLORER = (frozenset({"explorer.exe"}), frozenset({"cabinetwclass"}))
_CODE = (frozenset({"code.exe"}), ())
_APP_IDENTITIES = {
    "notepad": (frozenset({"notepad.exe"}), frozenset({"notepad"})),
    "calc": _CALC, "calculator": _CALC,
    "netflix": (frozenset({"netflix.exe", "applicationframehost.exe",
                           "msedge.exe"}), ()),
    "edge": _EDGE, "microsoft edge": _EDGE,
    "chrome": _CHROME, "google chrome": _CHROME,
    "brave": _BRAVE, "brave browser": _BRAVE,
    "explorer": _EXPLORER, "file explorer": _EXPLORER, "file_explorer": _EXPLORER,
    "vscode": _CODE, "code": _CODE, "vs code": _CODE,
    "word": (frozenset({"winword.exe"}), ()),
    "excel": (frozenset({"excel.exe"}), ()),
    "powerpoint": (frozenset({"powerpnt.exe"}), ()),
}

# Alternate titles each app's window is known to carry. Anchored (whole
# title), never substring: "home - netflix" is the web app's browse page,
# "Netflix Prices - Wikipedia" is somebody's reading.
_WINDOW_ALIASES = {
    "calc": {"calculator"}, "calculator": {"calc"},
    "notepad": {"untitled - notepad"},
    "netflix": {"home - netflix", "movies - netflix", "netflix - microsoft edge"},
    "chatgpt": {
        "chatgpt - brave",
        "chatgpt - google chrome",
        "chatgpt - microsoft edge",
        "chatgpt - mozilla firefox",
        "chatgpt - opera",
    },
    "edge": {"microsoft edge"}, "chrome": {"google chrome"},
    "brave": {"brave browser"},
    "explorer": {"file explorer"}, "file_explorer": {"file explorer"},
    "cmd": {"command prompt", "terminal"},
    "command prompt": {"cmd", "terminal"},
    "terminal": {"command prompt", "cmd"},
    "powershell": {"windows powershell"},
}

class AmbiguousWindow(DesktopBlocked):
    """Two or more windows plausibly match a name, so the lookup asks.

    Guessing between them sends clicks and typing to a window the user did
    not mean, and the wrong window cannot tell that it was not meant. The
    message is the question VAVE speaks: it names every candidate so the
    user can answer with the exact name.
    """

    def __init__(self, wanted, windows):
        names = sorted({(w.Name or "").strip() for w in windows} - {""})
        listed = ", ".join(f"'{name}'" for name in names)
        super().__init__(
            f"Two windows match '{wanted}': {listed}. "
            f"Which window should I use? Say the exact name.")
        self.wanted = wanted
        self.names = names


def _process_name(window):
    """Best-effort process image name ("notepad.exe") behind a window.

    The name is read from the OS through the window's own handle and must
    agree with the pid the window reports, so a stale or fabricated handle
    cannot vouch for an identity. When nothing resolves (a protected
    process, a window that vanished), the caller treats the window as
    unverified rather than wrong: identity can clear a title, never invent
    one.
    """
    handle = getattr(window, "NativeWindowHandle", 0)
    pid = getattr(window, "ProcessId", 0)
    try:
        handle, pid = int(handle), int(pid)
    except Exception:
        return ""
    if not handle or not pid:
        return ""
    try:
        import win32process
        _thread, real_pid = win32process.GetWindowThreadProcessId(handle)
    except Exception:
        return ""
    if real_pid != pid:
        return ""
    try:
        psutil = system_tasks._get_psutil()
        return (psutil.Process(pid).name() or "").lower()
    except Exception:
        return ""


def _identity_matches(wanted, window, alias_titles):
    """Whether this window's app is one the name may mean.

    Resolved contrary evidence is what stops a title from winning in the
    wrong app: a test-app window called "notepad" runs the test app, and a
    browser tab called "Netflix" runs the browser. A browser window only
    ever vouches for a web app through an anchored alias title, because a
    tab's title belongs to the page, not to the app. When the process
    cannot be resolved the title stands as it always did.
    """
    proc = (_process_name(window) or "").lower()
    if not proc:
        return True
    name = (window.Name or "").strip().lower()
    cls = str(getattr(window, "ClassName", "") or "").lower()
    processes, classes = _APP_IDENTITIES.get(wanted, (frozenset(), frozenset()))
    if wanted in _CONSOLE_ALIASES:
        return _is_console_window(window) or proc in _TERMINAL_PROCESSES
    if proc in _BROWSER_PROCESSES and wanted not in _BROWSER_WANTEDS:
        if any(re.search(rf"\b{re.escape(b)}\b", wanted) for b in _BROWSER_WANTEDS):
            return True
        return name == wanted or name in alias_titles
    if proc in processes:
        return True
    if any(c and (c == cls or c in cls) for c in classes):
        return True
    if processes or classes:
        return False
    return True


def _eligible(wanted, window, alias_titles):
    # A terminal's title is its command line, which can contain any word - a
    # probe run as `python probe.py Netflix` made `_find_window("Netflix")`
    # match the console itself. Terminals only answer to terminal names.
    if wanted not in _CONSOLE_ALIASES and system_tasks._is_console_window(window):
        return False
    return _identity_matches(wanted, window, alias_titles)


def _class_matches(wanted, window):
    """Windows that answer to a name through their class rather than a title."""
    title = (getattr(window, "Name", None) or "").strip()
    if not title:
        return False
    cls = str(getattr(window, "ClassName", "") or "").lower()
    proc = (_process_name(window) or "").lower()
    if wanted == "notepad":
        return cls == "notepad"
    if wanted in ("calc", "calculator"):
        return cls == "calcframe"
    if wanted in ("explorer", "file explorer", "file_explorer"):
        return cls == "cabinetwclass"
    if wanted in ("brave", "brave browser"):
        return proc == "brave.exe"
    if wanted in _CONSOLE_ALIASES:
        return _is_console_window(window)
    return False


def _pick_window(wanted, windows, alias_titles, hint_fn=None):
    """The one window a name means, or a question when it means several.

    Matching is tiered the way a person reads: the exact name, then the
    known alternate titles for the app, then its window class, then a
    substring, then Chromium URL/page hints when available. Candidates below
    are already app-verified by _eligible.
    """
    plausible = [w for w in windows if _eligible(wanted, w, alias_titles)]
    tiers = (
        lambda w: (w.Name or "").strip().lower() == wanted,
        lambda w: (w.Name or "").strip().lower() in alias_titles,
        lambda w: _class_matches(wanted, w),
        lambda w: wanted in (w.Name or "").strip().lower(),
    )
    for matches in ([w for w in plausible if test(w)] for test in tiers):
        if len(matches) > 1:
            raise AmbiguousWindow(wanted, matches)
        if matches:
            return matches[0]

    if hint_fn is not None:
        from assistant.app_watcher import _score_browser_candidate
        explicit_browser = any(re.search(rf"\b{re.escape(b)}\b", wanted) for b in _BROWSER_WANTEDS)
        scored = []
        for w in windows:
            title_text = (w.Name or "").strip()
            if not title_text:
                continue
            proc = (_process_name(w) or "").lower()
            if proc and proc not in _BROWSER_PROCESSES and w not in plausible:
                continue
            hints = (hint_fn(w) or "").strip()
            if not hints:
                continue
            # Require actual URL/DOM hint evidence when a browser tab was rejected by _eligible,
            # so a generic page title mentioning an app name (e.g. "Netflix - Wikipedia") never wins.
            title_arg = title_text if (w in plausible or explicit_browser) else ""
            score = _score_browser_candidate(wanted, title_arg, hints)
            if score > 0:
                scored.append((score, w))
        if scored:
            top = max(item[0] for item in scored)
            top_matches = [item[1] for item in scored if item[0] == top]
            if len(top_matches) > 1:
                raise AmbiguousWindow(wanted, top_matches)
            return top_matches[0]
    return None


def _find_window(title):
    """Best-effort lookup of a top-level window by (partial) title or app alias."""
    system_tasks._ensure_com()
    import uiautomation as auto

    wanted = str(title).strip().lower()
    current_pid = os.getpid()
    execution = active_execution()
    if execution and execution.window and not selecting_window():
        if not execution.accepts(title):
            raise DesktopBlocked("That window is outside the current task.")
        return probe_control(execution.require_foreground().handle)

    native_non_browser = {
        "calc", "calculator", "notepad", "explorer", "file explorer",
        "file_explorer", "vscode", "code", "vs code", "word", "excel",
        "powerpoint", "cmd", "command prompt", "powershell", "terminal",
    }
    check_browser_hints = wanted not in native_non_browser
    windows = []
    if execution and selecting_window():
        import win32gui

        for handle in desktop_window_handles():
            name = str(window_title(handle) or "").lower()
            if win32gui.IsWindowVisible(handle) and name and (
                wanted in name
                or wanted in native_non_browser
                or (check_browser_hints and any(b in name for b in ("brave", "chrome", "edge")))
            ):
                try:
                    control = probe_control(handle)
                    if control and control.ProcessId != current_pid:
                        windows.append(control)
                except Exception:
                    continue
    else:
        for w in auto.GetRootControl().GetChildren():
            if w.ControlType == auto.ControlType.WindowControl and w.ProcessId != current_pid:
                windows.append(w)

    # This is the initial lookup - the window a whole task may be pinned to -
    # so a matching title in the wrong app cannot win it (_identity_matches),
    # and two plausible windows ask which one to use instead of picking for
    # the user (AmbiguousWindow).
    alias_titles = {wanted, *_WINDOW_ALIASES.get(wanted, set())}
    hint_fn = None
    if check_browser_hints:
        from assistant.app_watcher import _browser_window_hints
        hint_fn = lambda w: _browser_window_hints(auto, w)
    return _pick_window(
        wanted,
        windows,
        alias_titles,
        hint_fn=hint_fn,
    )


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
        return _desktop_result(
            "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'.",
            ActionStatus.UNSUPPORTED,
            tool="focus_window",
        )

    import time
    from assistant import call_context
    try:
        win = system_tasks._find_window(title)
        if not win:
            return _desktop_result(
                f"No open window matches '{title}'. Use list_windows to see what is available.",
                ActionStatus.FAILED,
                tool="focus_window",
            )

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

        handle = getattr(win, "NativeWindowHandle", None)
        activated = True
        if handle:
            activated = system_tasks.activate_window(handle)
        win.SetActive()
        try:
            win.SetTopmost(False)
        except Exception:
            logger.debug("ignored failure", exc_info=True)
        time.sleep(0.4)
        call_context.check_cancelled()
        record_activation(handle)
        if handle and activated is False:
            return _desktop_result(
                f"Failed to verify focus moved to '{win.Name}'.",
                ActionStatus.FAILED,
                tool="focus_window",
            )
        wrapped = _desktop_result(
            f"Focused the window '{win.Name}'.",
            ActionStatus.SUCCEEDED,
            tool="focus_window",
            verification=Verification.VERIFIED if (handle and activated is True) else Verification.REPORTED,
        )
        wrapped.target_handle = handle
        wrapped.target_process = getattr(win, "ProcessId", None) or None
        return wrapped
    except call_context.Cancelled:
        raise
    except AmbiguousWindow as e:
        # Two windows answered to the name; the question is the answer.
        return _desktop_result(str(e), ActionStatus.BLOCKED, tool="focus_window")
    except Exception as e:
        return _desktop_result(f"Failed to focus window: {e}", ActionStatus.FAILED, tool="focus_window")


def focus_browser_tab(tab_name: str, browser: str = "brave"):
    """Focus an open browser window and switch to a tab matching `tab_name` via UIA tabs."""
    needle = str(tab_name or "").strip().lower()
    if not needle:
        return "FAILED: Specify which browser tab to focus."
    if system_tasks.get_os() != "windows":
        return system_tasks.focus_window(browser or tab_name)

    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing."

    target_browser = str(browser or "").strip() or "brave"
    win = None
    for candidate_browser in ([target_browser] if browser else ["brave", "chrome", "edge"]):
        try:
            win = system_tasks._find_window(candidate_browser)
            if win:
                break
        except AmbiguousWindow as err:
            return str(err)
    if not win:
        return f"FAILED: No open '{target_browser}' browser window was found."

    if getattr(win, "NativeWindowHandle", None):
        system_tasks.activate_window(win.NativeWindowHandle)
        time.sleep(0.25)

    tab_candidates = []
    tab_names = []
    try:
        tab_type = auto.ControlType.TabItemControl
        needle_words = [w for w in re.findall(r"[a-z0-9]+", needle) if len(w) > 1]
        for idx, (ctrl, _depth) in enumerate(auto.WalkControl(win, maxDepth=7)):
            if idx > 140:
                break
            if getattr(ctrl, "ControlType", None) != tab_type:
                continue
            tname = str(getattr(ctrl, "Name", "") or "").strip()
            if not tname:
                continue
            tab_names.append(tname)
            low = tname.lower()
            score = 0
            if low == needle:
                score = 100
            elif needle in low:
                score = 80
            elif needle_words and all(w in low for w in needle_words):
                score = 60
            if score > 0:
                tab_candidates.append((score, tname, ctrl))
    except Exception as err:
        return f"FAILED: Could not scan tabs in '{win.Name}': {err}"

    if not tab_candidates:
        from assistant.app_watcher import _browser_window_hints
        hints = (_browser_window_hints(auto, win) or "").lower()
        if needle in hints:
            return f"Browser window '{win.Name}' is already on tab/site matching '{tab_name}'."
        listed = ", ".join(tab_names[:6]) or "none detected"
        return f"FAILED: No tab matching '{tab_name}' found in '{win.Name}'. Open tabs: {listed}"

    tab_candidates.sort(key=lambda item: item[0], reverse=True)
    _, matched_name, target_ctrl = tab_candidates[0]

    switched = False
    try:
        sel = target_ctrl.GetSelectionItemPattern()
        if sel is not None and hasattr(sel, "Select"):
            sel.Select()
            switched = True
    except Exception:
        logger.debug("SelectionItemPattern tab select skipped.", exc_info=True)
    if not switched:
        try:
            inv = target_ctrl.GetInvokePattern()
            if inv is not None and hasattr(inv, "Invoke"):
                inv.Invoke()
                switched = True
        except Exception:
            logger.debug("InvokePattern tab invoke skipped.", exc_info=True)
    if not switched:
        try:
            rect = target_ctrl.BoundingRectangle
            if rect.width() > 0 and rect.height() > 0:
                cx = rect.left + rect.width() // 2
                cy = rect.top + rect.height() // 2
                check_input(cx, cy)
                system_tasks._get_pyautogui().click(x=int(cx), y=int(cy))
                switched = True
        except DesktopBlocked:
            raise
        except Exception:
            logger.debug("Tab bounding-box click fallback skipped.", exc_info=True)

    if not switched:
        return f"FAILED: Found tab '{matched_name}' in '{win.Name}', but could not switch to it."
    time.sleep(0.25)
    record_activation(getattr(win, "NativeWindowHandle", None))
    return f"Switched to tab '{matched_name}' in '{win.Name}'."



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
                return "The window in focus belongs to ALINA, so it was left alone. Name the window to close instead."

        name = win.Name
        try:
            check_input()
            win.GetWindowPattern().Close()
        except DesktopBlocked:
            raise
        except Exception:
            check_input()
            win.SetActive()
            system_tasks.press_key("alt+f4")
        return f"Closed the window '{name}'."
    except AmbiguousWindow as e:
        # Closing the wrong one of two matches is not undoable, so ask.
        return str(e)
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
        try:
            window = system_tasks._find_window(clean_target)
        except AmbiguousWindow as error:
            return str(error)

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

    try:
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
    except AmbiguousWindow as error:
        return str(error)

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
