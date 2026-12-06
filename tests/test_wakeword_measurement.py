"""Wake-word false accepts: the log, the pairing, and the wiring.

A wake word is a classifier with a threshold, so "it fires too often" needs a
number before anyone can move the threshold. A detection followed by a command
is real; a detection followed by silence is the shape of a false accept.
"""

import time
from unittest import mock

from assistant import wakeword
from tests.support import VaveTestCase


class WakeLogTests(VaveTestCase):
    def test_a_detection_and_its_outcome_round_trip(self):
        wakeword.record_detection(0.87, "hey_jarvis")
        wakeword.record_outcome(True)

        events = wakeword.read_events()

        self.assertEqual(2, len(events))
        self.assertEqual("detected", events[0]["event"])
        self.assertEqual(0.87, events[0]["score"])
        self.assertEqual("hey_jarvis", events[0]["model"])
        self.assertTrue(events[1]["heard"])

    def test_a_detection_with_no_command_is_a_false_accept(self):
        now = time.time()
        events = [
            {"event": "detected", "ts": now, "score": 0.7},
            {"event": "outcome", "ts": now + 2, "heard": False},
        ]

        summary = wakeword.summarize(events)

        self.assertEqual(1, summary["detections"])
        self.assertEqual(1, summary["false_accepts"])
        self.assertEqual(0, summary["commands"])
        self.assertEqual(1.0, summary["false_accept_rate"])

    def test_a_late_command_does_not_rescue_the_detection(self):
        now = time.time()
        events = [
            {"event": "detected", "ts": now, "score": 0.7},
            {"event": "outcome", "ts": now + 600, "heard": True},
        ]

        summary = wakeword.summarize(events)

        self.assertEqual(1, summary["unresolved"])
        self.assertEqual(0, summary["commands"])

    def test_a_command_inside_the_window_counts(self):
        now = time.time()
        events = [
            {"event": "detected", "ts": now, "score": 0.9},
            {"event": "outcome", "ts": now + 3, "heard": True},
            {"event": "detected", "ts": now + 100, "score": 0.8},
            {"event": "outcome", "ts": now + 101, "heard": True},
        ]

        summary = wakeword.summarize(events)

        self.assertEqual(2, summary["commands"])
        self.assertEqual(0, summary["false_accepts"])
        self.assertEqual(0.0, summary["false_accept_rate"])

    def test_two_detections_do_not_share_one_outcome(self):
        now = time.time()
        events = [
            {"event": "detected", "ts": now, "score": 0.7},
            {"event": "detected", "ts": now + 1, "score": 0.7},
            {"event": "outcome", "ts": now + 2, "heard": True},
        ]

        summary = wakeword.summarize(events)

        self.assertEqual(1, summary["commands"])
        self.assertEqual(1, summary["unresolved"])

    def test_an_empty_log_is_not_an_error(self):
        summary = wakeword.summarize([])

        self.assertEqual(0, summary["detections"])
        self.assertEqual(0.0, summary["false_accept_rate"])

    def test_a_corrupt_line_does_not_lose_the_rest(self):
        path = wakeword._log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"event": "detected", "ts": 1, "score": 0.5}\n'
                        "this is not json\n"
                        '{"event": "outcome", "ts": 2, "heard": false}\n',
                        encoding="utf-8")

        self.assertEqual(2, len(wakeword.read_events()))


class WakeWiringTests(VaveTestCase):
    def test_the_controller_records_what_the_detection_produced(self):
        from assistant.controller import AssistantController

        controller = object.__new__(AssistantController)
        controller.run_once = mock.Mock(return_value=True)
        controller.process_command = lambda command: True

        with mock.patch("assistant.speech.interrupt_speech"), \
                mock.patch("assistant.wakeword.pause_wakeword"), \
                mock.patch("assistant.wakeword.resume_wakeword"), \
                mock.patch("assistant.wakeword.record_outcome") as outcome:
            controller._on_wakeword_detected()

        outcome.assert_called_once_with(False)

    def test_a_detection_that_hears_a_command_records_true(self):
        from assistant.controller import AssistantController

        with mock.patch("assistant.controller.set_speech_enabled"), \
             mock.patch("assistant.wakeword.set_callback"):
            controller = AssistantController(configure_speech_hooks=False, speech_enabled=False)

        def once():
            # What run_once does when speech produced a command.
            controller.process_command("open notepad")
            return True

        controller.run_once = once
        controller._state = None
        controller.set_state = lambda state: None
        controller.events = mock.Mock()

        with mock.patch("assistant.speech.interrupt_speech"), \
                mock.patch("assistant.wakeword.pause_wakeword"), \
                mock.patch("assistant.wakeword.resume_wakeword"), \
                mock.patch("assistant.wakeword.record_outcome") as outcome, \
                mock.patch("assistant.controller.execute_command",
                           return_value=True):
            controller._on_wakeword_detected()

        outcome.assert_called_once_with(True)
