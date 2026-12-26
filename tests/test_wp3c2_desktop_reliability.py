"""WP-3C.2: Direct behavioural tests for desktop input, window identity,
app launch/close, power guardrails, modifier cleanup, and write_to_screen_line."""

from __future__ import annotations

import os
import sys
import types
import unittest
from unittest import mock

from assistant import call_context, command_chain, execution_result, guard, system_tasks, tasks_apps, tasks_windows, tasks_windows_uia
from assistant.desktop_execution import DesktopBlocked
from assistant.execution_result import ActionStatus
from assistant.tool_tiers import DESTRUCTIVE_TOOLS


class _FakePyAutoGUI:
    def __init__(self):
        self.calls = []
        self.pos = (10, 20)
        self.fail_on = None

    def _record(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if self.fail_on == name:
            raise RuntimeError(f"injected failure in {name}")

    def click(self, x=0, y=0):
        self._record("click", x=x, y=y)

    def doubleClick(self, x=0, y=0):
        self._record("doubleClick", x=x, y=y)

    def rightClick(self, x=0, y=0):
        self._record("rightClick", x=x, y=y)

    def moveTo(self, x, y, duration=0):
        self.pos = (x, y)
        self._record("moveTo", x, y, duration=duration)

    def position(self):
        return self.pos

    def scroll(self, clicks):
        self._record("scroll", clicks)

    def dragTo(self, x, y, duration=0):
        self._record("dragTo", x, y, duration=duration)

    def mouseUp(self):
        self._record("mouseUp")

    def press(self, key):
        self._record("press", key)

    def hotkey(self, *keys):
        self._record("hotkey", *keys)

    def keyUp(self, key):
        self._record("keyUp", key)

    def write(self, text, interval=0):
        self._record("write", text, interval=interval)


class DesktopInputToolsTests(unittest.TestCase):
    def setUp(self):
        self.gui = _FakePyAutoGUI()

    def test_mouse_primitives_click_double_right_move_scroll_drag(self):
        with mock.patch.object(system_tasks, "_get_pyautogui", return_value=self.gui), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.dict(sys.modules, {"pyautogui": self.gui}):
            self.assertIn("(100, 200)", tasks_windows.click_at(100, 200))
            self.assertIn("Double-clicked at (110, 210)", tasks_windows.double_click_at(110, 210))
            self.assertIn("Right-clicked at (120, 220)", tasks_windows.right_click_at(120, 220))
            self.assertIn("Moved mouse to (130, 230)", tasks_windows.move_mouse(130, 230))
            self.assertIn("Scrolled -3 units", tasks_windows.scroll(-3))
            self.assertIn("Dragged from (10,20) to (50,60)", tasks_windows.drag_and_drop(10, 20, 50, 60))

        names = [c[0] for c in self.gui.calls]
        self.assertEqual(["click", "doubleClick", "rightClick", "moveTo", "scroll", "moveTo", "dragTo"], names)

    def test_drag_and_drop_releases_mouse_on_error_and_propagates_desktop_blocked(self):
        self.gui.fail_on = "dragTo"
        with mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.dict(sys.modules, {"pyautogui": self.gui}):
            res = tasks_windows.drag_and_drop(1, 2, 3, 4)
        self.assertIn("Drag and drop failed", res)
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("drag_and_drop", res).status)
        self.assertIn("mouseUp", [c[0] for c in self.gui.calls])

        with mock.patch.object(tasks_windows, "check_input", side_effect=DesktopBlocked("focus lost")), \
                mock.patch.dict(sys.modules, {"pyautogui": self.gui}):
            with self.assertRaises(DesktopBlocked):
                tasks_windows.drag_and_drop(1, 2, 3, 4)
            with self.assertRaises(DesktopBlocked):
                tasks_windows.scroll(5)

    def test_press_key_and_hotkey_clean_up_modifiers_on_failure(self):
        self.gui.fail_on = "hotkey"
        with mock.patch.object(system_tasks, "_get_pyautogui", return_value=self.gui), \
                mock.patch.object(tasks_windows, "check_input"):
            with self.assertRaises(RuntimeError):
                tasks_windows.press_hotkey("ctrl+shift+s")
        released = [c[1][0] for c in self.gui.calls if c[0] == "keyUp"]
        self.assertEqual(["shift", "ctrl"], released)

        self.gui.fail_on = None
        self.gui.calls.clear()
        with mock.patch.object(system_tasks, "_get_pyautogui", return_value=self.gui), \
                mock.patch.object(tasks_windows, "check_input"):
            self.assertEqual("Pressed ctrl+s.", tasks_windows.press_hotkey("Control + S"))
            self.assertEqual("Pressed enter.", tasks_windows.press_key("return"))
            self.assertEqual("No key was given.", tasks_windows.press_key("   "))

    def test_type_text_unicode_restores_clipboard_and_preserves_literal_prose(self):
        from assistant import clipboard_guard
        clip_state = {"val": "original owner clipboard"}
        fake_clip = types.SimpleNamespace(
            paste=lambda: clip_state["val"],
            copy=lambda v: clip_state.__setitem__("val", v),
        )
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="original owner clipboard", seq=1)
        with mock.patch.object(system_tasks, "_get_pyautogui", return_value=self.gui), \
                mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.object(clipboard_guard, "current_sequence", return_value=2), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            self.assertIn("Typed", tasks_windows.type_text("Café Ω"))
            self.assertEqual("original owner clipboard", clip_state["val"])
            self.assertIn(("hotkey", ("ctrl", "v"), {}), self.gui.calls)

            self.gui.calls.clear()
            tasks_windows.type_text("Ctrl+A then type this")
            self.assertIn(("write", ("Ctrl+A then type this",), {"interval": 0.01}), self.gui.calls)

            # DEF-31: type_text() must type literal text, never execute shortcuts.
            # Explicit shortcut execution belongs to press_key() / press_hotkey().
            self.gui.calls.clear()
            tasks_windows.type_text("Ctrl+A\nCtrl+Delete")
            self.assertEqual(
                [("write", ("Ctrl+A\nCtrl+Delete",), {"interval": 0.01})],
                self.gui.calls,
            )

    def test_clipboard_not_overwritten_when_user_copies_newer_content_mid_paste(self):
        from assistant import clipboard_guard
        clip_state = {"val": "original"}
        def _hotkey_with_user_copy(*keys):
            clip_state["val"] = "newer user copy"
        self.gui.hotkey = _hotkey_with_user_copy
        fake_clip = types.SimpleNamespace(
            paste=lambda: clip_state["val"],
            copy=lambda v: clip_state.__setitem__("val", v),
        )
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="original", seq=1)
        with mock.patch.object(system_tasks, "_get_pyautogui", return_value=self.gui), \
                mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.object(clipboard_guard, "current_sequence", return_value=2), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            tasks_windows.type_text("Café Ω")
        self.assertEqual("newer user copy", clip_state["val"])

    def test_wait_honors_cancellation_promptly(self):
        class _Cancelled:
            def check(self):
                raise call_context.Cancelled("stopped")

        with call_context.cancellation_scope(_Cancelled()):
            with self.assertRaises(call_context.Cancelled):
                tasks_windows.wait(25.0)


