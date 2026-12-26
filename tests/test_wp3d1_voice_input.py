"""WP-3D.1 synthetic offline test suite: mic lifecycle, wake word, STT, barge-in,
hotkeys, and audio resource cleanup (rows C-04, C-18, S-16, B-10, B-11, I-07..09).

Uses fake devices and synthetic PCM bytes only — never accesses a real microphone,
speaker, network, or wake-word hardware stream.
"""

from __future__ import annotations

import struct
import threading
import time
import unittest
from unittest import mock

import numpy as np

from assistant import barge_in, hotkeys, identity, speech, wakeword
from scripts import wakeword_report


def _pcm(level: float, samples: int = 512) -> bytes:
    amp = int(min(1.0, max(0.0, level)) / 3.5 * 32768)
    return struct.pack("<h", amp) * samples


class FakeMicrophone:
    def __init__(self, stream=None, enter_error=None):
        self.stream = stream
        self._enter_error = enter_error
        self.SAMPLE_WIDTH = 2
        self.CHUNK = 1024
        self.entered = 0
        self.exited = 0

    def __enter__(self):
        self.entered += 1
        if self._enter_error is not None:
            raise self._enter_error
        return self

    def __exit__(self, exc_type, exc, tb):
        self.exited += 1
        return False


class MicrophoneLifecycleTests(unittest.TestCase):
    """Part 9A: mic failure, mute safety, device switch recalibration."""

    def tearDown(self):
        speech.MIC_CALIBRATED = False
        speech._CALIBRATED_INDEX = None

    def test_muted_mic_never_opens_device_or_calls_recognizer(self):
        cfg = {"microphone_muted": True}
        with mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch.object(speech, "_get_recognizer") as rec:
            self.assertEqual("", speech.listen())
        rec.assert_not_called()

    def test_mic_unavailable_and_permission_denied_fail_cleanly(self):
        for err in (OSError("No default input device"), PermissionError("mic denied")):
            with self.subTest(err=type(err).__name__):
                fake_sr = mock.Mock(
                    WaitTimeoutError=type("WT", (Exception,), {}),
                    UnknownValueError=type("UV", (Exception,), {}),
                    RequestError=type("RE", (Exception,), {}),
                    Microphone=mock.Mock(return_value=FakeMicrophone(enter_error=err)),
                )
                fake_rec = mock.Mock(pause_threshold=1.0)
                errors = []
                with mock.patch.object(speech, "get_setting", return_value=False), \
                        mock.patch.object(speech, "_get_speech_recognition_module", return_value=fake_sr), \
                        mock.patch.object(speech, "_get_recognizer", return_value=fake_rec), \
                        mock.patch.object(speech, "speak"), \
                        mock.patch.object(speech, "_barge_in") as bi:
                    out = speech.listen(error_callback=lambda msg, e: errors.append((msg, e)))
                self.assertEqual("", out)
                self.assertEqual(1, len(errors))
                # Always restores pause_threshold and resumes barge-in in finally.
                self.assertEqual(1.0, fake_rec.pause_threshold)
                bi.assert_any_call("suspend")
                bi.assert_any_call("resume")

    def test_device_index_change_triggers_recalibration(self):
        speech.MIC_CALIBRATED = True
        speech._CALIBRATED_INDEX = 0
        fake_mic = FakeMicrophone(stream=mock.Mock(read=mock.Mock(return_value=_pcm(0.0))))
        fake_sr = mock.Mock(
            WaitTimeoutError=type("WT", (Exception,), {}),
            UnknownValueError=type("UV", (Exception,), {}),
            RequestError=type("RE", (Exception,), {}),
            Microphone=mock.Mock(return_value=fake_mic),
        )
        fake_rec = mock.Mock(pause_threshold=1.0)
        fake_rec.listen.return_value = mock.Mock()
        with mock.patch.object(speech, "get_setting", return_value=False), \
                mock.patch.object(speech, "get_int_setting", side_effect=lambda k, d=0: 2 if k == "microphone_index" else d), \
                mock.patch.object(speech, "_get_speech_recognition_module", return_value=fake_sr), \
                mock.patch.object(speech, "_get_recognizer", return_value=fake_rec), \
                mock.patch.object(speech, "active_engine", return_value="whisper"), \
                mock.patch.object(speech, "transcribe_local", return_value="hello"), \
                mock.patch.object(speech, "_barge_in"):
            out = speech.listen()
        self.assertEqual("hello", out)
        fake_rec.adjust_for_ambient_noise.assert_called_once()
        self.assertEqual(2, speech._CALIBRATED_INDEX)

    def test_muted_mid_capture_discards_audio_without_calling_stt(self):
        state = {"muted": False}
        fake_mic = FakeMicrophone(stream=mock.Mock())
        fake_sr = mock.Mock(
            WaitTimeoutError=type("WT", (Exception,), {}),
            UnknownValueError=type("UV", (Exception,), {}),
            RequestError=type("RE", (Exception,), {}),
            Microphone=mock.Mock(return_value=fake_mic),
        )
        fake_rec = mock.Mock(pause_threshold=1.0)

        def _capture(*a, **kw):
            state["muted"] = True
            return mock.Mock()

        fake_rec.listen.side_effect = _capture
        with mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: state["muted"] if k == "microphone_muted" else d), \
                mock.patch.object(speech, "_get_speech_recognition_module", return_value=fake_sr), \
                mock.patch.object(speech, "_get_recognizer", return_value=fake_rec), \
                mock.patch.object(speech, "transcribe_local") as local_stt, \
                mock.patch.object(speech, "_barge_in"):
            speech.MIC_CALIBRATED = True
            speech._CALIBRATED_INDEX = -1
            out = speech.listen()
        self.assertEqual("", out)
        local_stt.assert_not_called()


