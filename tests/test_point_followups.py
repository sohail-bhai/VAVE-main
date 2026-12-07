"""Saying it out loud, retrying a miss by number, and recording a click.

The arrow is pixels. These are the paths that reach someone who is not looking
at the screen (speech, the system log, the OS alert), the paths that turn a
near miss into a hit ("/point 2"), and the demonstration that now remembers
where a click landed.
"""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from assistant import announce, point_choice


class AnnounceTests(unittest.TestCase):
    def setUp(self):
        announce.reset()
        self.seen = []

    def tearDown(self):
        announce.reset()

    @mock.patch.object(announce, "_quiet", return_value=False)
    @mock.patch.object(announce, "_alert")
    @mock.patch.object(announce, "_say")
    def test_point_reaches_log_speech_and_os_alert(self, say, alert, _quiet):
        announce.set_window(lambda: 4242)
        text = announce.point_at("Save", (10, 20), sink=self.seen.append)
        self.assertIn("Save", text)
        self.assertIn("(10, 20)", text)
        self.assertEqual(self.seen, [text])
        say.assert_called_once_with(text)
        alert.assert_called_once_with(4242)

    @mock.patch.object(announce, "_quiet", return_value=False)
    @mock.patch.object(announce, "_say")
    def test_spoken_can_be_turned_off(self, say, _quiet):
        announce.announce("hello", spoken=False, sink=self.seen.append)
        say.assert_not_called()
        self.assertEqual(self.seen, ["hello"])

    @mock.patch.object(announce, "_alert")
    @mock.patch.object(announce, "_say")
    def test_a_quiet_run_neither_speaks_nor_alerts(self, say, alert):
        with mock.patch.dict(os.environ, {"VAVE_TEST_QUIET": "1"}):
            text = announce.point_at("Save", (1, 2), sink=self.seen.append)
        self.assertEqual(self.seen, [text])
        say.assert_not_called()
        alert.assert_not_called()

    def test_empty_text_says_nothing(self):
        self.assertFalse(announce.announce("   ", sink=self.seen.append))
        self.assertEqual(self.seen, [])

    @mock.patch.object(announce, "_quiet", return_value=False)
    @mock.patch.object(announce, "_alert", return_value=False)
    @mock.patch.object(announce, "_say")
    def test_missing_names_what_it_could_see(self, _say, _alert, _quiet):
        text = announce.missing("Save as", ["Save", "Save all"],
                                sink=self.seen.append)
        self.assertIn("'Save'", text)
        self.assertIn("/point 1", text)
        self.assertEqual(self.seen, [text])


class SuggestionTests(unittest.TestCase):
    def tearDown(self):
        point_choice.reset()

    def test_a_miss_is_answerable_by_number(self):
        point_choice.remember_suggestions(["Save as", "Save all"])
        self.assertEqual(point_choice.suggestion_at(1), "Save as")
        self.assertEqual(point_choice.suggestion_at(2), "Save all")
        self.assertEqual(point_choice.suggestion_at(3), "")
        self.assertEqual(point_choice.suggestion_at("two"), "")

    def test_suggestions_expire(self):
        point_choice.remember_suggestions(["Save"])
        with point_choice._lock:
            point_choice._suggestions["at"] -= (
                point_choice.SUGGESTION_SECONDS + 1)
        self.assertEqual(point_choice.suggestions(), [])
        self.assertEqual(point_choice.suggestion_at(1), "")

    def test_a_hit_clears_them(self):
        point_choice.remember_suggestions(["Save"])
        point_choice.remember_suggestions(None)
        self.assertEqual(point_choice.suggestions(), [])


class AcknowledgeTests(unittest.TestCase):
    def setUp(self):
        from assistant.desktop_execution import Window
        self.enterContext(mock.patch("assistant.screen_target.active_window",
                                     return_value=Window(101, 201, "Test window")))
        self.enterContext(mock.patch("assistant.screen_target.owns_point", return_value=True))

    def tearDown(self):
        point_choice.reset()

    @mock.patch("assistant.point_choice._speak")
    def test_okay_clears_a_live_arrow(self, _speak):
        point_choice.remember_point("Save", (5, 6))
        bus = mock.Mock()
        with mock.patch("assistant.events.get_global_event_bus",
                        return_value=bus):
            self.assertTrue(point_choice.answer_point_choice("okay"))
        bus.emit.assert_called_once()
        self.assertEqual(bus.emit.call_args.kwargs.get("target"), "")
        self.assertIsNone(point_choice.last_point())

    @mock.patch("assistant.point_choice._speak")
    def test_okay_without_a_point_is_not_swallowed(self, _speak):
        self.assertFalse(point_choice.answer_point_choice("okay"))

    @mock.patch("assistant.point_choice._speak")
    def test_click_still_presses_the_point(self, _speak):
        point_choice.remember_point("Save", (5, 6))
        with mock.patch.object(point_choice, "_click_at",
                               return_value="Clicked.") as click_at:
            self.assertTrue(point_choice.answer_point_choice("click it"))
        self.assertEqual(click_at.call_args.args[0]["point"], (5, 6))


class WidenedOfferTests(unittest.TestCase):
    def tearDown(self):
        point_choice.reset()

    @mock.patch("assistant.point_choice._speak")
    def test_volume_is_offered_with_nothing_to_point_at(self, speak):
        self.assertTrue(
            point_choice.offer_point_choice("how do i turn the volume up"))
        self.assertFalse(point_choice._pending["pointable"])
        self.assertIn("nothing on screen to point at",
                      speak.call_args[0][0].lower())

    @mock.patch("assistant.point_choice._speak")
    def test_an_ordinary_question_is_not_an_offer(self, _speak):
        self.assertFalse(
            point_choice.offer_point_choice("how do i feel about mondays"))


