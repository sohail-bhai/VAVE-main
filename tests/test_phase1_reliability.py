"""TDD tests for Phase 1 reliability fixes: silent mobile TTS, browser tab focus, URL-aware focus_window, and wait-for-response watcher routing."""

import queue
import unittest
from types import SimpleNamespace
from unittest import mock


class SilentRemoteSpeechTests(unittest.TestCase):
    def test_remote_origins_do_not_queue_desktop_audio(self):
        from assistant import call_context, speech

        pending = queue.Queue()
        seen_callbacks = []

        def fake_cb(text):
            seen_callbacks.append(text)

        with mock.patch.object(speech, "_speech_enabled", True), \
             mock.patch.object(speech, "_speech_queue", pending), \
             mock.patch.object(speech, "_assistant_response_callback", fake_cb), \
             mock.patch.object(speech, "start_speech_thread"):
            for origin in ("mobile", "sms", "whatsapp"):
                tok = call_context.set_origin(origin)
                try:
                    speech.speak(f"Reply for {origin}")
                finally:
                    call_context.reset_origin(tok)
            self.assertEqual(0, pending.qsize())
            self.assertEqual(["Reply for mobile", "Reply for sms",
                              "Reply for whatsapp"], seen_callbacks)

            tok = call_context.set_origin("voice")
            try:
                speech.speak("Local voice reply")
            finally:
                call_context.reset_origin(tok)
            self.assertEqual(1, pending.qsize())


class UrlAwareFocusAndTabTests(unittest.TestCase):
    def test_pick_window_matches_brave_chatgpt_tab_via_url_hints(self):
        from assistant import tasks_windows

        brave_win = SimpleNamespace(
            Name="Brainstorm Unique Track Idea - Brave",
            ClassName="Chrome_WidgetWin_1",
            NativeWindowHandle=42,
            ProcessId=999,
        )
        other_win = SimpleNamespace(
            Name="YouTube - Brave",
            ClassName="Chrome_WidgetWin_1",
            NativeWindowHandle=43,
            ProcessId=998,
        )
        hints = {
            42: "Address and search bar\nhttps://chatgpt.com/g/g-p-123/c/456\nChatGPT",
            43: "Address and search bar\nhttps://youtube.com",
        }
        with mock.patch.object(tasks_windows, "_process_name", return_value="brave.exe"):
            picked = tasks_windows._pick_window(
                "chatgpt in brave",
                [other_win, brave_win],
                {"chatgpt in brave"},
                hint_fn=lambda w: hints.get(w.NativeWindowHandle, ""),
            )
        self.assertIsNotNone(picked)
        self.assertEqual(42, picked.NativeWindowHandle)

    def test_focus_browser_tab_selects_matching_tab_item(self):
        from assistant import system_tasks

        brave_win = SimpleNamespace(Name="YouTube - Brave", NativeWindowHandle=50, ProcessId=777, ClassName="Chrome_WidgetWin_1")
        selected = []

        class _FakeSelPattern:
            def Select(self):
                selected.append("chatgpt_tab")

        class _FakeTab:
            def __init__(self, name, control_type, can_select=False):
                self.Name = name
                self.ControlType = control_type
                self._can_select = can_select

            def GetSelectionItemPattern(self):
                return _FakeSelPattern() if self._can_select else None

        import uiautomation as auto

        tab_youtube = _FakeTab("YouTube", auto.ControlType.TabItemControl)
        tab_chatgpt = _FakeTab("Brainstorm Unique Track Idea", auto.ControlType.TabItemControl, can_select=True)

        with mock.patch.object(system_tasks, "_find_window", return_value=brave_win), \
             mock.patch.object(system_tasks, "activate_window", return_value=True), \
             mock.patch("uiautomation.WalkControl", return_value=[(tab_youtube, 3), (tab_chatgpt, 3)]):
            out = system_tasks.focus_browser_tab("Brainstorm", browser="Brave")

        self.assertEqual(["chatgpt_tab"], selected)
        self.assertIn("Brainstorm Unique Track Idea", out)


class WaitForResponseRoutingTests(unittest.TestCase):
    def test_waiting_for_chatgpt_response_routes_to_watch_app_until_done(self):
        from assistant.tool_registry import select_tools

        for query in (
            "Waiting for the response from ChatGPT",
            "Wait for ChatGPT response to finish",
            "wait until Brave finishes answering",
        ):
            with self.subTest(query=query):
                names = [t["function"]["name"] for t in select_tools(query)]
                self.assertIn("watch_app_until_done", names[:3])
                self.assertNotIn("browse", names)

    def test_open_brave_tab_tools_include_focus_browser_tab(self):
        from assistant.tool_registry import select_tools

        names = [t["function"]["name"] for t in select_tools("Navigate to the Brave browser chatGPT tab")]
        self.assertIn("focus_browser_tab", names)
        self.assertIn("focus_window", names)


if __name__ == "__main__":
    unittest.main()