class WakeWordLifecycleTests(unittest.TestCase):
    """Part 9B/9E: transcript matching, mute in loop, reset on TTS, cooldown, device recovery."""

    def test_transcript_variants_and_false_activation_guards(self):
        for accepted in ("Alina", "Hey Alina", "Hey Alina, check battery", "Hey, Elena", "Hey Vave"):
            with self.subTest(accepted=accepted):
                self.assertTrue(identity.voice_request(accepted, True, False))
        for rejected in ("Selena", "Hello Lena", "tell Alina to wait", "random background chatter"):
            with self.subTest(rejected=rejected):
                self.assertEqual("", identity.voice_request(rejected, True, False))
                # Inside follow-up window, direct speech is accepted.
                self.assertEqual(rejected, identity.voice_request(rejected, True, True))

    def test_inner_loop_resets_model_during_tts_and_honors_mute_and_cooldown(self):
        cfg = {"microphone_muted": False, "wakeword_threshold": 0.6, "wakeword_model": "hey_jarvis"}
        pending = [True, False, False, False]
        scores = [0.95, 0.95, 0.95]
        triggered = []

        class FakeModel:
            def __init__(self):
                self.resets = 0

            def reset(self):
                self.resets += 1

            def predict(self, _data):
                val = scores.pop(0) if scores else 0.0
                if len(triggered) == 1:
                    # Simulate muting mid-session after first trigger.
                    cfg["microphone_muted"] = True
                return {"hey_jarvis": val}

        class FakeStream:
            def __init__(self):
                self.closed = False

            def read(self, _n, exception_on_overflow=False):
                return np.zeros(1280, dtype=np.int16).tobytes()

            def is_stopped(self):
                return self.closed

            def stop_stream(self):
                self.closed = True

            def close(self):
                self.closed = True

        fake_model = FakeModel()
        fake_stream = FakeStream()
        fake_audio = mock.Mock()
        fake_audio.open.return_value = fake_stream

        def _fake_output_pending():
            return pending.pop(0) if pending else False

        def _on_trigger():
            triggered.append(True)
            cfg["microphone_muted"] = True
            # Give the outer loop one tick to observe mute, then stop cleanly.
            threading.Timer(0.15, wakeword._wakeword_stop.set).start()

        saved_active = wakeword._wakeword_active
        saved_cb = wakeword._wakeword_callback
        wakeword._wakeword_stop.clear()
        wakeword._wakeword_active = True
        wakeword._wakeword_callback = _on_trigger
        try:
            with mock.patch.object(wakeword, "_load_wakeword_model", return_value=fake_model), \
                    mock.patch.object(wakeword.pyaudio, "PyAudio", return_value=fake_audio), \
                    mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                    mock.patch("assistant.config.get_int_setting", return_value=-1), \
                    mock.patch("assistant.speech.output_pending", side_effect=_fake_output_pending), \
                    mock.patch.object(wakeword, "record_detection"):
                t = threading.Thread(target=wakeword._wakeword_worker, daemon=True)
                t.start()
                t.join(timeout=3.0)
                self.assertFalse(t.is_alive())
        finally:
            wakeword._wakeword_stop.set()
            wakeword._wakeword_active = saved_active
            wakeword._wakeword_callback = saved_cb

        self.assertGreaterEqual(fake_model.resets, 1)
        self.assertEqual(1, len(triggered))
        self.assertTrue(fake_stream.closed)
        fake_audio.terminate.assert_called()

    def test_wakeword_report_summarizes_detections_and_false_accepts(self):
        events = [
            {"event": "detected", "ts": 100.0, "score": 0.8},
            {"event": "outcome", "ts": 105.0, "heard": True},
            {"event": "detected", "ts": 200.0, "score": 0.7},
            {"event": "outcome", "ts": 208.0, "heard": False},
        ]
        summary = wakeword_report.summarize(events, window=20.0)
        self.assertEqual(2, summary["detections"])
        self.assertEqual(1, summary["commands"])
        self.assertEqual(1, summary["false_accepts"])
        self.assertEqual(0.5, summary["false_accept_rate"])


