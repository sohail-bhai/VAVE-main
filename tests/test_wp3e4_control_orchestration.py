"""WP-3E.4 regression tests: Task Control Plane, Orchestration, A-096, A-097.

Covers:
- StepResult.of() strict ok/status/outcome parsing (no "false" -> True).
- HttpAdapter strict negative status propagation + remote timeout ambiguity.
- Planner._parse() bool rejection, skipped-entry index remapping, prose bracket
  handling, and auto-mode <=3B model resolution.
- plane_tasks._validate_steps() bool rejection & delegate() guards (stopped,
  terminal task, invalid/future/bool `after` dependencies).
- TaskExecutor remote HTTP timeout ambiguous-stop (zero blind retries), cancel
  mid-workflow, resume preserving finished steps, and duplicate submission.
- Notifier event.id dedupe & honest delivery_stats (delivered vs failed).
- FastAPI TestClient E3 coverage for A-096 (/delegate) and A-097 (/run).

100% isolated: temp SQLite DBs, fake transports, zero external network calls.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant.control.adapters import HttpAdapter
from assistant.control.executor import TaskExecutor
from assistant.control.models import (
    ActivityEvent,
    EventType,
    Helper,
    StepResult,
    StepStatus,
    TaskStatus,
)
from assistant.control.notifier import Notifier
from assistant.control.planner import Planner, _first_json_array
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class _ControlBase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="alina-wp3e4-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tempdir, ignore_errors=True)


class StepResultAndAdapterContractTests(unittest.TestCase):
    def test_step_result_rejects_string_false_and_negative_status(self):
        self.assertFalse(StepResult.of({"ok": "false", "output": "nope"}).ok)
        self.assertFalse(StepResult.of({"status": "failed", "output": "boom"}).ok)
        self.assertFalse(StepResult.of({"status": "error"}).ok)
        self.assertFalse(StepResult.of({"outcome": "cancelled"}).ok)
        self.assertTrue(StepResult.of({"ok": "true", "output": "ok"}).ok)
        self.assertTrue(StepResult.of({"ok": True, "output": "ok"}).ok)

    def test_http_adapter_propagates_negative_status_and_string_false(self):
        agent = Helper(id="h1", name="Remote", framework="http", endpoint="https://agent.example.com/run")
        with mock.patch("assistant.control.adapters.check_address"):
            ad_false = HttpAdapter(transport=lambda *a, **k: {"ok": "false", "error": "refused"})
            r1 = ad_false.run_step("do work", agent=agent)
            self.assertFalse(r1.ok)
            self.assertEqual(r1.error, "refused")

            ad_status = HttpAdapter(transport=lambda *a, **k: {"status": "failed", "output": "bad"})
            r2 = ad_status.run_step("do work", agent=agent)
            self.assertFalse(r2.ok)


class PlannerHardeningTests(unittest.TestCase):
    def test_first_json_array_skips_prose_brackets(self):
        raw = "Note [1]: here is the plan: [{\"label\": \"Read\", \"depends_on\": []}]"
        arr = _first_json_array(raw)
        self.assertEqual(len(arr), 1)
        self.assertEqual(arr[0]["label"], "Read")

    def test_parse_rejects_bool_deps_and_remaps_after_skipped_entry(self):
        p = Planner(ask=lambda _prompt: (
            '[{"label": "", "depends_on": []},'
            ' {"label": "First", "depends_on": [true]},'
            ' {"label": "Second", "depends_on": [1]}]'
        ))
        steps = p.plan("Organize files")
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0]["label"], "First")
        self.assertEqual(steps[0]["depends_on"], [])
        self.assertEqual(steps[1]["label"], "Second")
        self.assertEqual(steps[1]["depends_on"], [0])

    def test_planner_auto_mode_selects_eligible_model(self):
        p = Planner()
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: "" if k == "llm_model" else d), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                mock.patch("assistant.ai_brain.query_local_llm_chat", return_value={"content": '[{"label":"Check","depends_on":[]}]'}) as ql:
            steps = p.plan("Prepare workspace report")
        self.assertEqual(steps[0]["label"], "Check")
        self.assertEqual(ql.call_args.kwargs["model"], "qwen2.5:3b")


class PlaneValidationAndDelegationTests(_ControlBase):
    def test_validate_steps_rejects_bool_dependency(self):
        with self.assertRaises(ValueError):
            self.plane.create_task(
                "Bad dep",
                steps=[{"label": "a"}, {"label": "b"}, {"label": "c", "depends_on": [True]}],
            )

    def test_delegate_guards_stopped_terminal_and_invalid_after(self):
        helper = Helper(id="ag1", name="Worker", framework="native", capabilities=["files.read"])
        self.store.save_helper(helper)
        task = self.plane.create_task("Main", steps=["Step 0"])
        with self.assertRaises(ValueError):
            self.plane.delegate(task.id, "Bad dep", capability="files.read", after=[5])
        with self.assertRaises(ValueError):
            self.plane.delegate(task.id, "Bool dep", capability="files.read", after=[True])
        step = self.plane.delegate(task.id, "Read doc", capability="files.read", after=[0])
        self.assertEqual(step.position, 1)
        self.assertEqual(step.depends_on, [0])

        self.plane.complete_task(task.id, "done")
        with self.assertRaises(ValueError):
            self.plane.delegate(task.id, "Too late", capability="files.read")

        t2 = self.plane.create_task("Another", steps=["One"])
        self.plane.emergency_stop()
        with self.assertRaises(RuntimeError):
            self.plane.delegate(t2.id, "Blocked", capability="files.read")


class ExecutorAndNotifierTests(_ControlBase):
    def test_remote_http_timeout_is_ambiguous_and_not_retried(self):
        helper = Helper(
            id="http1", name="RemoteWrite", framework="http",
            endpoint="https://remote.example.com/step",
            capabilities=["filesystem.write"],
        )
        self.store.save_helper(helper)
        calls = []

        def timeout_transport(*a, **k):
            calls.append(1)
            raise TimeoutError("timed out waiting for remote agent")

        from assistant.control.adapters import AdapterRegistry
        reg = AdapterRegistry()
        reg.register(HttpAdapter(transport=timeout_transport), framework="http")
        ex = TaskExecutor(plane=self.plane, adapters=reg, max_attempts=3, backoff=0)
        task = self.plane.create_task(
            "Write remotely",
            steps=[{"label": "Save output", "agent_id": helper.id, "capability": "filesystem.write"}],
        )
        with mock.patch("assistant.control.adapters.check_address"):
            ex.run(task.id)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.plane.get_task(task.id).status, TaskStatus.FAILED)
        self.assertIn("may already have changed something", self.plane.get_task(task.id).summary)

    def test_cancel_mid_workflow_preserves_completed_steps_and_duplicate_submit_reuses_thread(self):
        ran = []
        entered_step2 = threading.Event()
        release_step2 = threading.Event()

        def runner(instruction, context, authorize=None, token=None):
            ran.append(instruction)
            if instruction == "Step 2":
                entered_step2.set()
                release_step2.wait(timeout=3)
                token.check()
            return f"ok:{instruction}"

        ex = TaskExecutor(plane=self.plane, runner=runner, backoff=0)
        task = self.plane.create_task("Five steps", steps=["Step 1", "Step 2", "Step 3"])
        ex.submit(task.id)
        ex.submit(task.id)  # duplicate submit must not spawn a second run
        self.assertTrue(entered_step2.wait(timeout=3))
        ex.stop(task.id, "owner cancelled after step 1")
        release_step2.set()
        ex.wait(task.id, timeout=3)
        steps = self.store.list_steps(task.id)
        self.assertEqual(steps[0].status, StepStatus.DONE)
        self.assertNotIn("Step 3", ran)
        self.assertEqual(self.plane.get_task(task.id).status, TaskStatus.CANCELLED)

    def test_notifier_dedupes_events_and_tracks_honest_delivery_stats(self):
        seen = []

        class _OkChan:
            name = "ok"
            def deliver(self, n):
                seen.append(n.event.id)

        class _FailChan:
            name = "fail"
            def deliver(self, n):
                raise RuntimeError("push down")

        notifier = Notifier(self.plane, channels=[_OkChan(), _FailChan()])
        self.addCleanup(notifier.close)
        ev = ActivityEvent(id="evt-123", type=EventType.TASK_COMPLETED, message="finished")
        notifier._on_event(ev)
        notifier._on_event(ev)  # duplicate must be suppressed
        self.assertTrue(notifier.flush(timeout=3))
        self.assertEqual(seen, ["evt-123"])
        self.assertEqual(notifier.delivery_stats["delivered"], 1)
        self.assertEqual(notifier.delivery_stats["failed"], 1)
        self.assertEqual(notifier.delivery_stats["deduped"], 1)


class ControlApiA096A097Tests(_ControlBase):
    def test_api_run_and_delegate_routes_e3(self):
        from fastapi.testclient import TestClient
        from assistant import confirm as _confirm
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity
        from assistant.safety_stop import reset_hard_stop

        orig_bus = _confirm._broker._bus
        _confirm._broker._bus = None
        self.addCleanup(setattr, _confirm._broker, "_bus", orig_bus)
        self.addCleanup(reset_hard_stop)

        helper = Helper(id="h-cap", name="Reader", framework="native", capabilities=["files.read"])
        self.store.save_helper(helper)
        ex = TaskExecutor(plane=self.plane, runner=lambda inst, ctx: f"done:{inst}", backoff=0)
        sec = ApiSecurity(self.store, require_auth=False, rate_limit_per_minute=10000)
        app = create_app(control=self.plane, executor=ex, security=sec)
        client = TestClient(app)

        created = client.post("/api/tasks", json={"goal": "Doc task", "steps": ["Find doc"]})
        self.assertEqual(created.status_code, 201)
        tid = created.json()["id"]

        # A-096: invalid `after` -> 422; valid delegation -> 201.
        bad_del = client.post(f"/api/tasks/{tid}/delegate", json={"label": "Oops", "capability": "files.read", "after": [99]})
        self.assertEqual(bad_del.status_code, 422)
        ok_del = client.post(f"/api/tasks/{tid}/delegate", json={"label": "Read doc", "capability": "files.read", "after": [0]})
        self.assertEqual(ok_del.status_code, 201)
        self.assertEqual(ok_del.json()["position"], 1)

        # A-097: run starts and completes task; second run on terminal task -> 409.
        run_resp = client.post(f"/api/tasks/{tid}/run")
        self.assertEqual(run_resp.status_code, 202)
        ex.wait(tid, timeout=5)
        self.assertEqual(self.plane.get_task(tid).status, TaskStatus.COMPLETED)
        again = client.post(f"/api/tasks/{tid}/run")
        self.assertEqual(again.status_code, 409)

    def test_api_submit_cancel_late_finish_rejected_and_receipt_honest(self):
        from fastapi.testclient import TestClient
        from assistant import confirm as _confirm
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity
        from assistant.safety_stop import reset_hard_stop

        orig_bus = _confirm._broker._bus
        _confirm._broker._bus = None
        self.addCleanup(setattr, _confirm._broker, "_bus", orig_bus)
        self.addCleanup(reset_hard_stop)

        started = threading.Event()
        release = threading.Event()

        def slow_runner(inst, ctx, authorize=None, token=None):
            started.set()
            release.wait(timeout=3)
            token.check()
            return "ok"

        ex = TaskExecutor(plane=self.plane, runner=slow_runner, backoff=0)
        sec = ApiSecurity(self.store, require_auth=False, rate_limit_per_minute=10000)
        app = create_app(control=self.plane, executor=ex, security=sec)
        client = TestClient(app)

        created = client.post("/api/tasks", json={"goal": "Cancelable job", "steps": ["Work", "Cleanup"]})
        self.assertEqual(created.status_code, 201)
        tid = created.json()["id"]

        self.assertEqual(client.post(f"/api/tasks/{tid}/run").status_code, 202)
        self.assertTrue(started.wait(timeout=3))
        cancelled = client.post(f"/api/tasks/{tid}/cancel")
        self.assertEqual(cancelled.status_code, 200)
        release.set()
        ex.wait(tid, timeout=3)

        detail = client.get(f"/api/tasks/{tid}").json()
        self.assertEqual(detail["status"], "cancelled")
        # Late success update on a cancelled task must be rejected with 409.
        late = client.post(f"/api/tasks/{tid}/steps/finish", json={"position": 1, "detail": "late ok", "failed": False})
        self.assertEqual(late.status_code, 409)
        self.assertIsNone(self.plane.finish_step(tid, 1, detail="late ok", failed=False))
        # Terminal event recorded honestly as cancelled, never completed.
        events = [e for e in self.store.list_events(task_id=tid)]
        types = [e.type for e in events]
        self.assertIn(EventType.TASK_CANCELLED, types)
        self.assertNotIn(EventType.TASK_COMPLETED, types)

    def test_lease_expiry_and_approval_preserved_across_resume(self):
        task = self.plane.create_task("Lease and approval", steps=["Guarded step"])
        # Owner A claims with expired lease; Owner B steals; Owner A cannot renew lost lease.
        self.assertTrue(self.plane.claim_task(task.id, "owner-a", -1))
        self.assertTrue(self.plane.claim_task(task.id, "owner-b", 30))
        self.assertFalse(self.plane.renew_claim(task.id, "owner-a", 30))
        self.plane.release_claim(task.id, "owner-b")

        # Approval stays persisted while task waits for owner answer.
        from assistant.control.models import Approval, ApprovalStatus, RiskLevel
        approval = Approval(
            task_id=task.id, action="send_email", question="Send mail?",
            reason="outbound", impact="external", capability="google.gmail.send",
            risk=RiskLevel.HIGH, status=ApprovalStatus.PENDING,
        )
        self.store.save_approval(approval)
        self.plane.store.transition_task(task.id, TaskStatus.WAITING_APPROVAL)
        pending = self.store.list_approvals(pending_only=True)
        self.assertTrue(any(a.id == approval.id and a.task_id == task.id for a in pending))
        resumable = self.plane.interrupted_tasks()
        self.assertTrue(any(t.id == task.id for t in resumable))


if __name__ == "__main__":
    unittest.main()
