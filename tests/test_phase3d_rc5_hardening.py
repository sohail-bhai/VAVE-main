"""Phase 3D RC5 hardening tests: unified quote-aware segmentation,
general correction execution veto, real WAV validation, manifest status,
full speech privacy matrix, and rapid interruption safety.

Zero real audio hardware, zero outbound network calls.
"""

from __future__ import annotations

import os
import queue
import struct
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest import mock

from assistant import (
    agent_loop,
    agent_tools,
    ai_brain,
    call_context,
    command_chain,
    commands,
    guard,
    speech,
    voice_pack,
)


class UnifiedSegmentationTests(unittest.TestCase):
    """Part 2: split_chain() and split_steps() share quote-aware parsing."""

    def test_quoted_then_open_chrome_never_splits_mid_quote(self):
        text = 'Type "first then open Chrome" then save'
        self.assertEqual(['Type "first then open Chrome"', "save"], command_chain.split_chain(text))
        self.assertEqual(['Type "first then open Chrome"', "save"], agent_tools.split_steps(text))

    def test_unicode_quotes_multiline_code_escapes_and_paths(self):
        u_text = "Type \u201cfirst then second\u201d then save"
        self.assertEqual(["Type \u201cfirst then second\u201d", "save"], agent_tools.split_steps(u_text))

        ml = 'Type "def f():\n    return 1" then save'
        self.assertEqual(['Type "def f():\n    return 1"', "save"], agent_tools.split_steps(ml))

        esc = 'Type "say \\"then\\"  loud" then save'
        self.assertEqual(['Type "say \\"then\\"  loud"', "save"], agent_tools.split_steps(esc))

        path_cmd = r"Open C:\dir\a;b.txt"
        self.assertEqual([path_cmd], agent_tools.split_steps(path_cmd))

    def test_actually_use_and_instead_corrections_resolve_cleanly(self):
        resolved, discarded = command_chain.resolve_correction("Open Chrome then actually use Brave instead.")
        self.assertEqual("Brave", resolved)
        self.assertEqual(["Open Chrome"], discarded)
        self.assertEqual(["Brave"], agent_tools.split_steps("Open Chrome then actually use Brave instead."))

        resolved2, discarded2 = command_chain.resolve_correction("Search for cats, no, search for dogs.")
        self.assertEqual("search for dogs", resolved2)
        self.assertEqual(["Search for cats"], discarded2)

        resolved3, discarded3 = command_chain.resolve_correction("Rename report.pdf to old.pdf, actually rename report.pdf to final.pdf")
        dt = agent_tools.discarded_targets_for(resolved3, discarded3)
        self.assertIn("old.pdf", dt)
        self.assertNotIn("report.pdf", dt)
        self.assertNotIn("final.pdf", dt)

        resolved4, discarded4 = command_chain.resolve_correction("Open Chrome then never mind")
        self.assertEqual("", resolved4)
        self.assertEqual(["Open Chrome"], discarded4)
        self.assertEqual([], agent_tools.split_steps("Open Chrome then never mind"))


class CorrectionVetoContractTests(unittest.TestCase):
    """Part 1: discarded target proposals are deterministically vetoed."""

    def test_contradicts_discarded_across_apps_searches_files_recipients_and_workspaces(self):
        cases = [
            ("Open Chrome then actually open Brave.", "open_app", {"app_name": "chrome"}, True),
            ("Open Chrome then actually open Brave.", "open_app", {"app_name": "brave"}, False),
            ("Search for cats, no, search for dogs.", "search_google", {"query": "cats"}, True),
            ("Search for cats, no, search for dogs.", "search_google", {"query": "dogs"}, False),
            ("Rename report.pdf to old.pdf, actually rename report.pdf to final.pdf", "rename_file", {"path": "report.pdf", "new_name": "old.pdf"}, True),
            ("Rename report.pdf to old.pdf, actually rename report.pdf to final.pdf", "rename_file", {"path": "report.pdf", "new_name": "final.pdf"}, False),
            ("Send email to alice@example.com, no, send email to bob@example.com", "send_email", {"to": "alice@example.com"}, True),
            ("Send email to alice@example.com, no, send email to bob@example.com", "send_email", {"to": "bob@example.com"}, False),
            ("Switch workspace to alpha, actually use beta", "switch_workspace", {"workspace": "alpha"}, True),
            ("Switch workspace to alpha, actually use beta", "switch_workspace", {"workspace": "beta"}, False),
        ]
        for text, tool, args, expect_block in cases:
            with self.subTest(text=text, tool=tool, args=args):
                resolved, discarded = command_chain.resolve_correction(text)
                dt = agent_tools.discarded_targets_for(resolved, discarded)
                reason = agent_tools.contradicts_discarded(tool, args, dt)
                if expect_block:
                    self.assertIsNotNone(reason, f"Expected block for {tool}({args}) on {text!r}")
                else:
                    self.assertIsNone(reason, f"Unexpected block for {tool}({args}) on {text!r}: {reason}")

    def test_pure_cancellation_correction_blocks_tools_end_to_end(self):
        launched = []
        open_tool = [{
            "type": "function",
            "function": {
                "name": "open_app",
                "description": "Open app.",
                "parameters": {"type": "object", "properties": {"app_name": {"type": "string"}}, "required": ["app_name"]},
            },
        }]
        fake_brain = mock.Mock(OllamaInferenceTimeout=TimeoutError)
        fake_brain.chat_with_fallback.side_effect = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "open_app", "arguments": {"app_name": "chrome"}}},
            ]},
            {"role": "assistant", "content": "Okay, nothing was opened."},
        ]
        saved_hist = list(ai_brain.conversation_history)
        ai_brain.conversation_history = [{"role": "system", "content": "sys"}]
        tok = call_context.set_origin("voice")
        try:
            with mock.patch.object(ai_brain, "init_history"), \
                    mock.patch.object(ai_brain, "speak"), \
                    mock.patch.object(commands, "speak"), \
                    mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": "mem"}), \
                    mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                    mock.patch.object(ai_brain, "select_tools", return_value=open_tool), \
                    mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                    mock.patch.dict(agent_loop.AVAILABLE_FUNCTIONS, {"open_app": lambda app_name="": launched.append(app_name) or "ok"}), \
                    mock.patch.object(guard, "tier_of", return_value="safe"):
                commands.execute_command_detailed("Open Chrome then never mind.")
        finally:
            call_context.reset_origin(tok)
            ai_brain.conversation_history = saved_hist
        self.assertEqual([], launched)