class SpeechRecognitionPrivacyAndFallbackTests(unittest.TestCase):
    """Part 9C: local_only blocks Google STT, error paths return empty string."""

    def test_local_only_cloud_mode_blocks_google_web_stt(self):
        for setting in ("auto", "google", "whisper"):
            with self.subTest(setting=setting):
                cfg = {"cloud_routing_mode": "local_only", "online_stt_allowed": True}
                with mock.patch.object(speech, "_stt_engine", return_value=setting), \
                        mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                        mock.patch("importlib.util.find_spec", return_value=None):
                    self.assertEqual("unavailable", speech.active_engine())

    def test_local_only_uses_whisper_when_installed(self):
        cfg = {"cloud_routing_mode": "local_only", "online_stt_allowed": True}
        with mock.patch.object(speech, "_stt_engine", return_value="auto"), \
                mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch("importlib.util.find_spec", return_value=object()):
            self.assertEqual("whisper", speech.active_engine())
        # Explicit google choice stays unavailable under local_only (never silently re-routes).
        with mock.patch.object(speech, "_stt_engine", return_value="google"), \
                mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch("importlib.util.find_spec", return_value=object()):
            self.assertEqual("unavailable", speech.active_engine())

    def test_timeout_unknown_and_request_errors_return_empty_honestly(self):
        wt = type("WT", (Exception,), {})
        uv = type("UV", (Exception,), {})
        re_err = type("RE", (Exception,), {})
        for err in (wt(), uv(), re_err("network down")):
            with self.subTest(err=type(err).__name__):
                fake_sr = mock.Mock(
                    WaitTimeoutError=wt,
                    UnknownValueError=uv,
                    RequestError=re_err,
                    Microphone=mock.Mock(return_value=FakeMicrophone(stream=mock.Mock())),
                )
                fake_rec = mock.Mock(pause_threshold=1.0)
                fake_rec.listen.side_effect = err
                speech.MIC_CALIBRATED = True
                speech._CALIBRATED_INDEX = -1
                with mock.patch.object(speech, "get_setting", return_value=False), \
                        mock.patch.object(speech, "_get_speech_recognition_module", return_value=fake_sr), \
                        mock.patch.object(speech, "_get_recognizer", return_value=fake_rec), \
                        mock.patch.object(speech, "speak"), \
                        mock.patch.object(speech, "_barge_in"):
                    self.assertEqual("", speech.listen())


class BargeInAndHotkeysTests(unittest.TestCase):
    """Part 9D/C-18: mid-utterance mute stops barge-in; hotkeys list interrupt & kill switch."""

    def test_barge_in_stops_watching_immediately_when_muted_mid_reply(self):
        reads = {"n": 0}
        state = {"enabled": True}

        def read():
            reads["n"] += 1
            if reads["n"] == 1:
                state["enabled"] = False
            return _pcm(0.9)

        monitor = barge_in.BargeInMonitor(on_interrupt=lambda: None)
        monitor.note_speech_started()
        with mock.patch.object(barge_in, "_enabled", side_effect=lambda: state["enabled"]):
            self.assertFalse(monitor._watch(read))
        self.assertEqual(1, reads["n"])

    def test_hotkey_sheet_contains_interrupt_kill_switch_and_push_to_talk(self):
        with mock.patch("assistant.config.get_setting", return_value="ctrl+alt+space"):
            rows = hotkeys.shortcut_rows()
        combos = {c for c, _ in rows}
        self.assertIn(hotkeys.INTERRUPT, combos)
        self.assertIn(hotkeys.KILL_SWITCH, combos)
        self.assertIn("ctrl+alt+space", combos)


if __name__ == "__main__":
    unittest.main()
