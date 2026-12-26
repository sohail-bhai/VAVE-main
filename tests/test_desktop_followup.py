"""Focused regression tests for desktop review follow-up findings (DEF-30..DEF-34)."""

from __future__ import annotations

import sys
import types
import unittest
from unittest import mock

from assistant import call_context, clipboard_guard, execution_result, system_tasks, tasks_windows
from assistant.desktop_execution import DesktopBlocked
from assistant.execution_result import ActionStatus


class _FakePyAutoGUI:
    def __init__(self):
        self.calls = []
        self.fail_on = None
        self.hotkey_hook = None

    def _rec(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if name == "hotkey" and self.hotkey_hook:
            self.hotkey_hook(*args)
        if self.fail_on == name:
            raise RuntimeError(f"boom in {name}")

    def hotkey(self, *keys):
        self._rec("hotkey", *keys)

    def keyUp(self, key):
        self._rec("keyUp", key)

    def write(self, text, interval=0):
        self._rec("write", text, interval=interval)

    def press(self, key):
        self._rec("press", key)


class FocusVerificationBeforeTypingTests(unittest.TestCase):
    """DEF-30: failed or ambiguous focus must block typing/pasting."""

    def _run_with_focus(self, focus_return, text="hello", target="Docs"):
        gui = _FakePyAutoGUI()
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(system_tasks, "focus_window", return_value=focus_return), \
                mock.patch.object(tasks_windows, "active_execution", return_value=None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch("assistant.tasks_windows.time.sleep"):
            out = tasks_windows.type_text(text, window_title=target)
        return out, gui

    def test_failed_focus_blocks_write(self):
        for msg in (
            "No open window matches 'Docs'. Use list_windows to see what is available.",
            "Failed to verify focus moved to 'Docs'.",
            "Two windows match 'Docs': 'Docs 1', 'Docs 2'. Which window should I use? Say the exact name.",
            "Failed to focus window: Access denied",
            "ERROR: The 'uiautomation' module is missing.",
        ):
            with self.subTest(msg=msg):
                out, gui = self._run_with_focus(msg, text="hello")
                self.assertEqual([], gui.calls)
                outcome = execution_result.from_legacy("type_text", out)
                self.assertIn(outcome.status, (ActionStatus.FAILED, ActionStatus.BLOCKED, ActionStatus.UNSUPPORTED))

    def test_changed_foreground_handle_blocks_typing_after_focus(self):
        gui = _FakePyAutoGUI()
        win_cls = types.SimpleNamespace
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(system_tasks, "focus_window", return_value="Focused the window 'Docs'."), \
                mock.patch.object(system_tasks, "_find_window", return_value=win_cls(NativeWindowHandle=100, ProcessId=42, Name="Docs")), \
                mock.patch.object(tasks_windows, "active_execution", return_value=None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch("assistant.desktop_execution.foreground_handle", return_value=999), \
                mock.patch("assistant.desktop_execution.window_identity", return_value=win_cls(handle=999, process=77, title="Other")), \
                mock.patch("assistant.tasks_windows.time.sleep"):
            out = tasks_windows.type_text("secret", window_title="Docs")
        self.assertEqual([], gui.calls)
        self.assertEqual(ActionStatus.BLOCKED, execution_result.from_legacy("type_text", out).status)

    def test_verify_target_foreground_fails_closed_on_errors_missing_handle_and_reuse(self):
        # Exception reading foreground handle
        with mock.patch("assistant.desktop_execution.foreground_handle", side_effect=OSError("no desktop")):
            self.assertFalse(tasks_windows._verify_target_foreground("Docs", expected_handle=123))
        # Generic exception in _find_window when no expected handle
        with mock.patch("assistant.desktop_execution.foreground_handle", return_value=500), \
                mock.patch.object(system_tasks, "_find_window", side_effect=RuntimeError("uia down")):
            self.assertFalse(tasks_windows._verify_target_foreground("Docs"))
        # Target lacks usable NativeWindowHandle
        with mock.patch("assistant.desktop_execution.foreground_handle", return_value=500), \
                mock.patch.object(system_tasks, "_find_window", return_value=types.SimpleNamespace(NativeWindowHandle=0, Name="Docs")):
            self.assertFalse(tasks_windows._verify_target_foreground("Docs"))
        # Reused handle belonging to a different process
        with mock.patch("assistant.desktop_execution.foreground_handle", return_value=123), \
                mock.patch("assistant.desktop_execution.window_identity", return_value=types.SimpleNamespace(handle=123, process=999, title="Other")):
            self.assertFalse(tasks_windows._verify_target_foreground("Docs", expected_handle=123, expected_process=42))
        # Matching handle + matching process succeeds
        with mock.patch("assistant.desktop_execution.foreground_handle", return_value=123), \
                mock.patch("assistant.desktop_execution.window_identity", return_value=types.SimpleNamespace(handle=123, process=42, title="Docs")):
            self.assertTrue(tasks_windows._verify_target_foreground("Docs", expected_handle=123, expected_process=42))

    def test_focus_lost_before_clipboard_copy_or_ascii_write_emits_zero_keystrokes(self):
        gui = _FakePyAutoGUI()
        focus_ok = tasks_windows._desktop_result("Focused the window 'Docs'.", ActionStatus.SUCCEEDED, tool="focus_window")
        focus_ok.target_handle = 100
        focus_ok.target_process = 42
        clip_copy = mock.Mock()
        fake_clip = types.SimpleNamespace(paste=lambda: "orig", copy=clip_copy)
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="orig", seq=1)

        # First check (post-focus) passes, second check (pre-clipboard-copy) fails.
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(system_tasks, "focus_window", return_value=focus_ok), \
                mock.patch.object(tasks_windows, "active_execution", return_value=None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(tasks_windows, "_verify_target_foreground", side_effect=[True, False]), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}), \
                mock.patch("assistant.tasks_windows.time.sleep"):
            out = tasks_windows.type_text("Café Ω", window_title="Docs")
        self.assertEqual([], gui.calls)
        clip_copy.assert_not_called()
        self.assertEqual(ActionStatus.BLOCKED, execution_result.from_legacy("type_text", out).status)

        # ASCII direct write path also blocks when focus drops before write().
        gui.calls.clear()
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(system_tasks, "focus_window", return_value=focus_ok), \
                mock.patch.object(tasks_windows, "active_execution", return_value=None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(tasks_windows, "_verify_target_foreground", side_effect=[True, False]), \
                mock.patch("assistant.tasks_windows.time.sleep"):
            out2 = tasks_windows.type_text("plain ascii", window_title="Docs")
        self.assertEqual([], gui.calls)
        self.assertEqual(ActionStatus.BLOCKED, execution_result.from_legacy("type_text", out2).status)

    def test_verify_target_foreground_non_windows_fails_closed(self):
        with mock.patch.object(system_tasks, "get_os", return_value="darwin"), \
                mock.patch.object(system_tasks, "_osascript", return_value=(1, "")):
            self.assertFalse(tasks_windows._verify_target_foreground("Notes"))
        with mock.patch.object(system_tasks, "get_os", return_value="darwin"), \
                mock.patch.object(system_tasks, "_osascript", return_value=(0, "Untitled - Notes")):
            self.assertTrue(tasks_windows._verify_target_foreground("Notes"))
        with mock.patch.object(system_tasks, "get_os", return_value="linux"), \
                mock.patch.object(system_tasks, "_have_tool", return_value=False):
            self.assertFalse(tasks_windows._verify_target_foreground("Notes"))


class LiteralTextVsShortcutTests(unittest.TestCase):
    """DEF-31: type_text must type literal text, never execute shortcuts."""

    def test_shortcut_like_strings_are_typed_literally(self):
        cases = (
            "Ctrl+A",
            "Ctrl+S",
            "Alt+F4",
            "Ctrl+A\nCtrl+Delete",
            "Use Ctrl+A followed by Ctrl+Delete to clear a field.",
            "def shortcut(): return 'ctrl+s'",
        )
        for text in cases:
            with self.subTest(text=text):
                gui = _FakePyAutoGUI()
                with mock.patch.object(system_tasks, "_ensure_com"), \
                        mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                        mock.patch.object(system_tasks, "press_key") as press_key, \
                        mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                        mock.patch.object(tasks_windows, "check_input"):
                    out = tasks_windows.type_text(text)
                press_key.assert_not_called()
                self.assertEqual([("write", (text,), {"interval": 0.01})], gui.calls)
                self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("type_text", out).status)


class UncertainPasteNoDuplicateTests(unittest.TestCase):
    """DEF-32: exception after ctrl+v dispatch must NOT fall through to write()."""

    def test_exception_during_paste_returns_uncertain_without_write(self):
        gui = _FakePyAutoGUI()
        gui.fail_on = "hotkey"
        clip_state = {"val": "before"}
        fake_clip = types.SimpleNamespace(
            paste=lambda: clip_state["val"],
            copy=lambda v: clip_state.__setitem__("val", v),
        )
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="before", seq=1)
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.object(clipboard_guard, "current_sequence", return_value=2), \
                mock.patch.object(clipboard_guard, "restore_clipboard", return_value=True), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            out = tasks_windows.type_text("Café Ω")
        self.assertFalse(any(c[0] == "write" for c in gui.calls))
        outcome = execution_result.from_legacy("type_text", out)
        self.assertEqual(ActionStatus.UNCERTAIN, outcome.status)

    def test_failure_before_clipboard_mutation_never_pastes_or_silently_drops_unicode(self):
        gui = _FakePyAutoGUI()
        fake_clip = types.SimpleNamespace(
            paste=lambda: "before",
            copy=mock.Mock(side_effect=RuntimeError("clipboard locked")),
        )
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="before", seq=1)
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            out = tasks_windows.type_text("Café Ω")
        self.assertEqual([], gui.calls)
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("type_text", out).status)

    def test_failure_before_clipboard_mutation_allows_ascii_symbol_write(self):
        gui = _FakePyAutoGUI()
        fake_clip = types.SimpleNamespace(
            paste=lambda: "before",
            copy=mock.Mock(side_effect=RuntimeError("clipboard locked")),
        )
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="before", seq=1)
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            out = tasks_windows.type_text("a@b.com")
        self.assertEqual([("write", ("a@b.com",), {"interval": 0.01})], gui.calls)
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("type_text", out).status)

    def test_cancelled_during_paste_raises_cancelled_without_name_error(self):
        gui = _FakePyAutoGUI()
        class _BoomCancel(call_context.Cancelled):
            pass
        def _cancel_hotkey(*keys):
            raise _BoomCancel("stopped")
        gui.hotkey = _cancel_hotkey
        clip_state = {"val": "before"}
        fake_clip = types.SimpleNamespace(
            paste=lambda: clip_state["val"],
            copy=lambda v: clip_state.__setitem__("val", v),
        )
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="before", seq=1)
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.object(clipboard_guard, "current_sequence", return_value=2), \
                mock.patch.object(clipboard_guard, "restore_clipboard", return_value=True), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            with self.assertRaises(call_context.Cancelled):
                tasks_windows.type_text("Café Ω")


