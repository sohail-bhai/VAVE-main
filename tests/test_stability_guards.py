"""Guards added by the stability pass: residue, repair, ports, auto-approval.

Each one exists because the failure it prevents was silent: a corrupt store
moved aside and never mentioned, a typo'd setting that turned nothing on, a
taken port surfacing as a uvicorn traceback, and a one-shot run that could not
answer the guard's question about a tool it already calls safe.
"""

import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import confirm, doctor


class StoreResidueTests(unittest.TestCase):
    def test_set_aside_stores_are_named(self):
        with tempfile.TemporaryDirectory(prefix="vave-residue-") as folder:
            root = Path(folder)
            (root / "site_notes.json.bad").write_text("", encoding="utf-8")
            (root / "cloud_usage.json.bad-2").write_text("", encoding="utf-8")
            (root / "latency.json.corrupt").write_text("", encoding="utf-8")
            (root / "control.db").write_text("", encoding="utf-8")
            with mock.patch("assistant.memory.get_data_dir", return_value=root):
                result = doctor.check_store_residue()

        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("site_notes.json.bad", result["detail"])
        self.assertNotIn("control.db", result["detail"])
        self.assertTrue(result["fix"])

    def test_a_clean_folder_has_nothing_to_report(self):
        with tempfile.TemporaryDirectory(prefix="vave-residue-") as folder:
            root = Path(folder)
            (root / "notes.txt").write_text("hello", encoding="utf-8")
            with mock.patch("assistant.memory.get_data_dir", return_value=root):
                result = doctor.check_store_residue()

        self.assertEqual(doctor.OK, result["status"])

    def test_a_missing_data_folder_is_not_a_problem(self):
        with mock.patch("assistant.memory.get_data_dir",
                        return_value=Path("C:/nowhere/vave-missing")):
            result = doctor.check_store_residue()

        self.assertEqual(doctor.OK, result["status"])


class RepairUnknownSettingsTests(unittest.TestCase):
    def test_repair_drops_settings_this_version_never_reads(self):
        with tempfile.TemporaryDirectory(prefix="vave-repair-") as folder:
            root = Path(folder)
            config_path = root / "config.json"
            config_path.write_text(
                json.dumps({"user_name": "Sohail", "test_key": True}),
                encoding="utf-8")
            data_dir = root / "data"

            with mock.patch("assistant.config.CONFIG_FILE", config_path), \
                    mock.patch("assistant.config._config_backup_path",
                               return_value=root / "config.json.bak"), \
                    mock.patch("assistant.memory.get_data_dir",
                               return_value=data_dir), \
                    mock.patch("assistant.paths.state_root", return_value=root):
                actions = doctor.repair()

            saved = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual({"user_name": "Sohail"}, saved)
        self.assertTrue(any("dropped" in action for action in actions), actions)

    def test_a_clean_config_is_left_alone(self):
        with tempfile.TemporaryDirectory(prefix="vave-repair-") as folder:
            root = Path(folder)
            config_path = root / "config.json"
            original = json.dumps({"user_name": "Sohail"})
            config_path.write_text(original, encoding="utf-8")

            with mock.patch("assistant.config.CONFIG_FILE", config_path), \
                    mock.patch("assistant.config._config_backup_path",
                               return_value=root / "config.json.bak"), \
                    mock.patch("assistant.memory.get_data_dir",
                               return_value=root / "data"), \
                    mock.patch("assistant.paths.state_root", return_value=root):
                actions = doctor.repair()

            unchanged = config_path.read_text(encoding="utf-8")
        self.assertEqual(original, unchanged)
        self.assertFalse(any("dropped" in action for action in actions), actions)


