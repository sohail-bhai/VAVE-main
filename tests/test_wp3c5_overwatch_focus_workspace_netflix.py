"""WP-3C.5: Realistic synthetic behavioural tests across all 11 assigned rows:
T-125, T-126, T-127, T-128, T-145, T-146, V-17, V-19, V-24, V-28, B-22.

Zero real desktop clicks, accounts, monitors, or background automation.
"""

from __future__ import annotations

import json
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from assistant import (
    call_context,
    focus_mode,
    guard,
    netflix_playback,
    workspace_start,
)
from assistant.desktop_execution import Control, DesktopBlocked
from assistant.overwatch import engine as ow_engine
from assistant.overwatch.rules import OverwatchRule


class _FakeControl:
    def __init__(self, name="Continue", *, offscreen=False, enabled=True, fail_click=False):
        self.Name = name
        self.IsOffscreen = offscreen
        self.IsEnabled = enabled
        self.fail_click = fail_click
        self.clicks = 0
        self.focused = 0

    def SetFocus(self):
        self.focused += 1

    def Click(self, waitTime=0.1):
        self.clicks += 1
        if self.fail_click:
            raise TimeoutError("click timed out after dispatch")


class OverwatchLifecycleAndSafetyTests(unittest.TestCase):
    """T-126, T-128, T-146, B-22."""

    def test_empty_rule_never_matches_everything(self):
        self.assertFalse(OverwatchRule("", True, False, "contains").matches("Delete All"))
        self.assertFalse(OverwatchRule("   ", True, False, "contains").matches("Continue"))
        self.assertTrue(OverwatchRule("Continue", True, False, "exact").matches("continue"))
        self.assertTrue(OverwatchRule("cont", True, False, "contains").matches("Continue"))

    def test_start_stop_repeated_concurrent_pause_resume_and_shutdown_latency(self):
        eng = ow_engine.OverwatchEngine()
        bus = mock.MagicMock()
        eng.configure(bus)
        stop_seen = threading.Event()

        def _fake_scan(max_z_order=3):
            stop_seen.set()
            return []

        with mock.patch.object(ow_engine, "scan_windows", side_effect=_fake_scan), \
                mock.patch.object(ow_engine, "get_setting", return_value={"scan_interval": 0.0, "rules": []}):
            # scan_interval=0.0 must clamp >= MIN_SCAN_INTERVAL to avoid CPU spin.
            self.assertGreaterEqual(eng._scan_interval(), ow_engine.MIN_SCAN_INTERVAL)

            self.assertTrue(eng.start())
            self.assertFalse(eng.start())  # repeated start must not spawn duplicate thread
            first_thread = eng._thread
            self.assertIsNotNone(first_thread)
            self.assertTrue(stop_seen.wait(timeout=2.0))

            # Pause and resume
            self.assertTrue(eng.pause())
            self.assertFalse(eng.pause())
            self.assertTrue(eng.resume())
            self.assertFalse(eng.resume())

            # Measure shutdown latency
            t0 = time.perf_counter()
            self.assertTrue(eng.stop())
            shutdown_ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(shutdown_ms, 2000.0)
            self.assertFalse(first_thread.is_alive())
            self.assertIsNone(eng._thread)
            # Repeated stop is clean and does not emit duplicate state events.
            self.assertTrue(eng.stop())
            self.assertTrue(eng.status()["owner_stopped"])
            self.assertFalse(eng.resume())  # cannot silently reactivate after owner stop

    def test_start_overwatch_and_stop_overwatch_tools_do_not_mutate_config(self):
        original_cfg = {"rules": [], "scan_interval": 1.0}
        saved = {}
        def _fake_update(key, val):
            saved[key] = val

        with mock.patch.object(ow_engine, "is_available", return_value=True), \
                mock.patch.object(ow_engine, "get_setting", return_value=original_cfg), \
                mock.patch("assistant.config.update_setting", side_effect=_fake_update), \
                mock.patch.object(ow_engine._engine, "start", return_value=True), \
                mock.patch.object(ow_engine._engine, "stop", return_value=True):
            res_start = ow_engine.start_overwatch(rules=[{"target_text": "OK", "auto_click": False}])
            self.assertEqual("Overwatch started.", res_start)
            self.assertEqual([], original_cfg["rules"])  # original dict untouched
            self.assertEqual(1, len(saved["overwatch"]["rules"]))
            self.assertEqual("Overwatch stopped.", ow_engine.stop_overwatch())

        # Invalid rules rejected honestly.
        with mock.patch.object(ow_engine, "is_available", return_value=True):
            self.assertIn("must be a list", ow_engine.start_overwatch(rules="bad"))

    def test_auto_click_origin_dedup_timeout_kill_switch_and_offscreen_guards(self):
        eng = ow_engine.OverwatchEngine()
        bus = mock.MagicMock()
        eng.configure(bus)
        eng._active = True
        rule = OverwatchRule("Continue", auto_click=True, require_focus=True, pattern="exact")

        # 1. Offscreen & disabled targets never click.
        off_ctrl = _FakeControl(offscreen=True)
        dis_ctrl = _FakeControl(enabled=False)
        with mock.patch.object(guard, "call") as gcall:
            eng._handle_match({"name": "Continue", "runtime_id": [1], "control": off_ctrl}, rule)
            eng._handle_match({"name": "Continue", "runtime_id": [2], "control": dis_ctrl}, rule)
        gcall.assert_not_called()

        # 2. Kill switch blocks auto-click completely.
        live_ctrl = _FakeControl()
        with mock.patch.object(guard, "is_killed", return_value=True), \
                mock.patch.object(guard, "call") as gcall:
            eng._handle_match({"name": "Continue", "runtime_id": [3], "control": live_ctrl}, rule)
        gcall.assert_not_called()
        self.assertEqual(0, live_ctrl.clicks)

        # 3. Normal guarded click runs with origin="overwatch" and tool="overwatch_auto_click" (T-146).
        seen = {}
        def _fake_guard(fn, _tool_name=None, **kw):
            seen["origin"] = call_context.get_origin()
            seen["tool"] = _tool_name
            return fn()

        ctrl_timeout = _FakeControl(fail_click=True)
        with mock.patch.object(guard, "is_killed", return_value=False), \
                mock.patch.object(guard, "call", side_effect=_fake_guard):
            # First attempt times out AFTER click dispatch.
            eng._handle_match({"name": "Continue", "runtime_id": [99], "control": ctrl_timeout}, rule)
            # Immediate repeated detection must NOT click a second time!
            eng._handle_match({"name": "Continue", "runtime_id": [99], "control": ctrl_timeout}, rule)
        self.assertEqual("overwatch", seen["origin"])
        self.assertEqual("overwatch_auto_click", seen["tool"])
        self.assertEqual(1, ctrl_timeout.clicks)
        self.assertEqual(1, ctrl_timeout.focused)

        # 4. ToolDenied records a denial cooldown so repeated polls do not storm approvals.
        ctrl_denied = _FakeControl()
        with mock.patch.object(guard, "is_killed", return_value=False), \
                mock.patch.object(guard, "call", side_effect=guard.ToolDenied("denied")) as gcall:
            eng._handle_match({"name": "Continue", "runtime_id": [77], "control": ctrl_denied}, rule)
            eng._handle_match({"name": "Continue", "runtime_id": [77], "control": ctrl_denied}, rule)
        self.assertEqual(0, ctrl_denied.clicks)
        self.assertEqual(1, eng.stats["clicks_denied"])
        self.assertEqual(1, gcall.call_count)
        self.assertIn((77,), eng._recent_denials)

        # 5. Dedup maps stay bounded under churn.
        base = time.monotonic()
        for i in range(ow_engine.MAX_TRACKED_IDS + 50):
            eng._recent_clicks[(i,)] = base
            eng._recent_candidates[(i,)] = base
        eng._prune_dedup_maps(base)
        self.assertLessEqual(len(eng._recent_clicks), ow_engine.MAX_TRACKED_IDS)
        self.assertLessEqual(len(eng._recent_candidates), ow_engine.MAX_TRACKED_IDS)

    def test_t146_remains_capability_only(self):
        from assistant.tool_registry import AVAILABLE_FUNCTIONS
        self.assertNotIn("overwatch_auto_click", AVAILABLE_FUNCTIONS)


