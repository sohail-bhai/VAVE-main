"""Keep Windows desktop actions attached to one window and its observed state."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import logging
import os
import re
import sys
import time
import uuid

from assistant.call_context import check_cancelled

logger = logging.getLogger(__name__)


class DesktopBlocked(RuntimeError):
    """The next desktop action has no safe, verifiable target."""


class DesktopFocusLost(DesktopBlocked):
    """A bound desktop task needs its window brought back by the user."""


@dataclass(frozen=True)
class Window:
    handle: int
    process: int
    title: str

    @property
    def identity(self):
        return self.handle, self.process


@dataclass(frozen=True)
class Control:
    label: str
    kind: str
    point: tuple[int, int] | None = None


_CONTROL = re.compile(
    r"^- '(.+)' \(([^\n]+?)\): (?:click_element|find_and_click_text)\(.*$",
    re.MULTILINE,
)
_POINT = re.compile(r"click_at\(x=(-?\d+), y=(-?\d+)\)")
_BROWSER_TAB = re.compile(r"\s+-\s+(?:Netflix|Microsoft Edge|Google Chrome)(?:\s+-|$)", re.I)
_ACTIVE = ContextVar("windows_desktop_execution", default=None)
_SELECTING = ContextVar("windows_desktop_selecting", default=False)

WINDOW_TOOLS = frozenset({
    "get_clickable_elements", "click_element", "choose_from_list",
    "find_and_click_text", "type_text",
})
INPUT_TOOLS = frozenset({
    "click_element", "choose_from_list", "find_and_click_text", "type_text",
    "click_at", "double_click_at", "right_click_at", "move_mouse",
    "press_key", "press_hotkey", "scroll", "drag_and_drop",
})
SCREEN_TOOLS = frozenset({"read_screen", "analyze_screen", "take_screenshot"})
SELECT_TOOLS = frozenset({"open_app", "focus_window"})
CLOSE_TOOLS = frozenset({"close_window"})
DESKTOP_TOOLS = WINDOW_TOOLS | INPUT_TOOLS | SCREEN_TOOLS | SELECT_TOOLS | CLOSE_TOOLS
UNSCOPED_ACTIONS = frozenset({"close_app", "snap_window", "organize_workspace", "write_to_screen_line"})


def foreground_handle():
    foreground = ctypes.windll.user32.GetForegroundWindow
    foreground.restype = wintypes.HWND
    return foreground()


def window_identity(handle):
    if not handle:
        return None
    user32 = ctypes.windll.user32
    process = wintypes.DWORD()
    if not user32.GetWindowThreadProcessId(handle, ctypes.byref(process)):
        return None
    title = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(handle) + 1)
    user32.GetWindowTextW(handle, title, len(title))
    return Window(int(handle), process.value, title.value.strip())


def _owner_of(handle):
    """The window that owns this one (its dialog's parent), or 0."""
    user32 = ctypes.windll.user32
    get_window = user32.GetWindow
    get_window.argtypes = [wintypes.HWND, wintypes.UINT]
    get_window.restype = wintypes.HWND
    try:
        owner = get_window(wintypes.HWND(handle), 4)  # GW_OWNER
        return int(owner) if owner else 0
    except Exception:
        return 0


def owned_dialog(pinned, foreground):
    """Whether the foreground window is the pinned window's own dialog.

    A modal dialog - Notepad's Save As, say - is a separate top-level
    window wearing the same "#32770" dress as every other app's dialog, so
    the checks that keep input inside the task cannot accept it on looks.
    It belongs to the task when it is the same process AND owned (directly
    or through an owner chain) by the window the task pinned. A look-alike
    from another app fails the process check outright; a stray unowned
    window of the same process fails the owner check.
    """
    if not pinned or not foreground:
        return False
    if foreground.process != pinned.process:
        return False
    seen = set()
    owner = _owner_of(foreground.handle)
    while owner and owner not in seen:
        if owner == pinned.handle:
            return True
        seen.add(owner)
        owner = _owner_of(owner)
    return False


def window_at(x, y):
    # WindowFromPoint takes a POINT by value. Use its native signature so
    # negative desktop coordinates and Win64 window handles survive the call.
    user32 = ctypes.windll.user32
    hit_test = user32.WindowFromPoint
    hit_test.argtypes = [wintypes.POINT]
    hit_test.restype = wintypes.HWND
    ancestor = user32.GetAncestor
    ancestor.argtypes = [wintypes.HWND, wintypes.UINT]
    ancestor.restype = wintypes.HWND
    hit = hit_test(wintypes.POINT(int(x), int(y)))
    return ancestor(hit, 2) if hit else None  # GA_ROOT


def desktop_window_handles():
    user32 = ctypes.windll.user32
    thread_desktop = user32.GetThreadDesktop
    thread_desktop.restype = wintypes.HANDLE
    current = thread_desktop(ctypes.windll.kernel32.GetCurrentThreadId())
    handles = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def collect(handle, _):
        handles.append(handle)
        return True

    enumerate_windows = user32.EnumDesktopWindows
    enumerate_windows.argtypes = [wintypes.HANDLE, callback_type, wintypes.LPARAM]
    enumerate_windows(current, collect, 0)
    return handles


def probe_control(handle, timeout=2.0):
    """The uiautomation control for a window, or None if it will not answer.

    UIA asks the window's own process for its provider, and a wedged window
    never answers - which would hang a voice command or the release gate
    forever. The probe runs beside the caller and gives up after ``timeout``;
    a window that will not answer is simply not a candidate. The worker may
    outlive the wait (it is a daemon), and that is the cost of never hanging.
    """
    import threading
    import uiautomation as auto

    found = []

    def ask():
        try:
            # UIA is COM; a thread that has not initialised it cannot ask a
            # window anything, and every probe would fail like a dead window.
            with auto.UIAutomationInitializerInThread():
                found.append(auto.ControlFromHandle(handle))
        except Exception:
            logger.debug("window probe failed", exc_info=True)
            found.append(None)

    worker = threading.Thread(target=ask, daemon=True,
                              name=f"vave-uia-probe-{int(handle)}")
    worker.start()
    worker.join(timeout)
    return found[0] if found else None


def window_title(handle, timeout=1.0):
    """A window's title, or None when the window will not answer.

    GetWindowText can block forever on a window whose process was killed
    while its window was still up - the title read sends a message the dead
    queue never answers. The hung check is cheap and catches most of them;
    the bounded read catches the rest. Same bargain as probe_control: a
    window that will not answer is not a candidate.
    """
    import threading
    import win32gui

    try:
        if ctypes.windll.user32.IsHungAppWindow(int(handle)):
            return None
    except (OSError, ValueError):
        return None

    found = []

    def ask():
        try:
            found.append(win32gui.GetWindowText(handle))
        except Exception:
            logger.debug("window title read failed", exc_info=True)
            found.append("")

    worker = threading.Thread(target=ask, daemon=True,
                              name=f"vave-title-{int(handle)}")
    worker.start()
    worker.join(timeout)
    return found[0] if found else None


def active_execution():
    return _ACTIVE.get()


def selecting_window():
    return _SELECTING.get()


def supported():
    return sys.platform == "win32"


def record_activation(handle):
    execution = active_execution()
    if execution and selecting_window():
        execution.bind(handle)


def check_input(x=None, y=None):
    check_cancelled()
    execution = active_execution()
    if execution and execution.window:
        window = execution.require_foreground()
        if x is not None and y is not None and window_at(x, y) != window.handle:
            raise DesktopBlocked("Another window covers that control. I left it untouched.")


def controls_from_listing(listing):
    controls = []
    for line in str(listing or "").splitlines():
        match = _CONTROL.match(line)
        if not match:
            continue
        label, kind = match.groups()
        if "[disabled]" in kind or _BROWSER_TAB.search(label):
            continue
        point = _POINT.search(line)
        controls.append(Control(label, kind, tuple(map(int, point.groups())) if point else None))
    return tuple(controls)


def find_control(controls, label):
    matches = [control for control in controls if control.label.casefold() == label.casefold()]
    if len(matches) > 1:
        raise DesktopBlocked(f"More than one visible control is called '{label}'.")
    return matches[0] if matches else None


def _fingerprint(controls):
    return tuple((c.label.casefold(), c.kind, c.point) for c in controls)


def changed(before, after):
    return {(item.label.casefold(), item.kind) for item in before} != {
        (item.label.casefold(), item.kind) for item in after
    }


_STEP = re.compile(
    r"^(?:please\s+)?(open|launch|start|focus|switch\s+to|close|click|select|choose|pick|"
    r"press|type|take)\s+(.+?)$", re.I,
)


def _normal_label(text):
    text = re.sub(r"^(?:the|button named)\s+", "", str(text or "").strip(), flags=re.I)
    text = re.sub(r"\s+(?:on|in)\s+the next (?:page|screen)$", "", text, flags=re.I)
    text = re.sub(r"\s+(?:button|profile|app|window)$", "", text, flags=re.I)
    return text.strip(" \"'“”‘’").casefold().removesuffix("'s").removesuffix("’s")


def matches_step(step, tool, arguments, controls=()):
    """Match a receipt to the requested action and subject, in order."""
    match = _STEP.fullmatch(str(step or "").strip())
    if not match:
        return False
    verb, subject = match.groups()
    verb, subject = verb.casefold(), _normal_label(subject)
    if tool in SELECT_TOOLS | CLOSE_TOOLS:
        verbs = {
            "open_app": {"open", "launch", "start"},
            "focus_window": {"focus", "switch to"},
            "close_window": {"close"},
        }
        named = _normal_label(arguments.get("app_name") or arguments.get("title"))
        return verb in verbs[tool] and (
            named == subject or {subject, named} <= {"calc", "calculator"}
        )
    if tool in {"click_element", "choose_from_list", "find_and_click_text", "click_at"}:
        name = arguments.get("name") or arguments.get("target_text")
        if tool == "click_at":
            point = (arguments.get("x"), arguments.get("y"))
            names = [item.label for item in controls if item.point == point]
            name = names[0] if len(names) == 1 else ""
        return verb in {"click", "select", "choose", "pick", "open"} and _normal_label(name) == subject
    if tool in {"press_key", "press_hotkey", "type_text"}:
        arg = arguments.get("key") or arguments.get("keys") or arguments.get("text")
        return verb == ("type" if tool == "type_text" else "press") and _normal_label(arg) == subject
    return tool == "take_screenshot" and verb == "take" and "screenshot" in subject


@dataclass(frozen=True)
class Transition:
    status: str
    controls: tuple[Control, ...]
    result: object = None


@dataclass
class ChainStep:
    """One step of a desktop chain, in the words the surfaces show.

    ``status`` is the truth about the goal, not about the click: "verified"
    only when the expected change was seen, "attempted" when the click landed
    but nothing confirmed it, and "blocked" when the step never got a safe
    target. ``reason`` says why anything is not verified, and ``elapsed`` is
    how long the step took.
    """

    name: str
    status: str
    reason: str = ""
    elapsed: float = 0.0

    def as_dict(self):
        return {
            "name": self.name,
            "status": self.status,
            "reason": self.reason,
            "elapsed": round(float(self.elapsed or 0.0), 2),
        }


_READ_ONLY_TOOLS = (WINDOW_TOOLS - INPUT_TOOLS) | (SCREEN_TOOLS - {"take_screenshot"}) | {
    "view_screen", "select_region_view",
}


def _action_name(tool, arguments):
    """One human line for a chain step: the verb and what it acted on."""
    if tool == "type_text":
        return "type text"
    target = str(arguments.get("name") or arguments.get("title")
                or arguments.get("app_name")
                or arguments.get("keys") or "")
    verbs = {
        "open_app": "open",
        "focus_window": "focus",
        "close_window": "close",
        "choose_from_list": "click",
        "click_control": "click",
        "find_and_click_text": "click text",
        "press_key": "press",
    }
    verb = verbs.get(tool, tool.replace("_", " "))
    if not target:
        return verb
    shown = target if len(target) <= 40 else target[:37] + "..."
    return f"{verb} '{shown}'"


_PROGRESS_VERBS = {
    "open": "Opening",
    "focus": "Focusing",
    "close": "Closing",
    "click": "Clicking",
    "click text": "Clicking",
    "press": "Pressing",
    "type": "Typing",
}


def _progress_line(tool, arguments):
    """The step a person would name, in the tense they would use."""
    line = _action_name(tool, arguments)
    verb, _, rest = line.partition(" ")
    gerund = _PROGRESS_VERBS.get(verb)
    return f"{gerund} {rest}".strip() if gerund else f"Working on {line}"


class DesktopExecution:
    """One turn's window identity, last observation, and attempted inputs."""

    def __init__(self, *, budget=50):
        self.window = None
        self.alias = ""
        self.controls = ()
        self.attempts = set()
        self.deadline = time.monotonic() + budget
        self.chain_id = uuid.uuid4().hex[:8]
        self.steps: list[ChainStep] = []
        self._last_point = time.monotonic()

    @contextmanager
    def scope(self, *, selecting=False):
        active = _ACTIVE.set(self)
        selecting_token = _SELECTING.set(selecting)
        try:
            yield
        finally:
            _SELECTING.reset(selecting_token)
            _ACTIVE.reset(active)

    def bind(self, handle):
        window = window_identity(handle)
        if window and window.process != os.getpid() and foreground_handle() == window.handle:
            if self.window is None or self.window.identity != window.identity:
                self.controls = ()
            self.window = window

    def accepts(self, label):
        if not label or not self.window:
            return True
        window = window_identity(self.window.handle)
        names = (self.alias, self.window.title, window.title if window else "")
        return str(label).strip().casefold() in {name.casefold() for name in names}

    def require_foreground(self):
        if time.monotonic() >= self.deadline:
            raise DesktopBlocked("The desktop step ran out of time.")
        if self.window is None:
            raise DesktopBlocked("I could not verify the target window.")
        current = window_identity(foreground_handle())
        # The task's own modal dialog (Notepad's Save As) is a different
        # window in front of the pinned one; anything else in front is not
        # this task and gets no input.
        if current is None or (
                current.identity != self.window.identity
                and not owned_dialog(self.window, current)):
            raise DesktopFocusLost(f"'{self.window.title}' lost focus. I stopped before sending more input.")
        return current

    def scan_handle(self):
        """The window to read right now: the pinned one, or its own dialog.

        A modal dialog covers the task window and is what the user is
        looking at, so the scan reads it instead - but only after
        require_foreground has verified it is the task's own dialog and not
        a look-alike wearing the same title.
        """
        return self.require_foreground().handle

    def owns_point(self, x, y):
        return window_at(x, y) == self.require_foreground().handle

    def focused_text(self):
        """Read the focused editor only when it belongs to the pinned window."""
        import uiautomation as auto

        window = self.require_foreground()
        control = auto.GetFocusedControl()
        if control is None or control.IsPassword or control.ProcessId != window.process:
            return None
        parent = control
        for _ in range(16):
            if parent.NativeWindowHandle == window.handle:
                break
            parent = parent.GetParentControl()
            if parent is None:
                return None
        else:
            return None
        try:
            pattern = control.GetValuePattern()
            return pattern.Value if pattern else control.GetTextPattern().DocumentRange.GetText(4096)
        except (AttributeError, OSError):
            return None

    def announce(self, text):
        """Say what this execution is doing right now, before it does it."""
        from assistant import task_progress

        task = self.alias or (self.window.title if self.window else "")
        return task_progress.announce(text, task=task)

    def record_step(self, name, status, reason="", elapsed=0.0):
        """Add one step to this chain and mirror it into the journal.

        The journal is where a person goes to see what happened, so the step
        is written as it completes rather than saved for a summary that may
        never run when the chain aborts. Journaling is best effort: a chain
        must not fail because the ledger is busy.
        """
        step = ChainStep(str(name), str(status), str(reason or ""), float(elapsed or 0.0))
        self.steps.append(step)
        self._last_point = time.monotonic()
        try:
            from assistant import task_journal
            task_journal.record_chain_step(
                self.chain_id, step.name, step.status, step.reason, step.elapsed)
        except Exception:
            logger.debug("chain step journaling failed", exc_info=True)
        return step

    def blocked(self, reason):
        """Construct and record a flow-level stop on this execution only."""
        self.record_step("the task stopped", "blocked", str(reason),
                         time.monotonic() - self._last_point)
        return DesktopBlocked(str(reason))

    def dispatch(self, tool, function, arguments, record=True):
        """Run through the existing guard, with a second check after approval.

        ``record=False`` is for steps the caller judges itself (``choose``
        verifies the goal after the click), so one action earns one chain
        entry carrying its final verdict instead of a premature one.
        """
        from assistant import guard, system_tasks
        from assistant.agent_tools import _result_ok

        selecting = tool in SELECT_TOOLS
        started = time.monotonic()
        record = record and tool not in _READ_ONLY_TOOLS
        action = _action_name(tool, arguments)
        if tool in INPUT_TOOLS | SELECT_TOOLS | CLOSE_TOOLS:
            # Before, not after: a launch or a click can take a second, and
            # the orb must say what is happening while it happens. Read-only
            # steps are left out because they are fast and would overwrite a
            # more specific line with "Looking at the window".
            self.announce(_progress_line(tool, arguments))

        def failure_reason(value):
            if tool == "type_text":
                if not isinstance(value, DesktopBlocked):
                    return "The typing tool did not confirm success."
                reason = str(value)
                payload = str(arguments.get("text") or "")
                return reason.replace(payload, "[text omitted]") if payload else reason
            return str(value or "The tool did not confirm success.")

        try:
            if selecting:
                self.window = None
                self.controls = ()
                self.alias = str(arguments.get("app_name") or arguments.get("title") or "").strip()
            if not selecting:
                self.require_foreground()
                if tool in WINDOW_TOOLS and not self.accepts(arguments.get("window_title")):
                    raise DesktopBlocked("That control is outside the window selected for this step.")
                if tool in CLOSE_TOOLS and not self.accepts(arguments.get("title")):
                    raise DesktopBlocked("That window is outside the current task.")

            def checked(**kwargs):
                if not selecting:
                    self.require_foreground()
                    if tool in INPUT_TOOLS and self.controls:
                        current = controls_from_listing(system_tasks.get_clickable_elements())
                        self.require_foreground()
                        if changed(self.controls, current):
                            raise DesktopBlocked("The task window changed during approval. I left it untouched.")
                        if tool in {"click_at", "double_click_at", "right_click_at", "drag_and_drop"} and (
                            _fingerprint(current) != self.screen
                        ):
                            raise DesktopBlocked("The controls moved since they were observed. I left them untouched.")
                elif time.monotonic() >= self.deadline:
                    raise DesktopBlocked("The desktop step ran out of time before launch.")
                check_cancelled()
                return function(**kwargs)

            with self.scope(selecting=selecting):
                result = guard.call(checked, _tool_name=tool, **arguments)

            if selecting:
                if self.window is None and str(result).casefold().startswith("failed"):
                    raise DesktopBlocked(result)
                self.require_foreground()
            if tool == "get_clickable_elements":
                self.require_foreground()
                self.controls = controls_from_listing(result)
        except Exception as error:
            if record:
                self.record_step(action, "blocked", failure_reason(error),
                                 time.monotonic() - started)
            raise
        if record:
            if not _result_ok(result):
                status, reason = "blocked", failure_reason(result)
            elif selecting:
                status, reason = "verified", ""
            else:
                status, reason = "attempted", "The tool returned without verifying the requested effect."
            self.record_step(action, status, reason, time.monotonic() - started)
        return result

    def observe(self, *, record_stop=True):
        from assistant import system_tasks

        try:
            self.dispatch("get_clickable_elements", system_tasks.get_clickable_elements, {})
        except DesktopBlocked as error:
            if record_stop:
                self.record_step("the task stopped", "blocked", str(error),
                                 time.monotonic() - self._last_point)
            raise
        return self.controls

    @property
    def screen(self):
        return _fingerprint(self.controls)

    def choose(self, label, expected, controls):
        """Click one observed label and check the caller's goal-specific effect.

        The chain entry this earns carries the verdict on the goal, not the
        click: "verified" only when the expected change was seen, "attempted"
        when the click landed but nothing confirmed it.
        """
        from assistant import guard, system_tasks

        name = _action_name("choose_from_list", {"name": label})
        started = time.monotonic()
        try:
            control = find_control(controls, label)
        except (DesktopBlocked, guard.ToolDenied) as error:
            self.record_step(name, "blocked", str(error), time.monotonic() - started)
            raise
        if not control:
            self.record_step(name, "blocked", "no such control is visible",
                             time.monotonic() - started)
            return Transition("blocked", controls)
        attempt = (self.screen, label.casefold())
        if attempt in self.attempts:
            self.record_step(name, "blocked", "already tried once on this screen",
                             time.monotonic() - started)
            return Transition("blocked", controls)
        self.attempts.add(attempt)
        try:
            result = self.dispatch("choose_from_list", system_tasks.choose_from_list,
                                   {"name": label, "exact": True}, record=False)
        except DesktopFocusLost as error:
            # No click acknowledgement arrived. A continuation can inspect
            # the restored window and re-evaluate this control.
            self.attempts.discard(attempt)
            self.record_step(name, "blocked", str(error), time.monotonic() - started)
            raise
        except (DesktopBlocked, guard.ToolDenied) as error:
            self.record_step(name, "blocked", str(error), time.monotonic() - started)
            raise
        if result is not True and not str(result or "").startswith("Clicked"):
            check_cancelled()
            try:
                self.require_foreground()
            except DesktopFocusLost as error:
                self.record_step(name, "attempted", str(error), time.monotonic() - started)
                raise
            self.record_step(name, "blocked", str(result or "the click did not land"),
                             time.monotonic() - started)
            return Transition("blocked", controls, result)
        for index in range(2):
            try:
                after = self.observe(record_stop=False)
                verified = expected(after)
            except (DesktopBlocked, guard.ToolDenied) as error:
                self.record_step(name, "attempted", str(error), time.monotonic() - started)
                raise
            if verified:
                self.record_step(name, "verified", "", time.monotonic() - started)
                return Transition("verified", after, result)
            if index == 0:
                time.sleep(0.35)
        self.record_step(name, "attempted", "clicked, but the expected change was not seen",
                         time.monotonic() - started)
        return Transition("attempted", after, result)
