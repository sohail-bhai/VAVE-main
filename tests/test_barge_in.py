"""Acoustic barge-in: talking over VAVE stops VAVE talking.

Everything here runs on raw PCM bytes and an injected microphone stream, so
no sound card is touched and the tests are the same everywhere.
"""

import struct
import threading
import unittest
from contextlib import contextmanager
from unittest import mock

from assistant import barge_in


def pcm(level):
    """Raw 16-bit PCM whose normalised RMS reads back as `level`."""
    amplitude = int(min(1.0, max(0.0, level)) / 3.5 * 32768)
    return struct.pack("<h", amplitude) * 512


class BargeInWatchTests(unittest.TestCase):
    """The decision part: when is a level somebody talking over the reply?"""

    def _monitor(self, chunks, fired=None, interrupt=None):
        sink = fired if fired is not None else []
        monitor = barge_in.BargeInMonitor(
            on_interrupt=interrupt or (lambda: sink.append(True)))

        def read():
            if not chunks:
                # Nothing more to hear: end the speech the way the worker does.
                monitor.note_speech_finished()
                return pcm(0.0)
            return chunks.pop(0)

        monitor.note_speech_started()
        return monitor, read

    def test_sustained_loud_input_is_a_barge_in(self):
        monitor, read = self._monitor([pcm(0.9)] * 3)

        self.assertTrue(monitor._watch(read))

    def test_a_loud_burst_shorter_than_the_threshold_is_not(self):
        with mock.patch("assistant.barge_in._setting",
                        side_effect=lambda name, default, cast=float: (
                            3 if name == "barge_in_confirm_chunks" else default)):
            monitor, read = self._monitor([pcm(0.9), pcm(0.0), pcm(0.9),
                                           pcm(0.9), pcm(0.0)])

            self.assertFalse(monitor._watch(read))

    def test_a_quiet_room_is_never_a_barge_in(self):
        monitor, read = self._monitor([pcm(0.05)] * 20)

        self.assertFalse(monitor._watch(read))

    def test_the_monitor_stands_aside_while_the_recogniser_owns_the_mic(self):
        monitor, read = self._monitor([pcm(0.9)] * 5)
        monitor.suspend()

        self.assertFalse(monitor._watch(read))

    def test_the_cooldown_limits_how_often_it_fires(self):
        fired = []
        now = [10.0]
        monitor = barge_in.BargeInMonitor(
            on_interrupt=lambda: fired.append(True), clock=lambda: now[0])

        monitor._fire()  # the first interrupt
        now[0] = 10.5
        monitor._fire()  # half a second later: inside the cooldown
        now[0] = 20.0
        monitor._fire()  # ten seconds later: a new interrupt is allowed

        self.assertEqual(2, len(fired))

    def test_a_noisy_room_lifts_the_bar_instead_of_stopping_the_reply(self):
        # 0.3 is a fan in the room: quieter than the setting, louder than
        # silence. It lifts the floor, and what used to clear the bar no
        # longer does - until somebody speaks clearly over it.
        monitor, read = self._monitor([pcm(0.3)] * 100)
        self.assertFalse(monitor._watch(read))
        self.assertGreater(monitor._noise_floor, 0.2)

        monitor, read = self._monitor([pcm(0.5)] * 3)
        monitor._noise_floor = 0.3
        self.assertFalse(monitor._watch(read))

        monitor, read = self._monitor([pcm(0.9)] * 3)
        monitor._noise_floor = 0.3
        self.assertTrue(monitor._watch(read))

    def test_a_quiet_room_keeps_the_bar_where_it_was(self):
        monitor, read = self._monitor([pcm(0.05)] * 50)
        self.assertFalse(monitor._watch(read))
        self.assertEqual(0.4, monitor._trigger_level(0.4))

    def test_firing_goes_idle_until_speech_starts_again(self):
        fired = []
        monitor = barge_in.BargeInMonitor(
            on_interrupt=lambda: fired.append(True))
        monitor.note_speech_started()

        monitor._fire()

        self.assertEqual(1, len(fired))
        self.assertFalse(monitor._speaking.is_set())


class BargeInMonitorTests(unittest.TestCase):
    """The thread part: it runs beside the speaker and stops cleanly."""

    def setUp(self):
        self.monitor = None

    def tearDown(self):
        if self.monitor is not None:
            self.monitor.stop()

    def test_the_monitor_interrupts_while_speech_is_playing(self):
        fired = threading.Event()

        @contextmanager
        def open_stream():
            chunks = [pcm(0.9)] * 3 + [pcm(0.0)] * 50

            def read():
                return chunks.pop(0) if chunks else pcm(0.0)

            yield read

        self.monitor = barge_in.BargeInMonitor(on_interrupt=fired.set,
                                               open_stream=open_stream)
        self.assertTrue(self.monitor.start())
        self.monitor.note_speech_started()

        self.assertTrue(fired.wait(5.0), "the barge-in never fired")
        self.monitor.note_speech_finished()

    def test_no_microphone_is_not_a_crash(self):
        fired = threading.Event()

        @contextmanager
        def open_stream():
            raise RuntimeError("no microphone here")
            yield None  # pragma: no cover

        self.monitor = barge_in.BargeInMonitor(on_interrupt=fired.set,
                                               open_stream=open_stream)
        self.assertTrue(self.monitor.start())
        self.monitor.note_speech_started()

        self.assertFalse(fired.wait(0.5))
        thread = self.monitor._thread
        self.assertTrue(thread.is_alive())
        self.monitor.stop()
        self.assertFalse(thread.is_alive())

    def test_a_switched_off_monitor_watches_nothing(self):
        with mock.patch("assistant.barge_in._enabled", return_value=False):
            monitor = barge_in.BargeInMonitor(on_interrupt=lambda: None)
            self.assertFalse(monitor.start())
            monitor.note_speech_started()
            self.assertFalse(monitor._speaking.is_set())

    def test_the_module_monitor_follows_the_speaker(self):
        with mock.patch.object(barge_in._monitor, "_fire") as fire:
            barge_in.note_speech_started()
            try:
                self.assertTrue(barge_in._monitor._speaking.is_set())
            finally:
                barge_in.note_speech_finished()
            self.assertFalse(barge_in._monitor._speaking.is_set())
            fire.assert_not_called()


if __name__ == "__main__":
    unittest.main()