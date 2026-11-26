"""Offline routing latency benchmark (scripts/latency_bench.py, R5.1 prep)."""

import importlib.util
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH_PATH = os.path.join(ROOT, "scripts", "latency_bench.py")


def _load_bench():
    spec = importlib.util.spec_from_file_location("latency_bench", BENCH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _load_bench()


class PercentileTests(unittest.TestCase):
    def test_nearest_rank_on_a_known_list(self):
        values = list(range(1, 21))  # 1..20
        self.assertEqual(bench.percentile(values, 50), 10)
        self.assertEqual(bench.percentile(values, 95), 19)
        self.assertEqual(bench.percentile(values, 100), 20)

    def test_order_of_input_does_not_matter(self):
        self.assertEqual(bench.percentile([5, 1, 4, 2, 3], 95), 5)

    def test_single_sample(self):
        self.assertEqual(bench.percentile([7.5], 95), 7.5)

    def test_empty_input_is_refused_not_zero(self):
        # An empty run must never read as a fast one.
        with self.assertRaises(ValueError):
            bench.percentile([], 95)


class BenchmarkRunTests(unittest.TestCase):
    def test_every_command_gets_one_sample_per_round(self):
        import tempfile

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data_dir:
            previous = os.environ.get("TEJAS_DATA_DIR")
            os.environ["TEJAS_DATA_DIR"] = data_dir
            try:
                samples = bench.run_bench(reps=2)
            finally:
                if previous is None:
                    os.environ.pop("TEJAS_DATA_DIR", None)
                else:
                    os.environ["TEJAS_DATA_DIR"] = previous
        self.assertEqual(len(bench.BENCH_COMMANDS), 20)
        self.assertEqual(set(samples), set(bench.BENCH_COMMANDS))
        for command, values in samples.items():
            self.assertEqual(len(values), 2, command)
            self.assertTrue(all(value >= 0 for value in values), command)

    def test_table_reports_every_command_and_an_overall_row(self):
        fake = {command: [0.001, 0.002] for command in bench.BENCH_COMMANDS}
        table, overall_p95 = bench.format_table(fake)
        for command in bench.BENCH_COMMANDS:
            self.assertIn(command[:42], table)
        self.assertIn("all routes", table)
        self.assertAlmostEqual(overall_p95, 2.0)

    def test_main_exit_code_follows_the_budget(self):
        import contextlib
        import io

        original = bench.run_bench
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                bench.run_bench = lambda reps: {c: [0.001] for c in bench.BENCH_COMMANDS}
                self.assertEqual(bench.main(["--reps", "1"]), 0)
                bench.run_bench = lambda reps: {c: [0.2] for c in bench.BENCH_COMMANDS}
                self.assertEqual(bench.main(["--reps", "1"]), 1)
        finally:
            bench.run_bench = original

    def test_zero_reps_is_refused(self):
        import contextlib
        import io

        # argparse prints its usage line to stderr; keep the test output clean.
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                bench.main(["--reps", "0"])


class RoutingBudgetTests(unittest.TestCase):
    def test_routing_p95_is_under_the_budget(self):
        # Routing is string matching with every side effect stubbed; a p95
        # over the budget here is a regression in the router, not machine noise.
        samples = bench.run_bench(reps=5)
        values = [v * 1000 for vals in samples.values() for v in vals]
        self.assertLess(bench.percentile(values, 95), bench.ROUTING_P95_BUDGET_MS)


class NoAudioEngineTests(unittest.TestCase):
    def test_bench_never_loads_an_audio_engine(self):
        # Run in a clean interpreter so modules loaded by this test process
        # cannot hide an engine import made by the bench.
        code = (
            "import importlib.util, sys, os, tempfile\n"
            f"spec = importlib.util.spec_from_file_location('b', {BENCH_PATH!r})\n"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "m.main(['--reps', '1'])\n"
            "bad = [n for n in ('pyttsx3', 'speech_recognition', 'pyaudio', "
            "'pyautogui', 'sounddevice') if n in sys.modules]\n"
            "print('AUDIO_ENGINES=' + ','.join(bad))\n"
        )
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                capture_output=True, text=True, timeout=240,
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        report = [line for line in result.stdout.splitlines()
                  if line.startswith("AUDIO_ENGINES=")]
        self.assertEqual(report, ["AUDIO_ENGINES="])


if __name__ == "__main__":
    unittest.main()