class TestHistoryInDoctorTests(unittest.TestCase):
    def _history(self, folder, **run):
        path = Path(folder) / "test_history.json"
        entry = {"when": "2026-01-01T10:00:00", "set": "fast",
                 "ran": 100, "failed": []}
        entry.update(run)
        path.write_text(json.dumps({"runs": [entry]}), encoding="utf-8")
        return Path(folder)

    def test_a_clean_run_is_ok(self):
        with tempfile.TemporaryDirectory(prefix="vave-history-") as folder:
            root = self._history(folder, status=0)
            with mock.patch("assistant.memory.get_data_dir", return_value=root):
                result = doctor.check_test_history()

        self.assertEqual(doctor.OK, result["status"])
        self.assertIn("0 failing", result["detail"])

    def test_a_run_that_exited_without_naming_a_test_is_a_warning(self):
        with tempfile.TemporaryDirectory(prefix="vave-history-") as folder:
            root = self._history(folder, status=2)
            with mock.patch("assistant.memory.get_data_dir", return_value=root):
                result = doctor.check_test_history()

        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("exited 2", result["detail"])

    def test_a_test_that_failed_before_and_passes_now_is_called_flaky(self):
        with tempfile.TemporaryDirectory(prefix="vave-history-") as folder:
            path = Path(folder) / "test_history.json"
            path.write_text(json.dumps({"runs": [
                {"when": "2026-01-01T10:00:00", "set": "fast", "ran": 10,
                 "failed": ["tests.test_a.C.test_b"], "status": 1},
                {"when": "2026-01-01T11:00:00", "set": "fast", "ran": 10,
                 "failed": [], "status": 0},
            ]}), encoding="utf-8")
            with mock.patch("assistant.memory.get_data_dir",
                            return_value=Path(folder)):
                result = doctor.check_test_history()

        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("flaky", result["detail"])

    def test_no_history_is_not_a_problem(self):
        with tempfile.TemporaryDirectory(prefix="vave-history-") as folder:
            with mock.patch("assistant.memory.get_data_dir",
                            return_value=Path(folder)):
                result = doctor.check_test_history()

        self.assertEqual(doctor.OK, result["status"])


