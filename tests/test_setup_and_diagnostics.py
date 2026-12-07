"""Tests for the redacted diagnostics export and the setup wizard logic."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.support import VaveTestCase


class DiagnosticsTests(VaveTestCase):
    def _config(self, tmp, **extra):
        config = {"user_name": "Sohail", "llm_model": "qwen2.5:3b",
                  "telegram_chat_id": "12345"}
        config.update(extra)
        path = tmp / "config.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    def test_secret_keys_are_dropped_not_redacted(self):
        from assistant import diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            path = self._config(Path(tmp),
                                cloud_api_keys={"groq": "gsk_secret"},
                                telegram_bot_token="t0k3n")
            out = diagnostics.redacted_config(path)
        self.assertEqual("<dropped>", out["cloud_api_keys"])
        self.assertEqual("<dropped>", out["telegram_bot_token"])
        self.assertNotIn("gsk_secret", json.dumps(out))
        self.assertNotIn("t0k3n", json.dumps(out))

    def test_secretish_names_are_redacted(self):
        from assistant import diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            path = self._config(Path(tmp), api_password="hunter2")
            out = diagnostics.redacted_config(path)
        self.assertNotIn("hunter2", json.dumps(out))

    def test_plain_settings_survive(self):
        from assistant import diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            path = self._config(Path(tmp))
            out = diagnostics.redacted_config(path)
        self.assertEqual("Sohail", out["user_name"])

    def test_bundle_contains_all_parts(self):
        from assistant import diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._config(root)
            (root / "logs").mkdir()
            (root / "logs" / "vave.log").write_text(
                "\n".join(f"line {i}" for i in range(300)), encoding="utf-8")
            dest = root / "bundle.zip"
            with mock.patch.object(diagnostics, "doctor_report",
                                   return_value='[]'):
                with mock.patch.object(diagnostics, "last_journal_entries",
                                       return_value="[]"):
                    out = diagnostics.build_bundle(destination=dest,
                                                   project_root=root)
            self.assertEqual(dest, out)
            with __import__("zipfile").ZipFile(dest) as zf:
                names = set(zf.namelist())
            self.assertIn("versions.txt", names)
            self.assertIn("doctor.json", names)
            self.assertIn("config.redacted.json", names)
            self.assertIn("log-tail.txt", names)
            self.assertIn("journal-tail.json", names)

    def test_log_tail_is_bounded(self):
        from assistant import diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "vave.log"
            log.write_text("\n".join(f"line {i}" for i in range(500)))
            tail = diagnostics.last_log_lines(log)
            self.assertEqual(200, len(tail.strip().splitlines()))
            self.assertIn("line 499", tail)
            self.assertNotIn("line 0\n", tail)

    def test_corrupt_config_reported_not_raised(self):
        from assistant import diagnostics
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{not json", encoding="utf-8")
            out = diagnostics.redacted_config(path)
        self.assertIn("error", out)


class WizardLogicTests(VaveTestCase):
    def test_needs_setup_false_when_marked(self):
        from assistant import config
        from gui import wizard
        config.update_setting("setup_complete", True)
        self.assertFalse(wizard.needs_setup())
        config.update_setting("setup_complete", False)
        self.assertTrue(wizard.needs_setup())

    def test_check_brain_reports_missing_model(self):
        from gui import wizard
        with mock.patch("gui.wizard.urllib.request.urlopen",
                        side_effect=OSError("refused")):
            result = wizard.check_brain()
        self.assertFalse(result["ok"])
        self.assertIn("not reachable", result["detail"])

    def test_check_brain_detects_pulled_model(self):
        from gui import wizard
        payload = json.dumps({"models": [{"name": "qwen2.5:3b"}]}).encode()
        response = mock.Mock()
        response.__enter__ = mock.Mock(return_value=mock.Mock(
            read=lambda: payload))
        response.__exit__ = mock.Mock(return_value=False)
        with mock.patch("gui.wizard.urllib.request.urlopen",
                        return_value=response):
            result = wizard.check_brain()
        self.assertTrue(result["ok"])

    def test_choose_speech_persists_engine(self):
        from assistant import config
        from gui import wizard
        wizard.choose_speech("google")
        self.assertEqual("google", config.get_setting("stt_engine"))
        wizard.choose_speech("local")
        self.assertEqual("auto", config.get_setting("stt_engine"))

    def test_install_local_speech_reports_failure(self):
        from gui import wizard
        progress = []
        with mock.patch("subprocess.Popen", side_effect=OSError("no pip")):
            ok = wizard.install_local_speech(progress=progress.append)
        self.assertFalse(ok)
        self.assertTrue(any("Install failed" in p for p in progress))

    def test_live_test_handles_model_failure(self):
        from gui import wizard
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        side_effect=OSError("connection refused")):
            result = wizard.run_live_test("Reply with: ready")
        self.assertFalse(result["ok"])
        self.assertIn("failed", result["detail"])

    def test_live_test_reads_the_model_message_without_offering_tools(self):
        from gui import wizard
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"role": "assistant", "content": " ready "}) as query:
            result = wizard.run_live_test("Reply with: ready", timeout=10)
        self.assertEqual({"ok": True, "detail": "ready"}, result)
        query.assert_called_once_with([{"role": "user", "content": "Reply with: ready"}],
                                      model="qwen2.5:3b", tools=False, timeout=10)

    def test_live_test_rejects_a_message_without_text(self):
        from gui import wizard
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"role": "assistant", "content": " "}):
            result = wizard.run_live_test("Reply with: ready")
        self.assertEqual({"ok": False, "detail": "The model returned nothing."}, result)

    def test_check_brain_marks_reachable_but_unpulled(self):
        # The pull button only makes sense when Ollama runs but the model
        # is missing; "not reachable" needs "start Ollama", not a pull.
        from gui import wizard
        payload = json.dumps({"models": [{"name": "other:1b"}]}).encode()
        response = mock.Mock()
        response.__enter__ = mock.Mock(return_value=mock.Mock(
            read=lambda: payload))
        response.__exit__ = mock.Mock(return_value=False)
        with mock.patch("gui.wizard.urllib.request.urlopen",
                        return_value=response):
            result = wizard.check_brain()
        self.assertFalse(result["ok"])
        self.assertTrue(result["reachable"])

    def test_check_microphone_passes_what_was_heard(self):
        from gui import wizard
        with mock.patch("assistant.speech.listen",
                        return_value="  hello there "):
            result = wizard.check_microphone()
        self.assertTrue(result["ok"])
        self.assertEqual("hello there", result["heard"])
        self.assertIn("hello there", result["detail"])

    def test_check_microphone_reports_silence_honestly(self):
        # Silence must never be reported as a tick: an honest "did not
        # hear" is the whole point of the microphone step.
        from gui import wizard
        with mock.patch("assistant.speech.listen", return_value=""):
            result = wizard.check_microphone()
        self.assertFalse(result["ok"])
        self.assertIn("Did not hear", result["detail"])

    def test_cloud_choices_skip_custom_endpoint(self):
        from gui import wizard
        names = [row["provider"] for row in wizard.cloud_choices()]
        self.assertIn("groq", names)
        self.assertNotIn("custom", names)

    def test_save_cloud_key_needs_a_key(self):
        from gui import wizard
        ok, message = wizard.save_cloud_key("groq", "   ")
        self.assertFalse(ok)
        self.assertIn("Paste a key", message)

    def test_save_cloud_key_refuses_a_duplicate(self):
        from gui import wizard
        with mock.patch("assistant.cloud_brain.duplicate_of",
                        return_value="gemini"):
            ok, message = wizard.save_cloud_key("groq", "gsk_1234567890")
        self.assertFalse(ok)
        self.assertIn("gemini", message)

    def test_save_cloud_key_stores_and_says_it_is_off(self):
        from gui import wizard
        with mock.patch("assistant.cloud_brain.duplicate_of",
                        return_value=""), \
                mock.patch("assistant.cloud_brain.set_key",
                           return_value=True) as set_key:
            ok, message = wizard.save_cloud_key("groq", "gsk_1234567890")
        self.assertTrue(ok)
        set_key.assert_called_once_with("groq", "gsk_1234567890")
        self.assertIn("switched on", message)

    def test_check_cloud_key_reports_the_provider_answer(self):
        from gui import wizard
        with mock.patch("assistant.cloud_brain.test_provider",
                        return_value={"ok": True,
                                      "detail": "Groq answered: ready"}):
            ok, message = wizard.check_cloud_key("groq")
        self.assertTrue(ok)
        self.assertEqual("Groq answered: ready", message)

    def test_check_microphone_reports_mic_errors(self):
        from gui import wizard
        with mock.patch("assistant.speech.listen",
                        side_effect=OSError("no default input")):
            result = wizard.check_microphone()
        self.assertFalse(result["ok"])
        self.assertIn("Microphone error", result["detail"])


if __name__ == "__main__":
    unittest.main()
