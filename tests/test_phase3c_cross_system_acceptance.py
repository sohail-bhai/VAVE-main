"""Part 5: 12 cross-system synthetic behavioural acceptance workflows across Phase 3C."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from assistant import (
    call_context,
    clipboard_guard,
    command_chain,
    execution_result,
    files as shared_files,
    guard,
    system_tasks,
    tasks_files,
    tasks_windows,
    vision,
    workspace_start,
)
from assistant.browser import actions as browser_actions
from assistant.control.executor import TaskExecutor, _AmbiguousStepError
from assistant.execution_result import ActionStatus
from assistant.overwatch import engine as ow_engine
from assistant.overwatch.rules import OverwatchRule


class Phase3CCrossSystemWorkflowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_01_browser_observation_followed_by_file_operation(self):
        fake_session = mock.MagicMock()
        fake_session.read_text.return_value = "Release Notes: v1.0"
        fake_session.describe.return_value = {"title": "Docs", "url": "https://example.com"}
        with mock.patch.object(browser_actions, "_session", return_value=fake_session):
            page = browser_actions.browser_read()
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("browser_read", page).status)
        out_file = self.root / "notes.txt"
        write_res = tasks_files.write_file(str(out_file), str(page))
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("write_file", write_res).status)
        self.assertIn("Release Notes: v1.0", out_file.read_text(encoding="utf-8"))

    def test_02_desktop_input_followed_by_verified_file_save(self):
        gui = mock.MagicMock()
        focus_ok = tasks_windows._desktop_result("Focused the window 'Editor'.", ActionStatus.SUCCEEDED, tool="focus_window")
        focus_ok.target_handle = 10
        focus_ok.target_process = 99
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(system_tasks, "focus_window", return_value=focus_ok), \
                mock.patch.object(tasks_windows, "active_execution", return_value=None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(tasks_windows, "_verify_target_foreground", return_value=True), \
                mock.patch("assistant.tasks_windows.time.sleep"):
            typed = tasks_windows.type_text("draft text", window_title="Editor")
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("type_text", typed).status)
        saved_file = self.root / "saved.txt"
        saved = tasks_files.write_file(str(saved_file), "draft text")
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("write_file", saved).status)
        self.assertEqual("draft text", saved_file.read_text(encoding="utf-8"))

    def test_03_ocr_observation_followed_by_guarded_action(self):
        eng = ow_engine.OverwatchEngine()
        eng._active = True
        rule = OverwatchRule("Allow", auto_click=True, require_focus=False, pattern="exact")
        ctrl = mock.MagicMock(IsOffscreen=False, IsEnabled=True)
        with mock.patch.object(vision, "_find_tesseract", return_value=None), \
                mock.patch.object(vision, "ocr_screen", return_value=[("Allow", [(0, 0), (20, 0), (20, 10), (0, 10)], 0.99)]):
            obs = vision.read_screen_text(region=(0, 0, 100, 100))
        self.assertEqual("Allow", obs)
        with mock.patch.object(guard, "is_killed", return_value=False), \
                mock.patch.object(guard, "call", side_effect=lambda fn, **kw: fn()) as gcall:
            eng._handle_match({"name": obs, "runtime_id": (5, 5), "control": ctrl}, rule)
        self.assertEqual(1, gcall.call_count)
        self.assertEqual(1, ctrl.Click.call_count)

    def test_04_workspace_launch_with_partial_failure(self):
        folder = self.root / "ws"
        folder.mkdir()
        spec = {"demo": {"app": "missing", "folder": str(folder), "tabs": ["https://example.com"]}}
        with mock.patch.object(workspace_start, "workspaces", return_value=spec), \
                mock.patch.object(guard, "call", side_effect=lambda fn, **kw: fn()), \
                mock.patch.object(workspace_start, "_open_app", return_value="Failed: missing app"), \
                mock.patch.object(workspace_start, "_open_path", side_effect=lambda p: str(p)), \
                mock.patch.object(workspace_start, "_open_tab", side_effect=lambda u: u):
            res = workspace_start.run_workspace("demo")
        by_step = {r["step"]: r["ok"] for r in res}
        self.assertEqual({"the app": False, "the folder": True, "tab https://example.com": True}, by_step)

    def test_05_monitoring_interrupted_by_owner_stop(self):
        eng = ow_engine.OverwatchEngine()
        ctrl = mock.MagicMock(IsOffscreen=False, IsEnabled=True)
        rule = OverwatchRule("Submit", auto_click=True, require_focus=False, pattern="exact")
        with mock.patch.object(ow_engine, "scan_windows", return_value=[]), \
                mock.patch.object(ow_engine, "get_setting", return_value={"scan_interval": 0.25, "rules": []}):
            eng.start()
            eng.stop()
        with mock.patch.object(guard, "call") as gcall:
            eng._handle_match({"name": "Submit", "runtime_id": (1,), "control": ctrl}, rule)
        gcall.assert_not_called()

    def test_06_file_transfer_interrupted_by_cancellation(self):
        folder = self.root / "src_dir"
        folder.mkdir()
        (folder / "f1.txt").write_text("data", encoding="utf-8")
        dest_zip = self.root / "dest.zip"
        dest_zip.write_bytes(b"intact")

        class _Cancel:
            def check(self):
                raise call_context.Cancelled("aborted")

        with call_context.cancellation_scope(_Cancel()):
            with self.assertRaises(call_context.Cancelled):
                tasks_files.compress_to_zip(str(folder), str(dest_zip))
        self.assertEqual(b"intact", dest_zip.read_bytes())

    def test_07_browser_timeout_after_possible_side_effect_blocks_chain(self):
        fake_session = mock.MagicMock()
        fake_session.click.side_effect = TimeoutError("timed out after click")
        with mock.patch.object(browser_actions, "_session", return_value=fake_session):
            res = browser_actions.browser_click("Submit")
        outcome = execution_result.from_legacy("browser_click", res)
        self.assertEqual(ActionStatus.UNCERTAIN, outcome.status)
        self.assertFalse(outcome.ok)

    def test_08_routine_with_unsuccessful_prerequisite_stops_safely(self):
        # Verify quote-aware chain splits real steps and does not replay uncertain step.
        steps = command_chain.split_chain('Write "alpha; beta" then Compress "doc"')
        self.assertEqual(2, len(steps))
        plane = mock.MagicMock()
        plane.store = mock.MagicMock()
        ex = TaskExecutor(plane=plane, runner=lambda *a, **kw: None)
        ex._report_health = mock.MagicMock()
        step = types.SimpleNamespace(
            label="prerequisite", position=1, agent_id="", capability="",
            fallback_label="alt", fallback_capability="", used_fallback=False,
        )
        ex._ambiguous_failure = lambda t, s, e, cancelled=False: (False, _AmbiguousStepError("uncertain", tuple(e), cancelled=cancelled))
        def _run(label, ctx, agent=None, token=None, task_id=None, record=None):
            record.append("write_file")
            raise RuntimeError("boom")
        ex._call_runner = _run
        ok, err = ex._try_fallback_branch("t1", step, {}, types.SimpleNamespace(id="a1", can=lambda c: True), types.SimpleNamespace(cancelled=False, check=lambda: None))
        self.assertFalse(ok)
        self.assertIsInstance(err, _AmbiguousStepError)

    def test_09_clipboard_content_changed_during_automation_is_preserved(self):
        state = {"val": "before"}
        gui = mock.MagicMock()
        gui.hotkey.side_effect = lambda *k: state.__setitem__("val", "user new copy")
        fake_clip = types.SimpleNamespace(paste=lambda: state["val"], copy=lambda v: state.__setitem__("val", v))
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="before", seq=1)
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.object(clipboard_guard, "current_sequence", return_value=2), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            tasks_windows.type_text("Café Ω")
        self.assertEqual("user new copy", state["val"])

    def test_10_recovery_after_uncertain_paste_never_duplicates_typing(self):
        gui = mock.MagicMock()
        gui.hotkey.side_effect = RuntimeError("mid-paste error")
        fake_clip = types.SimpleNamespace(paste=lambda: "before", copy=lambda v: None)
        snap = clipboard_guard.ClipboardSnapshot(kind="text", text="before", seq=1)
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(tasks_windows, "_LAST_OPENED_APP", None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(clipboard_guard, "snapshot_clipboard", return_value=snap), \
                mock.patch.object(clipboard_guard, "current_sequence", return_value=2), \
                mock.patch.dict(sys.modules, {"pyperclip": fake_clip}):
            res = tasks_windows.type_text("Café Ω")
        self.assertEqual(ActionStatus.UNCERTAIN, execution_result.from_legacy("type_text", res).status)
        gui.write.assert_not_called()

    def test_11_foreground_changed_between_observation_and_input_blocks(self):
        gui = mock.MagicMock()
        focus_ok = tasks_windows._desktop_result("Focused the window 'Docs'.", ActionStatus.SUCCEEDED, tool="focus_window")
        focus_ok.target_handle = 10
        focus_ok.target_process = 99
        with mock.patch.object(system_tasks, "_ensure_com"), \
                mock.patch.object(system_tasks, "_get_pyautogui", return_value=gui), \
                mock.patch.object(system_tasks, "focus_window", return_value=focus_ok), \
                mock.patch.object(tasks_windows, "active_execution", return_value=None), \
                mock.patch.object(tasks_windows, "check_input"), \
                mock.patch.object(tasks_windows, "_verify_target_foreground", return_value=False), \
                mock.patch("assistant.tasks_windows.time.sleep"):
            res = tasks_windows.type_text("sensitive", window_title="Docs")
        self.assertEqual(ActionStatus.BLOCKED, execution_result.from_legacy("type_text", res).status)
        gui.write.assert_not_called()
        gui.hotkey.assert_not_called()

    def test_12_cloud_provider_unavailable_falls_back_to_local_ollama(self):
        img_path = self.root / "dialog.png"
        from PIL import Image
        Image.new("RGB", (64, 64), (240, 240, 240)).save(img_path)
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = json.dumps({"response": "Local VLM answer."}).encode("utf-8")
        with mock.patch("assistant.cloud_brain.look", return_value=None), \
                mock.patch("urllib.request.urlopen", return_value=resp):
            out = vision.analyze_screen(prompt="Describe", image_path=str(img_path))
        self.assertEqual("Local VLM answer.", out)


if __name__ == "__main__":
    unittest.main()
