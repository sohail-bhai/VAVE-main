"""Chaos: two processes, one database, and a crash in the middle.

Claims, leases and recovery are the parts of the control plane that unit tests
with an injected runner cannot prove, because the danger is the second process
and the killed one. QA reproduced both failures once; these are the automated
forms of those probes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from assistant.control.executor import TaskExecutor
from assistant.control.models import StepStatus, TaskStatus
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore

ROOT = Path(__file__).resolve().parent.parent
# slow: spawns real processes and waits on them


# argv: root, db path, task id, start_at, owner
CHILD_CLAIM = (
    "import sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from pathlib import Path\n"
    "from assistant.control.store import ControlStore\n"
    "start_at = float(sys.argv[4])\n"
    "while time.time() < start_at:\n"
    "    time.sleep(0.001)\n"
    "store = ControlStore(Path(sys.argv[2]))\n"
    "now = time.time()\n"
    "won = store.claim_task(sys.argv[3], sys.argv[5], now + 600, now)\n"
    "print('WON' if won else 'LOST', flush=True)\n"
)


class ChaosTestCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="vave-chaos-"))
        self.db = self.root / "control.db"
        self.store = ControlStore(self.db)
        self.plane = ControlPlane(store=self.store)
        patcher = _env({"VAVE_DATA_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def executor(self, runner):
        return TaskExecutor(plane=self.plane, runner=runner, max_attempts=1)

    def wait_until_finished(self, task_id, timeout=30):
        """Resumed work runs on a worker thread; wait for the real outcome."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            task = self.plane.get_task(task_id)
            if task is not None and task.status.is_terminal:
                return task
            time.sleep(0.02)
        self.fail(f"task {task_id} did not finish within {timeout}s")


def _env(values):
    from unittest import mock

    return mock.patch.dict(os.environ, values)


class ClaimRaceTests(ChaosTestCase):
    def _race(self, task_id, owners=("process-a", "process-b")):
        start_at = time.time() + 3
        env = dict(os.environ)
        children = [
            subprocess.Popen(
                [sys.executable, "-c", CHILD_CLAIM, str(ROOT), str(self.db),
                 task_id, str(start_at), owner],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=env,
            )
            for owner in owners
        ]
        answers = []
        for child in children:
            out, err = child.communicate(timeout=60)
            self.assertEqual(0, child.returncode, err)
            answers.append(out.strip())
        return answers

    def test_two_processes_cannot_both_claim_one_task(self):
        task = self.plane.create_task("chaos claim")

        answers = self._race(task.id)

        self.assertEqual(1, answers.count("WON"), answers)
        self.assertEqual(1, answers.count("LOST"), answers)

    def test_the_winner_holds_the_lease(self):
        task = self.plane.create_task("chaos lease")

        self._race(task.id)
        row = self.store._row(
            "SELECT owner, lease_until FROM tasks WHERE id = ?", (task.id,))

        self.assertIn(row["owner"], ("process-a", "process-b"))
        self.assertGreater(row["lease_until"], time.time())


