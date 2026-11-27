"""One owner per task, across processes, and no replay of risky interrupted steps.

Two control planes on one database file stand in for two processes: the
dashboard and the standalone API must never both work the same task.
"""

import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from assistant.control.executor import TaskExecutor
from assistant.control.models import StepStatus, TaskStatus
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class TaskClaimTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="tejas-claims-test-")
        self.path = Path(self.tempdir) / "control.db"
        self.stores = []
        self.plane_a = self.open_plane()
        self.plane_b = self.open_plane()
        self.calls = []

    def tearDown(self):
        for store in self.stores:
            store.close()
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def open_plane(self):
        store = ControlStore(self.path)
        self.stores.append(store)
        return ControlPlane(store=store)

    def executor(self, plane, runner, lease_seconds=30):
        return TaskExecutor(plane=plane, runner=runner, approval_timeout=5,
                            backoff=0, lease_seconds=lease_seconds)

    def recording(self, reply="Done.", pause=0.0):
        def run(instruction, context):
            self.calls.append(instruction)
            if pause:
                time.sleep(pause)
            return reply
        return run

    def set_capability(self, task, position, capability):
        step = self.plane_a.store.list_steps(task.id)[position]
        step.capability = capability
        self.plane_a.store.save_step(step)

    def test_only_one_process_can_claim_a_task(self):
        task = self.plane_a.create_task("Goal")

        self.assertTrue(self.plane_a.claim_task(task.id, "A", 30))
        self.assertFalse(self.plane_b.claim_task(task.id, "B", 30))

    def test_a_dead_owners_lease_can_be_taken_over(self):
        task = self.plane_a.create_task("Goal")
        # Owner A claimed it and died: its lease has already run out.
        self.assertTrue(self.plane_a.claim_task(task.id, "A", -1))

        self.assertTrue(self.plane_b.claim_task(task.id, "B", 30))

    def test_a_live_owner_keeps_its_lease_while_it_works(self):
        task = self.plane_a.create_task("Long goal")
        observed = []

        def run(instruction, context):
            # The lease is 0.6s. Without renewal it would have expired by now.
            time.sleep(1.2)
            observed.append(self.plane_b.claim_task(task.id, "B", 30))
            return "Done."

        self.executor(self.plane_a, run, lease_seconds=0.6).run(task.id)

        self.assertEqual([False], observed)

    def test_the_claim_is_released_when_the_run_ends(self):
        task = self.plane_a.create_task("Goal")
        self.executor(self.plane_a, self.recording()).run(task.id)

        self.assertTrue(self.plane_b.claim_task(task.id, "B", 30))

    def test_concurrent_submits_run_the_task_once(self):
        task = self.plane_a.create_task("Goal")
        executor = self.executor(self.plane_a, self.recording(pause=0.2))

        threads = [threading.Thread(target=executor.submit, args=(task.id,))
                   for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        executor.wait(task.id, timeout=10)

        self.assertEqual(1, len(self.calls))

    def test_two_processes_resuming_the_same_task_run_each_step_once(self):
        task = self.plane_a.create_task("Two parts", steps=["First", "Second"])
        self.plane_a.start_step(task.id, 0)
        self.plane_a.finish_step(task.id, 0, "Already done.")
        # The process that was working on it died, and its lease ran out.
        self.assertTrue(self.plane_a.claim_task(task.id, "dead", -1))

        first, second = (self.executor(self.open_plane(), self.recording())
                         for _ in range(2))
        first.resume_interrupted()
        second.resume_interrupted()
        first.wait(task.id, timeout=10)
        second.wait(task.id, timeout=10)

        self.assertEqual(["Second"], self.calls)
        self.assertEqual(TaskStatus.COMPLETED,
                         self.plane_a.get_task(task.id).status)

    def test_a_running_step_is_not_replayed_after_a_crash(self):
        # Sending mail is not safe to repeat: the send may already have happened.
        task = self.plane_a.create_task("Send it", steps=["Send the email"])
        self.set_capability(task, 0, "google.gmail.send")
        self.plane_a.start_step(task.id, 0)

        self.executor(self.plane_b, self.recording()).resume_interrupted()

        self.assertEqual([], self.calls)
        self.assertEqual(TaskStatus.FAILED, self.plane_b.get_task(task.id).status)
        step = self.plane_b.store.list_steps(task.id)[0]
        self.assertEqual(StepStatus.FAILED, step.status)
        self.assertIn("not run again", step.detail)

    def test_a_running_low_risk_step_is_retried_after_a_crash(self):
        task = self.plane_a.create_task("Look it up", steps=["Read the page"])
        self.set_capability(task, 0, "browser.read")
        self.plane_a.start_step(task.id, 0)

        executor = self.executor(self.plane_b, self.recording())
        executor.resume_interrupted()
        executor.wait(task.id, timeout=10)

        self.assertEqual(["Read the page"], self.calls)
        self.assertEqual(TaskStatus.COMPLETED, self.plane_b.get_task(task.id).status)

    def test_a_stop_from_another_process_ends_the_run(self):
        task = self.plane_a.create_task("Two parts", steps=["First", "Second"])
        started = threading.Event()
        release = threading.Event()

        def run(instruction, context):
            self.calls.append(instruction)
            if instruction == "First":
                started.set()
                release.wait(5)
            return "Done."

        executor = self.executor(self.plane_a, run)
        executor.submit(task.id)
        self.assertTrue(started.wait(5))

        self.plane_b.cancel_task(task.id, "You stopped this.")
        release.set()
        executor.wait(task.id, timeout=10)

        self.assertEqual(["First"], self.calls)
        self.assertEqual(TaskStatus.CANCELLED,
                         self.plane_a.get_task(task.id).status)


if __name__ == "__main__":
    unittest.main()
