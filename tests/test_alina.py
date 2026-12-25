"""Offline identity and behaviour contracts, with no model, mic or desktop."""
import unittest
from unittest.mock import patch

from assistant import brain_prompts, identity, personality, commands, config
from assistant.tool_registry import select_tools


class AlinaTests(unittest.TestCase):
    def setUp(self):
        self.settings = patch.object(config, "load_config", return_value={}).start()
        self.addCleanup(patch.stopall)
        self.addCleanup(personality.switch, "talk normally")

    def test_migration(self):
        for raw in ("Vave", "JARVIS", "Alina", "ALINA", "Nova"):
            profile = {"assistant_name": raw}
            self.settings.return_value = profile
            self.assertEqual(config.get_setting("assistant_name"), "Nova" if raw == "Nova" else "Alina")
            self.assertEqual(profile["assistant_name"], raw)

    def test_prompts(self):
        for tools in ([], ["list_windows"], None):
            prompt = brain_prompts.get_system_prompt_for_tools(tools)
            self.assertIn("ALINA", prompt)
            self.assertNotRegex(prompt, r"(?i)vave|jarvis|sohail")

    def test_address(self):
        for prefix in (*identity.WAKE_PHRASES, "Hey Vave", "Jarvis"):
            self.assertEqual(identity.addressed_request(prefix + ", time"), "time")
        for other in ("call Alina", "alinah time", "hey alien"):
            self.assertEqual(identity.addressed_request(other), other)

    def test_authority(self):
        for text in ("How do I delete this file?", "Don't delete this file.",
                     "Imagine deleting this file.", "Hey Alina"):
            self.assertEqual(select_tools(text), [], text)
        self.assertTrue(select_tools("Delete this file."))
        self.assertTrue(select_tools("Hi Alina, open Notepad"))

    def test_local_modes(self):
        with patch.object(commands, "speak") as output:
            for text, want in [("Alina, let's focus.", "focus"), ("Teach me this", "mentor"),
                               ("Be brutally honest", "engineer"), ("Be professional", "professional"),
                               ("Talk normally", "friend")]:
                commands.execute_command(text)
                self.assertEqual(personality.preferences()[0], want)
                self.assertTrue(output.called)
            commands.execute_command("Stop joking for a while.")
            self.assertIn("no jokes", personality.guidance("chat with me"))
            with patch.object(personality.paths, "data_dir", return_value="another"):
                self.assertIn("wit", personality.guidance("chat with me"))
            with patch.object(personality.time, "monotonic", return_value=1e12):
                self.assertIn("wit", personality.guidance("chat with me"))

    def test_tone(self):
        for text in ("security incident", "urgent", "I'm frustrated", "formal email",
                     "teach me recursion", "debug this", "keep it short"):
            self.assertIn("no jokes", personality.guidance(text))
        for rule in ("reasons", "uncertainty", "memories", "experiences", "results"):
            self.assertIn(rule, personality.guidance("what do you think?"))

    def test_wake_gate(self):
        for text in ("Hey, Elena.", "Hey Alina, time", "Alina", "Hey Vave"):
            self.assertTrue(identity.voice_request(text, True, False))
        for text in ("Hello Lena", "Selena", "Elena", "tell Alina to wait"):
            self.assertFalse(identity.voice_request(text, True, False))
            self.assertEqual(identity.voice_request(text, True, True), text)

    def test_summary(self):
        from assistant import speech, speech_text
        self.assertNotIn("sensitive", speech.safe_text("api_key=sensitive"))
        spoken = speech_text.spoken("ALINA **API** https://example.com/private 12GB main.py 2026-12-23")
        self.assertNotIn("private", spoken)
        for phrase in ("Alina", "A P I", "12 gigabytes", "main dot py", "December"):
            self.assertIn(phrase, spoken)
        self.assertLess(len(speech_text.spoken("word " * 800)), 480)

    def test_cancel_in_flight(self):
        import queue
        from assistant import speech
        pending = queue.Queue()
        with patch.object(speech, "_speech_queue", pending), patch.object(speech, "_speech_enabled", True), \
                patch.object(speech, "start_speech_thread"), patch.object(speech, "_stop_pygame_mixer"), \
                patch.object(speech, "_stop_active_pyttsx3"), patch.object(speech, "_barge_in"), \
                patch.object(speech.sys, "platform", "test"):
            speech.speak("First reply. " * 30)
            _, start, _ = pending.get_nowait()
            self.assertFalse(start.cancelled.is_set())
            self.assertFalse(pending.empty())
            commands.execute_command("Alina, stop speaking")
            self.assertTrue(start.cancelled.is_set())
            self.assertTrue(pending.empty())
            pending.task_done()

    def test_offline_fallback(self):
        from assistant import speech, local_voice
        with patch.object(local_voice, "synthesize", side_effect=OSError), \
                patch.object(speech, "_get_piper_voice") as piper:
            self.assertFalse(speech._offline_wav("Hi", "unused", "kokoro"))
            self.assertEqual(speech.voice_status(), "System voice")
            piper.assert_not_called()

    def test_preview(self):
        from assistant import local_voice
        from scripts.preview_alina import SAMPLES
        self.assertEqual(len(SAMPLES), 5)
        self.assertGreaterEqual(len(set(local_voice.VOICES)), 3)
        with self.assertRaises(ValueError):
            local_voice.synthesize("text", "unused", "unsupported")

    def test_owner_speech_permission(self):
        from assistant import guard, settings_transfer
        self.assertTrue(guard.hard_denial_reason("update_setting", {
            "key": "online_speech_allowed", "value": True}))
        self.assertTrue(settings_transfer.is_secret_key("online_speech_allowed"))

    def test_exclude_assistant_windows(self):
        for name in ("VAVE", "Alina — Your AI"):
            self.assertTrue(identity.assistant_window(name))
        self.assertFalse(identity.assistant_window("New document"))

    def test_short_greeting(self):
        self.assertLess(len(personality.guidance("Hi!")), 60)

    def test_explicit_voice_controls_use_guard(self):
        from assistant import system_tasks
        with patch.object(commands.guard, "call", return_value="handled") as call, \
                patch.object(commands, "speak") as say, patch.object(commands, "ask_ai") as model:
            for text, tool in [("mute microphone", "disable_voice_input"),
                               ("unmute microphone", "enable_voice_input"),
                               ("disable speech output", "disable_speech_output"),
                               ("enable speech output", "enable_speech_output")]:
                commands.execute_command(text)
                call.assert_called_with(getattr(system_tasks, tool), tool)
                say.assert_called_with("handled")
            model.assert_not_called()

    def test_muting_blocks_capture_and_unmute_is_passive(self):
        from assistant import system_tasks, speech
        with patch("assistant.config.update_setting", side_effect=self.settings.return_value.__setitem__), \
                patch("assistant.wakeword.pause_wakeword") as pause, \
                patch("assistant.wakeword.ensure_started") as start, \
                patch("assistant.barge_in.stop"), patch.object(speech, "_get_recognizer") as mic:
            system_tasks.disable_voice_input()
            self.assertEqual(speech.listen(), "")
            mic.assert_not_called()
            pause.assert_called_once()
            system_tasks.enable_voice_input()
            self.assertFalse(config.get_setting("microphone_muted"))
            start.assert_not_called()

    def test_speech_output_controls(self):
        from assistant import system_tasks, speech
        with patch("assistant.config.update_setting"), patch.object(speech, "set_speech_enabled") as set_enabled, \
                patch.object(speech, "interrupt_speech") as interrupt:
            system_tasks.disable_speech_output()
            set_enabled.assert_called_once_with(False)
            interrupt.assert_called_once()
            system_tasks.enable_speech_output()
            set_enabled.assert_called_with(True)

    def test_desktop_reply_does_not_inherit_remote_preferences(self):
        from assistant import call_context
        with patch.object(call_context, "get_origin", return_value="mobile"):
            self.assertIsNone(personality.switch("go quiet"))
            self.assertEqual(personality.preferences(), ("friend", False))

    def test_hypothetical_chain_stays_whole(self):
        with patch.object(commands, "ask_ai") as ask, patch.object(commands.guard, "call") as call:
            commands.execute_command("Alina, imagine deleting a file then mute microphone")
            utterance = ask.call_args.args[0]
            self.assertIn("then", utterance)
            self.assertFalse(select_tools(utterance))
            call.assert_not_called()

    def test_worker_drops_cancelled_generation_before_device_access(self):
        import queue
        import threading
        from assistant import speech

        pending = queue.Queue()
        stopped = threading.Event()
        finished = []
        generation = threading.Event()

        def started(text):
            self.fail("cancelled response reached the speaker")

        def synthesize(text, path, choice):
            generation.set()
            stopped.set()
            return True

        started.cancelled = generation
        pending.put(("Synthetic reply", started, finished.append))
        with patch.object(speech, "_offline_wav", side_effect=synthesize), \
                patch.object(speech, "_quit_pygame_mixer"), \
                patch.object(speech, "get_setting", return_value="kokoro"), \
                patch.object(speech, "_get_edge_breaker") as breaker, \
                patch.object(speech, "extract_wav_envelope") as envelope:
            speech._audio_worker(pending, stopped)
            breaker.return_value.allow.assert_not_called()
            envelope.assert_not_called()
        self.assertEqual(finished, ["Synthetic reply"])
        self.assertEqual(pending.unfinished_tasks, 0)