class NumberedPointTests(unittest.TestCase):
    def tearDown(self):
        point_choice.reset()

    def test_point_two_uses_the_second_suggested_name(self):
        from assistant import guidance
        point_choice.remember_suggestions(["Save as", "Save all"])
        bus = mock.Mock()
        with mock.patch.object(guidance, "get_global_event_bus",
                               return_value=bus):
            self.assertTrue(guidance.handle_point_request("/point 2"))
        self.assertEqual(bus.emit.call_args.kwargs.get("target"), "Save all")

    def test_a_plain_label_is_untouched(self):
        from assistant import guidance
        point_choice.remember_suggestions(["Save as"])
        bus = mock.Mock()
        with mock.patch.object(guidance, "get_global_event_bus",
                               return_value=bus):
            self.assertTrue(guidance.handle_point_request("/point Send"))
        self.assertEqual(bus.emit.call_args.kwargs.get("target"), "Send")


class FakeRect:
    def __init__(self, left, top, width, height):
        self.left, self.top = left, top
        self._w, self._h = width, height

    def width(self):
        return self._w

    def height(self):
        return self._h


class FakeControl:
    def __init__(self, name, rect=None):
        self.Name = name
        self.BoundingRectangle = rect


class ControlFallbackTests(unittest.TestCase):
    """OCR sees drawn text; an icon-only button publishes only a name."""

    def _uia(self, controls, at=None):
        module = types.ModuleType("uiautomation")
        module.GetForegroundControl = lambda: types.SimpleNamespace(
            children=controls)
        module.WalkControl = lambda control, maxDepth=6: iter(
            [(item, 1) for item in control.children])
        module.ControlFromPoint = lambda x, y: at
        return module

    def test_an_icon_button_is_found_by_its_name(self):
        from assistant import vision
        module = self._uia([FakeControl("Send", FakeRect(10, 20, 40, 20))])
        with mock.patch.dict(sys.modules, {"uiautomation": module}):
            self.assertEqual(
                vision.find_control_on_screen("send", within=(0, 0, 100, 100)),
                (30, 30))

    def test_a_control_outside_the_window_is_ignored(self):
        from assistant import vision
        module = self._uia([FakeControl("Send", FakeRect(400, 400, 20, 20))])
        with mock.patch.dict(sys.modules, {"uiautomation": module}):
            self.assertIsNone(
                vision.find_control_on_screen("send", within=(0, 0, 100, 100)))

    def test_control_at_names_what_was_clicked(self):
        from assistant import vision
        module = self._uia([], at=FakeControl("Close tab"))
        with mock.patch.dict(sys.modules, {"uiautomation": module}):
            self.assertEqual(vision.control_at(5, 5),
                             {"name": "Close tab", "kind": ""})

    def test_control_at_without_a_name_is_none(self):
        from assistant import vision
        module = self._uia([], at=FakeControl(""))
        with mock.patch.dict(sys.modules, {"uiautomation": module}):
            self.assertIsNone(vision.control_at(5, 5))


class TeachClickTests(unittest.TestCase):
    def setUp(self):
        from assistant import walkthrough_teach as teach
        self.teach = teach
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.addCleanup(teach.reset)
        self.path = Path(scratch.name) / "walkthroughs.json"
        patches = [
            mock.patch.object(teach, "TEACH_PATH", str(self.path)),
            mock.patch.object(teach, "_speak"),
            # No real mouse, and no thread left running after the test.
            mock.patch.object(teach, "_start_watcher"),
            mock.patch.object(teach, "_stop_watcher"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    @mock.patch("assistant.vision.control_at",
                return_value={"name": "Send", "kind": "Button"})
    def test_a_click_becomes_a_replayable_step(self, _control_at):
        self.teach.start("Send an invoice")
        self.teach.record("open the invoice page")
        locator = {"label": "Send", "window_title": "Invoice", "app": "invoice.exe"}
        with mock.patch("assistant.screen_target.owns_point", return_value=True), \
             mock.patch("assistant.screen_target.locator_for", return_value=locator):
            self.teach._note_click((100, 200))
        saved = self.teach.finish()
        steps = saved["steps"]
        self.assertEqual([step["say"] for step in steps],
                         ["open the invoice page", "Click 'Send'"])
        self.assertNotIn("action", steps[0])
        self.assertEqual(steps[1]["action"], {"tool": "click_at", "args": locator})

    @mock.patch("assistant.vision.control_at", return_value=None)
    def test_an_unnameable_click_is_still_recorded(self, _control_at):
        self.teach.start("Click the icon")
        self.teach._note_click((12, 34))
        saved = self.teach.finish()
        self.assertIn("Repeat the click", saved["steps"][0]["say"])
        self.assertIsNone(saved["steps"][0]["action"])

    def test_the_watcher_fires_once_per_press(self):
        seen = []
        watcher = self.teach._ClickWatcher(seen.append)
        presses = iter([False, True, True, False, False])
        with mock.patch.object(self.teach, "_button_down",
                               lambda: next(presses, False)), \
                mock.patch.object(self.teach, "_click_position",
                                  return_value=(7, 8)):
            for _ in range(5):
                watcher.poll_once()
        self.assertEqual(seen, [(7, 8)])

    def test_no_click_is_noted_when_nothing_is_recording(self):
        self.teach._note_click((1, 2))
        self.assertIsNone(self.teach.recording())


if __name__ == "__main__":
    unittest.main()
