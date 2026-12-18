"""Tests for the read-only `vave doctor` checks."""

import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import doctor


class DoctorBasicsTests(unittest.TestCase):
    def test_every_check_returns_a_complete_result(self):
        results = doctor.run_checks()
        self.assertTrue(results)
        for item in results:
            self.assertIn("name", item)
            self.assertIn(item["status"], (doctor.OK, doctor.WARN, doctor.FAIL))
            self.assertIsInstance(item["detail"], str)

    def test_python_check_passes_on_a_supported_interpreter(self):
        result = doctor.check_python()
        self.assertEqual(doctor.OK, result["status"])

    def test_a_crashing_check_becomes_a_failure_not_an_exception(self):
        def explode():
            raise RuntimeError("boom")

        with mock.patch.object(doctor, "CHECKS", [explode]):
            results = doctor.run_checks(include_packages=False)

        self.assertEqual(doctor.FAIL, results[0]["status"])
        self.assertIn("boom", results[0]["detail"])

    def test_summary_counts_each_status(self):
        counts = doctor.summarize([
            {"status": doctor.OK}, {"status": doctor.OK},
            {"status": doctor.WARN}, {"status": doctor.FAIL},
        ])
        self.assertEqual(2, counts[doctor.OK])
        self.assertEqual(1, counts[doctor.WARN])
        self.assertEqual(1, counts[doctor.FAIL])

    def test_report_mentions_fixes_only_for_problems(self):
        report = doctor.format_report([
            {"name": "Good", "status": doctor.OK, "detail": "fine", "fix": ""},
            {"name": "Bad", "status": doctor.WARN, "detail": "missing",
             "fix": "install it"},
        ])
        self.assertIn("[ok]    Good: fine", report)
        self.assertIn("fix: install it", report)
        self.assertEqual(1, report.count("fix:"))


class ConfigCheckTests(unittest.TestCase):
    def test_valid_config_passes(self):
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir, "config.json")
            path.write_text('{"a": 1}', encoding="utf-8")
            result = doctor.check_config(path)
        self.assertEqual(doctor.OK, result["status"])

    def test_broken_json_fails_with_a_fix_hint(self):
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir, "config.json")
            path.write_text("{not json", encoding="utf-8")
            result = doctor.check_config(path)
        self.assertEqual(doctor.FAIL, result["status"])
        self.assertTrue(result["fix"])


class PathCheckTests(unittest.TestCase):
    def test_the_default_config_comes_from_the_project_not_the_cwd(self):
        result = doctor.check_config()
        self.assertEqual(doctor.OK, result["status"])
        self.assertTrue((doctor.PROJECT_ROOT / "config.json").exists())

    def test_a_missing_data_folder_is_reported_not_created(self):
        with tempfile.TemporaryDirectory() as tempdir:
            missing = Path(tempdir) / "not-created-yet"
            with mock.patch("assistant.paths.data_dir",
                            return_value=missing):
                result = doctor.check_data_dir()
        self.assertEqual(doctor.OK, result["status"])
        self.assertFalse(missing.exists(), "a checkup must not create folders")


class OllamaCheckTests(unittest.TestCase):
    def _fake_urlopen(self, models):
        response = mock.MagicMock()
        response.read.return_value = json.dumps(
            {"models": [{"name": name} for name in models]}).encode("utf-8")
        response.__enter__ = lambda self_: response
        response.__exit__ = lambda *args: False
        return mock.Mock(return_value=response)

    def test_unreachable_server_is_a_warning_with_a_fix(self):
        from urllib.error import URLError

        with mock.patch("urllib.request.urlopen", side_effect=URLError("down")):
            result = doctor.check_ollama()
        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("ollama serve", result["fix"])

    def test_missing_model_is_a_warning_naming_the_pull_command(self):
        with mock.patch("urllib.request.urlopen", self._fake_urlopen(["other:1b"])), \
                mock.patch("assistant.config.get_setting",
                           side_effect=lambda key, default=None:
                           "qwen2.5:3b" if key == "llm_model" else default):
            result = doctor.check_ollama()
        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("ollama pull qwen2.5:3b", result["fix"])

    def test_pulled_model_passes(self):
        with mock.patch("urllib.request.urlopen", self._fake_urlopen(["qwen2.5:3b"])), \
                mock.patch("assistant.config.get_setting",
                           side_effect=lambda key, default=None:
                           "qwen2.5:3b" if key == "llm_model" else default):
            result = doctor.check_ollama()
        self.assertEqual(doctor.OK, result["status"])


