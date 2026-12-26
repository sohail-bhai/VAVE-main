"""Windows UI Automation: reading the screen and clicking what is on it.

The accessibility-tree half of tasks_windows (roadmap R4.4): finding
text and controls on screen, reading the screen, and clicking or typing
into elements. tasks_windows keeps app launching, window finding and
focus, mouse and keyboard input, and the window organisers - and
re-exports every name here, so system_tasks and every caller is
unchanged.

As in tasks_windows, every call into a sibling task or a shared OS
primitive goes through the system_tasks namespace, so tests patching
assistant.system_tasks.<name> keep working. Import this module the same
way tasks_windows is imported: after assistant.system_tasks.
"""
from __future__ import annotations

from assistant.identity import assistant_window
import logging
logger = logging.getLogger(__name__)

import os

# assistant.system_tasks re-exports from this module's sibling, so the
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

from assistant.call_context import Cancelled
from assistant.desktop_execution import (
    DesktopBlocked, DesktopFocusLost, active_execution, check_input,
)

def _window_bounds(window):
    rect = window.BoundingRectangle
    bounds = (rect.left, rect.top, rect.right, rect.bottom)
    return bounds if bounds[2] > bounds[0] and bounds[3] > bounds[1] else None


def _window_is_foreground(auto, window):
    try:
        foreground = auto.GetForegroundControl()
        handle = getattr(window, "NativeWindowHandle", None)
        return foreground is window or bool(
            handle and getattr(foreground, "NativeWindowHandle", None) == handle)
    except Exception:
        return False


