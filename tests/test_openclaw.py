"""Tests for the optional OpenClaw worker bridge.

The bridge is the part that can silently lie: a delegation that did not happen
must read as a failure, and a missing install must not raise. These tests pin
both, plus the envelope parsing that stands between the CLI's log noise and a
usable reply.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

import assistant.ai_brain as ai_brain
import assistant.openclaw as openclaw

ENVELOPE = {
    "ok": True,
    "result": {
        "meta": {"runner": "embedded", "model": "qwen2.5:3b"},
        "finalAssistantMessageRawText": "OPENCLAW_OK",
    },
}


def _completed(stdout="", stderr="", returncode=0):
    return mock.MagicMock(stdout=stdout, stderr=stderr, returncode=returncode)


class DiscoveryTests(unittest.TestCase):
    def test_the_configured_path_wins(self):
        with mock.patch("assistant.config.get_setting",
                        return_value=r"C:\tools\openclaw.cmd"), \
                mock.patch.object(Path, "is_file", return_value=True):
            self.assertEqual(openclaw.find_cli(),
                             Path(r"C:\tools\openclaw.cmd"))

    def test_a_missing_install_is_not_an_error(self):
        with mock.patch("assistant.config.get_setting", return_value=""), \
                mock.patch.object(Path, "is_file", return_value=False), \
                mock.patch("assistant.openclaw.shutil.which", return_value=None):
            self.assertIsNone(openclaw.find_cli())
            self.assertFalse(openclaw.available())

    def test_version_is_the_bare_number(self):
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch("assistant.openclaw.subprocess.run",
                           return_value=_completed("OpenClaw 2026.11.7 (e31bbf0)\n")):
            self.assertEqual(openclaw.version(), "2026.11.7")

    def test_a_cli_that_cannot_answer_has_no_version(self):
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch("assistant.openclaw.subprocess.run",
                           side_effect=OSError("not executable")):
            self.assertEqual(openclaw.version(), "")


class EnvelopeTests(unittest.TestCase):
    def test_log_lines_around_the_json_are_ignored(self):
        noisy = ("[agent/embedded] prep stages: runId=x\n"
                 + json.dumps(ENVELOPE) + "\n[agent] run finished\n")
        self.assertEqual(openclaw._final_text(openclaw._parse_envelope(noisy)),
                         "OPENCLAW_OK")

    def test_junk_is_not_a_reply(self):
        self.assertIsNone(openclaw._parse_envelope("no json here"))

    def test_the_agent_exec_final_field_is_read(self):
        self.assertEqual(openclaw._final_text({"ok": True, "final": "EXEC"}),
                         "EXEC")


def _popen_factory(stdout_text="", stderr_text="", times_out=False):
    """A fake at the Popen seam (run_task writes CLI output to files).

    Records every call so the tests can inspect command and environment.
    pid 999999 cannot belong to anyone, so the timeout tree-kill is inert.
    """
    calls = []

    class FakeProcess:
        pid = 999999
        returncode = 0

        def __init__(self, args, **kwargs):
            calls.append((args, kwargs))
            for handle, text in ((kwargs.get("stdout"), stdout_text),
                                 (kwargs.get("stderr"), stderr_text)):
                if hasattr(handle, "write"):
                    handle.write(text)

        def wait(self, timeout=None):
            if times_out:
                raise __import__("subprocess").TimeoutExpired("cli", timeout or 1)
            return self.returncode

    return FakeProcess, calls


class RunTaskTests(unittest.TestCase):
    def test_a_successful_run_returns_the_reply(self):
        process, calls = _popen_factory(stdout_text=json.dumps(ENVELOPE))
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch("assistant.openclaw.subprocess.Popen", process):
            result = openclaw.run_task("say openclaw ok")
        self.assertTrue(result["ok"])
        self.assertEqual(result["output"], "OPENCLAW_OK")
        command = calls[0][0]
        self.assertIn("agent", command)
        self.assertIn("exec", command)
        self.assertIn("--isolated", command)
        self.assertIn("--message-file", command)

    def test_the_configured_local_model_is_used_by_default(self):
        process, calls = _popen_factory(stdout_text=json.dumps(ENVELOPE))
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch("assistant.config.get_setting",
                           return_value="qwen2.5:3b"), \
                mock.patch("assistant.openclaw.subprocess.Popen", process):
            openclaw.run_task("say ok")
        command = calls[0][0]
        self.assertIn("--model", command)
        self.assertIn("ollama/qwen2.5:3b", command)

    def test_the_local_ollama_marker_is_supplied(self):
        process, calls = _popen_factory(stdout_text=json.dumps(ENVELOPE))
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch.dict("os.environ", {}, clear=True), \
                mock.patch("assistant.openclaw.subprocess.Popen", process):
            openclaw.run_task("say ok")
        self.assertEqual(calls[0][1]["env"]["OLLAMA_API_KEY"],
                         openclaw.LOCAL_OLLAMA_MARKER)

    def test_a_failed_envelope_is_a_failure(self):
        payload = {"ok": False, "error": {"message": "Unknown model: nope"}}
        process, _calls = _popen_factory(stdout_text=json.dumps(payload))
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch("assistant.openclaw.subprocess.Popen", process):
            result = openclaw.run_task("do something")
        self.assertFalse(result["ok"])
        self.assertIn("Unknown model", result["error"])

    def test_a_missing_install_says_how_to_install(self):
        with mock.patch.object(openclaw, "find_cli", return_value=None):
            result = openclaw.run_task("do something")
        self.assertFalse(result["ok"])
        self.assertIn("npm install", result["error"])

    def test_a_timeout_is_reported_not_raised(self):
        process, _calls = _popen_factory(times_out=True)
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch("assistant.openclaw.subprocess.Popen", process):
            result = openclaw.run_task("do something", timeout=1)
        self.assertFalse(result["ok"])
        self.assertIn("did not finish", result["error"])

    def test_an_empty_task_is_refused(self):
        self.assertFalse(openclaw.run_task("   ")["ok"])

    def test_the_tool_answer_reads_as_failure_when_it_failed(self):
        with mock.patch.object(openclaw, "run_task",
                               return_value={"ok": False, "error": "no install"}):
            answer = openclaw.ask_openclaw("do something")
        self.assertTrue(answer.startswith("FAILED:"))
        self.assertFalse(ai_brain._result_ok(answer))


class BackgroundTests(unittest.TestCase):
    class _ImmediateThread:
        """Run the worker on start(), so the test never races the thread."""
        def __init__(self, target=None, daemon=None, name=None):
            self._target = target

        def start(self):
            self._target()

    def test_a_background_job_starts_and_records_its_outcome(self):
        recorded = {}
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch.object(openclaw, "run_task",
                                  return_value={"ok": True, "output": "done"}), \
                mock.patch.object(openclaw.threading, "Thread",
                                  self._ImmediateThread), \
                mock.patch("assistant.task_journal.record_task_attempt",
                           side_effect=lambda **kwargs: recorded.update(kwargs)):
            reply = openclaw.ask_openclaw("tidy my downloads", background=True)
        self.assertIn("background", reply)
        self.assertEqual(recorded["outcome"], "completed")
        self.assertEqual(recorded["origin"], "openclaw")
        self.assertIn("ask_openclaw", recorded["tools_run"])

    def test_a_background_job_that_failed_is_recorded_as_an_error(self):
        recorded = {}
        with mock.patch.object(openclaw, "find_cli", return_value=Path("cli")), \
                mock.patch.object(openclaw, "run_task",
                                  return_value={"ok": False, "error": "boom"}), \
                mock.patch.object(openclaw.threading, "Thread",
                                  self._ImmediateThread), \
                mock.patch("assistant.task_journal.record_task_attempt",
                           side_effect=lambda **kwargs: recorded.update(kwargs)):
            openclaw.ask_openclaw("tidy my downloads", background=True)
        self.assertEqual(recorded["outcome"], "error")
        self.assertEqual(recorded["reason"], "boom")

    def test_a_background_job_without_an_install_is_refused(self):
        with mock.patch.object(openclaw, "find_cli", return_value=None):
            reply = openclaw.ask_openclaw("tidy my downloads", background=True)
        self.assertTrue(reply.startswith("FAILED:"))


class ToolWiringTests(unittest.TestCase):
    def test_naming_openclaw_offers_the_tool(self):
        names = [tool["function"]["name"]
                 for tool in ai_brain.select_tools(
                     "ask openclaw to summarise my downloads folder")]
        self.assertIn("ask_openclaw", names)

    def test_the_tool_can_actually_be_called(self):
        self.assertIn("ask_openclaw", ai_brain.AVAILABLE_FUNCTIONS)

    def test_delegation_is_guarded_as_sensitive(self):
        from assistant import guard
        from assistant.control.capabilities import capability_for_tool

        self.assertEqual(capability_for_tool("ask_openclaw"), "agent.delegate")
        self.assertEqual(guard.tier_of("ask_openclaw"), "sensitive")


if __name__ == "__main__":
    unittest.main()
