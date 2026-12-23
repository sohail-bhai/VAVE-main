"""The suite runner must not let a wrong interpreter look like a broken project.

Running ``scripts/run_tests.py`` with a Python outside the project venv reports
hundreds of unrelated import errors. These pin the two answers: say what is
missing, and run again under the venv when there is one.
"""

import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.support import VaveTestCase


try:
    from scripts import run_tests
except ImportError:  # a checkout without the scripts folder
    run_tests = None


class RunnerPreflightTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")

    def _outside_any_venv(self):
        return mock.patch.object(run_tests.sys, "prefix", "C:/python"),
        mock.patch.object(run_tests.sys, "base_prefix", "C:/python")

    def test_a_run_inside_a_virtualenv_is_not_relaunched(self):
        with mock.patch.object(run_tests.sys, "prefix", "C:/venv"), \
                mock.patch.object(run_tests.sys, "base_prefix", "C:/python"), \
                mock.patch.object(run_tests, "project_venv_python") as venv:
            self.assertIsNone(run_tests.relaunch_in_venv(["--fast"]))
        venv.assert_not_called()

    def test_no_venv_silently_keeps_this_interpreter(self):
        with mock.patch.object(run_tests.sys, "prefix", "C:/python"), \
                mock.patch.object(run_tests.sys, "base_prefix", "C:/python"), \
                mock.patch.object(run_tests, "project_venv_python",
                                  return_value=None), \
                mock.patch.object(run_tests.subprocess, "call") as call:
            self.assertIsNone(run_tests.relaunch_in_venv(["--fast"]))
        call.assert_not_called()

    def test_the_venv_gets_the_same_arguments_and_the_guard(self):
        venv_python = Path("C:/project/venv/Scripts/python.exe")
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(run_tests.sys, "prefix", "C:/python"), \
                mock.patch.object(run_tests.sys, "base_prefix", "C:/python"), \
                mock.patch.object(run_tests, "project_venv_python",
                                  return_value=venv_python), \
                mock.patch.object(run_tests.subprocess, "call",
                                  return_value=7) as call:
            os.environ.pop("VAVE_TEST_REEXEC", None)
            with contextlib.redirect_stdout(io.StringIO()):
                status = run_tests.relaunch_in_venv(
                    ["--fast", "tests.test_config"])

        self.assertEqual(status, 7)
        command = call.call_args.args[0]
        self.assertEqual(command[0], str(venv_python))
        self.assertEqual(command[2:], ["--fast", "tests.test_config"])
        self.assertEqual(call.call_args.kwargs["env"]["VAVE_TEST_REEXEC"], "1")

    def test_the_guard_prevents_a_second_hop(self):
        with mock.patch.dict(os.environ, {"VAVE_TEST_REEXEC": "1"}), \
                mock.patch.object(run_tests.sys, "prefix", "C:/python"), \
                mock.patch.object(run_tests.sys, "base_prefix", "C:/python"), \
                mock.patch.object(run_tests, "project_venv_python",
                                  return_value=Path("C:/project/venv/python.exe")), \
                mock.patch.object(run_tests.subprocess, "call") as call:
            self.assertIsNone(run_tests.relaunch_in_venv(["--fast"]))
        call.assert_not_called()

    def test_missing_packages_are_named_not_counted(self):
        with mock.patch.object(run_tests, "project_venv_python",
                               return_value=None), \
                mock.patch("importlib.util.find_spec", return_value=None):
            warnings = "\n".join(run_tests.interpreter_warnings())
        self.assertIn("cryptography", warnings)
        self.assertIn("pip install -r requirements.txt", warnings)

    def test_a_healthy_interpreter_produces_no_warning(self):
        with mock.patch.object(run_tests.sys, "prefix", "C:/venv"), \
                mock.patch.object(run_tests.sys, "base_prefix", "C:/python"), \
                mock.patch("importlib.util.find_spec", return_value=object()):
            self.assertEqual(run_tests.interpreter_warnings(), [])

    def test_the_fast_set_skips_the_heavy_modules_and_keeps_the_rest(self):
        fast = run_tests.modules(True)
        full = run_tests.modules(False)
        self.assertIn("tests.test_config", fast)
        self.assertNotIn("tests.test_gui", fast)
        self.assertIn("tests.test_gui", full)
        self.assertLess(len(fast), len(full))


