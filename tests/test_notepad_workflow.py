"""A native Windows workflow beyond Netflix: Notepad, typed, saved.

The executor is only as good as its worst moment - a modal dialog. Notepad's
own Save As opens a separate top-level window over the pinned one, and a
look-alike dialog from another app dresses exactly the same. This file runs
the real workflow end to end (open Notepad, type a sentence, Save As,
verify the file's exact contents) and pins that a dialog is accepted only
when it belongs to the task's own window.

The windows are real. In the workflow, Notepad and its dialog really take
the foreground. The look-alike test supplies which window is in front (the
same stand test_desktop_native uses) while the process and owner checks run
against the real OS with real handles.
"""
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SENTENCE = "The quick brown fox jumps over the lazy dog."

# A window wearing Notepad's dialog title, in another process.
_LOOK_ALIKE = r"""
import win32api, win32con, win32gui
module = win32api.GetModuleHandle(None)
cls = win32gui.WNDCLASS()
cls.hInstance = module
cls.lpszClassName = "VaveLookAlikeDialog"
cls.lpfnWndProc = win32gui.DefWindowProc
try:
    win32gui.RegisterClass(cls)
except win32gui.error:
    pass
handle = win32gui.CreateWindowEx(
    0, cls.lpszClassName, "Save As",
    win32con.WS_OVERLAPPEDWINDOW | win32con.WS_VISIBLE,
    120, 120, 420, 260, 0, 0, module, None)
print(handle, flush=True)
win32gui.PumpMessages()
"""


class DialogOwnershipTests(unittest.TestCase):
    """A dialog belongs to the task only through process and owner."""

    PINNED = None
    FG = {"handle": 0}
    IDENTITIES = {}
    OWNERS = {}

    def setUp(self):
        from assistant import call_context
        from assistant.desktop_execution import Window

        # Phase 2D: ambient origin is missing (deny-safe); model the
        # local voice principal explicitly.
        self._origin_token = call_context.set_origin("voice")
        self.PINNED = Window(100, 1, "Untitled - Notepad")
        self.IDENTITIES = {}
        self.OWNERS = {}
        self.FG = {"handle": 100}

    def tearDown(self):
        from assistant import call_context
        call_context.reset_origin(self._origin_token)

    def _execution(self):
        from assistant import desktop_execution as desktop

        execution = desktop.DesktopExecution()
        execution.window = self.PINNED
        return execution

    def _run(self, fn, *args):
        from assistant import desktop_execution as desktop

        with mock.patch.object(desktop, "foreground_handle",
                               side_effect=lambda: self.FG["handle"]), \
             mock.patch.object(
                 desktop, "window_identity",
                 side_effect=lambda h: self.IDENTITIES.get(h)), \
             mock.patch.object(
                 desktop, "_owner_of",
                 side_effect=lambda h: self.OWNERS.get(h, 0)):
            return fn(*args)

    def _window(self, handle, process, title):
        from assistant.desktop_execution import Window

        window = Window(handle, process, title)
        self.IDENTITIES[handle] = window
        return window

    def test_the_pinned_window_itself_stays_valid(self):
        self._window(100, 1, "Untitled - Notepad")
        self._run(self._execution().require_foreground)

    def test_the_tasks_own_dialog_is_accepted(self):
        # Notepad's Save As: same process, owned by the pinned window.
        dialog = self._window(200, 1, "Save As")
        self.OWNERS[200] = 100
        self.FG["handle"] = 200
        execution = self._execution()
        current = self._run(execution.require_foreground)
        # The checks follow the dialog while it is up: clicks and scans must
        # target what the user sees, not the window it covers.
        self.assertEqual(200, current.handle)
        self.assertEqual(200, self._run(execution.scan_handle))
        self.assertIs(dialog, current)

    def test_an_owner_chain_still_counts_as_the_tasks_dialog(self):
        self._window(201, 1, "Save As")
        self.OWNERS[201] = 200
        self.OWNERS[200] = 100
        self.FG["handle"] = 201
        execution = self._execution()
        self.assertEqual(201, self._run(execution.scan_handle))

    def test_a_look_alike_dialog_from_another_app_is_rejected(self):
        # Same title, same dress, different app: refused.
        self._window(300, 2, "Save As")
        self.FG["handle"] = 300
        execution = self._execution()
        with self.assertRaises(desktop_blocked()) as caught:
            self._run(execution.scan_handle)
        self.assertIn("lost focus", str(caught.exception))

    def test_an_unowned_window_of_the_same_process_is_rejected(self):
        # A stray window of the task's own app that is not its dialog.
        self._window(400, 1, "Save As")
        self.FG["handle"] = 400
        execution = self._execution()
        with self.assertRaises(desktop_blocked()):
            self._run(execution.scan_handle)

    def test_input_never_reaches_a_look_alike(self):
        # The rejection happens before any keystroke is sent.
        self._window(300, 2, "Save As")
        self.FG["handle"] = 300
        execution = self._execution()
        never = mock.Mock(side_effect=AssertionError(
            "input reached a look-alike dialog"))

        def go():
            execution.dispatch("type_text", never, {"text": "owned.txt"})

        with self.assertRaises(desktop_blocked()):
            self._run(go)
        never.assert_not_called()


