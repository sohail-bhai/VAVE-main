"""Phase 2E WP2: the shared OrchestrationBudget contract (ADR-0003).

One root request, one budget: children inherit it by reference through
spawn_thread, counters are lock-guarded, and depth/cycle/child limits
refuse entry with a typed BudgetExceeded naming the resource.
"""
import threading
import unittest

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


if __name__ == "__main__":
    unittest.main()