class FocusModeTests(unittest.TestCase):
    """T-125, T-127, V-19."""

    def test_start_stop_repeated_invalid_durations_and_corrupt_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "focus_mode.json"
            with mock.patch.object(focus_mode, "_state_path", return_value=state_file):
                self.assertIn("already off", focus_mode.stop_focus_mode())
                self.assertIn("enabled for 15 minutes", focus_mode.start_focus_mode(minutes=15, reason="Deep work"))
                self.assertTrue(focus_mode.is_focus_active())
                self.assertEqual("Focus mode turned off.", focus_mode.stop_focus_mode())
                self.assertFalse(focus_mode.is_focus_active())

                # NaN, inf, zero, negative and non-numeric durations rejected cleanly.
                for bad in (float("nan"), float("inf"), 0, -5, "abc"):
                    with self.subTest(bad=bad):
                        out = focus_mode.start_focus_mode(minutes=bad)
                        self.assertTrue(out.startswith("Failed:"))
                        self.assertFalse(focus_mode.is_focus_active())

                # Corrupt JSON treated as inactive without crashing.
                state_file.write_text("{corrupt", encoding="utf-8")
                self.assertFalse(focus_mode.is_focus_active())


class WorkspaceLaunchTests(unittest.TestCase):
    """T-145, V-17, V-24."""

    def test_partial_failure_missing_app_missing_path_dedup_retry_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "proj"
            folder.mkdir()
            missing_file = Path(tmp) / "missing.md"
            spec = {
                "work": {
                    "app": "nonexistent-app",
                    "folder": str(folder),
                    "notes": str(missing_file),
                    "tabs": ["https://example.com", "https://EXAMPLE.COM"],
                }
            }
            opened_paths = []
            opened_tabs = []

            def _fake_guard(fn, _tool_name=None, **kw):
                return fn()

            with mock.patch.object(workspace_start, "workspaces", return_value=spec), \
                    mock.patch.object(guard, "call", side_effect=_fake_guard), \
                    mock.patch.object(workspace_start, "_open_app", return_value="Could not find app 'nonexistent-app'."), \
                    mock.patch.object(workspace_start, "_open_path", side_effect=lambda p: (
                        (_ for _ in ()).throw(FileNotFoundError(f"path not found: {p}"))
                        if not Path(p).exists() else (opened_paths.append(str(p)) or str(p))
                    )), \
                    mock.patch.object(workspace_start, "_open_tab", side_effect=lambda u: (opened_tabs.append(u) or u)):
                results = workspace_start.run_workspace("work")

            by_step = {r["step"]: r for r in results}
            self.assertFalse(by_step["the app"]["ok"])        # missing app MUST NOT report ok=True
            self.assertTrue(by_step["the folder"]["ok"])
            self.assertFalse(by_step["the notes"]["ok"])      # missing path failed cleanly
            self.assertEqual(["https://example.com"], opened_tabs)  # deduplicated
            self.assertTrue(by_step["tab https://example.com"]["ok"])

            # Safe retry skips already-completed steps so folder/tab are NOT launched twice.
            opened_paths.clear()
            opened_tabs.clear()
            with mock.patch.object(workspace_start, "workspaces", return_value=spec), \
                    mock.patch.object(guard, "call", side_effect=_fake_guard), \
                    mock.patch.object(workspace_start, "_open_app", return_value="Opened nonexistent-app."), \
                    mock.patch.object(workspace_start, "_open_path", side_effect=lambda p: opened_paths.append(str(p))), \
                    mock.patch.object(workspace_start, "_open_tab", side_effect=lambda u: opened_tabs.append(u)):
                retry = workspace_start.run_workspace(
                    "work",
                    skip_completed={"the folder", "tab https://example.com"},
                )
            # Only unfinished 'the notes' is retried; completed folder & tab are NOT duplicated.
            self.assertEqual([str(missing_file)], opened_paths)
            self.assertEqual([], opened_tabs)
            self.assertTrue({r["step"]: r for r in retry}["the app"]["ok"])

            # Duplicate folder/notes path deduplicates to one step.
            dup_steps = workspace_start._workspace_steps({"folder": str(folder), "notes": str(folder)})
            self.assertEqual(1, len(dup_steps))

            # Cancellation stops remaining steps.
            class _StopNow:
                def check(self):
                    raise call_context.Cancelled("stopped")
            with mock.patch.object(workspace_start, "workspaces", return_value=spec), \
                    call_context.cancellation_scope(_StopNow()):
                cancelled = workspace_start.run_workspace("work")
            self.assertEqual(1, len(cancelled))
            self.assertEqual("cancelled", cancelled[0]["detail"])


