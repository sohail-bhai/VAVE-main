"""Exercise Whisper's lazy inference errors without a microphone."""

import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from assistant import speech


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

    def test_successful_silence_does_not_switch_from_cuda(self):
        self.cuda.transcribe.return_value = iter(()), None

        self.assertEqual("", speech.transcribe_local(self.audio))
        self.factory.assert_called_once_with("tiny", device="cuda", compute_type="float16")

    def test_cpu_failure_returns_empty_without_trying_cuda_again(self):
        self.cuda.transcribe.side_effect = RuntimeError("CUDA unavailable")
        self.cpu.transcribe.side_effect = RuntimeError("CPU transcription failed")

        self.assertEqual("", speech.transcribe_local(self.audio))
        self.assertEqual("", speech.transcribe_local(self.audio))
        self.assertEqual(2, self.factory.call_count)
        self.assertEqual(1, self.cuda.transcribe.call_count)
        self.assertEqual(2, self.cpu.transcribe.call_count)

