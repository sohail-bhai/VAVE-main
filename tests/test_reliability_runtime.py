"""Reliability models, circuit breaker, lifecycle, and supervisor tests."""

import json
import os
import tempfile
import threading
import time
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

from assistant import paths
from assistant.reliability import diagnostics, lifecycle, supervisor
from assistant.reliability.circuit_breaker import (
    CircuitBreaker,
    CircuitOpen,
    CircuitState,
)
from assistant.reliability.diagnostics import doctor_cli
from assistant.reliability.models import (
    CheckStatus,
    HealthCheck,
    HealthLevel,
    HealthReport,
)
from assistant.reliability.instance import InstanceLock


class HealthModelTests(unittest.TestCase):
    def test_critical_failure_sets_failed_level(self):
        report = HealthReport([
            HealthCheck("optional", CheckStatus.WARNING, "slow"),
            HealthCheck("core", CheckStatus.FAILED, "down", critical=True),
        ])
        self.assertEqual(HealthLevel.FAILED, report.level)
        self.assertEqual(1, report.exit_code)
        self.assertEqual("failed", report.to_dict()["level"])

    def test_optional_warning_is_degraded_not_failed(self):
        report = HealthReport([
            HealthCheck("optional", CheckStatus.WARNING, "not configured")
        ])
        self.assertEqual(HealthLevel.DEGRADED, report.level)
        self.assertEqual(0, report.exit_code)


class ModelStorageTests(unittest.TestCase):
    def _check(self, ollama_models, *, is_dir=True, system="Windows",
               system_drive="C:"):
        from assistant.reliability.diagnostics import check_model_storage
        env = {"SystemDrive": system_drive, "OLLAMA_MODELS": ollama_models}
        with mock.patch("platform.system", return_value=system), \
             mock.patch.dict("os.environ", env), \
             mock.patch("pathlib.Path.is_dir", return_value=is_dir):
            return check_model_storage()

    def test_models_on_a_non_system_drive_are_ok(self):
        self.assertEqual(CheckStatus.OK,
                         self._check(r"E:\ollama\models").status)

    def test_models_on_the_system_drive_fail(self):
        self.assertEqual(
            CheckStatus.FAILED,
            self._check(r"C:\ollama\models", system_drive="C:").status)

    def test_unset_models_path_fails(self):
        # Unset means Ollama falls back to its profile folder on the system
        # drive, so it is not exempt from the off-C: rule.
        self.assertEqual(CheckStatus.FAILED, self._check("").status)

    def test_missing_directory_warns(self):
        self.assertEqual(
            CheckStatus.WARNING,
            self._check(r"E:\ollama\models", is_dir=False).status)

    def test_non_windows_is_skipped(self):
        self.assertEqual(
            CheckStatus.SKIPPED,
            self._check(r"E:\ollama\models", system="Linux").status)


class CircuitBreakerTests(unittest.TestCase):
    def test_opens_and_half_opens_after_cooldown(self):
        now = [100.0]
        breaker = CircuitBreaker(
            failure_threshold=2,
            recovery_seconds=10,
            clock=lambda: now[0],
        )
        breaker.record_failure()
        self.assertEqual(CircuitState.CLOSED, breaker.state)
        breaker.record_failure()
        self.assertEqual(CircuitState.OPEN, breaker.state)
        with self.assertRaises(CircuitOpen):
            breaker.call(lambda: None)
        now[0] += 11
        self.assertEqual(CircuitState.HALF_OPEN, breaker.state)
        breaker.call(lambda: "ok")
        self.assertEqual(CircuitState.CLOSED, breaker.state)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        lifecycle.clear_for_tests()

    def tearDown(self):
        lifecycle.shutdown_all(join_timeout=1)
        lifecycle.clear_for_tests()

    def test_shutdown_stops_and_joins_registered_thread(self):
        stop_event = threading.Event()
        thread = threading.Thread(
            target=lambda: stop_event.wait(5),
            daemon=True,
            name="managed-test-thread",
        )
        thread.start()
        lifecycle.register_thread("test", thread, stop_event.set)
        remaining = lifecycle.shutdown_all(join_timeout=1)
        self.assertFalse(thread.is_alive())
        self.assertEqual([], remaining)