class NetflixSyntheticScenarioTests(unittest.TestCase):
    """V-28."""

    def test_login_required_detected_explicitly(self):
        fake_exec = mock.MagicMock()
        fake_exec.observe.return_value = [
            Control("Sign In", "Button", (100, 100)),
            Control("Email or mobile number", "Edit", (100, 160)),
        ]
        fake_exec.blocked.side_effect = lambda msg: DesktopBlocked(msg)
        with self.assertRaises(DesktopBlocked) as ctx:
            netflix_playback.open_profile(fake_exec, "Sohail")
        self.assertIn("signing in", str(ctx.exception).lower())

    def test_ambiguous_profile_and_missing_playback_controls_block(self):
        fake_exec = mock.MagicMock()
        fake_exec.observe.return_value = [
            Control("Sohail", "Button", (10, 10)),
            Control("Sohail", "Button", (50, 10)),
        ]
        fake_exec.blocked.side_effect = lambda msg: DesktopBlocked(msg)
        with self.assertRaises(DesktopBlocked):
            netflix_playback.open_profile(fake_exec, "Sohail")

        fake_exec.observe.return_value = [Control("Current Profile: Sohail", "Text", (1, 1))]
        with self.assertRaises(DesktopBlocked) as ctx:
            netflix_playback.play_after_profile(fake_exec, [Control("Home", "Button", (1, 1))], "play Dune")
        self.assertIn("could not identify", str(ctx.exception).lower())


if __name__ == "__main__":
    unittest.main()