class RunRecordTests(VaveTestCase):
    """The history is what lets the doctor see a test that agrees with itself."""

    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")
        self.path = Path(self.temp_dir) / "test_history.json"

    def test_a_run_is_appended_and_read_back(self):
        run_tests.record_run("fast", 10, ["tests.test_a.C.test_b"], path=self.path)
        runs = run_tests.load_history(self.path)

        self.assertEqual(1, len(runs))
        self.assertEqual("fast", runs[0]["set"])
        self.assertEqual(10, runs[0]["ran"])
        self.assertEqual(["tests.test_a.C.test_b"], runs[0]["failed"])

    def test_a_run_that_died_before_its_summary_keeps_its_exit_status(self):
        # No failing test to name, but the run was not green either: the doctor
        # reads this instead of reporting "0 tests, 0 failing".
        run_tests.record_run("fast", 0, [], status=3, path=self.path)

        runs = run_tests.load_history(self.path)

        self.assertEqual(3, runs[-1]["status"])

    def test_an_unreadable_history_is_treated_as_empty(self):
        self.path.write_text("not json", encoding="utf-8")

        self.assertEqual([], run_tests.load_history(self.path))

    def test_a_test_that_failed_before_and_passes_now_is_flaky(self):
        runs = [
            {"failed": ["tests.test_a.C.test_b", "tests.test_c.D.test_e"]},
            {"failed": []},
        ]

        self.assertEqual(["tests.test_a.C.test_b", "tests.test_c.D.test_e"],
                         run_tests.flaky_tests(runs))

    def test_a_test_that_fails_every_run_is_broken_not_flaky(self):
        runs = [{"failed": ["tests.test_a.C.test_b"]},
                {"failed": ["tests.test_a.C.test_b"]}]

        self.assertEqual([], run_tests.flaky_tests(runs))

    def test_one_recorded_run_is_not_enough_to_call_anything_flaky(self):
        self.assertEqual([], run_tests.flaky_tests([{"failed": ["x"]}]))


