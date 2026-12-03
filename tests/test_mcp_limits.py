"""The MCP server's second half of safety: which tools, and how many calls.

`--allow-risky` answers "how dangerous is a call". It says nothing about a
client that should only read, or about a model that loops. A research client
asking for `write_file` and a session making ten thousand calls are both
allowed by a flag that only looks at risk tiers.
"""

import json
import unittest

from assistant import mcp_server


class AllowlistTests(unittest.TestCase):
    def test_no_list_means_every_tool(self):
        limits = mcp_server.SessionLimits()

        self.assertTrue(limits.permits("write_file"))
        self.assertEqual("", limits.take("write_file"))

    def test_a_list_limits_which_tools_are_reachable(self):
        limits = mcp_server.SessionLimits(allow_tools=["browser_*", "read_notes"])

        self.assertTrue(limits.permits("browser_read"))
        self.assertTrue(limits.permits("read_notes"))
        self.assertFalse(limits.permits("write_file"))

    def test_a_refused_tool_never_runs(self):
        limits = mcp_server.SessionLimits(allow_tools=["read_notes"])

        answer = mcp_server.call_tool("write_file", {"path": "x"}, limits=limits)

        self.assertTrue(answer["isError"])
        self.assertIn("allowlist", answer["content"][0]["text"])

    def test_the_pattern_matches_the_whole_name(self):
        limits = mcp_server.SessionLimits(allow_tools=["read"])

        self.assertFalse(limits.permits("read_file"))
        self.assertTrue(limits.permits("read"))


class BudgetTests(unittest.TestCase):
    def test_a_budget_stops_the_session(self):
        limits = mcp_server.SessionLimits(max_calls=2)

        self.assertEqual("", limits.take("read_notes"))
        self.assertEqual("", limits.take("read_notes"))
        refusal = limits.take("read_notes")

        self.assertIn("budget", refusal)
        self.assertEqual(2, limits.calls)

    def test_zero_means_no_budget_for_a_deliberate_setup(self):
        limits = mcp_server.SessionLimits(max_calls=0)

        for _ in range(50):
            self.assertEqual("", limits.take("read_notes"))

    def test_a_spent_budget_is_an_error_not_a_crash(self):
        limits = mcp_server.SessionLimits(max_calls=1)
        limits.take("read_notes")

        answer = mcp_server.call_tool("read_notes", {}, limits=limits)

        self.assertTrue(answer["isError"])
        self.assertIn("budget", answer["content"][0]["text"])

    def test_a_refused_tool_does_not_spend_the_budget(self):
        limits = mcp_server.SessionLimits(allow_tools=["read_notes"], max_calls=1)

        limits.take("write_file")

        self.assertEqual(0, limits.calls)


class ArgumentTests(unittest.TestCase):
    def test_the_flags_are_parsed(self):
        limits = mcp_server.limits_from_arguments(
            ["--allow-tools", "browser_*, read_notes", "--max-calls", "5"])

        self.assertEqual(["browser_*", "read_notes"], limits.allow_tools)
        self.assertEqual(5, limits.max_calls)

    def test_the_default_budget_is_bounded(self):
        limits = mcp_server.limits_from_arguments([])

        self.assertEqual(mcp_server.DEFAULT_MAX_CALLS, limits.max_calls)
        self.assertTrue(limits.permits("anything"))

    def test_a_missing_value_falls_back_instead_of_crashing(self):
        limits = mcp_server.limits_from_arguments(["--allow-tools"])

        self.assertEqual([], limits.allow_tools)
        self.assertEqual(mcp_server.DEFAULT_MAX_CALLS, limits.max_calls)

    def test_tools_list_is_not_a_tool_call(self):
        # Listing has to work on a fresh session even with a spent budget.
        limits = mcp_server.SessionLimits(max_calls=0)
        response = mcp_server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, limits=limits)

        self.assertIn("tools", response["result"])
        self.assertEqual(0, limits.calls)


if __name__ == "__main__":
    unittest.main()
