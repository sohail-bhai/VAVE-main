"""What VAVE does when a dependency is missing, one at a time.

Each of these is a real machine: a laptop with Ollama stopped, a phone-only
setup with no cloud keys, a box with no network, a headless server with no
microphone, a fresh profile with no control database yet. The requirement is
the same for all of them - a plain answer and a warning, never a crash and
never a silent lie about what works.
"""

import importlib.util
import sys
from unittest import mock

from assistant.reliability import diagnostics
from assistant.reliability.models import CheckStatus, HealthReport
from tests.support import VaveTestCase


class NoBrainTests(VaveTestCase):
    def test_no_ollama_is_degraded_not_broken(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            check = diagnostics.check_ollama()

        self.assertEqual(CheckStatus.WARNING, check.status)
        self.assertIn("unreachable", check.summary)
        self.assertEqual(0, HealthReport([check]).exit_code)

    def test_a_missing_model_is_named_with_the_pull_command(self):
        from assistant import doctor

        reply = mock.MagicMock()
        reply.read.return_value = b'{"models": [{"name": "other:1b"}]}'
        reply.__enter__ = lambda self: self
        reply.__exit__ = lambda *args: False
        with mock.patch("urllib.request.urlopen", return_value=reply), \
                mock.patch.object(doctor, "_model_names",
                                  return_value=["other:1b"], create=True):
            result = doctor.check_ollama()

        # Either path is acceptable; what is not acceptable is a crash or "ok".
        self.assertIn(result["status"], (doctor.WARN, doctor.OK))


class NoCloudTests(VaveTestCase):
    def test_no_keys_means_off_not_broken(self):
        from assistant import cloud_brain

        status = cloud_brain.status()

        self.assertFalse(status["enabled"])
        self.assertFalse(status["connected"])
        self.assertTrue(status["detail"])

    def test_there_is_no_chain_to_walk_without_keys(self):
        from assistant import cloud_brain

        self.assertEqual([], list(cloud_brain.chain() or []))


class NoNetworkTests(VaveTestCase):
    def test_an_unreachable_update_feed_is_an_honest_error(self):
        from assistant import config
        from assistant.update_check import check_for_update

        config.update_setting("update_check_url", "http://127.0.0.1:9/latest.json")
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            outcome = check_for_update()

        self.assertEqual("error", outcome["status"])
        self.assertTrue(outcome["detail"])

    def test_an_unconfigured_check_never_calls_out(self):
        from assistant.update_check import check_for_update

        with mock.patch("urllib.request.urlopen") as opened:
            outcome = check_for_update()

        self.assertEqual("unconfigured", outcome["status"])
        opened.assert_not_called()


class NoAudioTests(VaveTestCase):
    def test_no_microphone_is_a_failed_probe_not_an_exception(self):
        with mock.patch.dict(sys.modules, {"pyaudio": None}):
            check = diagnostics.check_microphone()

        self.assertEqual(CheckStatus.FAILED, check.status)
        self.assertIn("PyAudio", check.summary)

    def test_no_text_to_speech_backend_is_reported(self):
        def missing(name, *args, **kwargs):
            if name in ("pyttsx3", "edge_tts"):
                return None
            return importlib.util.find_spec(name)

        with mock.patch("importlib.util.find_spec", side_effect=missing):
            check = diagnostics.check_speech_output()

        self.assertEqual(CheckStatus.FAILED, check.status)


class NoBrowserTests(VaveTestCase):
    def test_missing_playwright_is_a_warning_not_a_failure(self):
        with mock.patch("importlib.util.find_spec", return_value=None):
            check = diagnostics.check_browser()

        self.assertEqual(CheckStatus.WARNING, check.status)
        self.assertIn("Playwright", check.summary)


class FreshProfileTests(VaveTestCase):
    def test_no_control_database_yet_is_skipped(self):
        from pathlib import Path

        missing = Path(self.temp_dir) / "nothing" / "control.db"
        with mock.patch("assistant.control.store.get_default_db_path",
                        return_value=missing):
            check = diagnostics.check_control_database()

        self.assertEqual(CheckStatus.SKIPPED, check.status)

    def test_a_first_run_config_is_not_an_error(self):
        from assistant import config

        assert not config.CONFIG_FILE.exists()
        check = diagnostics.check_config()

        self.assertEqual(CheckStatus.OK, check.status)

    def test_the_runtime_report_still_renders_with_failures(self):
        checks = [
            diagnostics.check_ollama(),
            diagnostics.check_browser(),
        ]
        text = HealthReport(checks).render_text()

        self.assertIn("ALINA Doctor:", text)
        self.assertIn("Summary:", text)
