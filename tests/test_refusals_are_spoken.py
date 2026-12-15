"""A refused destructive request must be said out loud.

Three voice handlers swallowed the guard's refusal with a bare ``pass``:
clear my notes, shut down, restart. The action was correctly blocked, and the
person heard nothing - so a refusal looked exactly like a command that was
never heard, and they tried again.

One handler (the coding workflow) already speaks its refusal. These pin the
same answer for the three that did not.
"""

import unittest
from unittest import mock

from assistant import commands, guard
from tests.support import VaveTestCase


class SpokenRefusalTests(VaveTestCase):
    def _run(self, command):
        spoken = []
        with mock.patch.object(commands, "speak",
                               side_effect=spoken.append), \
                mock.patch.object(guard, "call",
                                  side_effect=guard.ToolDenied("denied")), \
                mock.patch.object(commands, "_record_usage"):
            handled = commands.execute_command(command)
        return handled, " ".join(str(line) for line in spoken)

    def test_a_refused_shutdown_says_why(self):
        handled, said = self._run("shutdown the computer")

        self.assertTrue(handled)
        self.assertIn("shutting down", said.lower())
        self.assertIn("not allowed", said.lower())

    def test_a_refused_restart_says_why(self):
        handled, said = self._run("restart the computer")

        self.assertTrue(handled)
        self.assertIn("restarting", said.lower())
        self.assertIn("not allowed", said.lower())

    def test_a_refused_note_clear_says_why(self):
        handled, said = self._run("clear my notes")

        self.assertTrue(handled)
        self.assertIn("notes", said.lower())
        self.assertIn("not allowed", said.lower())

    def test_a_refused_coding_workflow_says_why(self):
        handled, said = self._run("implement a small helper")

        self.assertTrue(handled)
        self.assertIn("coding workflow", said.lower())
        self.assertIn("not allowed", said.lower())

    def test_a_normal_refusal_line_is_not_spoken_when_the_call_is_allowed(self):
        spoken = []
        with mock.patch.object(commands, "speak",
                               side_effect=spoken.append), \
                mock.patch.object(guard, "call", return_value=None), \
                mock.patch.object(commands, "_record_usage"):
            handled = commands.execute_command("shutdown the computer")

        self.assertTrue(handled)
        self.assertNotIn("not allowed", " ".join(str(s) for s in spoken).lower())


if __name__ == "__main__":
    unittest.main()
