"""Project Manager: one small coding workflow, proven in a disposable repo.

Section 5 of docs/stability-plan.md asks for exactly three phenomena in the
proof: cancellation, failed checks, and a blocked approval. Each is pinned
here against a disposable repository, plus the safety boundary (a proposal
cannot escape the repo) and the real policy's default for `repo.apply`.
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import coding_supervisor as pm


class FakePlane:
    """Stands in for the control plane: grant, block, or refuse."""

    def __init__(self, decision="granted"):
        self.decision = decision
        self.granted = False
        self.requests = []
        self.approvals = {}

    def has_capability(self, capability, task_id="", resource=""):
        return self.granted

    def request_capability(self, capability, agent_id="", task_id="",
                           resource="", seconds=0, reason=""):
        self.requests.append(capability)
        if self.decision == "waiting":
            approval = {"id": "appr-1", "status": "pending"}
            self.approvals["appr-1"] = approval
            return {"status": "waiting", "judgement": {}, "permission": None,
                    "approval": approval}
        if self.decision == "denied":
            return {"status": "denied", "judgement": {}, "permission": None,
                    "approval": None}
        self.granted = True
        return {"status": "granted", "judgement": {},
                "permission": {"id": "perm-1"}, "approval": None}

    def resolve_approval(self, approval_id, approved):
        entry = self.approvals[approval_id]
        entry["status"] = "approved" if approved else "declined"
        if approved:
            self.granted = True
        return entry


FIXED_CALC = "def add(a, b):\n    return a + b\n"


class DisposableRepoTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vave-pm-")
        self.addCleanup(self._tmp.cleanup)
        self.repo = pm.make_disposable_repo(Path(self._tmp.name) / "repo")

    def test_the_seeded_repo_really_fails_its_checks(self):
        ok, output = pm.run_checks(self.repo)
        self.assertFalse(ok)
        self.assertIn("FAIL", output)

    def test_a_fixed_repo_passes(self):
        (self.repo / "calc.py").write_text(FIXED_CALC, encoding="utf-8")
        ok, output = pm.run_checks(self.repo)
        self.assertTrue(ok, output)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vave-pm-")
        self.addCleanup(self._tmp.cleanup)
        self.repo = pm.make_disposable_repo(Path(self._tmp.name) / "repo")

    def _run(self, runner, plane, on_event=None):
        workflow = pm.Workflow(self.repo, "fix the failing addition",
                               runner=runner, plane=plane, on_event=on_event)
        return workflow.run(), workflow

    def test_a_failing_check_is_seen_then_fixed_and_applied(self):
        runner = pm.ScriptedRunner([{"ok": True, "file": "calc.py",
                                     "content": FIXED_CALC}])
        plane = FakePlane(decision="granted")
        result, _ = self._run(runner, plane)

        self.assertEqual("applied", result["status"])
        checks = [e for e in result["journal"] if e["step"] == "check"]
        self.assertFalse(checks[0]["ok"])           # the failed check was seen
        self.assertTrue(checks[1]["ok"])             # and the fix passes
        self.assertEqual(1, len(result["failed_checks"]))
        self.assertEqual("def add(a, b):\n    return a + b\n",
                         (self.repo / "calc.py").read_text(encoding="utf-8"))
        self.assertEqual(["repo.apply"], plane.requests)

    def test_a_bad_fix_fails_the_checks_and_is_never_applied(self):
        runner = pm.ScriptedRunner([{"ok": True, "file": "calc.py",
                                     "content": "def add(a, b):\n    return 0\n"}])
        plane = FakePlane(decision="granted")
        result, _ = self._run(runner, plane)

        self.assertEqual("checks_failed", result["status"])
        self.assertEqual([], plane.requests)        # apply was never asked
        self.assertNotEqual("def add(a, b):\n    return 0\n",
                            (self.repo / "calc.py").read_text(encoding="utf-8"))

    def test_cancellation_stops_the_workflow_before_apply(self):
        plane = FakePlane(decision="granted")
        holder = {}

        def cancel_at_fix(event):
            if event["step"] == "fix":
                holder["workflow"].cancel()

        runner = pm.ScriptedRunner([{"ok": True, "file": "calc.py",
                                     "content": FIXED_CALC}])
        workflow = pm.Workflow(self.repo, "fix the failing addition",
                               runner=runner, plane=plane,
                               on_event=cancel_at_fix)
        holder["workflow"] = workflow
        result = workflow.run()

        self.assertEqual("cancelled", result["status"])
        self.assertEqual([], plane.requests)
        self.assertNotIn("done", [e["step"] for e in result["journal"]])

    def test_apply_blocks_on_a_pending_approval(self):
        runner = pm.ScriptedRunner([
            {"ok": True, "file": "calc.py", "content": FIXED_CALC},
            {"ok": True, "file": "calc.py", "content": FIXED_CALC},
        ])
        plane = FakePlane(decision="waiting")
        result, _ = self._run(runner, plane)

        self.assertEqual("blocked", result["status"])
        self.assertEqual("appr-1", result["approval_id"])

        # The user answers the approval; the rerun applies.
        plane.resolve_approval("appr-1", True)
        result, _ = self._run(runner, plane)
        self.assertEqual("applied", result["status"])

    def test_a_denied_approval_stops_the_change(self):
        runner = pm.ScriptedRunner([{"ok": True, "file": "calc.py",
                                     "content": FIXED_CALC}])
        plane = FakePlane(decision="denied")
        result, _ = self._run(runner, plane)

        self.assertEqual("denied", result["status"])
        self.assertNotEqual(FIXED_CALC,
                            (self.repo / "calc.py").read_text(encoding="utf-8"))

    def test_a_missing_worker_is_reported_never_raised(self):
        class BrokenRunner:
            def propose(self, *args):
                return {"ok": False,
                        "error": "OpenClaw is not installed. Install it with: x"}

        result, _ = self._run(BrokenRunner(), FakePlane())
        self.assertEqual("worker_failed", result["status"])
        self.assertIn("not installed", result["error"])

    def test_a_proposal_cannot_escape_the_repository(self):
        runner = pm.ScriptedRunner([{"ok": True, "file": "../evil.py",
                                     "content": "print('escaped')\n"}])
        result, _ = self._run(runner, FakePlane())

        self.assertEqual("unsafe_proposal", result["status"])
        self.assertFalse((self.repo.parent / "evil.py").exists())

    def test_checks_that_pass_first_need_no_fix(self):
        (self.repo / "calc.py").write_text(FIXED_CALC, encoding="utf-8")
        result, _ = self._run(pm.ScriptedRunner([]), FakePlane())
        self.assertEqual("already_passing", result["status"])


class RealPolicyTests(unittest.TestCase):
    """The real control plane must hold repo.apply for an approval."""

    def test_repo_apply_waits_for_an_approval_by_default(self):
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore

        with tempfile.TemporaryDirectory(prefix="vave-pm-db-") as tmp:
            with ControlStore(db_path=Path(tmp) / "control.db") as store:
                plane = ControlPlane(store=store)
                decision = plane.request_capability(
                    "repo.apply", agent_id="project-manager",
                    resource="C:\\disposable\\repo", reason="proof")
                self.assertEqual("waiting", decision["status"])
                self.assertIsNotNone(decision["approval"])

                approved = plane.resolve_approval(
                    decision["approval"]["id"], True)
                self.assertEqual("approved", approved.status)
                self.assertTrue(plane.has_capability(
                    "repo.apply", resource="C:\\disposable\\repo"))

    def test_the_capability_is_described_for_the_approval_screen(self):
        from assistant.control.capabilities import describe, risk_for

        self.assertIn("repository", describe("repo.apply"))
        self.assertEqual("high", risk_for("repo.apply").value)


class OllamaRunnerTests(unittest.TestCase):
    def test_a_direct_model_reply_becomes_a_proposal(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"content":
                            "BEGIN_FILE\ndef add(a, b):\n    return a + b\nEND_FILE"}):
            runner = pm.OllamaRunner(model="qwen2.5:3b")
            result = runner.propose("fix it", "calc.py", "broken", "FAIL")
        self.assertTrue(result["ok"])
        self.assertEqual("calc.py", result["file"])
        self.assertIn("return a + b", result["content"])

    def test_an_empty_reply_is_a_failure(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"content": ""}):
            runner = pm.OllamaRunner(model="qwen2.5:3b")
            result = runner.propose("fix it", "calc.py", "broken", "FAIL")
        self.assertFalse(result["ok"])

    def test_a_model_error_is_reported_not_raised(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        side_effect=RuntimeError("Ollama down")):
            runner = pm.OllamaRunner(model="qwen2.5:3b")
            result = runner.propose("fix it", "calc.py", "broken", "FAIL")
        self.assertFalse(result["ok"])
        self.assertIn("Ollama down", result["error"])


class OllamaRunnerDefaultsTests(unittest.TestCase):
    def test_the_fast_model_is_used_for_structured_proposals(self):
        with mock.patch("assistant.config.get_setting",
                        side_effect=lambda k, d="":
                            "qwen2.5:3b" if k == "llm_model" else d), \
                mock.patch("assistant.ai_brain.query_local_llm_chat",
                           return_value={"content": "x"}) as call:
            pm.OllamaRunner().propose("g", "calc.py", "c", "e")
        self.assertIn("qwen2.5:3b", str(call.call_args))


if __name__ == "__main__":
    unittest.main()
