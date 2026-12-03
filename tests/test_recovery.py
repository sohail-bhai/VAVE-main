"""Tests for retries, resuming interrupted work, and handing a step to another agent.

The promise here is that a task survives a bad moment: a transient failure is
retried, work already done is never redone, and a step can be passed to an
agent better suited to it without starting a second task.
"""

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant.control.adapters import AdapterRegistry, HttpAdapter, NativeAdapter
from assistant.control.executor import TaskExecutor
from assistant.control.models import EventType, StepResult, StepStatus, TaskStatus
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class RecoveryTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-recovery-test-")
        self.path = Path(self.tempdir) / "control.db"
        self.store = ControlStore(self.path)
        self.plane = ControlPlane(store=self.store)
        self.calls = []

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def executor(self, runner=None, **kwargs):
        kwargs.setdefault("backoff", 0)
        return TaskExecutor(plane=self.plane,
                            runner=runner or (lambda instruction, context: "Done."),
                            approval_timeout=5, **kwargs)


class StepResultTests(unittest.TestCase):
    def test_plain_text_becomes_a_successful_result(self):
        result = StepResult.of("Found 3 files.")

        self.assertTrue(result.ok)
        self.assertEqual("Found 3 files.", result.output)

    def test_empty_text_still_says_something(self):
        self.assertEqual("Done.", StepResult.of("").output)

    def test_a_dict_carries_artifacts_and_failure(self):
        result = StepResult.of({"ok": False, "error": "no network",
                                "artifacts": ["/tmp/report.md"]})

        self.assertFalse(result.ok)
        self.assertEqual("no network", result.error)
        self.assertEqual(["/tmp/report.md"], result.artifacts)

    def test_a_result_passes_through_unchanged(self):
        original = StepResult(output="Done.")

        self.assertIs(original, StepResult.of(original))


class RetryTests(RecoveryTestCase):
    def flaky(self, failures, error=None):
        def run(instruction, context):
            self.calls.append(instruction)
            if len(self.calls) <= failures:
                raise (error or RuntimeError("the model was busy"))
            return "Done at last."
        return run

    def test_a_transient_failure_is_retried(self):
        task = self.plane.create_task("One part", steps=["Searching"])

        self.executor(self.flaky(1)).run(task.id)

        self.assertEqual(2, len(self.calls))
        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)

    def test_retries_stop_at_the_cap(self):
        task = self.plane.create_task("One part", steps=["Searching"])

        self.executor(self.flaky(10), max_attempts=3).run(task.id)

        self.assertEqual(3, len(self.calls))
        self.assertEqual(TaskStatus.FAILED, self.plane.get_task(task.id).status)

    def test_the_real_reason_survives_the_retries(self):
        task = self.plane.create_task("One part", steps=["Searching"])

        self.executor(self.flaky(10, RuntimeError("Ollama is not running")),
                      max_attempts=2).run(task.id)

        self.assertIn("Ollama is not running", self.plane.get_task(task.id).summary)

    def test_attempts_are_counted_on_the_step(self):
        task = self.plane.create_task("One part", steps=["Searching"])

        self.executor(self.flaky(1)).run(task.id)

        self.assertEqual(2, self.store.list_steps(task.id)[0].attempts)

    def test_a_retry_is_visible_on_the_timeline(self):
        task = self.plane.create_task("One part", steps=["Searching"])

        self.executor(self.flaky(1)).run(task.id)

        messages = [event.message for event in self.plane.list_events(task_id=task.id)]
        self.assertIn("That didn't work. Trying 'Searching' again.", messages)

    def test_an_agent_that_says_it_failed_is_retried_too(self):
        results = [StepResult(ok=False, error="page did not load"),
                   StepResult(output="Got it.")]

        def run(instruction, context):
            self.calls.append(instruction)
            return results[len(self.calls) - 1]

        task = self.plane.create_task("One part", steps=["Loading the page"])
        self.executor(run).run(task.id)

        self.assertEqual(2, len(self.calls))
        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)

    def test_artifacts_are_recorded_on_the_step(self):
        def run(instruction, context):
            return StepResult(output="Wrote the report.",
                              artifacts=["/tmp/report.md"])

        task = self.plane.create_task("One part", steps=["Writing"])
        self.executor(run).run(task.id)

        self.assertEqual(["/tmp/report.md"], self.store.list_steps(task.id)[0].artifacts)

    def test_a_cancelled_step_is_never_retried(self):
        def run(instruction, context):
            self.calls.append(instruction)
            executor.stop(task.id)
            executor.cancel_token(task.id).check()

        task = self.plane.create_task("One part", steps=["Searching"])
        executor = self.executor(run)

        executor.run(task.id)

        self.assertEqual(1, len(self.calls))