def desktop_blocked():
    from assistant.desktop_execution import DesktopBlocked

    return DesktopBlocked


def _is_own_notepad_title(title: str) -> bool:
    low = str(title or "").lstrip("* ").strip().lower()
    return (
        low.startswith("untitled")
        or low.startswith("vave draft ")
        or low.startswith("sentence.txt -")
        or "vave-notepad-" in low
    )


def _wm_close_handle(handle: int, timeout: float = 2.0) -> bool:
    try:
        import ctypes
        import win32gui
    except Exception:
        return False
    if not handle or not win32gui.IsWindow(handle):
        return True
    ctypes.windll.user32.PostMessageW(handle, 0x0010, 0, 0)  # WM_CLOSE
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not win32gui.IsWindow(handle):
            return True
        time.sleep(0.05)
    return not win32gui.IsWindow(handle)


def _close_notepad_window(execution):
    """Close the Notepad window this task opened cleanly via WM_CLOSE first.

    The title changes after Save As, and a Notepad left open (or killed abruptly)
    keeps its tab for Windows to restore on the next launch, which makes the next
    run see extra windows. Prefer WM_CLOSE so Windows 11 Notepad closes without
    accumulating crash-restored tabs.
    """
    from assistant import system_tasks
    from assistant.desktop_execution import window_identity

    try:
        handle = execution.window.handle if execution.window else None
        window = window_identity(handle) if handle else None
        title = window.title if window else ""
        if window and "notepad" in title.lower() and _is_own_notepad_title(title):
            if _wm_close_handle(window.handle, timeout=2.0):
                return
            system_tasks.close_window(title)
            return
    except Exception:
        pass
    try:
        system_tasks.close_window("Untitled - Notepad")
    except Exception:
        pass


def _poll_notepad_pinned(execution, system_tasks, timeout: float = 6.0):
    deadline = time.monotonic() + timeout
    while execution.window is None and time.monotonic() < deadline:
        try:
            execution.dispatch("focus_window", system_tasks.focus_window,
                               {"title": "Untitled - Notepad"})
        except Exception:
            try:
                execution.dispatch("focus_window", system_tasks.focus_window,
                                   {"title": "notepad"})
            except Exception:
                pass
        if execution.window is not None:
            break
        time.sleep(0.15)


def _poll_save_as_controls(send, execution, timeout: float = 6.0):
    from assistant import desktop_execution
    deadline = time.monotonic() + timeout
    last_labels = set()
    while time.monotonic() < deadline:
        fg = desktop_execution.foreground_handle()
        fg_win = desktop_execution.window_identity(fg)
        is_dialog = (
            fg_win is not None
            and execution.window is not None
            and fg_win.handle != execution.window.handle
            and desktop_execution.owned_dialog(execution.window, fg_win)
        )
        if is_dialog or time.monotonic() + 1.5 >= deadline:
            controls = send(execution.observe)
            last_labels = {control.label.casefold() for control in controls}
            if {"save", "cancel"} & last_labels:
                return last_labels
        time.sleep(0.15)
    return last_labels


