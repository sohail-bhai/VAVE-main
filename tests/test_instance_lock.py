"""The launcher lock is held by the OS, so real processes are the honest test.

Each child process takes one channel's lock, reports the result, then waits on
stdin. Closing stdin is a normal exit; killing the process is a crash.
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent

CHILD = (
    "import sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from assistant import instance_guard\n"
    "lease = instance_guard.acquire(sys.argv[2])\n"
    "print('ACQUIRED' if lease.acquired else 'BUSY', flush=True)\n"
    "sys.stdin.read()\n"
)


def _cleanup_temp(temp):
    """Remove the temp dir even when Windows lags behind a killed child.

    A terminated process closes its handles as it dies, but the delete can
    still be refused for a fraction of a second afterwards (WinError 32) -
    the suite's intermittent failure while removing a launcher lock file.
    Retry briefly; anything still undeletable after three seconds is a real
    problem, so the error is raised, not swallowed.
    """
    deadline = time.monotonic() + 3.0
    while True:
        try:
            temp.cleanup()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


class LauncherLockProcessTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(_cleanup_temp, self._tmp)
        self.env = dict(os.environ, VAVE_DATA_DIR=self._tmp.name)
        self.children = []
        self.addCleanup(self._stop_children)

    def _stop_children(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)
            for stream in (child.stdin, child.stdout):
                if stream:
                    stream.close()

    def _start(self, name="gui"):
        child = subprocess.Popen(
            [sys.executable, "-c", CHILD, str(ROOT), name],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, env=self.env)
        self.children.append(child)
        return child

    @staticmethod
    def _result(child):
        return child.stdout.readline().strip()

    def _finish(self, child):
        """Normal exit: close stdin so the child returns and releases."""
        child.stdin.close()
        child.wait(timeout=20)
        self.assertEqual(0, child.returncode)

    def test_two_launchers_started_together_only_one_gets_the_lock(self):
        first = self._start()
        second = self._start()

        results = sorted([self._result(first), self._result(second)])

        self.assertEqual(["ACQUIRED", "BUSY"], results)

    def test_a_normal_exit_releases_the_lock(self):
        holder = self._start()
        self.assertEqual("ACQUIRED", self._result(holder))
        self._finish(holder)

        next_launch = self._start()

        self.assertEqual("ACQUIRED", self._result(next_launch))

    def test_a_killed_launcher_releases_the_lock(self):
        # A crash leaves the PID file behind, naming a process that is gone.
        holder = self._start()
        self.assertEqual("ACQUIRED", self._result(holder))
        holder.kill()
        holder.wait(timeout=10)

        next_launch = self._start()

        self.assertEqual("ACQUIRED", self._result(next_launch))

    def test_channels_do_not_block_each_other(self):
        gui = self._start("gui")
        server = self._start("server")

        self.assertEqual("ACQUIRED", self._result(gui))
        self.assertEqual("ACQUIRED", self._result(server))


class SharedLockWithinOneProcessTests(unittest.TestCase):
    """`main.py --gui` takes the lock, then the dashboard asks for it again.

    Both used to be separate mechanisms (`.pid` and `.lock`), so asking twice in
    one process was harmless. Now that they are one OS lock, the second ask must
    recognise the first: refusing it closed the dashboard with "already running
    its dashboard (this process)".
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vave-shared-")
        self.addCleanup(_cleanup_temp, self._tmp)
        self.root = Path(self._tmp.name)

    def test_the_dashboard_can_reuse_the_lease_main_py_holds(self):
        from assistant import instance_guard
        from assistant.reliability.instance import InstanceLock

        launcher = InstanceLock("gui", self.root)
        self.assertTrue(launcher.acquire())
        self.addCleanup(launcher.release)

        lease = instance_guard.acquire("gui", directory=self.root)

        self.assertTrue(lease.acquired)
        self.addCleanup(lease.release)

    def test_two_launcher_facing_asks_still_conflict(self):
        from assistant.reliability.instance import InstanceLock

        first = InstanceLock("gui", self.root)
        second = InstanceLock("gui", self.root)
        self.assertTrue(first.acquire())
        self.addCleanup(first.release)
        try:
            self.assertFalse(second.acquire())
        finally:
            second.release()

    def test_a_lease_in_another_folder_is_not_handed_back(self):
        from assistant import instance_guard

        other = Path(self._tmp.name) / "other"
        other.mkdir()
        held = instance_guard.acquire("voice", directory=self.root)
        self.addCleanup(held.release)

        elsewhere = instance_guard.acquire("voice", directory=other)
        self.addCleanup(elsewhere.release)

        self.assertTrue(elsewhere.acquired)
        self.assertNotEqual(held.path, elsewhere.path)


class LauncherLockRaceTests(unittest.TestCase):
    """The race the old PID-file lock lost: a lock file with no PID written yet."""

    def setUp(self):
        from assistant import instance_guard

        self.guard = instance_guard
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(_cleanup_temp, self._tmp)
        patch = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self._tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(instance_guard.release_all)

    def test_an_empty_lock_file_held_by_a_starting_launcher_is_not_stolen(self):
        from assistant import filelock

        path = self.guard.data_dir() / ".vave-gui.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        holder = os.open(str(path), os.O_RDWR)
        self.addCleanup(os.close, holder)
        self.assertTrue(filelock.try_lock(holder))

        lease = self.guard.acquire("gui")

        self.assertFalse(lease.acquired)
        self.assertEqual(0, lease.holder_pid)
        self.assertEqual("another process", lease.holder)
        self.assertTrue(path.exists(), "the held lock file must not be deleted")

    def test_release_keeps_the_file_so_a_waiting_launcher_locks_the_same_file(self):
        first = self.guard.acquire("gui")
        path = first.path

        first.release()
        second = self.guard.acquire("gui")

        self.assertTrue(second.acquired)
        self.assertEqual(path, second.path)
        self.assertEqual(str(os.getpid()), path.read_text(encoding="utf-8"))

    def test_a_released_lease_no_longer_holds_anything(self):
        lease = self.guard.acquire("gui")
        lease.release()

        self.assertFalse(lease.acquired)
        lease.release()  # second release is a no-op


if __name__ == "__main__":
    unittest.main()
