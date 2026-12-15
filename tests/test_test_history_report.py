"""The history report must see every checkout, and call a flake a flake."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock


from tests.support import VaveTestCase

try:
    from scripts import test_history_report as report
except ImportError:  # a checkout without the scripts folder
    report = None


def _write(root: Path, runs) -> Path:
    folder = root / "data"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "test_history.json"
    path.write_text(json.dumps({"runs": runs}), encoding="utf-8")
    return path


class HistoryReportTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        if report is None:
            self.skipTest("scripts/test_history_report.py is not present")

    def test_two_checkouts_are_read_as_one_list_oldest_first(self):
        first, second = Path(self.temp_dir) / "a", Path(self.temp_dir) / "b"
        _write(first, [{"when": "2026-12-01T10:00:00", "set": "full",
                        "ran": 10, "failed": []}])
        _write(second, [{"when": "2026-12-02T10:00:00", "set": "fast",
                         "ran": 8, "failed": ["tests.x.C.test_y"]}])

        merged = report.collect(report.read_all([first, second]))

        self.assertEqual(["2026-12-01T10:00:00", "2026-12-02T10:00:00"],
                         [run["when"] for run in merged])
        self.assertEqual(["a", "b"], [run["where"] for run in merged])

    def test_a_missing_or_broken_history_is_skipped(self):
        folder = Path(self.temp_dir) / "broken"
        (folder / "data").mkdir(parents=True)
        (folder / "data" / "test_history.json").write_text("{not json",
                                                           encoding="utf-8")

        self.assertEqual([], report.read_all([folder]))
        self.assertEqual([], report.read_all([Path(self.temp_dir) / "none"]))

    def test_a_test_that_passed_sometimes_is_flaky(self):
        runs = [
            {"when": "1", "failed": ["tests.a.C.t"]},
            {"when": "2", "failed": []},
            {"when": "3", "failed": ["tests.a.C.t"]},
        ]

        self.assertEqual(["tests.a.C.t"], report.flaky_tests(runs))

    def test_a_test_that_always_fails_is_broken_not_flaky(self):
        runs = [{"when": str(n), "failed": ["tests.a.C.t"]} for n in range(3)]

        self.assertEqual([], report.flaky_tests(runs))

    def test_the_report_names_the_checkout_of_each_run(self):
        runs = [{"when": "2026-12-01T10:00:00", "set": "fast", "ran": 5,
                 "failed": [], "where": "vave-main"}]

        lines = report.summarise(runs)

        self.assertIn("vave-main", "\n".join(lines))
        self.assertIn("no test both passed and failed", "\n".join(lines))

    def test_limit_shows_only_the_newest_runs(self):
        runs = [{"when": str(n), "set": "fast", "ran": 1, "failed": [],
                 "where": "w"} for n in range(10)]

        lines = report.summarise(runs, limit=3)

        self.assertEqual(1 + 3 + 1, len(lines))

    def test_a_dead_run_shows_the_note_that_explains_it(self):
        runs = [{"when": "2026-12-14T23:51:58", "set": "full", "ran": 0,
                 "failed": [], "status": 1, "where": "w",
                 "note": "no test summary; exit 1"}]

        lines = report.summarise(runs)

        self.assertIn("no test summary; exit 1", "\n".join(lines))

    def test_failing_ids_are_named_with_their_run(self):
        runs = [{"when": "2026-12-14T23:25:38", "failed": ["tests.a.C.t"],
                 "where": "w"},
                {"when": "2026-12-14T23:26:00", "failed": [], "where": "w"}]

        self.assertEqual(["2026-12-14T23:25:38  w  tests.a.C.t"],
                         report.failure_lines(runs))

    def test_the_failed_flag_prints_one_line_per_failing_test(self):
        runs = [{"when": "1", "failed": ["tests.a.C.t", "tests.b.D.u"],
                 "where": "w"}]
        output = io.StringIO()
        with mock.patch.object(report, "collect", return_value=runs), \
                redirect_stdout(output):
            status = report.main(["--failed"])

        self.assertEqual(0, status)
        self.assertEqual(2, len(output.getvalue().strip().splitlines()))

    def test_the_failed_flag_says_so_when_nothing_failed(self):
        output = io.StringIO()
        with mock.patch.object(report, "collect",
                               return_value=[{"when": "1", "failed": [],
                                              "where": "w"}]), \
                redirect_stdout(output):
            report.main(["--failed"])

        self.assertIn("no failing test", output.getvalue())

    def test_the_flaky_flag_prints_only_test_ids(self):
        runs = [{"when": "1", "failed": ["tests.a.C.t"], "where": "w"},
                {"when": "2", "failed": [], "where": "w"}]
        output = io.StringIO()
        with mock.patch.object(report, "collect", return_value=runs), \
                redirect_stdout(output):
            status = report.main(["--flaky"])

        self.assertEqual(0, status)
        self.assertEqual("tests.a.C.t", output.getvalue().strip())

    def test_a_machine_without_history_says_so_and_passes(self):
        output = io.StringIO()
        with mock.patch.object(report, "collect", return_value=[]), \
                redirect_stdout(output):
            status = report.main([])

        self.assertEqual(0, status)
        self.assertIn("no test_history.json", output.getvalue())


if __name__ == "__main__":
    unittest.main()