class PortCheckTests(unittest.TestCase):
    def test_a_closed_port_reads_as_free(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        result = doctor.check_phone_port(port=port)
        self.assertEqual(doctor.OK, result["status"])
        self.assertIn("free", result["detail"])

    def test_a_listening_port_is_reported_as_in_use(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        try:
            result = doctor.check_phone_port(port=port)
        finally:
            listener.close()
        self.assertEqual(doctor.OK, result["status"])
        self.assertIn("in use", result["detail"])


class ControlDbCheckTests(unittest.TestCase):
    def test_missing_database_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as tempdir:
            with mock.patch("assistant.control.store.get_default_db_path",
                            return_value=Path(tempdir, "control.db")):
                result = doctor.check_control_db()
        self.assertEqual(doctor.OK, result["status"])

    def test_a_corrupt_database_is_reported(self):
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir, "control.db")
            path.write_bytes(b"this is not sqlite" * 40)
            with mock.patch("assistant.control.store.get_default_db_path",
                            return_value=path):
                result = doctor.check_control_db()
        self.assertIn(result["status"], (doctor.WARN, doctor.FAIL))
        self.assertTrue(result["detail"])


if __name__ == "__main__":
    unittest.main()


class EvalGateTests(unittest.TestCase):
    """The release gate: 80% or the doctor says warn (docs/release.md)."""

    @staticmethod
    def _summary(rate):
        return {"ran_at": "2026-11-24T18:00:00", "model": "qwen2.5:3b",
                "total": 33, "passed": round(rate * 33), "pass_rate": rate}

    def test_below_80_percent_warns_with_the_gate_hint(self):
        from assistant import doctor
        with mock.patch("assistant.usefulness_eval.latest_summary",
                        return_value=self._summary(0.79)):
            result = doctor.check_usefulness()
        self.assertEqual("warn", result["status"])
        self.assertIn("80%", result["fix"])

    def test_at_80_percent_passes_without_a_fix_hint(self):
        from assistant import doctor
        with mock.patch("assistant.usefulness_eval.latest_summary",
                        return_value=self._summary(0.97)):
            result = doctor.check_usefulness()
        self.assertEqual("ok", result["status"])
        self.assertEqual("", result["fix"])

    def test_never_run_stays_optional(self):
        from assistant import doctor
        with mock.patch("assistant.usefulness_eval.latest_summary",
                        return_value={}):
            result = doctor.check_usefulness()
        self.assertEqual("ok", result["status"])


class RoutingAbTests(unittest.TestCase):
    """The routing table carries the A/B pass rates next to it (R3.5)."""

    def test_routing_check_names_ab_winner_and_live_rate(self):
        from assistant import doctor
        with mock.patch("assistant.model_selection._tier_models",
                        return_value=("qwen2.5:3b", "qwen3:4b", "qwen3:4b")), \
             mock.patch("assistant.model_selection.get_setting",
                        return_value=True), \
             mock.patch("assistant.usefulness_eval.latest_ab_summary",
                        return_value={"winner": "qwen3:4b",
                                      "runs": {"qwen2.5:3b": {"pass_rate": 0.9},
                                               "qwen3:4b": {"pass_rate": 0.97}}}), \
             mock.patch("assistant.usefulness_eval.latest_summary",
                        return_value={"passed": 32, "total": 33,
                                      "pass_rate": 0.97}):
            result = doctor.check_model_routing()
        self.assertEqual("ok", result["status"])
        self.assertIn("A/B: qwen2.5:3b=90%, qwen3:4b=97% (winner qwen3:4b)",
                      result["detail"])
        self.assertIn("latest eval 32/33 (97%)", result["detail"])

    def test_ab_compare_ranks_and_persists(self):
        import json as json_mod
        from assistant import usefulness_eval
        with tempfile.TemporaryDirectory() as tmp:
            usefulness_eval.RESULTS_PATH = Path(tmp) / "usefulness_eval.json"
            self.addCleanup(setattr, usefulness_eval, "RESULTS_PATH", None)
            calls = []

            def fake_run_eval(model=None, limit=None):
                calls.append(model)
                return {"pass_rate": 0.5 if model == "a" else 0.9,
                        "passed": 5, "total": 10, "reply_shape_passes": 10,
                        "by_class": {}}

            with mock.patch.object(usefulness_eval, "run_eval",
                                   side_effect=fake_run_eval):
                result = usefulness_eval.compare_models(["a", "b"])
                saved = json_mod.loads(
                    usefulness_eval._results_path()
                    .with_name("eval_ab.json").read_text(encoding="utf-8"))
        self.assertEqual(["b", "a"], result["ranking"])
        self.assertEqual("b", result["winner"])
        self.assertEqual("b", saved["winner"])


class UpdateCheckTests(unittest.TestCase):
    """Read-only, off by default, honest in every state."""

    def test_unconfigured_is_ok_and_says_so(self):
        from assistant import update_check
        with mock.patch("assistant.config.get_setting", return_value=""):
            result = update_check.check_for_update()
        self.assertEqual("unconfigured", result["status"])
        self.assertIn("no update feed", result["detail"])

    def test_outdated_names_both_versions(self):
        from assistant import update_check
        payload = json.dumps({"version": "9.9.9"}).encode()
        response = mock.Mock()
        response.__enter__ = mock.Mock(return_value=mock.Mock(
            read=lambda: payload))
        response.__exit__ = mock.Mock(return_value=False)
        with mock.patch("assistant.config.get_setting",
                        return_value="https://example.com/latest.json"), \
                mock.patch("assistant.crash_report.app_version",
                           return_value="1.0.0"), \
                mock.patch("assistant.update_check.urllib.request.urlopen",
                           return_value=response):
            result = update_check.check_for_update()
        self.assertEqual("outdated", result["status"])
        self.assertIn("1.0.0", result["detail"])
        self.assertIn("9.9.9", result["detail"])

    def test_unreachable_feed_is_an_honest_error(self):
        import urllib.error
        from assistant import update_check
        with mock.patch("assistant.config.get_setting",
                        return_value="https://example.com/latest.json"), \
                mock.patch("assistant.update_check.urllib.request.urlopen",
                           side_effect=urllib.error.URLError("down")):
            result = update_check.check_for_update()
        self.assertEqual("error", result["status"])
        self.assertIn("unreachable", result["detail"])

    def test_doctor_check_maps_statuses(self):
        from assistant import doctor
        for feed_status, expected in (("ok", "ok"), ("unconfigured", "ok"),
                                      ("outdated", "warn"), ("error", "warn")):
            with self.subTest(feed_status=feed_status), \
                    mock.patch("assistant.update_check.check_for_update",
                               return_value={"status": feed_status,
                                             "detail": "d"}):
                result = doctor.check_update()
            self.assertEqual(expected, result["status"])


class UpdateSchemeTests(unittest.TestCase):
    """The update feed is the one URL that reaches out unprompted by the
    user's request, so its scheme is checked, not assumed."""

    def test_non_http_scheme_is_refused(self):
        from assistant import update_check
        for url in ("file:///etc/latest.json", "ftp://example.com/latest.json",
                    "javascript:alert(1)"):
            with self.subTest(url=url), \
                    mock.patch("assistant.config.get_setting", return_value=url):
                result = update_check.check_for_update()
            self.assertEqual("error", result["status"])
            self.assertIn("refusing", result["detail"])


class BrowserEngineCheckTests(unittest.TestCase):
    """Browser doctor checks must honor PLAYWRIGHT_BROWSERS_PATH overrides."""

    def test_browser_engine_respects_playwright_browsers_path_env(self):
        import os

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "chromium-1200").mkdir()
            empty_home = Path(tmp, "home")
            empty_home.mkdir()
            with mock.patch.dict(os.environ, {"PLAYWRIGHT_BROWSERS_PATH": tmp,
                                              "LOCALAPPDATA": str(empty_home)}), \
                 mock.patch("assistant.doctor_brain.Path.home", return_value=empty_home), \
                 mock.patch("importlib.util.find_spec", return_value=object()):
                result = doctor.check_browser_engine()
        self.assertEqual(doctor.OK, result["status"])
        self.assertIn(tmp, result["detail"])


class ConfigDriftSecretAgreementTests(unittest.TestCase):
    """check_config_drift must match doctor.repair on SECRET_KEYS/LOCAL_SETTING_KEYS."""

    def test_secret_and_retired_keys_do_not_false_trigger_config_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({
                    "llm_model": "x",
                    "gitlab_token": "secret://gitlab_token",
                    "openai_api_key": "retired-value",
                }),
                encoding="utf-8",
            )
            result = doctor.check_config_drift(path)
            self.assertEqual(doctor.OK, result["status"])

            # A genuine unknown non-secret setting still triggers drift WARN.
            path.write_text(
                json.dumps({"llm_model": "x", "bogus_typo_key": 1}),
                encoding="utf-8",
            )
            warned = doctor.check_config_drift(path)
            self.assertEqual(doctor.WARN, warned["status"])
            self.assertIn("bogus_typo_key", warned["detail"])
