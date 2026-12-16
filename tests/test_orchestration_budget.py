"""Phase 2E WP2: the shared OrchestrationBudget contract (ADR-0003).

One root request, one budget: children inherit it by reference through
spawn_thread, counters are lock-guarded, and depth/cycle/child limits
refuse entry with a typed BudgetExceeded naming the resource.
"""
import json
import threading
import unittest
from unittest.mock import patch

from assistant import call_context
from assistant.call_context import (
    BudgetExceeded, OrchestrationBudget, orchestration_scope)


class BudgetContractTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNone(call_context.current_budget(),
                          "a previous test leaked an active budget")

    def test_no_budget_means_unlimited_legacy_behavior(self):
        self.assertTrue(call_context.consume("model_calls"))
        self.assertTrue(call_context.consume("tool_calls"))

    def test_scope_creates_root_budget_and_removes_it_after(self):
        with orchestration_scope("agent") as budget:
            self.assertIs(call_context.current_budget(), budget)
            self.assertEqual(call_context.orchestration_stack(), ("agent",))
        self.assertIsNone(call_context.current_budget())
        self.assertEqual(call_context.orchestration_stack(), ())

    def test_children_share_the_parent_budget_object(self):
        with orchestration_scope("agent") as budget:
            with orchestration_scope("swarm"):
                self.assertIs(call_context.current_budget(), budget)
                self.assertTrue(call_context.consume("model_calls"))
            self.assertEqual(budget.snapshot()["used"]["children"], 1)
            self.assertEqual(budget.snapshot()["used"]["model_calls"], 1)

    def test_depth_limit_refuses_entry(self):
        budget = OrchestrationBudget({"depth": 2})
        from assistant import call_context as cc
        token = cc._budget.set(budget)
        self.addCleanup(cc._budget.reset, token)
        with orchestration_scope("executor"):
            with orchestration_scope("agent"):
                with self.assertRaises(BudgetExceeded) as caught:
                    with orchestration_scope("sub_agent"):
                        pass
        self.assertEqual(caught.exception.resource, "depth")

    def test_same_orchestrator_kind_cycle_refused(self):
        budget = OrchestrationBudget({"depth": 9})
        from assistant import call_context as cc
        token = cc._budget.set(budget)
        self.addCleanup(cc._budget.reset, token)
        with orchestration_scope("swarm"):
            with self.assertRaises(BudgetExceeded) as caught:
                with orchestration_scope("swarm"):
                    pass
        self.assertEqual(caught.exception.resource, "cycle")

    def test_child_total_limit_refuses_second_child(self):
        budget = OrchestrationBudget({"children": 1})
        from assistant import call_context as cc
        token = cc._budget.set(budget)
        self.addCleanup(cc._budget.reset, token)
        with orchestration_scope("agent"):
            with orchestration_scope("sub_agent"):
                pass
            with self.assertRaises(BudgetExceeded) as caught:
                with orchestration_scope("sub_agent"):
                    pass
        self.assertEqual(caught.exception.resource, "children")

    def test_concurrency_limit_counts_parallel_children(self):
        budget = OrchestrationBudget({"concurrent": 1})
        from assistant import call_context as cc
        token = cc._budget.set(budget)
        self.addCleanup(cc._budget.reset, token)
        with orchestration_scope("agent"):
            with orchestration_scope("sub_agent"):
                with self.assertRaises(BudgetExceeded) as caught:
                    with orchestration_scope("sub_agent"):
                        pass
        self.assertEqual(caught.exception.resource, "concurrent")
        self.assertEqual(budget.snapshot()["active"], 0)

    def test_deadline_refuses_consumption_and_entry(self):
        budget = OrchestrationBudget({"model_calls": 5},
                                     deadline_seconds=0.05)
        self.assertTrue(budget.consume("model_calls"))
        import time
        time.sleep(0.07)
        self.assertFalse(budget.consume("model_calls"))
        with self.assertRaises(BudgetExceeded) as caught:
            budget.check_deadline()
        self.assertEqual(caught.exception.resource, "deadline")
        self.assertEqual(budget.remaining(), 0.0)

    def test_consume_is_atomic_under_threads(self):
        budget = OrchestrationBudget({"tool_calls": 50})
        results = []
        lock = threading.Lock()

        def spend():
            ok = budget.consume("tool_calls")
            with lock:
                results.append(ok)

        threads = [threading.Thread(target=spend) for _ in range(100)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(results), 50)
        self.assertEqual(budget.snapshot()["used"]["tool_calls"], 50)

    def test_spawned_child_inherits_budget_and_stack(self):
        seen = {}

        def child():
            seen["budget"] = call_context.current_budget()
            seen["stack"] = call_context.orchestration_stack()
            seen["spent"] = call_context.consume("model_calls")

        with orchestration_scope("agent") as budget:
            thread = call_context.spawn_thread(child)
            thread.join()
        self.assertIs(seen["budget"], budget)
        self.assertEqual(seen["stack"], ("agent",))
        self.assertTrue(seen["spent"])
        self.assertEqual(budget.snapshot()["used"]["model_calls"], 1)

    def test_child_entry_does_not_reset_parent_counters(self):
        with orchestration_scope("agent") as budget:
            self.assertTrue(call_context.consume("model_calls", 3))
            with orchestration_scope("sub_agent"):
                self.assertTrue(call_context.consume("model_calls", 2))
            # The counter kept accumulating in the one shared budget.
            self.assertEqual(budget.snapshot()["used"]["model_calls"], 5)
            self.assertTrue(call_context.consume("model_calls"))

    def test_subprocess_timeout_capped_by_deadline(self):
        budget = OrchestrationBudget({}, deadline_seconds=3600)
        self.assertEqual(budget.subprocess_timeout(60), 60)
        short = OrchestrationBudget({}, deadline_seconds=1)
        self.assertLessEqual(short.subprocess_timeout(60), 1)