class ResumeTests(RecoveryTestCase):
    def interrupted_task(self):
        """A task left mid-flight, as a killed process would leave it."""
        task = self.plane.create_task("Two parts", steps=["First", "Second"])
        self.plane.start_step(task.id, 0)
        self.plane.finish_step(task.id, 0, "Already done.")
        return task

    def test_finished_steps_are_never_redone(self):
        task = self.interrupted_task()

        def run(instruction, context):
            self.calls.append(instruction)
            return "Done."

        self.executor(run).run(task.id)

        self.assertEqual(["Second"], self.calls)

    def test_an_interrupted_task_is_picked_back_up(self):
        task = self.interrupted_task()

        def run(instruction, context):
            self.calls.append(instruction)
            return "Done."

        executor = self.executor(run)
        resumed = executor.resume_interrupted()
        executor.wait(task.id, timeout=5)

        self.assertEqual([task.id], [item.id for item in resumed])
        self.assertEqual(["Second"], self.calls)
        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)

    def test_resuming_says_so_on_the_timeline(self):
        task = self.interrupted_task()
        executor = self.executor()

        executor.resume_interrupted()
        executor.wait(task.id, timeout=5)

        messages = [event.message for event in self.plane.list_events(task_id=task.id)]
        self.assertTrue(any(message.startswith("Picking this back up where it stopped.")
                            for message in messages), messages)

    def test_a_task_that_keeps_stopping_is_failed_not_run_again(self):
        task = self.interrupted_task()
        self.plane.save_checkpoint(task.id, {"resume_count": 2})

        def run(instruction, context):
            self.calls.append(instruction)
            return "Done."

        resumed = self.executor(run).resume_interrupted()

        self.assertEqual([], resumed)
        self.assertEqual([], self.calls)
        failed = self.plane.get_task(task.id)
        self.assertEqual(TaskStatus.FAILED, failed.status)
        self.assertIn("was not started again", failed.summary)

    def test_each_resume_is_counted_and_the_count_survives_later_checkpoints(self):
        task = self.interrupted_task()

        executor = self.executor()
        executor.resume_interrupted()
        executor.wait(task.id, timeout=5)

        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)
        self.assertEqual(1, self.plane.get_task(task.id).checkpoint["resume_count"])

    def test_finished_tasks_are_left_alone(self):
        task = self.plane.create_task("One part", steps=["First"])
        self.plane.complete_task(task.id, "Done.")

        self.assertEqual([], self.executor().resume_interrupted())

    def test_a_task_with_no_steps_is_not_resumed(self):
        self.plane.create_task("Just a goal")

        self.assertEqual([], self.executor().resume_interrupted())

    def test_progress_survives_a_restart(self):
        task = self.interrupted_task()
        self.store.close()

        store = ControlStore(self.path)
        self.addCleanup(store.close)
        plane = ControlPlane(store=store)

        steps = store.list_steps(task.id)
        self.assertEqual(StepStatus.DONE, steps[0].status)
        self.assertEqual("Already done.", steps[0].detail)
        self.assertEqual(1, len(plane.interrupted_tasks()))


    def test_waiting_approval_tasks_are_picked_back_up(self):
        # A restart must not strand work that was waiting on the user.
        task = self.plane.create_task("Needs a yes", steps=["First"])
        self.plane.request_approval(action="Do it", question="May I?",
                                    task_id=task.id)

        ids = [item.id for item in self.plane.interrupted_tasks()]
        self.assertIn(task.id, ids)

        executor = self.executor()
        with mock.patch.object(executor, "submit",
                               return_value=task) as mock_submit:
            resumed = executor.resume_interrupted()
        self.assertEqual([task.id], [item.id for item in resumed])
        mock_submit.assert_called_once_with(task.id)

    def test_later_steps_see_checkpointed_outputs(self):
        task = self.interrupted_task()
        self.plane.save_checkpoint(task.id, {
            "completed": [0],
            "outcomes": [{"step": "First", "outcome": "Already done."}],
        })

        seen = []

        def run(instruction, context):
            seen.append((instruction, context))
            return "Done."

        self.executor(run).run(task.id)

        self.assertEqual(1, len(seen))
        instruction, context = seen[0]
        self.assertEqual("Second", instruction)
        self.assertIn("Already done.", context)


