"""WP-3D.2 & Part 7 integrated offline speech-output, voice-pack, and
interruption evaluation suite (rows S-09, B-08, I-04, I-05, I-06, M-06).

Runs completely offline with fake synthesis/playback sinks, zero real speakers,
zero real microphones, and zero network calls.
"""

from __future__ import annotations

import json
import os
import queue
import tempfile
import threading
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

from assistant import (
    agent_loop,
    ai_brain,
    call_context,
    commands,
    delivery,
    guard,
    local_voice,
    speech,
    speech_text,
    voice_pack,
)
from scripts import build_voice_pack


class SpeechPreparationTests(unittest.TestCase):
    """Part 6A: preserve meaning, numbers, negations, and hide code/URLs in speech."""

    def test_code_urls_and_markdown_cleaned_without_changing_meaning(self):
        displayed = (
            "## Summary\n"
            "Do **not** delete `config.json`.\n"
            "See https://example.com/very/long/private/path for details.\n"
            "```python\nfor i in range(100):\n    print(i)\n```\n"
        )
        out = speech_text.spoken(displayed)
        self.assertIn("Do not delete", out)
        self.assertIn("Code is on screen.", out)
        self.assertIn("link on screen", out)
        self.assertNotIn("private/path", out)
        self.assertNotIn("range(100)", out)
        self.assertNotIn("**", out)
        self.assertNotIn("##", out)

    def test_serious_and_numeric_long_messages_never_truncate_away_conditions(self):
        long_warning = "Warning: do not remove files. " + ("Wait 5 seconds before confirming. " * 25)
        out = speech_text.spoken(long_warning)
        self.assertEqual("Please read the full message on screen.", out)

    def test_numbers_dates_units_and_acronyms_stay_accurate(self):
        out = speech_text.spoken("The API used 12GB RAM on 2026-12-23 in main.py.")
        self.assertIn("A P I", out)
        self.assertIn("12 gigabytes", out)
        self.assertIn("R A M", out)
        self.assertIn("December 23, 2026", out)
        self.assertIn("main dot py", out)

    def test_protected_delivery_profile_is_serious_for_negation_and_errors(self):
        for text in ("Do not proceed.", "Error: disk full", "Approval required", "I can't delete that."):
            with self.subTest(text=text):
                self.assertEqual("serious", delivery.profile(text))

    def test_chunks_preserve_decimals_titles_and_all_content(self):
        text = (
            "Dr. Smith measured 3.14 seconds across the initial run. "
            "Then we compared the baseline numbers against the optimized build in detail. "
            "Every single sentence should remain intact without splitting inside a decimal or title. "
            "That keeps playback smooth and avoids duplicated fragments."
        )
        pieces = list(speech_text.chunks(text))
        self.assertGreaterEqual(len(pieces), 2)
        self.assertTrue(all("Dr. " not in p[-4:] for p in pieces[:-1]))
        self.assertEqual(" ".join(text.split()), " ".join(p.strip() for p in pieces))


