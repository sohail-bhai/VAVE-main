"""Exercise Whisper's lazy inference errors without a microphone."""

import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from assistant import speech


class _FakeWaitTimeout(Exception):
    pass


class _FakeUnknownValue(Exception):
    pass


class _FakeRequestError(Exception):
    pass


class ListenFeedbackTests(unittest.TestCase):
    """A captured phrase that yields no text must not be answered with silence.

    The Google path says "Sorry, I could not understand"; the local engine
    used to return "" with no feedback at all (QA follow-up: empty-transcript
    fallback).
    """

    def setUp(self):
        self.recognizer = mock.MagicMock()
        self.spoken = []
        self.sr = SimpleNamespace(
            Microphone=mock.MagicMock(),
            WaitTimeoutError=_FakeWaitTimeout,
            UnknownValueError=_FakeUnknownValue,
            RequestError=_FakeRequestError,
        )
        self.enterContext(mock.patch.object(
            speech, "_get_speech_recognition_module", return_value=self.sr))
        self.enterContext(mock.patch.object(
            speech, "_get_recognizer", return_value=self.recognizer))
        self.enterContext(mock.patch.object(speech, "MIC_CALIBRATED", True))
        self.enterContext(mock.patch.object(
            speech, "active_engine", return_value="whisper"))
        self.enterContext(mock.patch.object(
            speech, "speak", side_effect=self.spoken.append))
        self.enterContext(mock.patch.object(
            speech, "get_setting", side_effect=lambda key, default=None: default))

    def listen_result(self, transcript):
        self.recognizer.listen.return_value = mock.Mock()
        self.enterContext(mock.patch.object(
            speech, "transcribe_local", return_value=transcript))
        return speech.listen()

    def test_an_empty_transcript_is_reported_to_the_user(self):
        self.assertEqual("", self.listen_result(""))
        self.assertEqual(["Sorry, I could not understand. Please try again."],
                         self.spoken)

    def test_a_recognised_phrase_is_returned_without_an_apology(self):
        self.assertEqual("take a note", self.listen_result("Take a note"))
        self.assertEqual([], self.spoken)

    def test_silence_is_still_just_silence(self):
        self.recognizer.listen.side_effect = _FakeWaitTimeout()

        self.assertEqual("", speech.listen())
        self.assertEqual([], self.spoken)


class WhisperFallbackTests(unittest.TestCase):
    def setUp(self):
        self.cuda = mock.Mock()
        self.cpu = mock.Mock()
        self.factory = mock.Mock(side_effect=[self.cuda, self.cpu])
        fake_module = SimpleNamespace(WhisperModel=self.factory)
        self.enterContext(mock.patch.dict(sys.modules, {"faster_whisper": fake_module}))
        self.enterContext(mock.patch.object(speech, "_local_stt_available", return_value=True))
        self.enterContext(mock.patch.object(speech, "_whisper_model", None))
        self.enterContext(mock.patch.object(speech, "_whisper_device", "cuda"))
        self.enterContext(mock.patch.object(speech, "get_setting", return_value="tiny"))
        self.audio = mock.Mock()
        self.audio.get_wav_data.return_value = b"fixture audio"

    def test_cuda_segment_failure_retries_same_audio_and_keeps_cpu(self):
        reads = []

        def cuda_segments(wav, **kwargs):
            reads.append(wav.read())
            yield SimpleNamespace(text="Unfinished CUDA result")
            raise RuntimeError("CUDA library unavailable during inference")

        def cpu_segments(wav, **kwargs):
            reads.append(wav.read())
            return iter([SimpleNamespace(text="Complete CPU result")]), None

        self.cuda.transcribe.side_effect = lambda wav, **kwargs: (cuda_segments(wav), None)
        self.cpu.transcribe.side_effect = cpu_segments

        self.assertEqual("Complete CPU result", speech.transcribe_local(self.audio))
        self.assertEqual("Complete CPU result", speech.transcribe_local(self.audio))
        self.assertEqual([b"fixture audio"] * 3, reads)
        self.assertEqual(2, self.audio.get_wav_data.call_count)
        self.assertEqual([
            mock.call("tiny", device="cuda", compute_type="float16"),
            mock.call("tiny", device="cpu", compute_type="int8"),
        ], self.factory.call_args_list)

    def test_cuda_failure_of_any_type_retries_on_cpu(self):
        self.cuda.transcribe.side_effect = ValueError("native CUDA layer failed")
        self.cpu.transcribe.return_value = iter([SimpleNamespace(text="Recovered")]), None

        self.assertEqual("Recovered", speech.transcribe_local(self.audio))
        self.assertEqual(1, self.cpu.transcribe.call_count)

    def test_empty_cuda_transcript_retries_on_cpu(self):
        self.cuda.transcribe.return_value = iter(()), None
        self.cpu.transcribe.return_value = iter([SimpleNamespace(text="Heard on CPU")]), None

        self.assertEqual("Heard on CPU", speech.transcribe_local(self.audio))
        self.assertEqual(1, self.cuda.transcribe.call_count)
        self.assertEqual(1, self.cpu.transcribe.call_count)
        self.assertEqual([
            mock.call("tiny", device="cuda", compute_type="float16"),
            mock.call("tiny", device="cpu", compute_type="int8"),
        ], self.factory.call_args_list)

    def test_empty_transcript_on_both_devices_stays_empty(self):
        self.cuda.transcribe.return_value = iter(()), None
        self.cpu.transcribe.return_value = iter(()), None

        self.assertEqual("", speech.transcribe_local(self.audio))
        self.assertEqual(1, self.cuda.transcribe.call_count)
        self.assertEqual(1, self.cpu.transcribe.call_count)

    def test_cpu_failure_returns_empty_without_trying_cuda_again(self):
        self.cuda.transcribe.side_effect = RuntimeError("CUDA unavailable")
        self.cpu.transcribe.side_effect = RuntimeError("CPU transcription failed")

        self.assertEqual("", speech.transcribe_local(self.audio))
        self.assertEqual("", speech.transcribe_local(self.audio))
        self.assertEqual(2, self.factory.call_count)
        self.assertEqual(1, self.cuda.transcribe.call_count)
        self.assertEqual(2, self.cpu.transcribe.call_count)

