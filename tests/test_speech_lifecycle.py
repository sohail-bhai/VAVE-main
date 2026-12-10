"""Speech thread lifecycle and stop/start concurrency tests."""

import queue
import struct
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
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

    def test_interrupt_speech_stops_active_pyttsx3_engine(self):
        fake_engine = mock.MagicMock()
        speech._set_active_pyttsx3(fake_engine)
        try:
            with mock.patch.object(speech, "_barge_in"):
                speech.interrupt_speech()
        finally:
            speech._set_active_pyttsx3(None)
        fake_engine.stop.assert_called_once()

    def test_interrupt_speech_runs_queued_callbacks_outside_speech_lock(self):
        pending = queue.Queue()
        probe_results = []

        def end_cb(_text):
            def _probe():
                acquired = speech._speech_lock.acquire(blocking=False)
                if acquired:
                    speech._speech_lock.release()
                probe_results.append(acquired)

            probe = threading.Thread(target=_probe)
            probe.start()
            probe.join(timeout=1.0)

        pending.put(("queued line", lambda _t: None, end_cb))
        with mock.patch.object(speech, "_speech_queue", pending), \
             mock.patch.object(speech, "_barge_in"):
            speech.interrupt_speech()

        self.assertEqual([True], probe_results)

    def test_interrupt_speech_uses_pygame_lock_against_mixer_teardown(self):
        self.assertTrue(hasattr(speech, "_pygame_lock"))
        fake_pygame = mock.MagicMock()
        fake_pygame.mixer.get_init.return_value = (22050, -16, 2)
        held_inside_stop = []

        def check_lock():
            can_acquire = speech._pygame_lock.acquire(blocking=False)
            if can_acquire:
                speech._pygame_lock.release()
            held_inside_stop.append(not can_acquire)

        fake_pygame.mixer.music.stop.side_effect = check_lock
        with mock.patch.dict("sys.modules", {"pygame": fake_pygame}), \
             mock.patch.object(speech, "_barge_in"):
            speech.interrupt_speech()

        self.assertEqual([True], held_inside_stop)


class OfflineSpeechEnvelopeTests(unittest.TestCase):
    def _write_test_wav(self, path: str, sample_rate: int = 16000) -> None:
        silent_samples = [0] * int(sample_rate * 0.1)
        loud_samples = [12000 if i % 2 == 0 else -12000 for i in range(int(sample_rate * 0.12))]
        pcm = struct.pack(f"<{len(silent_samples) + len(loud_samples)}h",
                          *(silent_samples + loud_samples))
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm)

    def test_extract_wav_envelope_computes_real_pcm_rms_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = str(Path(tmp) / "test.wav")
            self._write_test_wav(wav_path)
            env = speech.extract_wav_envelope(wav_path, step_ms=50)
        self.assertGreaterEqual(len(env), 4)
        self.assertLess(max(env[0], env[1]), 0.05)
        self.assertGreater(min(env[2], env[3]), 0.65)

    def test_piper_playback_streams_real_wav_envelope_to_audio_callback(self):
        levels = []
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = str(Path(tmp) / "voice.wav")
            self._write_test_wav(wav_path)
            env = speech.extract_wav_envelope(wav_path, step_ms=30)
            stop_evt = threading.Event()
            with mock.patch.object(speech, "_audio_level_callback", side_effect=levels.append):
                emitter = threading.Thread(
                    target=speech._emit_wav_envelope,
                    args=(env, 30, stop_evt),
                    daemon=True,
                )
                emitter.start()
                time.sleep(0.24)
                stop_evt.set()
                emitter.join(timeout=1.0)
        self.assertTrue(any(val > 0.6 for val in levels), f"Expected loud RMS ticks, got {levels}")
        self.assertEqual(0.0, levels[-1])

    def test_confirm_resolve_emits_resolved_event(self):
        from assistant import confirm

        bus = events.EventBus()
        broker = confirm.ConfirmationBroker()
        broker.configure(bus)
        seen = {}
        ready = threading.Event()

        def ask_thread():
            with mock.patch("assistant.approvals.consume_grant", return_value=False):
                seen["approved"] = broker.request_confirmation("Allow action?", origin="desktop")

        thread = threading.Thread(target=ask_thread, daemon=True)
        thread.start()
        deadline = time.monotonic() + 2.0
        req_id = ""
        while time.monotonic() < deadline and not req_id:
            for evt in bus.drain():
                if evt.event_type == events.EVENT_CONFIRM_REQUEST:
                    req_id = evt.payload["req_id"]
                    ready.set()
            if not req_id:
                time.sleep(0.01)
        self.assertTrue(ready.is_set())
        self.assertTrue(broker.resolve(req_id, True))
        thread.join(timeout=2.0)
        self.assertTrue(seen.get("approved"))

        resolved = [
            evt for evt in bus.drain()
            if evt.event_type == events.EVENT_CONFIRM_RESOLVED
        ]
        self.assertTrue(resolved)
        self.assertEqual(req_id, resolved[0].payload["req_id"])

    def test_extract_audio_envelope_decodes_mp3_pcm_rms(self):
        import av
        import numpy as np

        with tempfile.TemporaryDirectory() as tmp:
            mp3_path = str(Path(tmp) / "cloud.mp3")
            sr = 16000
            quiet = np.zeros(int(sr * 0.12), dtype=np.int16)
            t = np.arange(int(sr * 0.14))
            loud = (np.sin(2 * np.pi * 440 * t / sr) * 18000).astype(np.int16)
            pcm = np.concatenate([quiet, loud]).reshape(1, -1)
            with av.open(mp3_path, "w") as container:
                stream = container.add_stream("mp3", rate=sr)
                frame = av.AudioFrame.from_ndarray(pcm, format="s16", layout="mono")
                frame.rate = sr
                frame.pts = 0
                for packet in stream.encode(frame):
                    container.mux(packet)
                for packet in stream.encode(None):
                    container.mux(packet)

            env = speech.extract_audio_envelope(mp3_path, step_ms=50)
        self.assertGreaterEqual(len(env), 4)
        self.assertLess(env[0], 0.15)
        self.assertGreater(max(env[2:]), 0.5)


class SpeechWorkerConcurrencyTests(unittest.TestCase):
    def tearDown(self):
        speech.stop_speech_thread()

    def test_new_worker_survives_when_previous_worker_timed_out_on_stop(self):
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
            while True:
                try:
                    speech._speech_queue.get_nowait()
                    speech._speech_queue.task_done()
                except queue.Empty:
                    break
            speech.stop_speech_thread()


if __name__ == "__main__":
    unittest.main()
