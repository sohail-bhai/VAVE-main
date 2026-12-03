"""Speech thread lifecycle and stop/start concurrency tests."""

import queue
import threading
import time
import unittest
from unittest import mock

from assistant import speech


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