class SpeechFallbackAndPrivacyTests(unittest.TestCase):
    """Part 6C/6D: zero unauthorized TTS, empty WAV falls back, muted skips synthesis."""

    def test_muted_speech_enqueues_nothing_and_skips_synthesis(self):
        pending = queue.Queue()
        with mock.patch.object(speech, "_speech_enabled", False), \
                mock.patch.object(speech, "_speech_queue", pending), \
                mock.patch.object(speech, "start_speech_thread") as start_t:
            speech.speak("Hello there")
        start_t.assert_not_called()
        self.assertTrue(pending.empty())

    def test_stt_permission_never_authorizes_edge_tts(self):
        cfg = {"voice_engine": "edge", "online_speech_allowed": False, "online_stt_allowed": True}
        pending = queue.Queue()
        with mock.patch.object(speech, "_speech_enabled", True), \
                mock.patch.object(speech, "_speech_queue", pending), \
                mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch.object(speech, "start_speech_thread"):
            speech.speak("Testing privacy")
        _text, start_cb, _end_cb = pending.get_nowait()
        self.assertFalse(start_cb.allow_online)

    def test_empty_kokoro_and_piper_wav_return_false_so_system_fallback_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_wav = str(Path(tmp) / "empty.wav")
            Path(out_wav).write_bytes(b"\x00" * 16)
            with mock.patch("assistant.local_voice.synthesize", return_value=0.0):
                self.assertFalse(speech._offline_wav("hi", out_wav, "kokoro"))
            self.assertEqual("System voice", speech.voice_status())

            fake_voice = mock.Mock()
            fake_voice.synthesize_wav.side_effect = lambda _t, _s: None
            with mock.patch.object(speech, "_get_piper_voice", return_value=fake_voice):
                self.assertFalse(speech._offline_wav("hi", out_wav, "piper"))
            self.assertEqual("System voice", speech.voice_status())

    def test_local_voice_missing_or_incomplete_pack_raises_clear_error(self):
        with mock.patch.dict(os.environ, {"ALINA_VOICE_PACK": ""}, clear=False):
            with self.assertRaises(FileNotFoundError):
                local_voice.synthesize("hi", "unused.wav", "af_heart")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict("sys.modules", {"kokoro_onnx": mock.Mock()}):
            local_voice.load.cache_clear()
            with self.assertRaises(FileNotFoundError):
                local_voice.load(tmp)

    def test_interrupt_speech_response_under_200ms_and_zero_stale_items(self):
        pending = queue.Queue()
        starts = []
        for i in range(5):
            ev = threading.Event()
            cb = mock.Mock(cancelled=ev)
            pending.put((f"line {i}", cb, lambda _t: None))
            starts.append(cb)
        with mock.patch.object(speech, "_speech_queue", pending), \
                mock.patch.object(speech, "_stop_pygame_mixer"), \
                mock.patch.object(speech, "_stop_active_pyttsx3"), \
                mock.patch.object(speech, "_barge_in"), \
                mock.patch.object(speech.sys, "platform", "test"):
            t0 = time.perf_counter()
            speech.interrupt_speech()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 200.0)
        self.assertTrue(pending.empty())
        for cb in starts:
            cb.assert_not_called()

    def test_speech_prep_memory_bounded_across_repeated_calls(self):
        tracemalloc.start()
        before, _ = tracemalloc.get_traced_memory()
        for i in range(200):
            list(speech_text.chunks(f"Turn {i}: the API used 12MB in main.py. " * 4))
        after, _ = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        # Should stay well under 2 MB growth across 200 iterations.
        self.assertLess(after - before, 2 * 1024 * 1024)


class VoicePackManifestTests(unittest.TestCase):
    """Part 6E (S-09, M-06): deterministic manifests and fail-closed verification."""

    def test_manifest_is_deterministic_and_detects_tampering_missing_and_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "voice_pack"
            root.mkdir()
            (root / "a.bin").write_bytes(b"alpha")
            (root / "b.bin").write_bytes(b"beta")

            m1 = build_voice_pack.write_manifest(root, ["piper", "faster_whisper"]).read_text(encoding="utf-8")
            m2 = build_voice_pack.write_manifest(root, ["faster_whisper", "piper"]).read_text(encoding="utf-8")
            self.assertEqual(m1, m2)
            self.assertTrue(voice_pack.verify_manifest(root)[0])

            # Tamper checksum
            (root / "a.bin").write_bytes(b"TAMPERED")
            ok, reason = voice_pack.verify_manifest(root)
            self.assertFalse(ok)
            self.assertIn("Checksum mismatch", reason)

            # Missing asset
            (root / "a.bin").unlink()
            ok, reason = voice_pack.verify_manifest(root)
            self.assertFalse(ok)
            self.assertIn("Missing voice pack asset", reason)

            # Path traversal rejected
            (root / "manifest.json").write_text(
                json.dumps({"schema_version": 1, "files": {"../escape.txt": "0" * 64}}),
                encoding="utf-8",
            )
            ok, reason = voice_pack.verify_manifest(root)
            self.assertFalse(ok)
            self.assertIn("escapes", reason)

            # Unsupported schema version rejected
            (root / "manifest.json").write_text(
                json.dumps({"schema_version": 99, "files": {}}),
                encoding="utf-8",
            )
            ok, reason = voice_pack.verify_manifest(root)
            self.assertFalse(ok)
            self.assertIn("Unsupported", reason)

            # Corrupt JSON rejected
            (root / "manifest.json").write_text("{bad json", encoding="utf-8")
            ok, reason = voice_pack.verify_manifest(root)
            self.assertFalse(ok)
            self.assertIn("Corrupt", reason)

    def test_legacy_pack_without_manifest_remains_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "voice_pack"
            root.mkdir()
            ok, reason = voice_pack.verify_manifest(root)
            self.assertTrue(ok)
            self.assertIn("legacy", reason)