class EntryWiringTests(unittest.TestCase):
    """WP3: orchestrator entries are budget-scoped and refuse honestly."""

    def setUp(self):
        self.assertIsNone(call_context.current_budget())

    def _budget(self, limits):
        budget = OrchestrationBudget(limits)
        token = call_context._budget.set(budget)
        self.addCleanup(call_context._budget.reset, token)
        return budget

    def test_agent_cannot_nest_inside_agent(self):
        from assistant.agent_loop import _agent_loop
        with orchestration_scope("agent"):
            out = _agent_loop([{"role": "user", "content": "hi"}])
        self.assertTrue(out.startswith("Stopped:"), out)
        self.assertIn("cycle", out)

    def test_coding_workflow_cannot_nest_inside_itself(self):
        from assistant.coding_workflow import run_workflow
        with orchestration_scope("coding_workflow"):
            result = run_workflow("build a thing", project_path=".")
        self.assertFalse(result["ok"])
        self.assertIn("orchestration budget", result["report"])

    def test_project_manager_cannot_nest_inside_itself(self):
        from assistant.project_manager.manager import manage_coding_project
        with orchestration_scope("project_manager"):
            out = json.loads(manage_coding_project("build a thing"))
        self.assertFalse(out["ok"])
        self.assertIn("Orchestration budget", out["error"])

    def test_sub_agents_share_child_budget_and_exhaust_honestly(self):
        from assistant import swarm
        self._budget({"children": 1})
        done = {"content": "done"}
        with patch("assistant.ai_brain.query_local_llm_chat",
                   return_value=done):
            with orchestration_scope("agent"):
                self.assertEqual(swarm.run_sub_agent("r", "t"), "done")
                refused = swarm.run_sub_agent("r", "t")
        self.assertTrue(refused.startswith("Error: orchestration budget"),
                        refused)

    def test_default_sub_agent_toolset_excludes_orchestrators(self):
        from assistant import swarm
        allowed = swarm._allowed_tool_names(None)
        self.assertFalse(allowed & swarm.ORCHESTRATOR_TOOL_NAMES)
        self.assertIn("read_file", allowed)

    def test_legitimate_agent_to_sub_agent_nesting_succeeds(self):
        from assistant import swarm
        with patch("assistant.ai_brain.query_local_llm_chat",
                   return_value={"content": "ok"}):
            with orchestration_scope("agent"):
                self.assertEqual(swarm.run_sub_agent("r", "t"), "ok")