class OverwatchLifecycleTests(unittest.TestCase):
    """The UI scan loop stops cleanly and is a managed thread while it runs."""

    def setUp(self):
        lifecycle.clear_for_tests()

    def tearDown(self):
        from assistant.overwatch import engine as overwatch
        overwatch._engine.stop()
        lifecycle.clear_for_tests()

    def test_stop_wakes_and_joins_the_scan_thread(self):
        from assistant.overwatch import engine as overwatch

        engine = overwatch.OverwatchEngine()
        # A long interval is the point: stop must wake the loop, not wait it out.
        setting = lambda key, default=None: {"rules": [], "scan_interval": 30.0}
        with mock.patch.object(overwatch, "scan_windows", return_value=[]), \
                mock.patch.object(overwatch, "get_setting", side_effect=setting):
            engine.start()
            thread = engine._thread
            self.assertTrue(thread.is_alive())
            self.assertIn("overwatch",
                          [item["name"] for item in lifecycle.snapshot()])

            started = time.monotonic()
            engine.stop()
            elapsed = time.monotonic() - started

            self.assertFalse(thread.is_alive())
            self.assertLess(elapsed, 5.0)
            self.assertNotIn("overwatch",
                             [item["name"] for item in lifecycle.snapshot()])

    def test_shutdown_all_stops_the_scan_thread(self):
        from assistant.overwatch import engine as overwatch

        engine = overwatch.OverwatchEngine()
        setting = lambda key, default=None: {"rules": [], "scan_interval": 30.0}
        with mock.patch.object(overwatch, "scan_windows", return_value=[]), \
                mock.patch.object(overwatch, "get_setting", side_effect=setting):
            engine.start()
            thread = engine._thread
            remaining = lifecycle.shutdown_all(join_timeout=5)

            self.assertFalse(thread.is_alive())
            self.assertEqual([], remaining)

class InstanceLockTests(unittest.TestCase):
    def test_duplicate_role_is_refused_until_owner_releases(self):
        import tempfile

        with tempfile.TemporaryDirectory(prefix="vave-instance-") as root:
            first = InstanceLock("gui", root)
            second = InstanceLock("gui", root)
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            self.assertEqual(first.owner_pid, second.owner_pid)
            first.release()
            self.assertTrue(second.acquire())
            second.release()

    def test_acquiring_twice_keeps_the_first_lease(self):
        import tempfile

        with tempfile.TemporaryDirectory(prefix="vave-instance-") as root:
            lock = InstanceLock("voice", root)
            self.assertTrue(lock.acquire())
            first = lock._lease
            try:
                self.assertTrue(lock.acquire())
                self.assertIs(first, lock._lease)
            finally:
                lock.release()
            self.assertFalse(lock.acquired)

    def test_it_uses_the_same_lock_file_as_the_instance_guard(self):
        """One lock file per role: two schemes could not see each other."""
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory(prefix="vave-instance-") as root:
            lock = InstanceLock("server", root)
            self.assertTrue(lock.acquire())
            try:
                self.assertEqual(Path(root) / ".vave-server.lock", lock.path)
                self.assertFalse((Path(root) / ".vave-server.pid").exists())
            finally:
                lock.release()

    def test_a_lock_file_left_by_a_crashed_run_is_reclaimed(self):
        # The OS drops the lock when the holder dies; the file it leaves behind
        # is empty of meaning, so the next launcher simply takes it.
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory(prefix="vave-instance-") as root:
            stale = Path(root) / ".vave-server.lock"
            stale.write_text("99999999", encoding="utf-8")
            lock = InstanceLock("server", root)

            self.assertTrue(lock.acquire())
            lock.release()


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        supervisor.reset_for_tests()
        lifecycle.clear_for_tests()

    def tearDown(self):
        supervisor.reset_for_tests()
        lifecycle.clear_for_tests()

    def test_repeated_failure_opens_probe_circuit(self):
        calls = []

        def failed_probe():
            calls.append(1)
            return HealthCheck("broken", CheckStatus.FAILED, "down", critical=True)

        with mock.patch.object(
            supervisor,
            "RUNTIME_PROBES",
            (("broken", True, failed_probe),),
        ), mock.patch.object(
            supervisor.config,
            "get_setting",
            side_effect=lambda key, default=None: 2
            if key == "reliability_failure_threshold"
            else 300,
        ):
            supervisor.run_once()
            supervisor.run_once()
            report = supervisor.run_once()
        self.assertEqual(2, len(calls))
        self.assertIn("suppressed", report.checks[0].summary)

    def test_start_is_idempotent_and_registered(self):
        self.assertTrue(supervisor.start(60))
        first = supervisor._thread
        self.assertTrue(supervisor.start(60))
        self.assertIs(first, supervisor._thread)
        names = {item["name"] for item in lifecycle.snapshot()}
        self.assertIn("reliability_supervisor", names)


