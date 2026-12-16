"""TDD tests for external app completion watcher, notifications, tools, and API routes."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.control import capabilities
from assistant.control.models import EventType, RiskLevel
from assistant.control.notifier import Notifier
from assistant.control.planner import Planner
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from assistant.tool_registry import select_tools


class AppWatchStateMachineTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-watch-test-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.alerts = Notifier(self.plane)

    def tearDown(self):
        self.alerts.close()
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_emits_notification_when_busy_window_becomes_idle(self):
        from assistant.app_watcher import AppWatchManager, WindowProbeSnapshot

        sequence = iter([
            WindowProbeSnapshot(present=True, title="ChatGPT", busy=True, busy_reason="Stop streaming", signature="s1"),
            WindowProbeSnapshot(present=True, title="ChatGPT", busy=True, busy_reason="Stop streaming", signature="s2"),
            WindowProbeSnapshot(present=True, title="ChatGPT", busy=False, busy_reason="", signature="s3"),
            WindowProbeSnapshot(present=True, title="ChatGPT", busy=False, busy_reason="", signature="s3"),
        ])

        def probe(_target):
            try:
                return next(sequence)
            except StopIteration:
                return WindowProbeSnapshot(present=True, title="ChatGPT", busy=False, busy_reason="", signature="s3")

        manager = AppWatchManager(
            plane=self.plane,
            probe_fn=probe,
            poll_interval=0.01,
            stable_polls=2,
            idle_confirm_polls=4,
        )
        try:
            watch = manager.start_watch("ChatGPT", note="Code review")
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                cur = manager.get_watch(watch["id"])
                if cur["status"] != "watching":
                    break
                time.sleep(0.02)

            final = manager.get_watch(watch["id"])
            self.assertEqual("completed", final["status"])
            self.assertIn("ChatGPT", final["summary"])
            self.assertTrue(self.alerts.flush(timeout=2.0))

            recent = self.alerts.recent(limit=5)
            self.assertTrue(recent)
            self.assertEqual(EventType.APP_WATCH_FINISHED.value, recent[0]["type"])
            self.assertIn("ChatGPT", recent[0]["message"])
        finally:
            manager.stop_all()

    def test_emits_notification_when_changing_output_stabilizes_without_stop_button(self):
        from assistant.app_watcher import AppWatchManager, WindowProbeSnapshot

        sequence = iter([
            WindowProbeSnapshot(present=True, title="Windows PowerShell", busy=False, busy_reason="", signature="line-1"),
            WindowProbeSnapshot(present=True, title="Windows PowerShell", busy=False, busy_reason="", signature="line-2"),
            WindowProbeSnapshot(present=True, title="Windows PowerShell", busy=False, busy_reason="", signature="line-3"),
            WindowProbeSnapshot(present=True, title="Windows PowerShell", busy=False, busy_reason="", signature="line-3"),
            WindowProbeSnapshot(present=True, title="Windows PowerShell", busy=False, busy_reason="", signature="line-3"),
        ])

        manager = AppWatchManager(
            plane=self.plane,
            probe_fn=lambda _t: next(sequence, WindowProbeSnapshot(present=True, title="Windows PowerShell", busy=False, busy_reason="", signature="line-3")),
            poll_interval=0.01,
            stable_polls=2,
            idle_confirm_polls=6,
        )
        try:
            watch = manager.start_watch("PowerShell")
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if manager.get_watch(watch["id"])["status"] != "watching":
                    break
                time.sleep(0.02)
            final = manager.get_watch(watch["id"])
            self.assertEqual("completed", final["status"])
            self.assertGreaterEqual(final["polls"], 4)
        finally:
            manager.stop_all()

    def test_cancel_watch_stops_without_emitting_completion(self):
        from assistant.app_watcher import AppWatchManager, WindowProbeSnapshot

        manager = AppWatchManager(
            plane=self.plane,
            probe_fn=lambda _t: WindowProbeSnapshot(present=True, title="ChatGPT", busy=True, busy_reason="Stop", signature="x"),
            poll_interval=0.02,
            stable_polls=2,
        )
        try:
            watch = manager.start_watch("ChatGPT")
            cancelled = manager.cancel_watch(watch["id"])
            self.assertIsNotNone(cancelled)
            self.assertEqual("cancelled", cancelled["status"])
            self.assertTrue(self.alerts.flush(timeout=1.0))
            self.assertEqual([], self.alerts.recent(limit=5))
        finally:
            manager.stop_all()


class WatcherPlanningAndRoutingTests(unittest.TestCase):
    def test_planner_keeps_watch_app_request_single_step(self):
        planner = Planner(ask=lambda _p: (_ for _ in ()).throw(AssertionError("Should stay single-step")))
        for goal in (
            "notify me when chatgpt is done",
            "watch chatgpt and tell me when it finishes",
            "alert me when powershell finishes",
        ):
            with self.subTest(goal=goal):
                self.assertEqual([{"label": goal, "depends_on": []}], planner.plan(goal))

    def test_select_tools_prioritizes_watch_app_until_done_instead_of_browse(self):
        for query in (
            "notify me when chatgpt is done",
            "watch chatgpt until it finishes",
            "alert me when codex is done",
        ):
            with self.subTest(query=query):
                names = [t["function"]["name"] for t in select_tools(query)]
                self.assertIn("watch_app_until_done", names[:3])
                self.assertNotIn("browse", names)

    def test_watch_app_capability_registered_as_low_risk(self):
        cap = capabilities.capability_for_tool("watch_app_until_done")
        self.assertEqual("system.window.watch", cap)
        self.assertEqual(RiskLevel.LOW, capabilities.risk_for(cap))


class WatcherApiRoutesTests(unittest.TestCase):
    def setUp(self):
        from assistant import confirm as _confirm
        self._orig_broker_bus = _confirm._broker._bus
        _confirm._broker._bus = None
        self.addCleanup(setattr, _confirm._broker, "_bus",
                        self._orig_broker_bus)
        self.tempdir = tempfile.mkdtemp(prefix="vave-watch-api-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.guard = ApiSecurity(self.store, require_auth=False, trust_local=True)
        self.app = create_app(control=self.plane, security=self.guard)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.app.state.app_watcher.stop_all()
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_watchers_crud_and_notify_test_endpoints(self):
        from assistant.app_watcher import WindowProbeSnapshot

        with mock.patch.object(
            self.app.state.app_watcher,
            "_probe",
            return_value=WindowProbeSnapshot(present=True, title="ChatGPT", busy=True, busy_reason="Stop streaming", signature="sig1"),
        ):
            created = self.client.post("/api/system/watchers", json={"target": "ChatGPT", "note": "Review"})
            self.assertEqual(201, created.status_code)
            wid = created.json()["id"]

            listed = self.client.get("/api/system/watchers")
            self.assertEqual(200, listed.status_code)
            self.assertTrue(any(w["id"] == wid for w in listed.json()))

            deleted = self.client.delete(f"/api/system/watchers/{wid}")
            self.assertEqual(200, deleted.status_code)
            self.assertEqual("cancelled", deleted.json()["status"])

        ping = self.client.post("/api/system/notify-test")
        self.assertEqual(200, ping.status_code)
        self.assertTrue(ping.json()["sent"])
        self.assertTrue(self.app.state.notifier.flush(timeout=2.0))
        notes = self.client.get("/api/notifications")
        self.assertEqual(200, notes.status_code)
        self.assertTrue(any("test" in n["message"].lower() for n in notes.json()))


class WatcherWindowMatchingAndReplayTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-watch-replay-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)

    def tearDown(self):
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_preposition_phrase_matches_open_brave_chatgpt_window(self):
        from assistant.app_watcher import _pick_matching_window

        entries = [
            ("Some Other Tab - Brave", object()),
            ("ChatGPT - Brave", object()),
            ("Untitled - Notepad", object()),
        ]
        picked = _pick_matching_window("chatgpt in brave", entries)
        self.assertIsNotNone(picked)
        self.assertEqual("ChatGPT - Brave", picked[0])

        wrong_tab_only = [
            ("YouTube - Brave", object()),
            ("Untitled - Notepad", object()),
        ]
        self.assertIsNone(_pick_matching_window("chatgpt in brave", wrong_tab_only))

    def test_brave_chatgpt_conversation_tab_matches_via_url_hints_not_title(self):
        from assistant.app_watcher import _pick_matching_window, _extract_snapshot_from_controls

        # Real ChatGPT tab titles show the conversation name, not "ChatGPT - Brave".
        brave_win = object()
        desktop_chatgpt_win = object()
        youtube_win = object()
        hints = {
            brave_win: "Address and search bar\nhttps://chatgpt.com/g/g-p-123/c/abc\nChatGPT",
            youtube_win: "Address and search bar\nhttps://youtube.com/watch?v=123",
        }
        picked = _pick_matching_window(
            "chatgpt in brave",
            [
                ("YouTube - Brave", youtube_win),
                ("Brainstorm Unique Track Idea - Brave", brave_win),
                ("ChatGPT", desktop_chatgpt_win),
            ],
            hint_fn=lambda w: hints.get(w, ""),
        )
        self.assertIsNotNone(picked)
        self.assertIs(brave_win, picked[1])

        # Rejects Brave when only an unrelated website URL is active
        self.assertIsNone(
            _pick_matching_window(
                "chatgpt in brave",
                [("YouTube - Brave", youtube_win)],
                hint_fn=lambda w: hints.get(w, ""),
            )
        )

        # Signature updates capture response changes well beyond control #40 (sidebar/tab strip)
        base_controls = [(f"Tab {i}", "TabItemControl") for i in range(60)]
        snap1 = _extract_snapshot_from_controls("Brainstorm - Brave", base_controls + [("First reply", "TextControl")])
        snap2 = _extract_snapshot_from_controls("Brainstorm - Brave", base_controls + [("Updated longer reply", "TextControl")])
        self.assertNotEqual(snap1.signature, snap2.signature)

    def test_start_watch_reuses_identical_active_watcher_and_missing_returns_failed(self):
        from assistant.app_watcher import AppWatchManager, WindowProbeSnapshot, watch_app_until_done

        manager = AppWatchManager(
            plane=self.plane,
            probe_fn=lambda _t: WindowProbeSnapshot(present=True, title="ChatGPT - Brave", busy=True, signature="s1"),
            poll_interval=0.05,
        )
        try:
            first = manager.start_watch("ChatGPT")
            second = manager.start_watch("chatgpt in brave")
            self.assertEqual(first["id"], second["id"])
        finally:
            manager.stop_all()

        with mock.patch("assistant.app_watcher.get_app_watcher", return_value=AppWatchManager(
            plane=self.plane,
            probe_fn=lambda _t: WindowProbeSnapshot(present=False),
        )):
            msg = watch_app_until_done("nonexistent_app")
            self.assertTrue(msg.startswith("FAILED:"), msg)

    def test_watch_capability_is_replayable_without_ambiguous_failure(self):
        from assistant.control.executor import TaskExecutor

        self.assertFalse(TaskExecutor._changes_things("system.window.watch"))


if __name__ == "__main__":
    unittest.main()