def _is_input_desktop() -> bool:
    """True when this thread is attached to the interactive input desktop.

    An isolated sandbox or CI virtual desktop (e.g. ``exebox-*``) never
    becomes the OS input desktop, so ``GetForegroundWindow()`` stays 0 and
    ``DesktopExecution.require_foreground()`` correctly refuses to bind.
    Fails open (returns True) if desktop names cannot be queried.
    """
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        def _desktop_name(handle):
            if not handle:
                return ""
            buf = ctypes.create_unicode_buffer(256)
            needed = ctypes.c_ulong()
            if user32.GetUserObjectInformationW(handle, 2, buf, 512, ctypes.byref(needed)):
                return str(buf.value or "").strip()
            return ""

        cur_name = _desktop_name(user32.GetThreadDesktop(kernel32.GetCurrentThreadId()))
        inp_handle = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
        if not inp_handle:
            return True
        try:
            inp_name = _desktop_name(inp_handle)
        finally:
            user32.CloseDesktop(inp_handle)
        if cur_name and inp_name and cur_name.casefold() != inp_name.casefold():
            return False
    except Exception:
        return True
    return True


class NotepadWorkflowTests(unittest.TestCase):
    """The real workflow: open Notepad -> type -> Save As -> verify."""

    def setUp(self):
        # These three tests drive real windows. A suite started directly, while
        # the gate is running, closes them mid-test and the failure looks like
        # a product bug. Ask first; the gate itself always runs them.
        from tests.desktop_quiet import require_free_desktop
        require_free_desktop(self)
        if not _is_input_desktop():
            self.skipTest(
                "real-window Notepad test requires the interactive input desktop; "
                "current thread desktop is isolated"
            )
        from assistant import call_context
        self._origin_token = call_context.set_origin("voice")

    def tearDown(self):
        from assistant import call_context
        call_context.reset_origin(self._origin_token)

    def test_open_notepad_type_save_as_verifies_exact_contents(self):
        from assistant import desktop_execution, system_tasks
        from assistant.desktop_execution import DesktopBlocked, DesktopExecution

        tempdir = Path(tempfile.mkdtemp(prefix="vave-notepad-"))
        target = tempdir / "sentence.txt"
        execution = DesktopExecution()

        def send(call, *args, attempts=5):
            """Run one step, re-focusing when the shared desktop is stolen.

            Another test suite on this machine opens and closes windows while
            this one runs; a stolen focus must not decide this verdict. Every
            attempt goes through the real dispatch and its focus guard, and
            recovery refocuses the Notepad window this task pinned.
            """
            last = None
            for _ in range(attempts):
                try:
                    return call(*args)
                except DesktopBlocked as error:
                    last = error
                    if not any(word in str(error) for word in
                               ("lost focus", "verify the target window")):
                        raise
                    target_title = (
                        execution.window.title.lstrip("* ")
                        if execution.window and execution.window.title
                        else "Untitled - Notepad"
                    )
                    try:
                        execution.dispatch("focus_window", system_tasks.focus_window,
                                           {"title": target_title})
                    except DesktopBlocked:
                        pass
                    # Re-pin only the window this task opened. A desktop that
                    # hands back some other app must stop the test, not type
                    # the sentence into it.
                    handle = desktop_execution.foreground_handle()
                    window = desktop_execution.window_identity(handle)
                    if window and _is_own_notepad_title(window.title):
                        execution.bind(handle)
                    time.sleep(0.3)
            raise last

        try:
            try:
                execution.dispatch("open_app", system_tasks.open_app,
                                   {"app_name": "notepad"})
            except Exception as error:
                from assistant.tasks_windows import AmbiguousWindow
                if isinstance(error, AmbiguousWindow):
                    self.skipTest("another Notepad window is open; this real-window "
                                  "test needs a clean desktop")
                raise
            _poll_notepad_pinned(execution, system_tasks)
            self.assertIsNotNone(execution.window,
                                 "no Notepad window was pinned")
            if not _is_own_notepad_title(getattr(execution.window, "title", "")):
                self.skipTest("Notepad restored another window; this real-window "
                              "test needs a clean desktop")

            # Type the sentence and read it back out of the editor before
            # opening Save As: a freshly opened window can drop the first
            # keystrokes while its editor is still attaching, and a saved
            # file holding a partial sentence would pass or fail for the
            # wrong reason. Copy is the editor's own content, so it is the
            # read that cannot lie.
            import pyperclip
            for _ in range(3):
                send(execution.dispatch, "type_text", system_tasks.type_text,
                     {"text": SENTENCE})
                time.sleep(0.25)
                send(execution.dispatch, "press_key", system_tasks.press_key,
                     {"key": "ctrl+a"})
                send(execution.dispatch, "press_key", system_tasks.press_key,
                     {"key": "ctrl+c"})
                time.sleep(0.15)
                if str(pyperclip.paste() or "") == SENTENCE:
                    break
                send(execution.dispatch, "press_key", system_tasks.press_key,
                     {"key": "delete"})
                time.sleep(0.15)
            self.assertEqual(SENTENCE, str(pyperclip.paste() or ""),
                             "Notepad did not take the whole sentence")

            send(execution.dispatch, "press_key", system_tasks.press_key,
                 {"key": "ctrl+shift+s"})
            # The scan must follow the dialog: poll until the dialog's own
            # controls answer instead of sleeping blindly.
            labels = _poll_save_as_controls(send, execution)
            self.assertTrue({"save", "cancel"} & labels,
                            f"the Save As dialog was not read: {sorted(labels)}")

            send(execution.dispatch, "type_text", system_tasks.type_text,
                 {"text": str(target)})
            send(execution.dispatch, "choose_from_list", system_tasks.choose_from_list,
                 {"name": "Save", "exact": True})
            deadline = time.monotonic() + 10
            while not target.exists() and time.monotonic() < deadline:
                time.sleep(0.2)

            self.assertTrue(target.exists(),
                            "the Save As dialog did not write the file")
            # The contents are exactly the sentence that was typed.
            self.assertEqual(SENTENCE,
                             target.read_text(encoding="utf-8-sig"))
        finally:
            import shutil
            shutil.rmtree(tempdir, ignore_errors=True)
            _close_notepad_window(execution)

    def test_a_look_alike_dialog_from_another_app_is_rejected(self):
        from assistant import system_tasks
        from assistant.desktop_execution import DesktopBlocked, DesktopExecution

        execution = DesktopExecution()
        fixture = subprocess.Popen(
            [sys.executable, "-c", _LOOK_ALIKE],
            stdout=subprocess.PIPE, text=True, creationflags=0x08000000)
        try:
            handle = int(fixture.stdout.readline().strip())
            try:
                execution.dispatch("open_app", system_tasks.open_app,
                                   {"app_name": "notepad"})
            except Exception as error:
                from assistant.tasks_windows import AmbiguousWindow
                if isinstance(error, AmbiguousWindow):
                    self.skipTest("another Notepad window is open; this real-window "
                                  "test needs a clean desktop")
                raise
            _poll_notepad_pinned(execution, system_tasks)
            self.assertIsNotNone(execution.window,
                                 "no Notepad window was pinned")
            if not _is_own_notepad_title(getattr(execution.window, "title", "")):
                self.skipTest("Notepad restored another window; this real-window "
                              "test needs a clean desktop")

            # The user switches to the look-alike: same title as Notepad's
            # dialog, but it belongs to another process. The process and
            # owner checks here run against the real OS.
            never = mock.Mock(side_effect=AssertionError(
                "input reached a look-alike dialog"))
            with mock.patch("assistant.desktop_execution.foreground_handle",
                            return_value=handle):
                with self.assertRaises(DesktopBlocked):
                    execution.dispatch("type_text", never,
                                       {"text": "owned.txt"})
            never.assert_not_called()
        finally:
            # Close the fixture's window before killing the process: a killed
            # process can leave its window behind with a dead message queue,
            # and the next window lookup may block reading its title.
            if not _wm_close_handle(handle, timeout=1.5):
                try:
                    system_tasks.close_window("Save As")
                except Exception:
                    pass
            fixture.terminate()
            try:
                fixture.wait(timeout=5)
            except Exception:
                pass
            # The pipe is a handle of this process, not of the fixture: left
            # open, its TextIOWrapper is collected later as an unclosed file
            # and the gate reports a resource outliving this test.
            if fixture.stdout is not None:
                fixture.stdout.close()
            _close_notepad_window(execution)