"""The live step line: published as a step starts, kept for the Activity card."""
import unittest
from unittest.mock import patch

from assistant import desktop_execution as desktop, events, task_progress


class AnnounceTests(unittest.TestCase):
    def setUp(self):
        task_progress.clear()
        self.addCleanup(task_progress.clear)

    def test_a_step_is_published_the_moment_it_starts(self):
        bus = events.EventBus()
        with patch.object(events, "get_global_event_bus", return_value=bus):
            line = task_progress.announce("  Opening   Netflix ", task="Netflix")
        self.assertEqual("Opening Netflix", line)
        event = bus.get_nowait()
        self.assertEqual(events.EVENT_STATUS, event.event_type)
        self.assertEqual("Opening Netflix", event.message)
        self.assertTrue(event.payload.get("progress"))
        self.assertEqual("desktop", event.payload.get("scope"))

    def test_the_latest_line_is_kept_for_the_activity_card(self):
        with patch.object(events, "get_global_event_bus", return_value=events.EventBus()):
            task_progress.announce("Looking for the 'Sohail' profile", task="Netflix")
        current = task_progress.current()
        self.assertEqual("Looking for the 'Sohail' profile", current["text"])
        self.assertEqual("Netflix", current["task"])
        self.assertGreater(current["at"], 0.0)

    def test_announcing_without_a_bus_is_not_an_error(self):
        with patch.object(events, "get_global_event_bus", return_value=None):
            self.assertEqual("Clicking 'Play'", task_progress.announce("Clicking 'Play'"))
        self.assertEqual("", task_progress.announce("   "))

    def test_clear_forgets_the_finished_task(self):
        with patch.object(events, "get_global_event_bus", return_value=None):
            task_progress.announce("Clicking 'Play'", task="Netflix")
        task_progress.clear()
        self.assertEqual("", task_progress.current()["text"])

    def test_a_desktop_step_announces_before_it_runs(self):
        """The orb must speak while the step is slow, not after it lands."""
        execution = desktop.DesktopExecution()
        execution.window = desktop.Window(101, 8001, "Netflix")
        during = []

        def work(**_kwargs):
            during.append(task_progress.current()["text"])
            return True

        with patch.object(desktop, "window_identity", return_value=execution.window), \
             patch.object(desktop, "foreground_handle", return_value=101), \
             patch("assistant.guard.call",
                   side_effect=lambda function, _tool_name=None, **kwargs: function(**kwargs)):
            execution.dispatch("type_text", work, {"text": "hello"})

        self.assertEqual(["Typing text"], during)


if __name__ == "__main__":
    unittest.main()