class DelegationTests(RecoveryTestCase):
    def test_a_step_can_be_handed_to_an_agent_by_capability(self):
        agent = self.plane.register_helper("Document agent", ["documents"])
        task = self.plane.create_task("Find and read the report", steps=["Finding it"])

        step = self.plane.delegate(task.id, "Extracting the payment date",
                                   capability="documents")

        self.assertEqual(agent.id, step.agent_id)
        self.assertEqual(1, step.position)

    def test_delegated_work_waits_for_what_is_unfinished(self):
        self.plane.register_helper("Document agent", ["documents"])
        task = self.plane.create_task("Two parts", steps=["First", "Second"])

        step = self.plane.delegate(task.id, "Extracting the date",
                                   capability="documents")

        self.assertEqual([0, 1], step.depends_on)

    def test_delegation_can_name_its_own_dependencies(self):
        agent = self.plane.register_helper("Document agent", ["documents"])
        task = self.plane.create_task("Two parts", steps=["First", "Second"])

        step = self.plane.delegate(task.id, "Extracting the date",
                                   agent_id=agent.id, after=[0])

        self.assertEqual([0], step.depends_on)

    def test_delegation_without_anyone_available_is_refused(self):
        task = self.plane.create_task("One part", steps=["First"])

        self.assertIsNone(self.plane.delegate(task.id, "Extracting the date",
                                              capability="documents"))

    def test_a_delegated_step_runs_in_the_same_task(self):
        self.plane.register_helper("Document agent", ["documents"])
        task = self.plane.create_task("Find and read the report", steps=["Finding it"])

        def run(instruction, context):
            self.calls.append(instruction)
            if instruction == "Finding it":
                self.plane.delegate(task.id, "Extracting the date",
                                    capability="documents")
            return "Done."

        self.executor(run).run(task.id)

        self.assertEqual(["Finding it", "Extracting the date"], self.calls)
        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)

    def test_the_handoff_is_announced(self):
        self.plane.register_helper("Document agent", ["documents"])
        task = self.plane.create_task("One part", steps=["First"])

        self.plane.delegate(task.id, "Extracting the date", capability="documents")

        messages = [event.message for event in self.plane.list_events(task_id=task.id)]
        self.assertIn("Asked Document agent to extracting the date.", messages)

    def test_a_delegated_step_runs_through_its_agents_adapter(self):
        # An agent on this machine is refused unless the owner registered it
        # that way; this is the declared form.
        agent = self.plane.register_helper("Remote agent", ["documents"],
                                           framework="http",
                                           endpoint="http://localhost:9000/run",
                                           metadata={"allow_private_endpoint": True})
        task = self.plane.create_task("One part", steps=["First"])
        self.plane.delegate(task.id, "Extracting the date", agent_id=agent.id)

        registry = AdapterRegistry(default=NativeAdapter(runner=lambda i, c: "local"))
        registry.register(HttpAdapter(transport=lambda *args: {"output": "remote"}))
        TaskExecutor(plane=self.plane, adapters=registry, backoff=0).run(task.id)

        details = [step.detail for step in self.store.list_steps(task.id)]
        self.assertEqual(["local", "remote"], details)

    def test_a_local_endpoint_is_refused_without_the_owners_flag(self):
        agent = self.plane.register_helper("Remote agent", ["documents"],
                                           framework="http",
                                           endpoint="http://localhost:9000/run")
        task = self.plane.create_task("One part", steps=["First"])
        self.plane.delegate(task.id, "Extracting the date", agent_id=agent.id)

        registry = AdapterRegistry(default=NativeAdapter(runner=lambda i, c: "local"))
        registry.register(HttpAdapter(transport=lambda *args: {"output": "remote"}))
        TaskExecutor(plane=self.plane, adapters=registry, backoff=0).run(task.id)

        details = [step.detail for step in self.store.list_steps(task.id)]
        self.assertIn("Refusing to call", details[1])