class AudioIntegrityAndManifestStatusTests(unittest.TestCase):
    """Part 3: real WAV header/frame validation and manifest classification."""

    def _write_wav(self, path: Path, *, channels=1, sampwidth=2, rate=16000, frames=160):
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(sampwidth)
            wf.setframerate(rate)
            wf.writeframes(b"\x00" * (frames * channels * sampwidth))

    def test_validate_wav_accepts_short_quiet_pause_and_rejects_corrupt_or_truncated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "short_pause.wav"
            self._write_wav(good, frames=80)  # 5 ms quiet pause
            self.assertTrue(speech._validate_wav_file(str(good)))

            bad_header = root / "bad.wav"
            bad_header.write_bytes(b"NOT_A_WAV" * 20)
            self.assertFalse(speech._validate_wav_file(str(bad_header)))

            bad_rate = root / "rate.wav"
            self._write_wav(bad_rate, rate=1000)
            self.assertFalse(speech._validate_wav_file(str(bad_rate)))

            bad_ch = root / "ch.wav"
            self._write_wav(bad_ch, channels=3)
            self.assertFalse(speech._validate_wav_file(str(bad_ch)))

            empty_frames = root / "empty.wav"
            self._write_wav(empty_frames, frames=0)
            self.assertFalse(speech._validate_wav_file(str(empty_frames)))

            trunc = root / "trunc.wav"
            self._write_wav(trunc, frames=400)
            raw = trunc.read_bytes()
            trunc.write_bytes(raw[:100])
            self.assertFalse(speech._validate_wav_file(str(trunc)))

    def test_manifest_status_distinguishes_verified_legacy_and_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "legacy"
            legacy.mkdir()
            self.assertEqual("legacy_unverified", voice_pack.manifest_status(legacy)[0])

            bad = Path(tmp) / "bad"
            bad.mkdir()
            (bad / "manifest.json").write_text("{broken", encoding="utf-8")
            self.assertEqual("invalid", voice_pack.manifest_status(bad)[0])

            self.assertEqual("invalid", voice_pack.manifest_status(Path(tmp) / "missing")[0])

            from scripts import build_voice_pack
            valid = Path(tmp) / "valid"
            valid.mkdir()
            (valid / "a.bin").write_bytes(b"ok")
            build_voice_pack.write_manifest(valid, ["piper"])
            self.assertEqual("verified", voice_pack.manifest_status(valid)[0])


class SpeechPrivacyMatrixAndInterruptTests(unittest.TestCase):
    """Parts 6 & 7: full independent permission matrix & rapid interruptions."""

    def test_full_stt_permission_matrix(self):
        # (stt_engine, whisper_installed, online_stt_allowed, online_speech_allowed, routing_mode, expected)
        matrix = [
            ("auto", False, False, False, "auto", "unavailable"),
            ("auto", False, False, True, "auto", "unavailable"),
            ("auto", False, True, False, "auto", "google"),
            ("auto", False, True, True, "local_only", "unavailable"),
            ("auto", True, False, False, "auto", "whisper"),
            ("auto", True, False, False, "local_only", "whisper"),
            ("google", False, False, True, "auto", "unavailable"),
            ("google", False, True, False, "auto", "google"),
            ("google", True, True, True, "local_only", "unavailable"),
            ("whisper", False, True, True, "auto", "unavailable"),
            ("whisper", True, False, False, "auto", "whisper"),
        ]
        for engine, has_w, on_stt, on_tts, mode, want in matrix:
            with self.subTest(engine=engine, has_w=has_w, on_stt=on_stt, on_tts=on_tts, mode=mode):
                cfg = {
                    "online_stt_allowed": on_stt,
                    "online_speech_allowed": on_tts,
                    "cloud_routing_mode": mode,
                }
                with mock.patch.object(speech, "_stt_engine", return_value=engine), \
                        mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                        mock.patch("importlib.util.find_spec", return_value=object() if has_w else None):
                    self.assertEqual(want, speech.active_engine())

    def test_rapid_repeated_interruptions_clear_all_generations_cleanly(self):
        pending = queue.Queue()
        with mock.patch.object(speech, "_speech_queue", pending), \
                mock.patch.object(speech, "_stop_pygame_mixer"), \
                mock.patch.object(speech, "_stop_active_pyttsx3"), \
                mock.patch.object(speech, "_barge_in"), \
                mock.patch.object(speech.sys, "platform", "test"):
            for _ in range(5):
                ev = threading.Event()
                pending.put(("msg", mock.Mock(cancelled=ev), lambda _t: None))
                speech.interrupt_speech()
        self.assertTrue(pending.empty())


if __name__ == "__main__":
    unittest.main()
