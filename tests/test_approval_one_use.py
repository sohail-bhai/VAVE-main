"""A one-use approval authorizes at most one action, even across processes."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from assistant import approvals, filelock

ROOT = Path(__file__).resolve().parent.parent

CHILD = (
    "import sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from assistant import approvals\n"
    "start_at = float(sys.argv[3])\n"
    "while time.time() < start_at:\n"
    "    time.sleep(0.001)\n"
    "print('SPENT' if approvals.consume_grant(sys.argv[2]) else 'REFUSED', flush=True)\n"
)

MESSAGE = "voice wants to run write_file with {'path': 'data/race.txt'}."

# argv: root, message, start_at, op ('approve' or 'consume'), approval id
MIXED_CHILD = (
    "import sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from assistant import approvals\n"
    "start_at = float(sys.argv[3])\n"
    "while time.time() < start_at:\n"
    "    time.sleep(0.001)\n"
    "if sys.argv[4] == 'approve':\n"
    "    print('APPROVED' if approvals.approve(sys.argv[5]) else 'MISSED', flush=True)\n"
    "else:\n"
    "    print('SPENT' if approvals.consume_grant(sys.argv[2]) else 'REFUSED', flush=True)\n"
)


class OneUseGrantTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        patch = mock.patch.dict(os.environ, {"TEJAS_DATA_DIR": self._dir.name})
        patch.start()
        self.addCleanup(patch.stop)

    def _approved_message(self):
        entry = approvals.record(MESSAGE, "voice", "write a race file")
        approvals.approve(entry["id"])

    def test_six_processes_racing_for_one_grant_only_one_spends_it(self):
        self._approved_message()
        start_at = time.time() + 4
        env = dict(os.environ)
        children = [
            subprocess.Popen(
                [sys.executable, "-c", CHILD, str(ROOT), MESSAGE, str(start_at)],
                stdout=subprocess.PIPE, text=True, env=env)
            for _ in range(6)
        ]
        results = []
        for child in children:
            out, _ = child.communicate(timeout=60)
            self.assertEqual(0, child.returncode, out)
            results.append(out.strip())

        self.assertEqual(1, results.count("SPENT"), results)
        self.assertEqual(5, results.count("REFUSED"), results)

    def test_headless_and_dashboard_approvals_racing_consumers_spend_it_once(self):
        entry = approvals.record(MESSAGE, "voice", "write a race file")
        now = time.time()
        approvers = [[ROOT, MESSAGE, str(now + 2), "approve", entry["id"]] for _ in range(3)]
        consumers = [[ROOT, MESSAGE, str(now + 6), "consume", ""] for _ in range(3)]
        children = [
            subprocess.Popen([sys.executable, "-c", MIXED_CHILD, *map(str, args)],
                             stdout=subprocess.PIPE, text=True, env=dict(os.environ))
            for args in approvers + consumers
        ]
        results = []
        for child in children:
            out, _ = child.communicate(timeout=60)
            self.assertEqual(0, child.returncode, out)
            results.append(out.strip())

        self.assertEqual(1, results[:3].count("APPROVED"), results)
        self.assertEqual(1, results[3:].count("SPENT"), results)
        self.assertEqual(2, results[3:].count("REFUSED"), results)

    def test_a_store_held_by_another_process_does_not_spend_the_grant(self):
        self._approved_message()
        real_hold = filelock.hold
        lock_path = approvals._path().with_suffix(".lock")

        with real_hold(lock_path):
            # Another TEJAS is in the middle of a read-modify-write.
            with mock.patch.object(filelock, "hold",
                                   lambda path, timeout=10.0: real_hold(path, 0.3)):
                with self.assertRaises(TimeoutError):
                    approvals.consume_grant(MESSAGE)

        self.assertTrue(approvals.consume_grant(MESSAGE), "the grant must still be unspent")
        self.assertFalse(approvals.consume_grant(MESSAGE))


if __name__ == "__main__":
    unittest.main()
