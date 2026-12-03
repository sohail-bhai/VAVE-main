"""Tests for scripts/bench_cold_start.py deterministic benchmark harness."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest import mock

from scripts import bench_cold_start


class ColdStartBenchTests(unittest.TestCase):
    def test_run_benchmark_returns_expected_probe_summary(self):
        fake_timings = {
            "import assistant.config": 12.4,
            "import gui.app": 315.8,
        }
        report = bench_cold_start.run_benchmark(
            probes=[
                ("import_config", "import assistant.config"),
                ("import_gui_app", "import gui.app"),
            ],
            measurer=lambda stmt: fake_timings[stmt],
        )
        self.assertEqual(315.8, report["gui_app_import_ms"])
        self.assertEqual(2, len(report["probes"]))
        self.assertEqual("import_config", report["probes"][0]["probe"])

    def test_cli_json_flag_emits_valid_json(self):
        buf = io.StringIO()
        sample = {"probes": [{"probe": "import_gui_app", "ms": 200.0}], "gui_app_import_ms": 200.0, "elapsed_wall_s": 0.1}
        with mock.patch("scripts.bench_cold_start.run_benchmark", return_value=sample):
            with redirect_stdout(buf):
                rc = bench_cold_start.main(["--json"])
        self.assertEqual(0, rc)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(200.0, parsed["gui_app_import_ms"])


if __name__ == "__main__":
    unittest.main()
