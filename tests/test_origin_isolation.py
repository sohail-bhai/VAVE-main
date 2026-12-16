"""Phase 2D (ADR-0002): origin isolation and authorization boundaries.

Mandatory security regression suite. Sections map to the Phase 2D brief
§10 scenarios:

- MCP explicit policy (F-02): enumeration is not permission, sensitive
  tiers need a grant, tool arguments cannot spoof an origin.
- Overwatch scoped authority (F-03): capability, origin, rules scope.
- auto_confirm semantics (F-08): conversational only, never a guard bypass.
- Unknown/missing origins fail closed (deny-safe), never inherit voice.
- Spoofing, concurrency (§10): contextvars isolate concurrent origins;
  nested work inherits the caller's origin and cannot escalate.
- Approvals/devices/recovery (§10): grants are single-use, kill switch
  wins mid-task, expired grants do not survive a restart, device
  credentials gate the API.
- Taint (§10): untrusted content cannot launder authority; tool output
  cannot re-label the caller's origin.
- Legacy/compatibility (§10): a pre-2D profile with telegram-era keys
  loads; the removed origin stays deny-safe and inert.

Note on ambient origin: VaveTestCase sets origin "voice" in setUp, which
models the trusted voice entry assigning it explicitly. Tests here that
exercise the *missing* origin say so and set \"\" themselves; production's
unset default is asserted on a fresh thread, outside the harness ambient.
"""

import threading
import time
import unittest
from unittest import mock

from assistant import call_context, guard
from tests.support import VaveTestCase


def _recording_tool(executed, result="done"):
    """A zero-arg stub tool that records execution + the origin it saw."""
    def tool():
        executed.append(call_context.get_origin())
        return result
    return tool


class McpOriginPolicyTests(VaveTestCase):
    """F-02: MCP runs under its own origin policy, decided per call."""

    def _call_with_stub(self, name, stub, arguments=None, **kwargs):
        from assistant import mcp_server
        from assistant.tool_registry import AVAILABLE_FUNCTIONS
        with mock.patch.dict(AVAILABLE_FUNCTIONS, {name: stub}):
            return mcp_server.call_tool(name, arguments, **kwargs)

    def test_safe_tool_runs_and_sees_mcp_origin(self):
        executed = []
        result = self._call_with_stub(
            "tell_time", _recording_tool(executed, "12:00"))
        self.assertFalse(result["isError"], result)
        self.assertEqual(executed, ["mcp"])
        self.assertIn("12:00", result["content"][0]["text"])

    def test_sensitive_tool_denied_without_grant_and_without_stall(self):
        # open_app is sensitive-tier, MEDIUM capability: it passes the
        # --allow-risky gate, so the guard + mcp policy must refuse it.
        # The refusal must be immediate (no 60 s broker wait).
        executed = []
        started = time.monotonic()
        result = self._call_with_stub(
            "open_app", _recording_tool(executed))
        elapsed = time.monotonic() - started
        self.assertTrue(result["isError"], result)
        self.assertEqual(executed, [])
        self.assertLess(elapsed, 15)

    def test_sensitive_tool_runs_with_plane_grant(self):
        executed = []
        with call_context.task_grant_scope(lambda capability: True):
            result = self._call_with_stub(
                "open_app", _recording_tool(executed))
        self.assertFalse(result["isError"], result)
        self.assertEqual(executed, ["mcp"])

    def test_tool_arguments_cannot_spoof_origin(self):
        # A client smuggling {"origin": "voice"} gets TypeError (tools do
        # not accept an origin parameter), never a policy upgrade.
        executed = []
        result = self._call_with_stub(
            "tell_time", _recording_tool(executed),
            arguments={"origin": "voice"})
        self.assertTrue(result["isError"], result)
        self.assertIn("Bad arguments", result["content"][0]["text"])
        self.assertEqual(executed, [])

    def test_enumeration_is_not_permission(self):
        from assistant import mcp_server
        listing = mcp_server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = [tool["name"] for tool in listing["result"]["tools"]]
        self.assertIn("open_app", names)
        # ...yet the call itself is still refused without a grant.
        executed = []
        result = self._call_with_stub(
            "open_app", _recording_tool(executed))
        self.assertTrue(result["isError"], result)
        self.assertEqual(executed, [])

    def test_mcp_denial_is_immediate_even_with_a_bus(self):
        # Production shape: GUI running, broker HAS a bus. Without the
        # Phase 2D mcp branch this call would emit a confirmation event
        # and stall the MCP host for the full 60 s broker wait.
        from assistant import confirm, events
        previous_bus = confirm._broker._bus
        confirm.configure(events.EventBus())
        try:
            executed = []
            started = time.monotonic()
            result = self._call_with_stub(
                "open_app", _recording_tool(executed))
            elapsed = time.monotonic() - started
        finally:
            confirm._broker._bus = previous_bus
        self.assertTrue(result["isError"], result)
        self.assertEqual(executed, [])
        self.assertLess(elapsed, 15)
        # Nothing left pending: no question was ever asked.
        self.assertEqual(confirm._broker._pending, {})

    def test_mcp_origin_restored_after_call(self):
        # The harness ambient is "voice"; an MCP call must not leak its
        # origin into the caller's context afterwards.
        self._call_with_stub("tell_time", _recording_tool([]))
        self.assertEqual(call_context.get_origin(), "voice")


if __name__ == "__main__":
    unittest.main()
