"""Speech thread lifecycle and stop/start concurrency tests."""

import queue
import threading
import time
import unittest
from unittest import mock

from assistant import events, speech, wakeword
from assistant.controller import AssistantController
from assistant.state import AssistantState


class SpeechStateLifecycleTests(unittest.TestCase):
    def test_only_a_spoken_command_reply_can_start_barge_in(self):
        pending = queue.Queue()
        with mock.patch.object(speech, "_speech_enabled", True), \
             mock.patch.object(speech, "_speech_queue", pending), \
             mock.patch.object(speech, "get_setting", return_value="VAVE"), \
             mock.patch.object(speech, "start_speech_thread"), \
             mock.patch.object(speech, "_barge_in") as barge_in:
            speech.speak("typed reply")
            with speech.voice_reply():
                speech.speak("spoken reply")
            speech.speak("next typed reply")

            for expected in ([], [mock.call("start"),
                                   mock.call("note_speech_started"),
                                   mock.call("note_speech_finished")], []):
                text, start, end = pending.get_nowait()
                barge_in.reset_mock()
                start(text)
                end(text)
                self.assertEqual(expected, barge_in.call_args_list)

    def test_speaking_returns_to_idle_when_controller_not_in_run_forever(self):
        bus = events.EventBus()
        with mock.patch.object(wakeword, "ensure_started"), \
             mock.patch.object(wakeword, "pause_wakeword"):
            ctrl = AssistantController(event_bus=bus, configure_speech_hooks=False)

        self.assertFalse(ctrl._running)

        def fake_exec(cmd):
            ctrl._on_speech_started("Hello there")
            return True

        with mock.patch("assistant.controller.execute_command", side_effect=fake_exec):
            ctrl.handle_text_command("say hi", origin="desktop")

        self.assertEqual(AssistantState.SPEAKING, ctrl.state)
        ctrl._on_speech_finished("Hello there")
        self.assertEqual(AssistantState.IDLE, ctrl.state)

        states = [e.payload["state"] for e in bus.drain()
                  if e.event_type == events.EVENT_STATE_CHANGED]
        self.assertEqual("idle", states[-1])
        self.assertIn("speaking", states)

    def test_overlapping_speeches_stay_speaking_until_final_finish(self):
        bus = events.EventBus()
        with mock.patch.object(wakeword, "ensure_started"), \
             mock.patch.object(wakeword, "pause_wakeword"):
            ctrl = AssistantController(event_bus=bus, configure_speech_hooks=False)

        ctrl.set_state(AssistantState.IDLE)
        ctrl._on_speech_started("one")
        ctrl._on_speech_started("two")
        ctrl._on_speech_finished("one")
        self.assertEqual(AssistantState.SPEAKING, ctrl.state)
        ctrl._on_speech_finished("two")
        self.assertEqual(AssistantState.IDLE, ctrl.state)

    def test_stop_clears_stale_speaking_state(self):
        bus = events.EventBus()
        with mock.patch.object(wakeword, "ensure_started"), \
             mock.patch.object(wakeword, "pause_wakeword"):
            ctrl = AssistantController(event_bus=bus, configure_speech_hooks=False)

        ctrl._on_speech_started("stuck")
        self.assertEqual(AssistantState.SPEAKING, ctrl.state)
        ctrl.stop()
        self.assertEqual(AssistantState.STOPPED, ctrl.state)
        self.assertIsNone(ctrl._speak_started_at)

    def test_interrupt_speech_notifies_barge_in_and_clears_winsound(self):
        fake_winsound = mock.MagicMock()
        with mock.patch.object(speech, "_barge_in") as barge_in, \
             mock.patch.dict("sys.modules", {"winsound": fake_winsound}):
            speech.interrupt_speech()
        barge_in.assert_any_call("note_speech_finished")
        fake_winsound.PlaySound.assert_called()


class SpeechWorkerConcurrencyTests(unittest.TestCase):
    def tearDown(self):
        speech.stop_speech_thread()

    def test_new_worker_survives_when_previous_worker_timed_out_on_stop(self):
        started_old = threading.Event()
        release_old = threading.Event()

        def slow_tts(text):
            started_old.set()
            release_old.wait(timeout=3)

        speech.stop_speech_thread()
        with mock.patch.object(speech, "_synthesize_and_play", side_effect=slow_tts, create=True) if hasattr(speech, "_synthesize_and_play") else mock.patch("assistant.speech._get_piper_voice", side_effect=lambda: slow_tts("x") or None):
            # Enqueue a slow blocking item directly into edge-fallback path by opening breaker or using edge_tts failure
            pass

        # Repro directly: simulate a slow previous worker that does not exit before join(timeout)
        stale_queue = queue.Queue()
        released = threading.Event()

        def stuck_worker():
            started_old.set()
            released.wait(timeout=3)

        # Ensure stop_speech_thread(timeout) followed immediately by start_speech_thread()
        # does not kill the new worker if an unconsumed None sentinel was left behind.
        speech.stop_speech_thread()
        speech._speech_queue.put(None)  # simulate unconsumed sentinel from a timed-out stop
        speech.start_speech_thread()
        time.sleep(0.05)

        try:
            self.assertIsNotNone(speech._speech_thread)
            self.assertTrue(
                speech._speech_thread.is_alive(),
                "New speech worker died immediately due to leftover stop sentinel!",
            )
        finally:
            released.set()
            while True:
                try:
                    speech._speech_queue.get_nowait()
                    speech._speech_queue.task_done()
                except queue.Empty:
                    break
            speech.stop_speech_thread()


if __name__ == "__main__":
    unittest.main()