class QuarantineTests(VaveTestCase):
    def _write(self, document):
        import json
        import tempfile

        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8")
        with handle:
            json.dump(document, handle)
        self.addCleanup(lambda: Path(handle.name).unlink(missing_ok=True))
        return handle.name

    def test_a_malformed_entry_is_dropped_not_trusted(self):
        path = self._write({"quarantined": [
            {"test": "tests.a.B.c", "reason": "flaky DNS", "until": "2099-01-01"},
            {"test": "tests.a.B.d", "reason": "", "until": "2099-01-01"},
            {"test": "tests.a.B.e", "reason": "no date"},
            "nonsense",
        ]})

        entries = run_tests.load_quarantine(path)

        self.assertEqual(["tests.a.B.c"], [entry["test"] for entry in entries])

    def test_an_expired_entry_is_found(self):
        entries = [{"test": "tests.a.B.c", "reason": "r", "until": "2020-01-01"},
                   {"test": "tests.a.B.d", "reason": "r", "until": "2099-01-01"}]

        expired = run_tests.expired_quarantine(entries, today="2026-12-02")

        self.assertEqual(["tests.a.B.c"], [entry["test"] for entry in expired])

    def test_a_leaked_resource_line_is_counted(self):
        lines = [
            "....",
            "Exception ignored in: <_io.FileIO name='x'>",
            "ResourceWarning: unclosed socket",
            "Ran 3 tests in 0.1s",
        ]

        noise = run_tests.teardown_noise(lines)

        self.assertEqual(2, len(noise))

    def test_thread_exception_and_leftover_managed_threads_are_detected(self):
        lines = [
            "Exception in thread task-72a1d6cc:",
            "Traceback (most recent call last):",
            "AttributeError: 'NoneType' object has no attribute 'execute'",
            "Leftover managed threads: notifier:123",
            "Ran 1 tests in 0.1s",
            "OK",
        ]

        noise = run_tests.teardown_noise(lines)

        self.assertEqual(2, len(noise))
        self.assertIn("Exception in thread task-72a1d6cc:", noise[0])
        self.assertIn("Leftover managed threads: notifier:123", noise[1])

    def test_thread_exception_flips_green_suite_to_failure_unless_allowed(self):
        output = [
            "test_fake (tests.fake.Case.test_fake) ... ok",
            "Exception in thread worker-1:",
            "Ran 1 tests in 0.01s",
            "OK",
        ]
        with mock.patch.object(run_tests, "relaunch_in_venv", return_value=None), \
                mock.patch.object(run_tests, "modules", return_value=["tests.fake"]), \
                mock.patch.object(run_tests, "run_suite", return_value=(0, output)), \
                mock.patch.object(run_tests, "config_fingerprint", return_value={}), \
                mock.patch.object(run_tests, "data_snapshot", return_value=set()), \
                mock.patch.object(run_tests, "data_state", return_value={}), \
                mock.patch.object(run_tests, "load_quarantine", return_value=[]), \
                mock.patch.object(run_tests, "test_run_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(run_tests, "record_run", return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()):
            blocked = run_tests.main(["--fast"])
            allowed = run_tests.main(["--fast", "--allow-teardown-noise"])

        self.assertEqual(1, blocked)
        self.assertEqual(0, allowed)

    def test_lifecycle_active_names_reports_live_managed_threads(self):
        from assistant.reliability import lifecycle
        import threading

        gate = threading.Event()
        worker = threading.Thread(target=gate.wait, args=(2.0,))
        try:
            lifecycle.start_thread("test-active-names", worker, gate.set)
            self.assertIn("test-active-names", lifecycle.active_names())
        finally:
            gate.set()
            worker.join(timeout=2.0)
            lifecycle.unregister("test-active-names", worker)
        self.assertNotIn("test-active-names", lifecycle.active_names())


class DataFolderReportTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")

    def test_sidecar_locks_are_expected(self):
        self.assertEqual([], run_tests.unexpected_new_files(
            set(), {"pending_approvals.lock", "coverage.json"}))

    def test_a_store_written_by_a_test_is_reported(self):
        leaked = run_tests.unexpected_new_files(
            set(), {"site_notes.json", "reminders.json.lock"})

        self.assertEqual(["site_notes.json"], leaked)

    def test_a_whole_folder_left_behind_is_reported_too(self):
        leaked = run_tests.unexpected_new_files(set(), {"chroma_db/"})

        self.assertEqual(["chroma_db/"], leaked)

    def test_a_rewritten_store_is_reported(self):
        # The phone chat log and the reminder store leaked this way: the file
        # was already there, so a name-only snapshot never saw the write.
        before = {"reminders.json": (10, 1), "site_notes.json": (5, 1)}
        after = {"reminders.json": (20, 2), "site_notes.json": (5, 1)}

        self.assertEqual(["reminders.json"],
                         run_tests.unexpected_changed_files(before, after))

    def test_an_untouched_store_is_not_reported(self):
        before = {"reminders.json": (10, 1)}

        self.assertEqual([], run_tests.unexpected_changed_files(before, before))

    def test_new_files_and_folder_times_are_left_to_the_other_report(self):
        before = {"chroma_db/": (0, 1)}
        after = {"chroma_db/": (0, 2), "site_notes.json": (3, 9)}

        self.assertEqual([], run_tests.unexpected_changed_files(before, after))

    def test_the_runner_records_its_own_files_as_expected(self):
        before = {"startup.json": (10, 1)}
        after = {"startup.json": (12, 2)}

        self.assertEqual([], run_tests.unexpected_changed_files(before, after))

    def test_the_run_lock_follows_an_override(self):
        with mock.patch.dict(os.environ, {"VAVE_TEST_RUN_LOCK": "C:/tmp/x.lock"}):
            self.assertEqual(Path("C:/tmp/x.lock"), run_tests.run_lock_path())
        with mock.patch.dict(os.environ, {"VAVE_TEST_RUN_LOCK": ""}):
            self.assertEqual("vave-test-run.lock",
                             run_tests.run_lock_path().name)

    def test_failure_ids_are_read_from_unittest_output(self):
        lines = [
            "FAIL: test_a (tests.test_x.Case.test_a)",
            "ERROR: setUpClass (tests.test_y.Case)",
            "OK",
        ]

        self.assertEqual(["tests.test_x.Case.test_a", "tests.test_y.Case"],
                         run_tests.failed_test_ids(lines))

    def test_a_subtest_failure_names_the_test_not_its_argument(self):
        # Real line: the argument of a subTest lands in a second parenthesis
        # group, and a greedy match recorded `instruction=''` as the test id.
        lines = ["FAIL: test_offline (tests.test_a.Case.test_offline) "
                 "(instruction='')",
                 "FAIL: test_warm (tests.test_a.Case.test_warm)"]

        self.assertEqual(["tests.test_a.Case.test_offline",
                          "tests.test_a.Case.test_warm"],
                         run_tests.failed_test_ids(lines))

    def test_the_test_count_is_read_from_the_summary(self):
        self.assertEqual(12, run_tests.tests_run(["...", "Ran 12 tests in 3.1s"]))
        self.assertEqual(0, run_tests.tests_run(["no summary"]))

    def test_data_dir_and_coverage_default_follow_configured_data_dir(self):
        import json as _json
        import tempfile
        from pathlib import Path as _Path
        from scripts import coverage_report

        with tempfile.TemporaryDirectory(prefix="vave-paths-") as tmp:
            tmp_path = _Path(tmp)
            cfg = tmp_path / "config.json"
            custom = tmp_path / "custom-data"
            cfg.write_text(_json.dumps({"vave_data_dir": str(custom)}),
                           encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=False), \
                    mock.patch.object(run_tests, "ROOT", tmp_path):
                os.environ.pop("VAVE_DATA_DIR", None)
                self.assertEqual(custom, run_tests.data_dir())

            with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": str(custom)}):
                self.assertEqual(custom / "coverage.json",
                                 coverage_report._default_out_path())


class RunLockReportTests(VaveTestCase):
    """A gate that waits on another run must say so, not sit silent."""

    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")
        self.lock = Path(self.temp_dir) / "run.lock"

    def test_a_free_lock_is_not_held(self):
        self.assertFalse(run_tests.lock_is_held(self.lock))

    def test_a_held_lock_is_seen_before_waiting(self):
        from assistant.filelock import hold

        with hold(self.lock, timeout=1):
            self.assertTrue(run_tests.lock_is_held(self.lock))

    def test_the_wait_line_names_the_lock(self):
        holder = mock.Mock()
        holder.__enter__ = mock.Mock()
        holder.__exit__ = mock.Mock(return_value=False)

        def fake_hold(path, timeout=10.0):
            if timeout == 0:
                raise TimeoutError("held")
            return holder

        output = io.StringIO()
        with mock.patch("assistant.filelock.hold", side_effect=fake_hold), \
                mock.patch.dict(os.environ,
                                {"VAVE_TEST_RUN_LOCK": str(self.lock)}), \
                contextlib.redirect_stdout(output):
            with run_tests.test_run_lock(timeout=1):
                pass

        self.assertIn("waiting: another run holds", output.getvalue())


class FailureDetailTests(VaveTestCase):
    """The history keeps why a test failed, not only its name."""

    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")

    LINES = [
        "....",
        "======================================================================",
        "FAIL: test_offline (tests.test_a.Case.test_offline)",
        "----------------------------------------------------------------------",
        "Traceback (most recent call last):",
        "  File \"x.py\", line 5, in test_offline",
        "    self.assertEqual(1, 2)",
        "AssertionError: 1 != 2",
        "",
        "======================================================================",
        "ERROR: test_warm (tests.test_a.Case.test_warm)",
        "----------------------------------------------------------------------",
        "Traceback (most recent call last):",
        "RuntimeError: camera busy",
        "",
        "Ran 2 tests in 0.1s",
        "FAILED (failures=1, errors=1)",
    ]

    def test_the_reason_of_each_failure_is_kept(self):
        details = run_tests.failure_details(self.LINES)

        self.assertIn("AssertionError: 1 != 2", details["tests.test_a.Case.test_offline"])
        self.assertIn("RuntimeError: camera busy", details["tests.test_a.Case.test_warm"])
        self.assertNotIn("Ran 2 tests", details["tests.test_a.Case.test_warm"])

    def test_only_the_tail_of_a_long_traceback_is_kept(self):
        lines = ["FAIL: test_x (tests.a.C.t)", "----"] + \
            [f"line {n}" for n in range(20)]

        kept = run_tests.failure_details(lines, limit=3)["tests.a.C.t"]

        self.assertEqual("line 17\nline 18\nline 19", kept)

    def test_a_run_without_failures_keeps_nothing(self):
        self.assertEqual({}, run_tests.failure_details(["Ran 3 tests in 0.1s",
                                                        "OK"]))

    def test_record_run_keeps_the_reasons(self):
        path = Path(self.temp_dir) / "history.json"

        recorded = run_tests.record_run(
            "fast", 2, ["tests.a.C.t"], status=1, path=path,
            details={"tests.a.C.t": "AssertionError: 1 != 2"})

        self.assertEqual("AssertionError: 1 != 2",
                         recorded[-1]["details"]["tests.a.C.t"])


class DeadRunTests(VaveTestCase):
    """A run that died before its summary must still say what happened."""

    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")

    def test_a_killed_run_records_the_exit_code_and_last_line(self):
        note = run_tests.dead_run_note(["", "Traceback (most recent call last):",
                                        "KeyboardInterrupt"], 1)

        self.assertIn("no test summary", note)
        self.assertIn("exit 1", note)
        self.assertIn("KeyboardInterrupt", note)

    def test_a_clean_run_gets_no_note(self):
        self.assertEqual("", run_tests.dead_run_note(["Ran 5 tests"], 0))

    def test_a_silent_run_still_says_the_exit_code(self):
        self.assertEqual("no test summary; exit 3",
                         run_tests.dead_run_note([], 3))

    def test_record_run_keeps_the_note_and_omits_an_empty_one(self):
        path = Path(self.temp_dir) / "history.json"

        recorded = run_tests.record_run("fast", 0, [], status=1, path=path,
                                        note="no test summary; exit 1")
        plain = run_tests.record_run("fast", 5, [], status=0, path=path)

        self.assertEqual("no test summary; exit 1", recorded[-1]["note"])
        self.assertNotIn("note", plain[-1])


class ModuleSetTests(VaveTestCase):
    """--fast and --slow are the two halves of one list, not two lists."""

    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")
        self.root = Path(self.temp_dir)
        (self.root / "tests").mkdir()
        for name in ("test_gui_app.py", "test_api_route.py", "test_notes.py",
                     "test_helpers.py"):
            (self.root / "tests" / name).write_text("", encoding="utf-8")

    def test_the_slow_set_can_be_asked_for_by_name_alone(self):
        with mock.patch.object(run_tests, "ROOT", self.root):
            self.assertEqual(["tests.test_api_route", "tests.test_gui_app"],
                             run_tests.modules(slow=True))

    def _modules(self, fast=False, slow=False):
        with mock.patch.object(run_tests, "ROOT", self.root):
            return run_tests.modules(fast=fast, slow=slow)

    def test_fast_skips_the_slow_modules(self):
        self.assertEqual(["tests.test_helpers", "tests.test_notes"],
                         self._modules(fast=True))

    def test_slow_is_exactly_what_fast_skips(self):
        self.assertEqual(["tests.test_api_route", "tests.test_gui_app"],
                         self._modules(slow=True))

    def test_the_two_halves_add_up_to_the_full_set(self):
        fast = self._modules(fast=True)
        slow = self._modules(slow=True)

        self.assertEqual([], sorted(set(fast) & set(slow)))
        self.assertEqual(sorted(self._modules()), sorted(fast + slow))

    def test_fast_and_slow_together_are_refused(self):
        with contextlib.redirect_stderr(io.StringIO()) as error:
            with self.assertRaises(SystemExit) as raised:
                run_tests.main(["--fast", "--slow"])

        self.assertEqual(2, raised.exception.code)
        self.assertIn("pick one", error.getvalue())


class SkipTelemetryTests(VaveTestCase):
    """Skipped test ids and reasons are captured cleanly from runner output."""

    def setUp(self):
        super().setUp()
        if run_tests is None:
            self.skipTest("scripts/run_tests.py is not present")

    def test_skipped_tests_extracts_single_and_multiline_skips(self):
        lines = [
            "test_mac_only (tests.test_a.Case.test_mac_only) ... skipped 'requires macOS'",
            'test_multi (tests.test_b.Case.test_multi) ... ',
            "noisy setup log",
            'skipped "clean \'desktop\' needed"',
            "test_ok (tests.test_a.Case.test_ok) ... ok",
            "Ran 3 tests in 0.1s",
        ]
        found = run_tests.skipped_tests(lines)
        self.assertEqual(
            [
                {"test": "tests.test_a.Case.test_mac_only", "reason": "requires macOS"},
                {"test": "tests.test_b.Case.test_multi", "reason": "clean 'desktop' needed"},
            ],
            found,
        )

    def test_record_run_and_main_preserve_skipped_details_and_pass_verbose(self):
        path = Path(self.temp_dir) / "history.json"
        output = [
            "test_one (tests.fake.Case.test_one) ... skipped 'optional dependency missing'",
            "Ran 1 test in 0.01s",
            "OK (skipped=1)",
        ]
        stdout = io.StringIO()
        with mock.patch.object(run_tests, "relaunch_in_venv", return_value=None), \
                mock.patch.object(run_tests, "modules", return_value=["tests.fake"]), \
                mock.patch.object(run_tests, "run_suite", return_value=(0, output)) as run_suite, \
                mock.patch.object(run_tests, "config_fingerprint", return_value={}), \
                mock.patch.object(run_tests, "data_snapshot", return_value=set()), \
                mock.patch.object(run_tests, "data_state", return_value={}), \
                mock.patch.object(run_tests, "load_quarantine", return_value=[]), \
                mock.patch.object(run_tests, "test_run_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(run_tests, "history_path", return_value=path), \
                contextlib.redirect_stdout(stdout):
            status = run_tests.main(["--fast"])

        self.assertEqual(0, status)
        cmd = run_suite.call_args.args[0]
        self.assertIn("-v", cmd)
        self.assertIn("[tests] skipped: 1 test(s):", stdout.getvalue())
        self.assertIn("tests.fake.Case.test_one -- optional dependency missing", stdout.getvalue())
        saved = run_tests.load_history(path)
        self.assertEqual(
            [{"test": "tests.fake.Case.test_one", "reason": "optional dependency missing"}],
            saved[-1]["skipped"],
        )


if __name__ == "__main__":
    unittest.main()
