"""One guarded, deadline-bounded command runner.

`system_tasks.run_terminal_command` always had both a `shell_guard` in front
and a timeout behind; a call that started its own `subprocess` got neither.
These tests pin the shared helper, and the callers that now use it.
"""

import subprocess
import sys
import unittest

from assistant import shell_timeout


def _python(code):
    return [sys.executable, "-c", code]


class ShellTimeoutTests(unittest.TestCase):

    def test_a_list_runs_without_a_shell(self):
        result = shell_timeout.run(_python("print('hello')"), timeout=30)

        self.assertEqual(0, result.returncode)
        self.assertEqual("hello", result.stdout.strip())

    def test_the_guard_refuses_a_known_disaster(self):
        with self.assertRaises(shell_timeout.ShellRefused):
            shell_timeout.run("rm -rf /", timeout=5)

    def test_a_string_runs_through_the_shell(self):
        result = shell_timeout.run("echo hello", timeout=30)

        self.assertIn("hello", result.stdout)

    def test_a_wedged_command_is_killed_at_the_deadline(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            shell_timeout.run(_python("import time; time.sleep(5)"), timeout=1)

    def test_a_caller_may_name_its_own_streams(self):
        result = shell_timeout.run(
            _python("import sys; sys.stderr.write('note\\n')"),
            timeout=30, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE)

        self.assertIn("note", result.stderr)


class DevToolsShellTests(unittest.TestCase):

    def test_a_wedged_tool_command_reports_a_timeout_instead_of_hanging(self):
        from assistant.dev_tools import _run_shell

        out, err, code = _run_shell(
            _python("import time; time.sleep(5)"), timeout=1)

        self.assertEqual("", out)
        self.assertIn("timed out", err)
        self.assertEqual(1, code)

    def test_a_guarded_refusal_is_returned_as_text(self):
        from assistant.dev_tools import _run_shell

        out, err, code = _run_shell("rm -rf /", timeout=5)

        self.assertEqual("", out)
        self.assertNotEqual(0, code)
        self.assertTrue(err)


if __name__ == "__main__":
    unittest.main()