class ServerPortPreflightTests(unittest.TestCase):
    def setUp(self):
        from main import _port_in_use

        self.port_in_use = _port_in_use

    def test_a_listening_port_is_in_use(self):
        # Bound to the wildcard address, as `--server` does by default, and
        # probed through the same function for both spellings of the host.
        with socket.socket() as listener:
            listener.bind(("0.0.0.0", 0))
            listener.listen(5)
            port = listener.getsockname()[1]

            self.assertTrue(self.port_in_use("127.0.0.1", port))
            self.assertTrue(self.port_in_use("0.0.0.0", port))

    def test_a_free_port_is_free(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        self.assertFalse(self.port_in_use("127.0.0.1", port))


class AutoApproveSafeTests(unittest.TestCase):
    """`--text ... --auto-approve-safe` answers only safe-tier questions."""

    def tearDown(self):
        confirm.set_auto_approve_safe(False)
        confirm.set_interactive(True)

    def _ask(self, tier):
        broker = confirm.ConfirmationBroker()
        with mock.patch("assistant.approvals.record") as record:
            answer = broker.request_confirmation(
                "Run the tool?", "voice", tool="some_tool", tier=tier)
        return answer, record

    def test_a_safe_action_is_answered_without_a_person(self):
        confirm.set_interactive(False)
        confirm.set_auto_approve_safe(True)

        answer, record = self._ask("safe")

        self.assertTrue(answer)
        record.assert_not_called()

    def test_a_sensitive_action_still_waits_for_a_person(self):
        confirm.set_interactive(False)
        confirm.set_auto_approve_safe(True)

        answer, record = self._ask("sensitive")

        self.assertFalse(answer)
        record.assert_called_once()

    def test_a_destructive_action_still_waits_for_a_person(self):
        confirm.set_interactive(False)
        confirm.set_auto_approve_safe(True)

        answer, record = self._ask("destructive")

        self.assertFalse(answer)
        record.assert_called_once()

    def test_the_switch_is_off_unless_asked_for(self):
        confirm.set_interactive(False)

        answer, record = self._ask("safe")

        self.assertFalse(answer)
        record.assert_called_once()


class CoverageAndQuarantineDoctorTests(unittest.TestCase):
    def _doctor_with_data(self, name, document):
        """Run one doctor check against a temporary data folder."""
        import json
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock

        from assistant import doctor

        root = tempfile.mkdtemp(prefix="vave-doctor-")
        Path(root, name).write_text(json.dumps(document), encoding="utf-8")
        patched = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": root})
        patched.start()
        self.addCleanup(patched.stop)
        return doctor

    def test_a_coverage_drop_is_a_warning(self):
        doctor = self._doctor_with_data("coverage.json", {
            "set": "fast",
            "failures": 0,
            "lines": {"executable": 1000, "covered": 330, "percent": 33.0},
            "history": [{"set": "fast", "percent": 38.0},
                        {"set": "fast", "percent": 33.0}],
        })

        result = doctor.check_coverage()

        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("down 5.0", result["detail"])

    def test_a_coverage_report_taken_over_a_red_run_is_not_trusted(self):
        doctor = self._doctor_with_data("coverage.json", {
            "set": "fast", "failures": 2,
            "lines": {"executable": 1000, "covered": 330, "percent": 33.0},
        })

        result = doctor.check_coverage()

        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("failing test", result["detail"])

    def test_an_expired_quarantine_is_a_warning(self):
        doctor = self._doctor_with_data("test_quarantine.json", {
            "quarantined": [{"test": "tests.x.C.t", "reason": "flaky",
                             "until": "2020-01-01"}],
        })

        result = doctor.check_test_quarantine()

        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("tests.x.C.t", result["detail"])

    def test_no_quarantine_file_is_not_a_warning(self):
        doctor = self._doctor_with_data("unrelated.json", {})

        self.assertEqual(doctor.OK, doctor.check_test_quarantine()["status"])


class WebPushDoctorTests(unittest.TestCase):
    def _check(self, enabled=True, missing=(), key="pub", subs=1):
        from unittest import mock

        from assistant import doctor, web_push

        with mock.patch.object(web_push, "enabled", return_value=enabled), \
                mock.patch("assistant.doctor.importlib.util.find_spec",
                           side_effect=lambda name: None if name in missing else object()), \
                mock.patch.object(web_push, "vapid_public_key", return_value=key), \
                mock.patch.object(web_push, "subscriptions_count", return_value=subs):
            return doctor.check_web_push()

    def test_off_is_not_a_warning(self):
        self.assertEqual("ok", self._check(enabled=False)["status"])

    def test_missing_client_library_is_a_warning(self):
        result = self._check(missing=("pywebpush",))

        self.assertEqual("warn", result["status"])
        self.assertIn("pywebpush", result["detail"])

    def test_enabled_without_a_subscription_is_a_warning(self):
        self.assertEqual("warn", self._check(subs=0)["status"])

    def test_a_ready_setup_is_ok(self):
        result = self._check()

        self.assertEqual("ok", result["status"])
        self.assertIn("1 device", result["detail"])


class DefaultSettingsShapeTests(unittest.TestCase):
    def test_no_setting_is_defined_twice_in_the_defaults(self):
        """A repeated key in DEFAULT_CONFIG silently wins over the earlier one.

        The API bind pair was added twice during a merge: `api_host` was both
        0.0.0.0 and 127.0.0.1 in the literal, so the loopback copy won and the
        dead one read like the intended default. Only the source can show this -
        the dict has already collapsed by the time anything imports it.
        """
        import ast

        from assistant import config as config_module

        source = Path(config_module.__file__).read_text(encoding="utf-8")
        duplicates = []
        for node in ast.walk(ast.parse(source)):
            targets = getattr(node, "targets", [])
            if not any(isinstance(target, ast.Name)
                       and target.id == "DEFAULT_CONFIG" for target in targets):
                continue
            value = getattr(node, "value", None)
            if not isinstance(value, ast.Dict):
                continue
            seen = set()
            for key in value.keys:
                name = getattr(key, "value", None)
                if not isinstance(name, str):
                    continue
                if name in seen:
                    duplicates.append(name)
                seen.add(name)

        self.assertEqual([], duplicates)

    def test_the_api_binds_to_loopback_by_default(self):
        from assistant.config import DEFAULT_CONFIG

        self.assertEqual("127.0.0.1", DEFAULT_CONFIG["api_host"])


if __name__ == "__main__":
    unittest.main()