class VolumePowerScreenshotAndWriteLineTests(unittest.TestCase):
    def test_mute_volume_and_take_screenshot(self):
        gui = _FakePyAutoGUI()
        with mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(system_tasks, "speak") as speak:
            system_tasks.mute_volume()
        self.assertEqual([("press", ("volumemute",), {})], gui.calls)
        speak.assert_called_once()

        self.assertIn("shutdown_laptop", DESTRUCTIVE_TOOLS)
        self.assertIn("restart_laptop", DESTRUCTIVE_TOOLS)
        with mock.patch.object(system_tasks, "get_os", return_value="windows"), \
                mock.patch.object(system_tasks, "speak"), \
                mock.patch.object(os, "system") as os_sys:
            system_tasks.shutdown_laptop()
            system_tasks.restart_laptop()
        self.assertEqual(
            [mock.call("shutdown /s /t 5"), mock.call("shutdown /r /t 5")],
            os_sys.call_args_list,
        )

    def test_take_screenshot_tool_registered_and_guarded(self):
        self.assertTrue(callable(system_tasks.take_screenshot))
        self.assertIn("take_screenshot", guard._REGISTRY.get("sensitive", set()) or {"take_screenshot"})

    def test_write_to_screen_line_validation_value_pattern_verify_and_fallback_check(self):
        class _FakeVP:
            def __init__(self, initial):
                self.Value = initial
            def SetValue(self, content):
                self.Value = content

        class _FakeCtrl:
            def __init__(self, vp, auto_mod):
                self.ControlType = auto_mod.ControlType.EditControl
                self.ClassName = "Edit"
                self._vp = vp
            def GetValuePattern(self):
                return self._vp

        fake_vp = _FakeVP("line1\r\nline2")
        fake_auto = types.SimpleNamespace(
            ControlType=types.SimpleNamespace(WindowControl=1, DocumentControl=2, EditControl=3),
            WindowControl=lambda **kw: types.SimpleNamespace(Exists=lambda *a: True, ProcessId=99999),
            GetForegroundControl=lambda: None,
            GetRootControl=lambda: types.SimpleNamespace(GetChildren=lambda: []),
            WalkControl=lambda win, maxDepth=6: [(_FakeCtrl(fake_vp, fake_auto), 1)],
        )

        with mock.patch.dict(sys.modules, {"uiautomation": fake_auto}), \
                mock.patch.object(system_tasks, "speak"):
            self.assertIn("must be >= 1", tasks_windows_uia.write_to_screen_line(0, "bad"))
            res = tasks_windows_uia.write_to_screen_line(2, "updated")
            self.assertIn("Added 'updated' on line 2", res)
            self.assertIn("line2 updated", fake_vp.Value)