class DeadlinePropagationTests(unittest.TestCase):
    """WP4: an expired root deadline stops sub-agents and caps subprocesses."""

    def setUp(self):
        self.assertIsNone(call_context.current_budget())

    def _budget(self, budget):
        token = call_context._budget.set(budget)
        self.addCleanup(call_context._budget.reset, token)
        return budget

    def test_sub_agent_stops_at_deadline_before_calling_model(self):
        from assistant import swarm
        budget = self._budget(OrchestrationBudget({}, deadline_seconds=3600))
        with patch("assistant.ai_brain.query_local_llm_chat") as query:
            with orchestration_scope("agent"):
                budget._deadline = 0
                out = swarm.run_sub_agent("r", "t")
        self.assertTrue(out.startswith("Error: orchestration budget"), out)
        query.assert_not_called()

    def test_test_command_subprocess_budget_blocks_without_running(self):
        import sys
        from assistant.coding_workflow import run_test_command
        budget = self._budget(OrchestrationBudget({"subprocesses": 1}))
        self.assertTrue(budget.consume("subprocesses"))  # spend the one slot
        with patch("assistant.coding_workflow.subprocess.run") as run:
            result = run_test_command(f"{sys.executable} -m unittest", ".")
        run.assert_not_called()
        self.assertIn("subprocess budget", result["blocked"])

    def test_test_command_timeout_capped_by_deadline(self):
        import subprocess as sp
        import sys
        from assistant.coding_workflow import run_test_command
        self._budget(OrchestrationBudget({}, deadline_seconds=7))
        seen = {}

        def fake_run(*args, **kwargs):
            seen.update(kwargs)
            raise sp.TimeoutExpired("slow", kwargs.get("timeout"))

        with patch("assistant.coding_workflow.subprocess.run",
                   side_effect=fake_run):
            result = run_test_command(f"{sys.executable} -m unittest", ".",
                                      timeout=300)
        self.assertLessEqual(seen["timeout"], 7)
        self.assertGreaterEqual(seen["timeout"], 1)
        self.assertTrue(result["timed_out"])