class DraftRecoveryTests(RecoveryTestCase):
    """A draft must stay dormant across restarts (readiness audit P1)."""

    def test_a_draft_is_not_started_by_recovery(self):
        task = self.plane.create_task("Harmless draft", steps=["Do the thing"])

        resumed = self.executor().resume_interrupted()

        self.assertEqual([], resumed)
        self.assertEqual([], self.calls)
        self.assertEqual(TaskStatus.PENDING, self.plane.get_task(task.id).status)

    def test_a_draft_stays_pending_after_a_real_restart(self):
        # QA-03: a fresh process reads the same database and must not run it.
        task = self.plane.create_task("Draft across restart", steps=["Do the thing"])

        store = ControlStore(self.path)
        self.addCleanup(store.close)
        restarted = ControlPlane(store=store)
        resumed = TaskExecutor(plane=restarted, backoff=0,
                               runner=lambda i, c: self.calls.append(i) or "Done.",
                               approval_timeout=5).resume_interrupted()

        self.assertEqual([], resumed)
        self.assertEqual([], self.calls)
        self.assertEqual(TaskStatus.PENDING, restarted.get_task(task.id).status)

    def test_a_task_whose_run_was_requested_is_still_resumed(self):
        task = self.plane.create_task("Wanted work", steps=["Do the thing"])
        executor = self.executor()
        # What submit() records when Run is pressed.
        executor._mark_run_intent(task.id)

        resumed = executor.resume_interrupted()
        executor.wait(task.id, timeout=5)

        self.assertEqual([task.id], [item.id for item in resumed])
        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)

    def test_submit_records_the_intent_to_run(self):
        task = self.plane.create_task("Wanted work", steps=["Do the thing"])
        executor = self.executor()
        executor.submit(task.id)
        executor.wait(task.id, timeout=5)

        self.assertEqual("run", self.plane.get_task(task.id).checkpoint.get("intent"))


class TerminalTransitionTests(RecoveryTestCase):
    """A confirmed ending is never replaced by the losing writer (P1)."""

    def _finished_events(self, task_id):
        return [event for event in self.plane.list_events(task_id=task_id)
                if getattr(event, "type", None) == EventType.TASK_COMPLETED]

    def test_a_confirmed_cancellation_stays_cancelled(self):
        task = self.plane.create_task("Two parts", steps=["First", "Second"])
        self.plane.start_step(task.id, 0)
        self.plane.cancel_task(task.id, "You stopped this.")

        # The worker's late completion write arrives after the cancellation.
        self.plane.complete_task(task.id, "Done anyway.")

        final = self.plane.get_task(task.id)
        self.assertEqual(TaskStatus.CANCELLED, final.status)
        self.assertNotEqual("Done anyway.", final.summary)
        self.assertEqual([], self._finished_events(task.id))

    def test_a_late_cancellation_does_not_undo_a_completion(self):
        task = self.plane.create_task("One part", steps=["First"])
        self.plane.complete_task(task.id, "All done.")

        self.plane.cancel_task(task.id, "Too late.")

        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)

    def test_a_failure_does_not_overwrite_a_cancellation(self):
        task = self.plane.create_task("One part", steps=["First"])
        self.plane.cancel_task(task.id, "You stopped this.")

        self.plane.fail_task(task.id, "It broke.")

        self.assertEqual(TaskStatus.CANCELLED, self.plane.get_task(task.id).status)

    def test_a_checkpoint_write_never_resurrects_a_cancelled_task(self):
        task = self.plane.create_task("One part", steps=["First"])
        self.plane.start_step(task.id, 0)
        self.plane.cancel_task(task.id, "You stopped this.")

        self.plane.save_checkpoint(task.id, {"intent": "run", "outcomes": []})

        self.assertEqual(TaskStatus.CANCELLED, self.plane.get_task(task.id).status)

    def test_a_step_may_not_start_after_the_task_ended(self):
        task = self.plane.create_task("One part", steps=["First"])
        self.plane.cancel_task(task.id, "You stopped this.")

        self.assertIsNone(self.plane.start_step(task.id, 0))
        steps = self.store.list_steps(task.id)
        self.assertNotEqual(StepStatus.ACTIVE, steps[0].status)

    def test_a_cancel_through_a_second_connection_beats_the_workers_completion(self):
        release = threading.Event()
        started = threading.Event()

        def run(instruction, context):
            started.set()
            release.wait(10)
            return "Done."

        task = self.plane.create_task("One part", steps=["First"])
        executor = self.executor(run)
        executor.submit(task.id)
        self.assertTrue(started.wait(10))

        # The phone cancels through its own connection while the worker is
        # still busy - exactly the boundary the audit held.
        other = ControlPlane(store=ControlStore(self.path))
        try:
            other.cancel_task(task.id, "You stopped this.")
        finally:
            other.store.close()
        release.set()
        executor.wait(task.id, timeout=10)

        final = self.plane.get_task(task.id)
        self.assertEqual(TaskStatus.CANCELLED, final.status)
        self.assertEqual([], self._finished_events(task.id))


