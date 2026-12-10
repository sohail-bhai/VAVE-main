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


if __name__ == "__main__":
    unittest.main()