class SubsystemCircuitTests(unittest.TestCase):
    def test_invalid_google_grant_is_not_retried_until_reconnect(self):
        from assistant.workspace import auth

        auth._refresh_breaker = None
        auth._refresh_permanent_failure = False
        creds = mock.Mock()
        creds.refresh.side_effect = RuntimeError("invalid_grant: revoked")
        self.assertIsNone(auth._try_refresh(creds, object()))
        self.assertIsNone(auth._try_refresh(creds, object()))
        self.assertEqual(1, creds.refresh.call_count)
        auth._reset_refresh_circuit()

    def test_wakeword_microphone_failure_opens_circuit_and_stops_cleanly(self):
        from assistant import wakeword

        wakeword.stop_wakeword_engine()
        audio = mock.Mock()
        audio.open.side_effect = OSError("no microphone")

        def setting(key, default=None):
            values = {
                "wakeword_threshold": 0.6,
                "reliability_failure_threshold": 1,
                "reliability_recovery_seconds": 300,
            }
            return values.get(key, default)

        with mock.patch.object(
            wakeword,
            "_load_wakeword_model",
            return_value=mock.Mock(),
        ), mock.patch.object(
            wakeword.pyaudio,
            "PyAudio",
            return_value=audio,
        ), mock.patch(
            "assistant.config.get_setting",
            side_effect=setting,
        ):
            wakeword.start_wakeword_engine(lambda: None)
            deadline = time.time() + 2
            while audio.open.call_count == 0 and time.time() < deadline:
                time.sleep(0.01)
            wakeword.stop_wakeword_engine()

        self.assertEqual(1, audio.open.call_count)
        audio.terminate.assert_called_once()
        self.assertIsNone(wakeword._wakeword_thread)

    def test_speech_worker_registers_and_stops_cleanly(self):
        from assistant import speech

        speech.stop_speech_thread()
        speech.start_speech_thread()
        self.assertTrue(speech._speech_thread.is_alive())
        names = {item["name"] for item in lifecycle.snapshot()}
        self.assertIn("speech_output", names)
        speech.stop_speech_thread()
        self.assertIsNone(speech._speech_thread)
        names = {item["name"] for item in lifecycle.snapshot()}
        self.assertNotIn("speech_output", names)


class DoctorOutputTests(unittest.TestCase):
    def test_json_output_is_machine_readable(self):
        report = HealthReport([
            HealthCheck("config", CheckStatus.OK, "valid", critical=True)
        ])
        stream = StringIO()
        with mock.patch(
            "assistant.reliability.diagnostics.run_doctor",
            return_value=report,
        ):
            code = doctor_cli(json_output=True, stream=stream)
        self.assertEqual(0, code)
        self.assertEqual("healthy", json.loads(stream.getvalue())["level"])


class PackagedStatePathTests(unittest.TestCase):
    """State paths follow paths.py, not the project folder.

    The installed doctor named ``PROJECT_ROOT/data`` and ``PROJECT_ROOT/logs``
    (live QA on the built bundle), which in a packaged copy is inside the
    uninstaller's own tree - not the folder the writers use.
    """

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("VAVE_DATA_DIR", None)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(
            paths, "state_root", return_value=self.root))
        self.enterContext(mock.patch(
            "assistant.config.get_setting", lambda key, default=None: default))

    def test_the_data_folder_is_the_one_the_writers_use(self):
        self.assertEqual(self.root / "data", diagnostics._data_dir())

    def test_the_control_database_is_read_where_the_store_puts_it(self):
        check = diagnostics.check_control_database()
        self.assertEqual(str(self.root / "data" / "control.db"),
                         check.details["path"])

    def test_repair_creates_directories_under_the_state_root(self):
        result = diagnostics._repair_directories()
        self.assertTrue(result["ok"])
        for folder in ("data", "logs", Path("assets") / "screenshots"):
            self.assertTrue((self.root / folder).is_dir(), folder)

    def test_telegram_uses_the_same_profile_for_its_singleton_lock(self):
        from assistant import telegram_sync
        lock_path = self.root / "data" / ".telegram.pid"

        self.assertEqual(lock_path, telegram_sync._telegram_lock_path())
        self.assertTrue(telegram_sync._acquire_lock())
        self.addCleanup(telegram_sync._release_lock)
        self.assertTrue(lock_path.is_file())
        telegram_sync._release_lock()
        self.assertFalse(lock_path.exists())

        lock_path.write_text("not a running pid", encoding="utf-8")
        result = diagnostics._repair_stale_telegram_lock()
        self.assertTrue(result["ok"])
        self.assertFalse(lock_path.exists())


class ConfigCheckTests(unittest.TestCase):
    """A config that was never written is a first run, not a failure."""

    @staticmethod
    def info(**changes):
        base = {
            "path": "X:/profile/config.json",
            "backup_path": "X:/profile/config.backup.json",
            "exists": False, "valid_json": False, "backup_valid": False,
            "recoverable": False, "source": "default", "issues": [],
        }
        base.update(changes)
        return base

    def test_a_missing_config_is_the_first_run(self):
        with mock.patch.object(diagnostics.config, "inspect_config",
                               return_value=self.info()):
            check = diagnostics.check_config()
        self.assertEqual(CheckStatus.OK, check.status)
        self.assertIn("first run", check.summary)

    def test_an_unparseable_config_is_still_a_failure(self):
        broken = self.info(exists=True,
                           issues=[{"severity": "error",
                                    "message": "cannot parse config.json"}])
        with mock.patch.object(diagnostics.config, "inspect_config",
                               return_value=broken):
            check = diagnostics.check_config()
        self.assertEqual(CheckStatus.FAILED, check.status)


if __name__ == "__main__":
    unittest.main()