def find_and_click_text(target_text, window_title=None, *, exact=False):
    """
    Finds visible text on screen and clicks it.
    UI Automation first (fast, exact); screenshot OCR second, so text inside
    browsers, canvas apps and images is clickable too. Returns True if found
    and clicked, False otherwise.
    With window_title the search is scoped to that window: it is focused
    first and matches outside its bounds are ignored, so a same-named
    control in another window is never clicked. Without one, the OCR pass is
    scoped to the window in focus for the same reason.
    """
    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        system_tasks.speak("The UI Automation module is missing. Please run pip install uiautomation.")
        return False

    import time

    window = None
    within = None
    scope = "the whole screen"
    execution = active_execution()
    scan_from = None
    if execution and execution.window:
        exact = True
        if window_title is None:
            # The click may be aimed at the task's own modal dialog
            # (Notepad's Save As); scan_handle verifies it is that dialog
            # before any control in it is trusted.
            scan_from = execution.scan_handle()
        else:
            window_title = window_title or execution.window.title
    if scan_from:
        window = auto.ControlFromHandle(scan_from)
        try:
            within = _window_bounds(window)
            scope = f"'{getattr(window, 'Name', '')}'"
        except Exception:
            within = None
    elif window_title:
        window = system_tasks._find_window(window_title)
        if not window:
            return (f"No open window matches '{window_title}'. "
                    f"Use list_windows to see what is available.")
        try:
            if getattr(window, "NativeWindowHandle", None):
                system_tasks.activate_window(window.NativeWindowHandle)
                time.sleep(0.3)
            within = _window_bounds(window)
            scope = f"'{window_title}'"
        except Exception:
            within = None
        if within is None or not _window_is_foreground(auto, window):
            return f"Failed: bring '{window_title}' to the foreground before choosing '{target_text}'."
    else:
        # Not named: stay inside the window the user is looking at. A click
        # on the same word in some background window is never what was meant.
        within = system_tasks._foreground_window_bounds()
        if within is not None:
            scope = "the window in focus"

    logger.info(f"[VAVE Vision] Searching {scope} for '{target_text}'...")

    try:
        search_scope = {"searchFromControl": window} if window is not None else {}
        btn = auto.Control(Name=target_text, searchDepth=7, **search_scope)
        if btn.Exists(3, 1): # wait up to 3 seconds
            outside_page = (exact and window is not None
                            and system_tasks._is_chromium_window(window)
                            and system_tasks._is_page_content(btn, window) is False)
            if outside_page:
                logger.debug("Ignoring browser chrome while looking for '%s'", target_text)
            elif within is not None:
                try:
                    br = btn.BoundingRectangle
                    cx = br.left + (br.width() // 2)
                    cy = br.top + (br.height() // 2)
                except Exception:
                    cx = cy = None
                if cx is None or not (within[0] <= cx <= within[2] and within[1] <= cy <= within[3]):
                    logger.info(f"[VAVE Vision] UIA match for '{target_text}' is outside '{window_title}'; trying OCR inside it.")
                else:
                    if window is not None and not _window_is_foreground(auto, window):
                        return f"Failed: the active window changed while looking in '{window_title}'."
                    check_input(cx, cy)
                    btn.Click(simulateMove=False)
                    time.sleep(1)
                    return True
            else:
                check_input()
                btn.Click(simulateMove=False)
                time.sleep(1)
                return True
    except DesktopBlocked:
        raise
    except Exception as e:
        logger.info(f"[VAVE Vision Error] {e}")

    # OCR route: see the screen like a person does.
    try:
        from assistant.vision import find_text_on_screen
        matching = {"exact": True} if exact else {}
        coords = find_text_on_screen(target_text, within=within, **matching)
        if not coords and window is not None:
            # A Store app that was just focused is still painting its first
            # frame: the text is there a moment later, so look once more
            # before telling the user it is missing.
            time.sleep(0.8)
            if _window_is_foreground(auto, window):
                coords = find_text_on_screen(target_text, within=within, **matching)
    except Exception as e:
        logger.info(f"[VAVE Vision Error] OCR search failed: {e}")
        coords = None
    if coords:
        if window is not None and not _window_is_foreground(auto, window):
            return f"Failed: the active window changed while looking in '{window_title}'."
        cx, cy = coords
        logger.info(f"UIAutomation missed '{target_text}', but OCR found coordinates ({cx}, {cy}) in {scope}. Clicking...")
        return system_tasks.click_at(cx, cy)

    if not exact:
        system_tasks.speak(f"I could not find the text {target_text} in {scope}.")
    return False

def read_screen(line_number=None, **kwargs):
    """Reads all visible text or a specific line from an open window or screen."""
    from assistant.vision import read_screen_text
    
    text = read_screen_text()
    if text is None or not text.strip():
        if line_number is not None:
            msg = ("The window in focus has no readable text yet. "
                   "Type something or open a document first.")
            system_tasks.speak(msg)
            return msg
        return "No readable text found on the screen or the active document is blank."
        
    lines = text.splitlines()
    if line_number is not None:
        try:
            idx = int(line_number)
            if 1 <= idx <= len(lines):
                target_line = lines[idx - 1].strip()
                if not target_line:
                    return f"Line {idx} is blank."
                return f"Line {idx}: {target_line}"
            else:
                return f"The document has {len(lines)} lines. Cannot read line {idx}."
        except (ValueError, TypeError):
            return f"Failed: line number must be a positive integer (got {line_number!r})."
            
    return f"Visible text on screen:\n{text}"

def write_to_screen_line(line_number: int, text: str):
    """
    Writes or appends text to a specific line in an open editor window (like Notepad).
    Uses UIAutomation ValuePattern directly on the active document, falling back to keyboard navigation on the target window only.
    """
    import uiautomation as auto
    import time
    from assistant import call_context
    call_context.check_cancelled()

    clean_text = str(text).strip()
    try:
        idx = int(line_number)
    except (TypeError, ValueError):
        return f"Failed: line number must be a positive integer (got {line_number!r})."
    if idx < 1:
        return f"Failed: line number must be >= 1 (got {idx})."
    current_pid = os.getpid()
    
    # 1. Search candidate windows specifically for document/editor controls (EXCLUDING VAVE GUI)
    candidates = []

    # Priority 1: Check known document/editor windows directly (Notepad, etc.)
    for target_class in ("Notepad", "Notepad_Desktop_Old"):
        np = auto.WindowControl(searchDepth=1, ClassName=target_class)
        if np.Exists(0.2) and np.ProcessId != current_pid and np not in candidates:
            candidates.append(np)

    # Priority 2: Check current foreground window if not VAVE
    fg = auto.GetForegroundControl()
    if fg and fg.ControlType == auto.ControlType.WindowControl:
        if fg.ProcessId != current_pid and not assistant_window(fg.Name) and fg not in candidates:
            candidates.append(fg)

    # Priority 3: Desktop windows excluding VAVE
    for w in auto.GetRootControl().GetChildren():
        if w.ControlType == auto.ControlType.WindowControl:
            if w.ProcessId != current_pid and not assistant_window(w.Name) and w not in candidates:
                candidates.append(w)

    target_win = None
    target_doc_ctrl = None

    for win in candidates:
        for ctrl, depth in auto.WalkControl(win, maxDepth=6):
            if ctrl.ControlType in (auto.ControlType.DocumentControl, auto.ControlType.EditControl) or ctrl.ClassName in ("RichEditD2DPT", "Edit"):
                target_doc_ctrl = ctrl
                target_win = win
                break
        if target_doc_ctrl:
            break

    if target_doc_ctrl:
        # First attempt: ValuePattern SetValue directly on the document control
        try:
            vp = target_doc_ctrl.GetValuePattern()
            if vp:
                orig = vp.Value.replace("\r\n", "\n").replace("\r", "\n")
                lines = orig.splitlines() if orig else []
                
                while len(lines) < idx:
                    lines.append("")
                    
                if lines[idx - 1].strip():
                    lines[idx - 1] = f"{lines[idx - 1]} {clean_text}"
                else:
                    lines[idx - 1] = clean_text
                    
                new_content = "\r\n".join(lines)
                call_context.check_cancelled()
                vp.SetValue(new_content)
                actual = (vp.Value or "").replace("\r\n", "\n").replace("\r", "\n")
                if clean_text and clean_text not in actual:
                    return f"Failed to verify '{clean_text}' on line {idx}."
                system_tasks.speak(f"Added '{clean_text}' on line {idx}.")
                return f"Added '{clean_text}' on line {idx}."
        except Exception as e:
            logger.debug(f"UIAutomation ValuePattern set failed: {e}")

        # Fallback: Keyboard navigation ON THE TARGET EDITOR WINDOW ONLY
        try:
            if target_win:
                target_win.SetActive()
                if target_win.NativeWindowHandle:
                    system_tasks.activate_window(target_win.NativeWindowHandle)
                time.sleep(0.2)

            # Ensure keyboard focus is inside the target document control
            try:
                target_doc_ctrl.Click(simulateMove=False)
                time.sleep(0.1)
            except Exception:
                logger.debug("ignored failure", exc_info=True)

            call_context.check_cancelled()
            check_input()
            pyautogui = system_tasks._get_pyautogui()
            try:
                pyautogui.hotkey('ctrl', 'home')
            except BaseException:
                try:
                    pyautogui.keyUp('ctrl')
                except Exception:
                    logger.debug("ctrl cleanup failed.", exc_info=True)
                raise
            time.sleep(0.1)
            for _ in range(idx - 1):
                call_context.check_cancelled()
                pyautogui.press('down')
            pyautogui.press('end')
            check_input()
            pyautogui.write(f" {clean_text}", interval=0.01)
            system_tasks.speak(f"Added '{clean_text}' on line {idx}.")
            return f"Added '{clean_text}' on line {idx}."
        except (DesktopBlocked, call_context.Cancelled):
            raise
        except Exception as e:
            logger.warning(f"Keyboard fallback write failed: {e}")
            system_tasks.speak(f"Could not add text to line {idx}.")
            return f"Could not add text to line {idx}: {e}"

    # If no target editor control was found, DO NOT BLINDLY TYPE INTO WHATEVER IS ACTIVE!
    msg = f"Could not find an open editor window to add text on line {idx}."
    system_tasks.speak(msg)
    return msg


# ==========================================
# ATOMIC AGENTIC TOOLS (Mouse, Clipboard, Shell, File System)
# ==========================================

def _append_ocr_page_entries(active_window, elements, found_names, limit=40):
    """List a Chromium window's page text as clickable entries.

    UI Automation only ever sees browser chrome, so without this the model is
    offered toolbar buttons and tabs while the actual page (Netflix profiles,
    article links, form labels) is missing entirely. Screenshot OCR reads what
    a person sees; each line becomes an entry with real coordinates, which also
    satisfies the never-invent-coordinates rule. UIA-listed names win: lines
    already present are skipped.
    """
    try:
        from assistant.vision import ocr_screen, _box_center
    except Exception as e:
        logger.debug("OCR page scan unavailable: %s", e)
        return
    try:
        rect = active_window.BoundingRectangle
        left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
        if right - left <= 0 or bottom - top <= 0:
            return
        title = str(getattr(active_window, "Name", "") or "").replace("'", "")
        added = 0
        execution = active_execution()
        bounds = (left, top, right, bottom)
        lines = ocr_screen(within=bounds) if execution else ocr_screen()
        uia_names = set(found_names)
        for text, box, score in lines:
            if added >= limit:
                break
            try:
                if float(score or 0) < 0.5:
                    continue
            except Exception:
                continue
            label = " ".join(str(text or "").split())
            if not label or len(label) > 60:
                continue
            center = _box_center(box)
            if center is None:
                continue
            cx, cy = int(center[0]), int(center[1])
            if not (left <= cx <= right and top <= cy <= bottom):
                continue
            if execution and not execution.owns_point(cx, cy):
                continue
            if label.strip().lower() in (uia_names if execution else found_names):
                continue
            found_names.add(label.strip().lower())
            safe = label.replace("'", "")
            scope = f", window_title='{title}'" if title else ""
            elements.append(
                f"- '{label}' (page text): "
                f"find_and_click_text(target_text='{safe}'{scope})  "
                f"or click_at(x={cx}, y={cy})")
            added += 1
    except Exception as e:
        logger.debug("OCR page scan note: %s", e)


def get_clickable_elements(window_title=None):
    """
    Scans a window and returns a list of clickable elements with their text and (x, y) coordinates.
    This solves the 'Coordinate Problem' for AI agents, allowing you to know exactly where to click without vision guessing.
    Pass window_title to inspect a specific window instead of the one in focus.
    """
    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation' to enable screen reading capabilities."

    try:
        current_pid = os.getpid()

        execution = active_execution()
        scan_from = None
        if execution and execution.window and window_title is None:
            # The task may be sitting in its own modal dialog (Notepad's
            # Save As): read what is in front of the user - verified as the
            # task's own dialog - not the window the dialog covers.
            scan_from = execution.scan_handle()
        elif execution and execution.window:
            window_title = window_title or execution.window.title
        if scan_from:
            active_window = auto.ControlFromHandle(scan_from)
        elif window_title:
            active_window = system_tasks._find_window(window_title)
            if not active_window:
                return (f"No open window matches '{window_title}'. "
                        f"Use list_windows to see what is available.")
        else:
            active_window = auto.GetForegroundControl()
            if not active_window or active_window.ProcessId == current_pid or assistant_window((active_window.Name or "")):
                active_window = None
                for w in auto.GetRootControl().GetChildren():
                    if w.ControlType == auto.ControlType.WindowControl and w.BoundingRectangle.width() > 100:
                        if w.ProcessId != current_pid and not assistant_window((w.Name or "")):
                            active_window = w
                            break
            if not active_window:
                active_window = auto.GetRootControl()

        # Chromium keeps its page hidden until asked; flip it on first.
        system_tasks._prepare_window_for_scan(active_window)

        elements = []
        found_names = set()
        # Walk deep enough to reach real controls. Modern apps (Chrome, Electron,
        # WinUI) bury their buttons well below depth 4, which is why shallow
        # scans only ever came back with window chrome.
        for control, depth in auto.WalkControl(active_window, maxDepth=10):
            # We look for things that might be clickable: Buttons, MenuItems, ListItems, Tabs, Custom controls, Cards, Avatars, etc.
            if control.ControlType in system_tasks._clickable_control_types(auto):
                name = control.Name
                # Deep XAML label extraction: if container/card/avatar has no direct name, inspect child text
                if not name and control.ControlType in (
                    auto.ControlType.CustomControl,
                    auto.ControlType.ListItemControl,
                    auto.ControlType.GroupControl,
                    auto.ControlType.ImageControl,
                    auto.ControlType.PaneControl,
                ):
                    try:
                        for child in control.GetChildren():
                            if child.ControlType == auto.ControlType.TextControl and child.Name:
                                name = child.Name
                                break
                    except Exception:
                        logger.debug("ignored failure", exc_info=True)
                if not name:
                    name = control.AutomationId or getattr(control, "HelpText", "") or getattr(control, "ItemStatus", "")
                # Chromium scans hide page controls behind toolbar noise: the
                # model word-matches "profile" to Edge's own toolbar avatar
                # instead of the page. Browser chrome is therefore not offered
                # here at all - the OCR page entries below carry the actionable
                # text, and click_element by exact toolbar name still resolves
                # (matching is unfiltered) for genuine toolbar intent. Only
                # excludes on a definitive non-page verdict; unknown ancestry
                # stays listed.
                if name and system_tasks._is_chromium_window(active_window) and system_tasks._is_page_content(control, active_window) is False:
                    continue

                rect = control.BoundingRectangle
                if name and rect.width() > 0 and rect.height() > 0:
                    try:
                        if control.IsOffscreen:
                            continue
                    except Exception:
                        logger.debug("ignored failure", exc_info=True)
                    # Calculate center point for clicking
                    center_x = rect.left + (rect.width() // 2)
                    center_y = rect.top + (rect.height() // 2)
                    kind = control.ControlTypeName.replace("Control", "")
                    if control.ControlType == auto.ControlType.CustomControl:
                        kind = "Custom"
                    elif control.ControlType == auto.ControlType.ImageControl:
                        kind = "Image/Avatar"
                    elif control.ControlType == auto.ControlType.GroupControl:
                        kind = "Card/Group"

                    # Tell the model when a control cannot be actioned, so it
                    # stops retrying a greyed-out button forever.
                    try:
                        state = "" if control.IsEnabled else " [disabled]"
                    except Exception:
                        state = ""
                    # Both routes offered, name first: naming the control is the
                    # reliable one, and the coordinates are still needed for a
                    # right-click or when two controls share a label.
                    label = (f"- '{name}' ({kind}{state}): "
                             f"click_element(name='{name}')  "
                             f"or click_at(x={center_x}, y={center_y})")
                    if label not in elements:
                        elements.append(label)
                        found_names.add(name.strip().lower())
                if len(elements) >= 120:
                    break

        # A Chromium scan without page text is chrome-only: toolbar, tabs,
        # views. Read the page itself through OCR so there is something true
        # to act on (and so an empty scan still has a chance).
        if system_tasks._is_chromium_window(active_window):
            system_tasks._append_ocr_page_entries(active_window, elements, found_names)

        if not elements:
            return (f"Found no named controls in the window '{active_window.Name}'. "
                    f"Browsers and some apps only publish their controls while the window is "
                    f"in focus, so try focus_window first, or read_screen / analyze_screen "
                    f"instead.\n" + system_tasks.list_windows())

        header = f"Active window: '{active_window.Name}'\nFound these clickable elements:"
        body = "\n".join(elements)

        # Chromium suspends its accessibility tree for background windows, so a
        # near-empty result usually means we are looking at the wrong window
        # rather than an empty one. Say so instead of letting the model guess.
        if len(elements) <= 4:
            body += ("\n\nOnly a few controls were visible, which usually means this window is "
                     "not in focus. Consider focus_window then scanning again.\n" + system_tasks.list_windows())

        return header + "\n" + body
    except DesktopBlocked:
        raise
    except Exception as e:
        return f"Failed to get clickable elements: {e}"


def _clickable_control_types(auto):
    """The control kinds worth offering as something to click."""
    return (
        auto.ControlType.ButtonControl,
        auto.ControlType.MenuItemControl,
        auto.ControlType.TabItemControl,
        auto.ControlType.ListItemControl,
        auto.ControlType.HyperlinkControl,
        auto.ControlType.EditControl,
        auto.ControlType.CheckBoxControl,
        auto.ControlType.RadioButtonControl,
        auto.ControlType.ComboBoxControl,
        auto.ControlType.TreeItemControl,
        auto.ControlType.SliderControl,
        auto.ControlType.CustomControl,
        auto.ControlType.ImageControl,
        auto.ControlType.GroupControl,
        auto.ControlType.PaneControl,
    )


def click_element(name, window_title=None, *, exact=False):
    """Clicks the control with this label - a button, menu item, link or tab.

    The coordinate route works, but only if the coordinates survive the trip:
    handed a list of real buttons with real positions, the small model was
    measured calling `click_at(x=100, y=200)` - a number from nowhere, landing
    in the middle of the document. Naming the button removes the arithmetic, so
    there is nothing left to get wrong.

    An ambiguous name clicks nothing and says what matched, because guessing
    between two buttons is how you press Delete instead of Details.
    """
    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return ("ERROR: The 'uiautomation' module is missing. Please tell the "
                "user to run 'pip install uiautomation' to enable clicking.")

    wanted = str(name or "").strip()
    if not wanted:
        return "Tell me which element to click, by its label."

    try:
        execution = active_execution()
        scan_from = None
        if execution and execution.window:
            exact = True
            if window_title is None:
                scan_from = execution.scan_handle()
            else:
                window_title = window_title or execution.window.title
        if scan_from:
            window = auto.ControlFromHandle(scan_from)
        elif window_title:
            window = system_tasks._find_window(window_title)
            if not window:
                return (f"No open window matches '{window_title}'. "
                        f"Use list_windows to see what is available.")
        else:
            window = auto.GetForegroundControl()
            if not window:
                return ("Could not tell which window is in focus. "
                        "Use focus_window first.")

        if window and getattr(window, "NativeWindowHandle", None):
            system_tasks.activate_window(window.NativeWindowHandle)
            import time
            time.sleep(0.15)

        # Same Chromium caveat as the scan: the page's controls only exist
        # once the window has agreed to publish them.
        system_tasks._prepare_window_for_scan(window)

        def ocr_target():
            from assistant.vision import find_text_on_screen

            bounds = _window_bounds(window)
            if bounds is None or not _window_is_foreground(auto, window):
                return None
            matching = {"exact": True} if exact else {}
            return find_text_on_screen(wanted, within=bounds, **matching)

        lowered = wanted.lower()
        alt_words = {
            "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
            "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
            "+": "plus", "-": "minus", "*": "multiply", "/": "divide", "=": "equals"
        }
        alt_lowered = alt_words.get(lowered)

        matches_exact, starts, contains = [], [], []
        walk_count = 0
        for control, _depth in auto.WalkControl(window, maxDepth=10):
            walk_count += 1
            if walk_count > 800:
                break
            if control.ControlType not in system_tasks._clickable_control_types(auto):
                continue
            label = control.Name
            if not label and control.ControlType in (
                auto.ControlType.CustomControl,
                auto.ControlType.ListItemControl,
                auto.ControlType.GroupControl,
                auto.ControlType.ImageControl,
                auto.ControlType.PaneControl,
            ):
                try:
                    for child in control.GetChildren():
                        if child.ControlType == auto.ControlType.TextControl and child.Name:
                            label = child.Name
                            break
                except Exception:
                    logger.debug("ignored failure", exc_info=True)
            if not label:
                label = control.AutomationId or getattr(control, "HelpText", "") or getattr(control, "ItemStatus", "")
            if not label:
                continue
            rect = control.BoundingRectangle
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            try:
                if control.IsOffscreen:
                    continue
            except Exception:
                logger.debug("ignored failure", exc_info=True)
            found = label.lower()
            if found == lowered or (alt_lowered and found == alt_lowered):
                matches_exact.append(control)
            elif found.startswith(lowered) or (alt_lowered and found.startswith(alt_lowered)):
                starts.append(control)
            elif lowered in found or (alt_lowered and alt_lowered in found):
                contains.append(control)

        matches = matches_exact or ([] if exact else starts or contains)
        if not matches:
            # Fallback to OCR search before giving up
            try:
                coords = ocr_target()
                if coords and _window_is_foreground(auto, window):
                    cx, cy = coords
                    logger.info("UIAutomation missed '%s', but OCR found coordinates (%d, %d). Clicking...", wanted, cx, cy)
                    return system_tasks.click_at(cx, cy)
            except Exception as e:
                logger.debug("OCR fallback search failed: %s", e)

            return (f"Nothing labelled '{wanted}' in the window "
                    f"'{window.Name}'.\n" + system_tasks.get_clickable_elements(window_title))

        if len(matches) > 1:
            names = ", ".join(f"'{c.Name or c.AutomationId}'" for c in matches[:6])
            return (f"'{wanted}' matches {len(matches)} elements: {names}. "
                    f"Say which one exactly, or use click_at with its "
                    f"coordinates from get_clickable_elements.")

        target = matches[0]

        # Browser-chrome guard: in a Chromium window the page is usually
        # invisible to UI Automation, so a match outside the page (toolbar
        # button, tab, window chrome) is almost never what "click X on the
        # page" means - live case: Edge's own toolbar button "Profile 1
        # Profile" was clicked eight times instead of the Netflix profile.
        # Look at the page through OCR first; only fall through to the chrome
        # control when the page has no such text (genuine toolbar intent).
        if system_tasks._is_chromium_window(window) and system_tasks._is_page_content(target, window) is False:
            try:
                coords = ocr_target()
            except Exception as e:
                logger.debug("Chrome-guard OCR note: %s", e)
                coords = None
            if coords and _window_is_foreground(auto, window):
                cx, cy = coords
                logger.info("UIAutomation matched browser chrome for '%s', but OCR "
                            "found it on the page at (%d, %d). Clicking there...",
                            wanted, cx, cy)
                return system_tasks.click_at(cx, cy) + " (page text via screenshot OCR)"
            if execution:
                return f"Failed: '{wanted}' only matched browser chrome."

        try:
            if not target.IsEnabled:
                return (f"'{target.Name or wanted}' is greyed out and cannot be clicked "
                        f"right now.")
        except Exception:
            logger.debug("ignored failure", exc_info=True)

        rect = target.BoundingRectangle
        if rect.left < -1000 or rect.top < -1000:
            system_tasks.focus_window(window_title)
            rect = target.BoundingRectangle
            if rect.left < -1000 or rect.top < -1000:
                return f"Cannot click '{wanted}': window '{window.Name}' is minimized or off-screen."

        orig_fg = None
        try:
            orig_fg = auto.GetForegroundControl()
        except Exception:
            logger.debug("ignored failure", exc_info=True)

        x = rect.left + (rect.width() // 2)
        y = rect.top + (rect.height() // 2)

        # Chromium, Edge PWAs, Electron and friends expose an accessibility
        # tree but ignore InvokePattern: it reports success while the page
        # never moves. That is how clicking a Netflix profile "worked" eight
        # times in a row without the screen changing. Those surfaces do act on
        # a real mouse click at the element's centre, so web-backed controls
        # get one; native controls keep the cheaper InvokePattern.
        try:
            framework = str(target.GetFrameworkId() or "").lower()
        except Exception:
            framework = ""
        try:
            window_class = str(getattr(window, "ClassName", "") or "").lower()
        except Exception:
            window_class = ""
        web_backed = ("chrome" in framework or "electron" in framework
                      or "chrome" in window_class)

        target_name = target.Name or wanted
        invoked = False
        if not web_backed:
            try:
                pattern = target.GetInvokePattern()
                if pattern:
                    check_input()
                    pattern.Invoke()
                    invoked = True
            except DesktopBlocked:
                raise
            except Exception:
                invoked = False
        if not invoked:
            if window_title and not _window_is_foreground(auto, window):
                return f"Failed: the active window changed while looking in '{window_title}'."
            pyautogui = system_tasks._get_pyautogui()
            check_input(x, y)
            pyautogui.click(x, y)
        kind = target.ControlTypeName.replace("Control", "")

        # Closed-loop verification: check if focus switched or state transitioned
        import time
        time.sleep(0.25)
        verification = ""
        try:
            new_fg = auto.GetForegroundControl()
            if new_fg and orig_fg and getattr(new_fg, "NativeWindowHandle", None) != getattr(orig_fg, "NativeWindowHandle", None):
                verification = f" (Verified: Active window switched to '{new_fg.Name}')"
            else:
                state_changed = False
                try:
                    if (target.Name != target_name or target.BoundingRectangle.width() <= 0
                            or target.IsOffscreen):
                        state_changed = True
                except Exception:
                    state_changed = True

                if state_changed:
                    verification = " (Verified: Element state changed)"
                else:
                    verification = " (Action sent; effect unconfirmed)"
        except Exception:
            verification = " (Action sent; effect unconfirmed)"

        invoke_detail = " via InvokePattern" if invoked else f" at ({x}, {y})"
        return f"Clicked '{target_name}' ({kind}){invoke_detail}.{verification}"
    except (Cancelled, DesktopFocusLost):
        raise
    except Exception as e:
        return f"Failed to click '{wanted}': {e}"


def _label_match_score(label, wanted):
    """How well a control label matches what was asked for; 0 means not at all."""
    def plain(value):
        return "".join(ch for ch in str(value or "").lower() if ch.isalnum())

    found, target = plain(label), plain(wanted)
    if not found or not target:
        return 0
    if found == target:
        return 100
    # Short targets are not evidence of anything: "id" sits inside "Video"
    # and a one-letter request would match half the screen. Only an exact
    # match counts below these lengths.
    if len(target) < 2:
        return 0
    if found.startswith(target):
        return 80 - min(19, len(found) - len(target))
    if len(target) < 3:
        return 0
    if target in found:
        return 60 - min(19, len(found) - len(target))
    if found in target:
        return 50 - min(19, len(target) - len(found))
    return 0


def choose_from_list(name, window_title=None, *, exact=False):
    """Clicks the closest single match from a screen full of similar rows.

    click_element refuses an ambiguous label and asks which one was meant,
    which is right for two real buttons and wrong for a chooser: a profile
    row, a menu, a poster wall. The model cannot answer that question from
    near-identical labels, and the measured result was the same tile clicked
    three times. Here the closest label wins, and the reply names it.
    """
    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return ("ERROR: The 'uiautomation' module is missing. Please tell the "
                "user to run 'pip install uiautomation' to enable clicking.")

    wanted = str(name or "").strip()
    if not wanted:
        return "Tell me which item to choose, by its label."

    try:
        execution = active_execution()
        scan_from = None
        if execution and execution.window:
            exact = True
            if window_title is None:
                # The click may be aimed at the task's own modal dialog
                # (Notepad's Save As); scan_handle verifies it is that
                # dialog before any control in it is trusted.
                scan_from = execution.scan_handle()
            else:
                window_title = window_title or execution.window.title
        if scan_from:
            window = auto.ControlFromHandle(scan_from)
        elif window_title:
            window = system_tasks._find_window(window_title)
            if not window:
                return (f"No open window matches '{window_title}'. "
                        f"Use list_windows to see what is available.")
        else:
            window = auto.GetForegroundControl()
            if not window:
                return ("Could not tell which window is in focus. "
                        "Use focus_window first.")
        system_tasks._prepare_window_for_scan(window)
    except DesktopBlocked:
        raise
    except Exception as error:
        return f"Could not read the screen: {error}"

    scored = []
    try:
        for index, (control, _depth) in enumerate(auto.WalkControl(window, maxDepth=10)):
            if index >= 800:
                break
            if control.ControlType not in system_tasks._clickable_control_types(auto):
                continue
            label = control.Name
            if not label:
                try:
                    for child in control.GetChildren():
                        if (child.ControlType == auto.ControlType.TextControl
                                and child.Name):
                            label = child.Name
                            break
                except Exception:
                    logger.debug("ignored failure", exc_info=True)
            if not label:
                label = getattr(control, "AutomationId", "") or ""
            if not label:
                continue
            rect = control.BoundingRectangle
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            try:
                if control.IsOffscreen:
                    continue
            except Exception:
                logger.debug("ignored failure", exc_info=True)
            # The same browser-chrome caveat get_clickable_elements applies:
            # in a Chromium window the page is usually invisible to UI
            # Automation, so a toolbar "avatar" must not beat the page row.
            if (system_tasks._is_chromium_window(window)
                    and system_tasks._is_page_content(control, window) is False):
                continue
            score = system_tasks._label_match_score(label, wanted)
            if score and (not exact or score == 100):
                scored.append((score, len(str(label)), str(label)))
    except Exception as error:
        return f"Could not read the window's controls: {error}"

    matching = {"exact": True} if exact else {}
    if not scored:
        # The same two-tier fallback the plain click uses: UIA first, OCR next.
        return system_tasks.find_and_click_text(wanted, window_title=window_title, **matching)

    scored.sort(key=lambda item: (-item[0], item[1]))
    best_score = scored[0][0]
    best = list(dict.fromkeys(label for score, _length, label in scored
                              if score == best_score))
    occurrences = sum(1 for score, _length, _label in scored
                      if score == best_score)
    # Two controls with the same label are indistinguishable from here; a
    # click on "the first one" can be the wrong button.
    # These start with FAILED on purpose: the loop only treats an explicit
    # failure as one, and a chooser that clicked nothing must not count as a
    # completed step (that is how "pick a profile" reported itself done).
    if len(best) == 1 and occurrences > 1:
        return (f"FAILED: did not click - {occurrences} controls are labelled "
                f"'{best[0]}'. Use click_at with coordinates from "
                f"get_clickable_elements, or ask the user which one.")
    if len(best) > 1 and best_score < 100:
        listed = ", ".join(f"'{label}'" for label in best[:6])
        return (f"FAILED: did not click - '{wanted}' could be any of {listed}. "
                f"Say which one, or use click_at with coordinates from "
                f"get_clickable_elements.")
    return system_tasks.click_element(best[0], window_title=window_title, **matching)


_CONSOLE_WINDOW_CLASSES = (
    "cascadia_hosting_window_class", "consolewindowclass", "mintty",
)

# Words that legitimately mean "the terminal", so the console exclusion below
# does not block them.
_CONSOLE_ALIASES = ("cmd", "terminal", "command prompt", "powershell", "console")


def _is_console_window(window):
    cls = str(getattr(window, "ClassName", "") or "").lower()
    return any(c in cls for c in _CONSOLE_WINDOW_CLASSES)


def _is_chromium_window(window):
    """True for Edge/Chrome/Electron and PWAs built on them."""
    cls = str(getattr(window, "ClassName", "") or "").lower()
    return "chrome_widgetwin" in cls or "chromium" in cls


def _is_page_content(control, top_window):
    """True when a control lives inside the web page, not the browser chrome.

    Walks up at most 8 parents looking for the render host ("Chrome Legacy
    Window" or a *RenderWidgetHost* frame). Toolbar buttons, tabs and window
    chrome are direct children of the top window, so they never pass through
    it. Returns None when ancestry cannot be determined (treat as page).
    """
    try:
        top_handle = getattr(top_window, "NativeWindowHandle", None)
        node = control
        for _ in range(8):
            try:
                node = node.GetParentControl()
            except Exception:
                return None
            if node is None:
                return None
            try:
                if top_handle and getattr(node, "NativeWindowHandle", None) == top_handle:
                    return False
                name = str(getattr(node, "Name", "") or "")
                cls = str(getattr(node, "ClassName", "") or "").lower()
            except Exception:
                return None
            if name == "Chrome Legacy Window" or "renderwidgethost" in cls:
                return True
        return False
    except Exception:
        return None


_NUDGED_AT = {}


def _nudge_accessibility(window):
    """Ask a Chromium window to switch its accessibility tree on.

    Chromium keeps the renderer's accessibility engine off until a client
    asks for it, so UI automation only ever saw the browser chrome - a
    Netflix window exposed Edge's own toolbar "Profile 1" button and nothing
    from the page. A WM_GETOBJECT with OBJID_CLIENT flips the engine on,
    after which the page and every control on it are visible.

    Proven shape: nudge the top window plus every same-process Chromium
    window and render-widget child, because nudging only the top handle was
    measured leaving the tree off.
    """
    try:
        hwnd = int(getattr(window, "NativeWindowHandle", 0) or 0)
        pid = int(getattr(window, "ProcessId", 0) or 0)
    except Exception:
        return
    if not hwnd:
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        targets = [hwnd]
        try:
            ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            def _collect_top(h, _lp):
                try:
                    h = int(h or 0)
                    if not h:
                        return True
                    want = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(want))
                    if pid and want.value == pid:
                        buf = ctypes.create_unicode_buffer(256)
                        user32.GetClassNameW(ctypes.c_void_p(h), buf, 256)
                        if "chrome" in (buf.value or "").lower():
                            targets.append(h)
                except Exception:
                    logger.debug("ignored failure", exc_info=True)
                return True

            def _collect_child(h, _lp):
                try:
                    h = int(h or 0)
                    if not h:
                        return True
                    buf = ctypes.create_unicode_buffer(256)
                    user32.GetClassNameW(ctypes.c_void_p(h), buf, 256)
                    cls = (buf.value or "").lower()
                    if "chrome" in cls and "widget" in cls:
                        targets.append(h)
                except Exception:
                    logger.debug("ignored failure", exc_info=True)
                return True

            top_cb = ENUMPROC(_collect_top)
            child_cb = ENUMPROC(_collect_child)
            user32.EnumWindows(top_cb, 0)
            try:
                user32.EnumChildWindows(ctypes.c_void_p(hwnd), child_cb, 0)
            except Exception:
                logger.debug("ignored failure", exc_info=True)
        except Exception as e:
            logger.debug(f"[Vision] Accessibility enum note: {e}")

        for h in dict.fromkeys(targets):
            try:
                result = ctypes.c_ssize_t(0)
                user32.SendMessageTimeoutW(
                    ctypes.c_void_p(h),
                    0x003D,                 # WM_GETOBJECT
                    0,
                    ctypes.c_ssize_t(-4),   # OBJID_CLIENT
                    0x0002,                 # SMTO_ABORTIFHUNG
                    1200,
                    ctypes.byref(result),
                )
            except Exception:
                continue
    except Exception as e:
        logger.debug(f"[Vision] Accessibility nudge note: {e}")


def _prepare_window_for_scan(window):
    """Make a window's contents visible to UI automation before walking it."""
    import time
    try:
        if window is None or not system_tasks._is_chromium_window(window):
            return
    except Exception:
        return
    try:
        hwnd = int(getattr(window, "NativeWindowHandle", 0) or 0)
    except Exception:
        hwnd = 0
    # A task with a verified window waits for the user to bring it forward.
    # Unscoped reads still use the existing Chromium activation path.
    execution = active_execution()
    if execution and execution.window:
        if execution.scan_handle() != hwnd:
            raise DesktopBlocked("The browser scan no longer matches the foreground window.")
    elif hwnd:
        system_tasks.activate_window(hwnd)
    system_tasks._nudge_accessibility(window)
    # The renderer needs a moment to build the tree. Repeat scans inside one
    # task skip the wait - the message itself is cheap and idempotent.
    now = time.monotonic()
    wait = 0.9 if (now - _NUDGED_AT.get(hwnd, 0)) > 30 else 0.15
    if hwnd:
        _NUDGED_AT[hwnd] = now
    time.sleep(wait)