class IntegratedConversationFlowTests(unittest.TestCase):
    """Part 7: greet -> interrupt -> correct -> execute -> report actual outcome."""

    def test_greet_interrupt_correct_execute_and_report_result(self):
        pending = queue.Queue()
        launched = []
        spoken_log = []
        open_tool = [{
            "type": "function",
            "function": {
                "name": "open_app",
                "description": "Open an app.",
                "parameters": {"type": "object", "properties": {"app_name": {"type": "string"}}, "required": ["app_name"]},
            },
        }]
        fake_brain = mock.Mock(OllamaInferenceTimeout=TimeoutError)
        fake_brain.chat_with_fallback.side_effect = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "open_app", "arguments": {"app_name": "brave"}}},
            ]},
            {"role": "assistant", "content": "Opened Brave."},
        ]
        saved_hist = list(ai_brain.conversation_history)
        ai_brain.conversation_history = [{"role": "system", "content": "sys"}]
        tok = call_context.set_origin("voice")
        try:
            with mock.patch.object(speech, "_speech_queue", pending), \
                    mock.patch.object(speech, "_speech_enabled", True), \
                    mock.patch.object(speech, "start_speech_thread"), \
                    mock.patch.object(speech, "_stop_pygame_mixer"), \
                    mock.patch.object(speech, "_stop_active_pyttsx3"), \
                    mock.patch.object(speech, "_barge_in"), \
                    mock.patch.object(speech.sys, "platform", "test"):
                speech.speak("Hey! Starting your long greeting now. " * 10)
                first_item = pending.get_nowait()
                self.assertFalse(first_item[1].cancelled.is_set())
                commands.execute_command("Alina, stop speaking")
                self.assertTrue(first_item[1].cancelled.is_set())
                self.assertTrue(pending.empty())
                pending.task_done()

            with mock.patch.object(ai_brain, "init_history"), \
                    mock.patch.object(ai_brain, "speak", side_effect=spoken_log.append), \
                    mock.patch.object(commands, "speak", side_effect=spoken_log.append), \
                    mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": "mem"}), \
                    mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                    mock.patch.object(ai_brain, "select_tools", return_value=open_tool), \
                    mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                    mock.patch.dict(agent_loop.AVAILABLE_FUNCTIONS, {"open_app": lambda app_name="": launched.append(app_name.lower()) or f"Opened {app_name}."}), \
                    mock.patch.object(guard, "tier_of", return_value="safe"):
                outcome = commands.execute_command_detailed("Open Chrome then actually open Brave.")
        finally:
            call_context.reset_origin(tok)
            ai_brain.conversation_history = saved_hist

        self.assertTrue(outcome.should_continue)
        self.assertEqual(["brave"], launched)
        self.assertTrue(any("brave" in s.lower() for s in spoken_log))


if __name__ == "__main__":
    unittest.main()