class CrashRecoveryTests(ChaosTestCase):
    def _crash_after_first_step(self, task_id):
        """Leave the database exactly as a killed worker would."""
        self.plane.start_step(task_id, 0)
        self.plane.finish_step(task_id, 0, detail="written before the crash")
        now = time.time()
        # A dead owner: lease already expired, task still RUNNING.
        self.store.claim_task(task_id, "dead-process", lease_until=now - 60, now=now)
        self.store._write("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                          (TaskStatus.RUNNING.value, now, task_id))

    def test_resume_does_not_repeat_a_step_that_finished(self):
        task = self.plane.create_task("crash resume", steps=["First", "Second"])
        self._crash_after_first_step(task.id)
        calls = []

        def runner(instruction, context):
            calls.append(instruction)
            return "done"

        resumed = self.executor(runner).resume_interrupted()
        finished = self.wait_until_finished(task.id)

        self.assertEqual(1, len(resumed), "the crashed task should resume")
        self.assertEqual(["Second"], calls)
        self.assertEqual(TaskStatus.COMPLETED, finished.status)

    def test_a_live_lease_is_not_taken_over(self):
        task = self.plane.create_task("someone else's work", steps=["Only"])
        now = time.time()
        self.store.claim_task(task.id, "live-process", lease_until=now + 600,
                             now=now)
        calls = []

        def runner(instruction, context):
            calls.append(instruction)
            return "done"

        resumed = self.executor(runner).resume_interrupted()

        self.assertEqual([], resumed)
        self.assertEqual([], calls)


class FinishedStepTests(ChaosTestCase):
    def test_a_finished_step_keeps_its_record_after_resume(self):
        task = self.plane.create_task("keep the record", steps=["First", "Second"])
        self._crash_after_first_step(task.id)

        self.executor(lambda instruction, context: "done").resume_interrupted()
        self.wait_until_finished(task.id)

        steps = self.store.list_steps(task.id)
        self.assertEqual([StepStatus.DONE, StepStatus.DONE],
                         [step.status for step in steps])
        self.assertEqual("written before the crash", steps[0].detail)

    def test_the_resumed_work_does_not_repeat_the_finished_step(self):
        task = self.plane.create_task("keep the work", steps=["First", "Second"])
        self._crash_after_first_step(task.id)
        calls = []

        def runner(instruction, context):
            calls.append(instruction)
            return "done"

        self.executor(runner).resume_interrupted()
        self.wait_until_finished(task.id)

        self.assertEqual(["Second"], calls)

    def _crash_after_first_step(self, task_id):
        self.plane.start_step(task_id, 0)
        self.plane.finish_step(task_id, 0, detail="written before the crash")
        now = time.time()
        self.store.claim_task(task_id, "dead-process", lease_until=now - 60, now=now)
        self.store._write("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                          (TaskStatus.RUNNING.value, now, task_id))


class UncertainStepAndVaultReloadTests(ChaosTestCase):
    """2H-07 (L11): uncertain-effect crash never replays side effects and vault survives cold reload."""

    def test_uncertain_effect_step_crash_stops_without_replay_and_vault_survives_reload(self):
        from assistant.control import secrets

        vault_dir = Path(tempfile.mkdtemp(prefix="vave-vault-reload-"))
        self.addCleanup(shutil.rmtree, vault_dir, True)
        db_path = vault_dir / "control.db"

        with _env({"VAVE_DATA_DIR": str(vault_dir)}):
            secrets.reset_shared_store()
            self.addCleanup(secrets.reset_shared_store)

            initial_store = ControlStore(db_path)
            initial_plane = ControlPlane(store=initial_store)
            initial_plane.secrets.put(
                "persist_token", "persist-value-123", allowed_capabilities="web.search",
            )

            task = initial_plane.create_task(
                "uncertain effect crash",
                steps=[
                    {"label": "Run shell step", "capability": "system.shell.run"},
                    {"label": "Followup", "capability": "web.search"},
                ],
            )
            initial_plane.start_step(task.id, 0)
            now = time.time()
            initial_store.claim_task(task.id, "crashed-worker", lease_until=now - 60, now=now)
            initial_store._write(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                (TaskStatus.RUNNING.value, now, task.id),
            )

            # Simulate cold vault/store reopen into a fresh ControlPlane instance.
            initial_plane.close()
            secrets.reset_shared_store()

            cold_store = ControlStore(db_path)
            cold_plane = ControlPlane(store=cold_store)
            self.addCleanup(cold_plane.close)

            self.assertEqual(
                "persist-value-123",
                cold_plane.secrets.reveal("persist_token", capability="web.search"),
            )

            calls = []
            executor = TaskExecutor(
                plane=cold_plane,
                runner=lambda instr, ctx: calls.append(instr) or "done",
                max_attempts=1,
            )
            resumed = executor.resume_interrupted()

            self.assertEqual([], resumed)
            self.assertEqual([], calls)
            stopped = cold_plane.get_task(task.id)
            self.assertEqual(TaskStatus.FAILED, stopped.status)
            self.assertIn("not run again", stopped.summary)
            steps = cold_store.list_steps(task.id)
            self.assertEqual(StepStatus.FAILED, steps[0].status)


if __name__ == "__main__":
    unittest.main()