class AmbiguousReplayTests(RecoveryTestCase):
    """A step that may already have changed something is not replayed (P1)."""

    def _granted_task(self, capability, label="Add the note"):
        task = self.plane.create_task("Add a note", steps=[label])
        self.plane.grant(capability, [capability], task_id=task.id)
        return task

    def test_a_failed_attempt_that_changed_something_is_not_retried(self):
        calls = []

        def run(instruction, context, authorize=None, token=None):
            calls.append(instruction)
            allowed, _ = authorize("write_file")
            self.assertTrue(allowed)
            raise RuntimeError("the model timed out")

        task = self._granted_task("filesystem.write")
        self.executor(run).run(task.id)

        self.assertEqual(1, len(calls))   # one attempt, no silent replay
        final = self.plane.get_task(task.id)
        self.assertEqual(TaskStatus.FAILED, final.status)
        self.assertIn("may already have changed something", final.summary)
        self.assertIn("write_file", final.summary)

    def test_a_failed_attempt_that_only_read_is_still_retried(self):
        calls = []

        def run(instruction, context, authorize=None, token=None):
            calls.append(instruction)
            allowed, _ = authorize("read_file")
            self.assertTrue(allowed)
            if len(calls) == 1:
                raise RuntimeError("the model was busy")
            return "Done."

        task = self._granted_task("filesystem.read")
        self.executor(run).run(task.id)

        self.assertEqual(2, len(calls))
        self.assertEqual(TaskStatus.COMPLETED, self.plane.get_task(task.id).status)

    def test_the_timeline_says_what_may_have_happened(self):
        def run(instruction, context, authorize=None, token=None):
            authorize("write_file")
            raise RuntimeError("the model timed out")

        task = self._granted_task("filesystem.write")
        self.executor(run).run(task.id)

        messages = [event.message for event in self.plane.list_events(task_id=task.id)]
        self.assertTrue(any("may already have changed something" in message
                            and "write_file" in message for message in messages),
                        messages)

    def test_reads_and_benign_actions_are_replayable(self):
        from assistant.control.executor import TaskExecutor as Executor
        self.assertFalse(Executor._changes_things("filesystem.read"))
        self.assertFalse(Executor._changes_things("system.screen.read"))
        self.assertFalse(Executor._changes_things("web.search"))
        self.assertTrue(Executor._changes_things("filesystem.write"))
        self.assertTrue(Executor._changes_things("system.shell.run"))
        self.assertTrue(Executor._changes_things(""))   # unknown: assume it changed things


if __name__ == "__main__":
    unittest.main()