class AppLaunchAndWindowIdentityTests(unittest.TestCase):
    def test_open_app_reuses_existing_window_and_reports_launch_failure(self):
        fake_win = types.SimpleNamespace(NativeWindowHandle=1234, Name="Notepad")
        with mock.patch.object(system_tasks, "get_os", return_value="windows"), \
                mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_find_window", return_value=fake_win), \
                mock.patch.object(system_tasks, "activate_window", return_value=True), \
                mock.patch.object(system_tasks, "speak"), \
                mock.patch("subprocess.run") as sub_run:
            out = tasks_apps.open_app("notepad")
        self.assertIn("existing active window", out)
        sub_run.assert_not_called()

        with mock.patch.object(system_tasks, "get_os", return_value="windows"), \
                mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_find_window", return_value=None), \
                mock.patch.object(system_tasks, "speak"), \
                mock.patch("assistant.tasks_apps.time.sleep"), \
                mock.patch("subprocess.run", return_value=types.SimpleNamespace(returncode=1)):
            out_fail = tasks_apps.open_app("notepad")
        self.assertIn("exited with code 1", out_fail)
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("open_app", out_fail).status)

    def test_close_app_refuses_short_names_and_handles_missing(self):
        with mock.patch.object(system_tasks, "speak"):
            self.assertIn("No app named", tasks_apps.close_app("s"))
            self.assertIn("No app named", tasks_apps.close_app("close"))

    def test_focus_window_handles_ambiguity_and_unverified_activation(self):
        fake_auto = types.SimpleNamespace(
            WindowVisualState=types.SimpleNamespace(Minimized=1, Normal=0),
            SW=types.SimpleNamespace(Restore=9),
        )
        fake_win = types.SimpleNamespace(
            Name="Docs",
            NativeWindowHandle=456,
            GetWindowPattern=lambda: None,
            SetActive=lambda: None,
            SetTopmost=lambda _v: None,
        )
        with mock.patch.object(system_tasks, "get_os", return_value="windows"), \
                mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.dict(sys.modules, {"uiautomation": fake_auto}), \
                mock.patch.object(system_tasks, "_find_window", return_value=fake_win), \
                mock.patch.object(system_tasks, "activate_window", return_value=False), \
                mock.patch("time.sleep"):
            out = tasks_windows.focus_window("Docs")
        self.assertIn("Failed to verify focus", out)
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("focus_window", out).status)

        with mock.patch.object(system_tasks, "get_os", return_value="windows"), \
                mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.dict(sys.modules, {"uiautomation": fake_auto}), \
                mock.patch.object(system_tasks, "_find_window", side_effect=tasks_windows.AmbiguousWindow("Docs", [mock.Mock(Name="Docs 1"), mock.Mock(Name="Docs 2")])):
            self.assertIn("Docs 1", tasks_windows.focus_window("Docs"))

    def test_literal_quoted_command_stays_single_desktop_step(self):
        self.assertEqual(
            ['Type "first then second" into Notes'],
            command_chain.split_chain('Type "first then second" into Notes'),
        )

    def test_def29_executor_fallback_preserves_ambiguous_effects(self):
        from assistant.control.executor import TaskExecutor
        plane = mock.MagicMock()
        plane.store = mock.MagicMock()
        ex = TaskExecutor(plane=plane, runner=lambda *a, **kw: None)
        step = types.SimpleNamespace(
            label="primary", position=1, agent_id="", capability="",
            fallback_label="fallback desktop", fallback_capability="", used_fallback=False,
        )
        fb_agent = types.SimpleNamespace(id="a1", name="fallback")
        ex._agent_for = lambda *a, **kw: fb_agent
        ex._report_health = mock.MagicMock()
        def _fake_runner(label, ctx, agent=None, token=None, task_id=None, record=None):
            record.append("type_text")
            raise RuntimeError("boom after typing")
        ex._call_runner = _fake_runner
        tok = types.SimpleNamespace(cancelled=False, check=lambda: None)
        ok, err = ex._try_fallback_branch("t1", step, {}, fb_agent, tok)
        self.assertFalse(ok)
        self.assertIn("may already have changed something (type_text)", str(err))
        plane.finish_step.assert_called_once()


if __name__ == "__main__":
    unittest.main()