class ClipboardIntegrityGuardTests(unittest.TestCase):
    """DEF-33: never clobber non-text/rich/locked clipboard formats during type_text."""

    def test_non_text_clipboard_is_not_overwritten_for_unicode(self):
        gui = _FakePyAutoGUI()
        copy_spy = mock.Mock()
        fake_clip = types.SimpleNamespace(paste=lambda: "", copy=copy_spy)
        snap = clipboard_guard.ClipboardSnapshot(kind="non_text", formats=("CF_DIB",), seq=5)
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            out = tasks_windows.type_text("Café Ω")
        copy_spy.assert_not_called()
        self.assertEqual([], gui.calls)
        self.assertEqual(ActionStatus.BLOCKED, execution_result.from_legacy("type_text", out).status)

    def test_restore_skipped_when_sequence_number_changed(self):
        copy_spy = mock.Mock()
        fake_clip = types.SimpleNamespace(paste=lambda: "payload", copy=copy_spy)
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="orig", seq=10)
        with mock.patch.object(clipboard_guard, "current_sequence", return_value=12), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            restored = clipboard_guard.restore_clipboard(snap, expected_text="payload", expected_seq=11)
        self.assertFalse(restored)
        copy_spy.assert_not_called()


class ExecutorTypedFallbackAmbiguityTests(unittest.TestCase):
    """DEF-34: typed ambiguous fallback error + cancellation after fb_effects."""

    def _make_executor(self):
        from assistant.control.executor import TaskExecutor
        plane = mock.MagicMock()
        plane.store = mock.MagicMock()
        ex = TaskExecutor(plane=plane, runner=lambda *a, **kw: None)
        ex._report_health = mock.MagicMock()
        return ex, plane

    def test_run_step_preserves_ambiguous_fallback_without_string_matching(self):
        from assistant.control import executor as ex_mod
        ex, plane = self._make_executor()
        step = types.SimpleNamespace(
            label="primary", position=1, agent_id="", capability="",
            fallback_label="fallback desktop", fallback_capability="", used_fallback=False,
        )
        fb_agent = types.SimpleNamespace(id="a1", name="fallback", can=lambda c: True)
        ex._agent_for = lambda *a, **kw: fb_agent
        plane.get_task.return_value = types.SimpleNamespace(origin="voice", helper_id="a1")
        ex._call_runner = mock.Mock(return_value=ex_mod.StepResult(ok=False, error="primary failed"))
        ex._ambiguous_failure = mock.Mock(return_value=(False, ex_mod._AmbiguousStepError("custom ambiguous text", ("type_text",))))

        def _fb_runner(label, ctx, agent=None, token=None, task_id=None, record=None):
            record.append("type_text")
            raise RuntimeError("boom")

        # Bypass primary retry cleanly so fallback runs directly.
        calls = {"n": 0}
        def _side_effect(label, ctx, agent=None, token=None, task_id=None, record=None):
            calls["n"] += 1
            if label == "primary":
                return ex_mod.StepResult(ok=False, error="primary failed")
            return _fb_runner(label, ctx, agent=agent, token=token, task_id=task_id, record=record)

        ex._call_runner = _side_effect
        tok = types.SimpleNamespace(cancelled=False, check=lambda: None)
        ok, err = ex._run_step("t1", step, {}, tok)
        self.assertFalse(ok)
        self.assertIsInstance(err, ex_mod._AmbiguousStepError)
        # Caller must NOT overwrite the step detail with "Couldn't do this: ..."
        self.assertEqual(0, plane.finish_step.call_count)

    def test_cancelled_fallback_with_effects_records_ambiguity(self):
        from assistant.control import executor as ex_mod
        ex, plane = self._make_executor()
        step = types.SimpleNamespace(
            label="primary", position=1, agent_id="", capability="",
            fallback_label="fallback desktop", fallback_capability="", used_fallback=False,
        )
        fb_agent = types.SimpleNamespace(id="a1", name="fallback", can=lambda c: True)
        def _fb_runner(label, ctx, agent=None, token=None, task_id=None, record=None):
            record.append("write_file")
            raise call_context.Cancelled("user stopped")
        ex._call_runner = _fb_runner
        tok = types.SimpleNamespace(cancelled=False, check=lambda: None)
        ok, err = ex._try_fallback_branch("t1", step, {}, fb_agent, tok)
        self.assertFalse(ok)
        self.assertIsInstance(err, ex_mod._AmbiguousStepError)
        self.assertTrue(err.cancelled)
        self.assertEqual(("write_file",), err.effects)
        plane.finish_step.assert_called_once()


if __name__ == "__main__":
    unittest.main()
