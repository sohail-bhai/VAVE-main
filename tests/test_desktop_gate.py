"""The desktop release gate keeps its three kinds of results apart.

The gate's report is the product here: a fixture failure is a code defect,
a live app failure is this machine's desktop, and a model failure is the
local Ollama. These pins hold the report apart, hold the preflight's plain
failure messages together, and hold every gate target to being a real,
collectable test - the "the fixtures run in CI" claim rests on the same
targets the suite discovers.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

_GATE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "run_desktop_gate.py"
_spec = importlib.util.spec_from_file_location("vave_run_desktop_gate", _GATE_PATH)
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def _row(target="tests.x", status="PASS", tests=3, seconds=1.5):
    return {"target": target, "status": status, "tests": tests,
            "seconds": seconds, "output": ""}


def _tags(*names):
    """A fake /api/tags answer carrying the given model names."""
    payload = json.dumps({"models": [{"name": name} for name in names]}).encode()

    def urlopen(url, timeout=None):
        @contextlib.contextmanager
        def response():
            yield io.BytesIO(payload)
        return response()
    return urlopen


class GateTargetTests(unittest.TestCase):
    def test_every_gate_target_collects_real_tests(self):
        """The report's targets are runnable tests, not names drifting away."""
        loader = unittest.TestLoader()
        targets = ([target for target, _ in gate.FIXTURE_TARGETS]
                   + [target for target, _ in gate.LIVE_TARGETS]
                   + [gate.MODEL_TARGET])
        for target in targets:
            suite = loader.loadTestsFromName(target)
            self.assertGreater(suite.countTestCases(), 0,
                               f"{target} collects no tests")

    def test_the_fixtures_and_the_live_apps_share_no_target(self):
        fixtures = {target for target, _ in gate.FIXTURE_TARGETS}
        live = {target for target, _ in gate.LIVE_TARGETS}
        self.assertFalse(fixtures & live)
        self.assertNotIn(gate.MODEL_TARGET, fixtures | live)


class ReportTests(unittest.TestCase):
    def test_the_report_separates_fixtures_model_and_live_apps(self):
        report = gate.build_report([
            {"title": "fixtures", "status": "PASS", "note": "deterministic",
             "rows": [_row("tests.test_desktop_native.NativeDesktopGate")],
             "detail": ""},
            {"title": "live apps", "status": "NOT RUN", "note": "real apps",
             "rows": [], "detail": "skipped: --skip-live"},
            {"title": "real model (qwen2.5:3b)", "status": "FAIL",
             "note": "the local Ollama tier",
             "rows": [], "detail": "Ollama is not answering at http://x. "
                                  "Start it with 'ollama serve' and rerun."},
        ])
        self.assertIn("fixtures  [PASS]", report)
        self.assertIn("live apps  [NOT RUN]", report)
        self.assertIn("real model (qwen2.5:3b)  [FAIL]", report)
        self.assertLess(report.index("fixtures"), report.index("live apps"))
        self.assertLess(report.index("live apps"), report.index("real model"))
        # A model failure's reason reaches the report itself, not only a log.
        self.assertIn("ollama serve", report)

    def test_exit_code_is_zero_only_when_everything_that_ran_passed(self):
        ok = {"status": "PASS"}
        not_run = {"status": "NOT RUN"}
        self.assertEqual(0, gate.exit_code([ok, not_run, ok]))
        self.assertEqual(1, gate.exit_code([ok, {"status": "FAIL"}, not_run]))

    def test_a_hung_target_is_a_failure_not_a_hung_gate(self):
        def wedged(*args, **kwargs):
            raise subprocess.TimeoutExpired(args[0] if args else "x", 30)
        with mock.patch.object(gate.subprocess, "run", wedged):
            row = gate.run_target(Path("python"), "tests.x", {}, Path("."))
        self.assertEqual(row["status"], "FAIL")
        self.assertIn("timed out", row["output"])
        self.assertIn("report", row["output"])


class PreflightTests(unittest.TestCase):
    def test_a_missing_ollama_says_how_to_start_it(self):
        def refuse(url, timeout=None):
            raise urllib.error.URLError("connection refused")
        with mock.patch.object(gate, "urlopen", refuse):
            problem = gate.ollama_preflight("qwen2.5:3b")
        self.assertIsNotNone(problem)
        self.assertIn("not answering", problem)
        self.assertIn("ollama serve", problem)

    def test_a_missing_model_says_how_to_pull_it_and_what_exists(self):
        with mock.patch.object(gate, "urlopen", _tags("phi4:latest")):
            problem = gate.ollama_preflight("qwen2.5:3b")
        self.assertIsNotNone(problem)
        self.assertIn("not installed", problem)
        self.assertIn("ollama pull qwen2.5:3b", problem)
        self.assertIn("phi4:latest", problem)

    def test_an_installed_model_passes(self):
        with mock.patch.object(gate, "urlopen", _tags("qwen2.5:3b")):
            self.assertIsNone(gate.ollama_preflight("qwen2.5:3b"))

    def test_an_untagged_name_matches_a_tagged_install(self):
        with mock.patch.object(gate, "urlopen", _tags("qwen2.5:3b:latest")):
            self.assertIsNone(gate.ollama_preflight("qwen2.5"))
        with mock.patch.object(gate, "urlopen", _tags("qwen2.5:7b")):
            self.assertIsNotNone(gate.ollama_preflight("qwen2.5:3b"))


class WarmupTests(unittest.TestCase):
    def test_a_model_that_answers_the_warm_round_trip_passes(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"content": "ready"}):
            self.assertIsNone(gate.warm_model("qwen2.5:3b"))

    def test_a_model_that_does_not_answer_says_so(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value=None):
            problem = gate.warm_model("qwen2.5:3b")
        self.assertIn("no answer", problem)
        self.assertIn("Ollama", problem)

    def test_a_model_that_cannot_load_says_so(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        side_effect=OSError("out of memory")):
            problem = gate.warm_model("qwen2.5:3b")
        self.assertIn("did not answer", problem)
        self.assertIn("out of memory", problem)


if __name__ == "__main__":
    unittest.main()