"""WP-3B.3 regression tests: config integrity, DEF-20 fail-closed, toggles, NL routing, transfer."""
from __future__ import annotations

import json
import os
import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant import commands, config, guard, personality, settings_transfer, speech, system_tasks
from assistant.self_evolution import auto_implementer


class Def20FailClosedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="alina-wp3b3-def20-")
        self.root = Path(self.tmp.name)
        self.cfg_path = self.root / "config.json"
        self.local_path = self.root / "config.local.json"
        self.patches = [
            mock.patch.object(config, "CONFIG_FILE", self.cfg_path),
            mock.patch.object(config, "LOCAL_CONFIG_FILE", self.local_path),
            mock.patch.dict(os.environ, {}, clear=False),
        ]
        for p in self.patches:
            p.start()
        os.environ.pop("VAVE_DISABLE_SELF_MODIFICATION", None)
        config.reset_config_cache()

    def tearDown(self):
        config.reset_config_cache()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_env_disable_always_wins_over_config_true(self):
        self.cfg_path.write_text(json.dumps({"self_evolution_enabled": True}), encoding="utf-8")
        config.reset_config_cache()
        with mock.patch.dict(os.environ, {"VAVE_DISABLE_SELF_MODIFICATION": "1"}):
            disabled, reason = auto_implementer.self_modification_disabled()
        self.assertTrue(disabled)
        self.assertIn("VAVE_DISABLE_SELF_MODIFICATION", reason)

    def test_missing_config_fails_closed_without_creating_file(self):
        self.assertFalse(self.cfg_path.exists())
        disabled, reason = auto_implementer.self_modification_disabled()
        self.assertTrue(disabled)
        self.assertIn("missing", reason.lower())
        self.assertFalse(self.cfg_path.exists())

    def test_malformed_json_and_backup_fallback_fail_closed(self):
        self.cfg_path.write_text("{not-valid-json", encoding="utf-8")
        config._config_backup_path().write_text(
            json.dumps({"self_evolution_enabled": True}), encoding="utf-8"
        )
        config.reset_config_cache()
        disabled, _reason = auto_implementer.self_modification_disabled()
        self.assertTrue(disabled)

    def test_omitted_key_and_non_bool_values_fail_closed(self):
        for payload in (
            {"user_name": "Test"},
            {"self_evolution_enabled": "true"},
            {"self_evolution_enabled": 1},
            {"self_evolution_enabled": None},
            {"self_evolution_enabled": ["yes"]},
            {"self_evolution_enabled": False},
        ):
            with self.subTest(payload=payload):
                self.cfg_path.write_text(json.dumps(payload), encoding="utf-8")
                config.reset_config_cache()
                disabled, _reason = auto_implementer.self_modification_disabled()
                self.assertTrue(disabled)

    def test_read_exception_and_local_config_error_fail_closed(self):
        self.cfg_path.write_text(json.dumps({"self_evolution_enabled": True}), encoding="utf-8")
        config.reset_config_cache()
        with mock.patch.object(config, "get_setting", side_effect=PermissionError("denied")):
            disabled, reason = auto_implementer.self_modification_disabled()
        self.assertTrue(disabled)
        self.assertIn("PermissionError", reason)

        self.local_path.write_text("{bad-local", encoding="utf-8")
        config.reset_config_cache()
        disabled2, reason2 = auto_implementer.self_modification_disabled()
        self.assertTrue(disabled2)
        self.assertIn("local.config", reason2)

    def test_explicit_true_primary_config_allows_gate_check(self):
        self.cfg_path.write_text(json.dumps({"self_evolution_enabled": True}), encoding="utf-8")
        config.reset_config_cache()
        disabled, reason = auto_implementer.self_modification_disabled()
        self.assertFalse(disabled)
        self.assertEqual("", reason)


class VoiceSpeechRuntimeMatrixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="alina-wp3b3-voice-")
        self.root = Path(self.tmp.name)
        self.cfg_path = self.root / "config.json"
        self.local_path = self.root / "config.local.json"
        self.orig_speech_flag = speech.is_speech_enabled()
        self.patches = [
            mock.patch.object(config, "CONFIG_FILE", self.cfg_path),
            mock.patch.object(config, "LOCAL_CONFIG_FILE", self.local_path),
        ]
        for p in self.patches:
            p.start()
        self.cfg_path.write_text(
            json.dumps({"microphone_muted": False, "speech_enabled": True}), encoding="utf-8"
        )
        config.reset_config_cache()
        speech.set_speech_enabled(True)
        self.addCleanup(personality.switch, "talk normally")

    def tearDown(self):
        speech.set_speech_enabled(self.orig_speech_flag)
        config.reset_config_cache()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_all_four_runtime_combinations(self):
        for mic_muted, speech_on in ((False, True), (False, False), (True, True), (True, False)):
            with self.subTest(mic_muted=mic_muted, speech_on=speech_on):
                system_tasks.disable_voice_input() if mic_muted else system_tasks.enable_voice_input()
                system_tasks.enable_speech_output() if speech_on else system_tasks.disable_speech_output()

                self.assertEqual(mic_muted, config.get_setting("microphone_muted"))
                self.assertEqual(speech_on, config.get_setting("speech_enabled"))
                self.assertEqual(speech_on, speech.is_speech_enabled())

                # Simulate restart: reload from disk without modifying file.
                config.reset_config_cache()
                self.assertEqual(mic_muted, config.get_setting("microphone_muted"))
                self.assertEqual(speech_on, config.get_setting("speech_enabled"))

                # Verify listen() respects microphone_muted without opening hardware.
                with mock.patch.object(speech, "_get_speech_recognition_module", side_effect=AssertionError("mic opened")):
                    if mic_muted:
                        self.assertEqual("", speech.listen())

                # Verify speak() delivers text callback always, queues audio only when speech_on.
                q = queue.Queue()
                seen_text = []
                with mock.patch.object(speech, "_speech_queue", q), \
                        mock.patch.object(speech, "start_speech_thread"), \
                        mock.patch.object(speech, "_assistant_response_callback", seen_text.append):
                    speech.speak("Hello text check")
                self.assertEqual(["Hello text check"], seen_text)
                self.assertEqual(speech_on, not q.empty())

    def test_toggle_idempotency_and_persistence_failure_honesty(self):
        with mock.patch("assistant.barge_in.stop") as barge_stop, \
                mock.patch("assistant.wakeword.pause_wakeword") as pause_ww:
            first = system_tasks.disable_voice_input()
            second = system_tasks.disable_voice_input()
            self.assertIn("off", first.lower())
            self.assertIn("already off", second.lower())
            self.assertEqual(2, barge_stop.call_count)
            self.assertEqual(2, pause_ww.call_count)

        self.assertIn("unmuted", system_tasks.enable_voice_input().lower())
        self.assertIn("already enabled", system_tasks.enable_voice_input().lower())

        with mock.patch.object(speech, "interrupt_speech") as intr:
            self.assertIn("off", system_tasks.disable_speech_output().lower())
            self.assertIn("already off", system_tasks.disable_speech_output().lower())
            self.assertEqual(2, intr.call_count)
        self.assertIn("enabled", system_tasks.enable_speech_output().lower())
        self.assertIn("already enabled", system_tasks.enable_speech_output().lower())

        with mock.patch.object(config, "update_setting", side_effect=OSError("disk full")):
            # Flip from current saved states so persistence is attempted on each call.
            self.cfg_path.write_text(json.dumps({"microphone_muted": False, "speech_enabled": True}), encoding="utf-8")
            config.reset_config_cache()
            speech.set_speech_enabled(True)
            for fn in (system_tasks.disable_voice_input, system_tasks.disable_speech_output):
                msg = fn()
                self.assertIn("couldn't save", msg.lower())
                self.assertIn("unchanged", msg.lower())

            self.cfg_path.write_text(json.dumps({"microphone_muted": True, "speech_enabled": False}), encoding="utf-8")
            config.reset_config_cache()
            speech.set_speech_enabled(False)
            for fn in (system_tasks.enable_voice_input, system_tasks.enable_speech_output):
                msg = fn()
                self.assertIn("couldn't save", msg.lower())
                self.assertIn("unchanged", msg.lower())

    def test_natural_language_voice_commands_and_exclusions(self):
        from assistant import call_context, confirm
        tok = call_context.set_origin("desktop")
        self.addCleanup(call_context.reset_origin, tok)
        # Owner Decision 2 (WP-3B.3): local interactive desktop/voice requests to
        # disable speech output or microphone execute immediately without a modal.
        with mock.patch.object(confirm, "ask", return_value=True) as mock_confirm, \
                mock.patch.object(commands, "speak") as out, \
                mock.patch.object(speech, "interrupt_speech") as intr, \
                mock.patch.object(commands, "ask_ai") as ask_ai:
            commands.execute_command("Alina, stop talking.")
            intr.assert_called()
            self.assertTrue(config.get_setting("speech_enabled"))  # interrupt only!

            commands.execute_command("Stop speaking for now.")
            self.assertTrue(config.get_setting("speech_enabled"))  # temporary only!

            commands.execute_command("Mute your voice.")
            self.assertFalse(config.get_setting("speech_enabled"))
            self.assertFalse(config.get_setting("microphone_muted"))

            commands.execute_command("Turn your voice back on.")
            self.assertTrue(config.get_setting("speech_enabled"))

            commands.execute_command("Keep listening but don't speak.")
            self.assertFalse(config.get_setting("speech_enabled"))
            self.assertFalse(config.get_setting("microphone_muted"))

            commands.execute_command("Speak normally again.")
            self.assertIn("still off", out.call_args[0][0].lower())

            commands.execute_command("Reply in text only.")
            self.assertFalse(config.get_setting("speech_enabled"))

            commands.execute_command("Disable your microphone.")
            self.assertTrue(config.get_setting("microphone_muted"))

            commands.execute_command("Enable voice input.")
            self.assertFalse(config.get_setting("microphone_muted"))

            commands.execute_command("Enable speech output.")
            self.assertTrue(config.get_setting("speech_enabled"))

            commands.execute_command("Disable voice input and speech output.")
            self.assertTrue(config.get_setting("microphone_muted"))
            self.assertFalse(config.get_setting("speech_enabled"))

            mock_confirm.reset_mock()
            commands.execute_command("Don't change anything. Tell me the current settings.")
            self.assertTrue(config.get_setting("microphone_muted"))
            self.assertFalse(config.get_setting("speech_enabled"))
            self.assertIn("off", out.call_args[0][0].lower())
            mock_confirm.assert_not_called()

            # Negations and explanations must NOT mutate settings or prompt.
            ask_ai.reset_mock()
            for non_cmd in (
                "Don't turn off the microphone.",
                "How do I disable voice input?",
                "Explain what happens when I mute you.",
            ):
                commands.execute_command(non_cmd)
                self.assertTrue(config.get_setting("microphone_muted"))
                self.assertFalse(config.get_setting("speech_enabled"))
            mock_confirm.assert_not_called()
            self.assertEqual(3, ask_ai.call_count)


class GuardConfigAndTransferHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="alina-wp3b3-cfg-")
        self.root = Path(self.tmp.name)
        self.cfg_path = self.root / "config.json"
        self.local_path = self.root / "config.local.json"
        self.patches = [
            mock.patch.object(config, "CONFIG_FILE", self.cfg_path),
            mock.patch.object(config, "LOCAL_CONFIG_FILE", self.local_path),
        ]
        for p in self.patches:
            p.start()
        self.cfg_path.write_text(json.dumps({"voice_rate": 170, "speech_enabled": True}), encoding="utf-8")
        config.reset_config_cache()

    def tearDown(self):
        config.reset_config_cache()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_guard_blocks_protected_update_setting_keys(self):
        for key in (
            "self_evolution_enabled",
            "cloud_brain_enabled",
            "cloud_zero_cost_only",
            "cloud_background_allowed",
            "cloud_allow_private_to_trial_providers",
            "api_require_auth",
            "api_trust_localhost",
            "api_host",
            "vave_server_token",
            "microphone_muted",
            "online_speech_allowed",
            "require_wake_phrase",
            "safety.voice.allow_destructive",
            "overwatch.rules",
        ):
            with self.subTest(key=key):
                self.assertTrue(guard.hard_denial_reason("update_setting", {"key": key, "value": True}))
        self.assertEqual("", guard.hard_denial_reason("update_setting", {"key": "voice_rate", "value": 180}))

    def test_update_setting_rejects_python_equal_wrong_type(self):
        with self.assertRaises(ValueError):
            config.update_setting("speech_enabled", 1)
        with self.assertRaises(ValueError):
            config.update_setting("voice_rate", 170.0)

    def test_concurrent_setting_updates_preserve_both_keys(self):
        errors = []

        def worker(k, v):
            try:
                config.update_setting(k, v)
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=worker, args=("voice_rate", 195))
        t2 = threading.Thread(target=worker, args=("follow_up_seconds", 12))
        t1.start(); t2.start()
        t1.join(); t2.join()
        self.assertEqual([], errors)
        config.reset_config_cache()
        self.assertEqual(195, config.get_setting("voice_rate"))
        self.assertEqual(12, config.get_setting("follow_up_seconds"))

    def test_settings_transfer_blocks_authority_keys_and_is_atomic(self):
        bundle = settings_transfer.export_non_secret_settings()
        for key in (
            "self_evolution_enabled",
            "cloud_brain_enabled",
            "cloud_zero_cost_only",
            "cloud_background_allowed",
            "api_require_auth",
            "online_speech_allowed",
            "microphone_muted",
        ):
            self.assertNotIn(key, bundle["settings"])

        ok, errs = settings_transfer.validate_settings_bundle({
            "version": 1,
            "settings": {"self_evolution_enabled": True, "cloud_brain_enabled": True},
        })
        self.assertFalse(ok)
        self.assertTrue(any("self_evolution_enabled" in e for e in errs))
        self.assertTrue(any("cloud_brain_enabled" in e for e in errs))

        # Mid-import failure leaves original config unchanged.
        before = self.cfg_path.read_text(encoding="utf-8")
        with mock.patch.object(config, "save_config", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                settings_transfer.import_non_secret_settings(
                    {"version": 1, "settings": {"voice_rate": 210, "follow_up_seconds": 15}},
                    backup=False,
                )
        self.assertEqual(before, self.cfg_path.read_text(encoding="utf-8"))

        # Valid import succeeds atomically and accepts legacy app="VAVE" bundles.
        res = settings_transfer.import_non_secret_settings(
            {"version": 1, "app": "VAVE", "settings": {"voice_rate": 210, "follow_up_seconds": 15}},
            backup=True,
        )
        self.assertEqual(["follow_up_seconds", "voice_rate"], res["applied"])
        config.reset_config_cache()
        self.assertEqual(210, config.get_setting("voice_rate"))
        self.assertEqual(15, config.get_setting("follow_up_seconds"))


if __name__ == "__main__":
    unittest.main()