class ScenarioTests(unittest.TestCase):
    """Phase 2E WP7: §11 scenario pins not covered by WP2–WP4 suites."""

    def setUp(self):
        self.assertIsNone(call_context.current_budget())

    def _budget(self, budget):
        token = call_context._budget.set(budget)
        self.addCleanup(call_context._budget.reset, token)
        return budget

    def test_indirect_recursion_agent_workflow_agent_refused(self):
        from assistant.agent_loop import _agent_loop
        with orchestration_scope("agent"):
            with orchestration_scope("coding_workflow"):
                out = _agent_loop([{"role": "user", "content": "hi"}])
        self.assertTrue(out.startswith("Stopped:"), out)
        self.assertIn("cycle", out)

    def test_full_legitimate_chain_enters_at_default_depth(self):
        # self_evolution -> project_manager -> coding_workflow -> sub_agent
        # is the deepest legitimate chain; default depth 4 admits it.
        budget = self._budget(OrchestrationBudget(
            {"depth": 4, "children": 64, "concurrent": 8}))
        with orchestration_scope("self_evolution"):
            with orchestration_scope("project_manager"):
                with orchestration_scope("coding_workflow"):
                    with orchestration_scope("sub_agent"):
                        self.assertEqual(
                            call_context.orchestration_stack(),
                            ("self_evolution", "project_manager",
                             "coding_workflow", "sub_agent"))
        self.assertEqual(budget.snapshot()["used"]["children"], 3)

    def test_tool_call_budget_blocks_at_the_guard(self):
        from assistant import guard
        from assistant.execution_result import ActionStatus
        budget = self._budget(OrchestrationBudget({"tool_calls": 1}))
        self.assertTrue(budget.consume("tool_calls"))
        executed = []
        result = guard.call_result(
            lambda: executed.append(1), _tool_name="tell_time")
        self.assertEqual(result.status, ActionStatus.BLOCKED)
        self.assertEqual(executed, [])

    def test_side_effect_budget_blocks_after_policy_approval(self):
        from assistant import guard
        from assistant.execution_result import ActionStatus
        budget = self._budget(OrchestrationBudget({"side_effects": 1}))
        self.assertTrue(budget.consume("side_effects"))
        executed = []
        with patch.object(guard, "_evaluate_policy", return_value=True):
            result = guard.call_result(
                lambda: executed.append(1), _tool_name="open_app")
        self.assertEqual(result.status, ActionStatus.BLOCKED)
        self.assertEqual(executed, [])

    def test_model_budget_exhausted_returns_none_without_transport(self):
        from assistant import ai_brain
        budget = self._budget(OrchestrationBudget({"model_calls": 1}))
        self.assertTrue(budget.consume("model_calls"))
        with patch("assistant.ai_brain.urllib.request.urlopen") as post:
            out = ai_brain.query_local_llm_chat(
                [{"role": "user", "content": "hi"}])
        self.assertIsNone(out)
        post.assert_not_called()

    def test_cancelled_sub_agent_stops_honestly(self):
        from assistant import swarm

        class Token:
            def check(self):
                raise call_context.Cancelled("user stopped it")

        with patch("assistant.ai_brain.query_local_llm_chat") as query:
            with call_context.cancellation_scope(Token()):
                out = swarm.run_sub_agent("r", "t")
        self.assertTrue(out.startswith("Error: cancelled"), out)
        query.assert_not_called()

    def test_agent_loop_deadline_stops_before_model_call(self):
        from assistant.agent_loop import _agent_loop
        budget = self._budget(OrchestrationBudget({}, deadline_seconds=3600))
        with orchestration_scope("router"):
            budget._deadline = 0
            with patch("assistant.agent_loop._brain") as brain:
                out = _agent_loop([{"role": "user", "content": "hi"}])
        self.assertIn("deadline", out)
        brain.assert_not_called()

    def test_dag_wave_concurrency_is_bounded(self):
        import time as _time
        from assistant import swarm
        state = {"active": 0, "peak": 0}
        lock = threading.Lock()

        def fake_run(role, task, **kwargs):
            with lock:
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            _time.sleep(0.05)
            with lock:
                state["active"] -= 1
            return "ok"

        nodes = [{"id": f"n{i}", "role": "r", "task": "t"}
                 for i in range(6)]
        with patch.object(swarm, "run_sub_agent", side_effect=fake_run):
            result = swarm.run_swarm_dag(nodes)
        self.assertTrue(result["ok"], result)
        self.assertLessEqual(state["peak"], swarm._swarm_max_parallel())
        self.assertGreaterEqual(state["peak"], 2)  # waves really overlap


class SwarmCapTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNone(call_context.current_budget())

    def test_spawn_truncates_to_cap_and_says_so(self):
        from assistant import swarm
        from assistant.config import get_setting
        cap = swarm._swarm_max_parallel()
        tasks = [{"role": "r", "task": f"t{i}"} for i in range(cap + 2)]
        with patch.object(swarm, "run_sub_agent", return_value="ok"):
            report = swarm.spawn_parallel_agents(tasks)
        self.assertIn(f"[Truncated: 2 agent(s) not run", report)
        self.assertIn("Agent_0", report)
        self.assertNotIn(f"Agent_{cap + 1}", report)


if __name__ == "__main__":
    unittest.main()
