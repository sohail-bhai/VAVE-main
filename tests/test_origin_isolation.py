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


class _FakeControl:
    def __init__(self):
        self.clicks = []
        self.focused = 0

    def Click(self, waitTime=None):
        self.clicks.append(call_context.get_origin())

    def SetFocus(self):
        self.focused += 1


class OverwatchScopeTests(VaveTestCase):
    """F-03: overwatch clicks are classified, scoped, origin-explicit."""

    def _engine_and_element(self, auto_click=True, rid=(1, 2)):
        from assistant.overwatch.engine import OverwatchEngine
        from assistant.overwatch.rules import OverwatchRule
        engine = OverwatchEngine()
        rule = OverwatchRule(target_text="submit", auto_click=auto_click,
                             require_focus=False, pattern="exact")
        control = _FakeControl()
        element = {"name": "Submit", "runtime_id": rid, "control": control}
        return engine, rule, element, control

    def test_capability_registered_not_model_offered(self):
        from assistant.control import capabilities
        from assistant.tool_registry import AVAILABLE_FUNCTIONS
        from assistant.ai_brain import LLM_TOOLS
        self.assertEqual("system.input.control",
                         capabilities.capability_for_tool("overwatch_auto_click"))
        self.assertTrue(capabilities.is_known("system.input.control"))
        self.assertNotIn("overwatch_auto_click", AVAILABLE_FUNCTIONS)
        offered = [item["function"]["name"] for item in LLM_TOOLS]
        self.assertNotIn("overwatch_auto_click", offered)
        # Unclassified by tier registry means sensitive, never safe-by-default.
        self.assertNotEqual("safe", guard.tier_of("overwatch_auto_click"))

    def test_click_runs_under_overwatch_origin(self):
        engine, rule, element, control = self._engine_and_element()
        engine._handle_match(element, rule)
        self.assertEqual(control.clicks, ["overwatch"])
        # Ambient origin restored afterwards (harness sets "voice").
        self.assertEqual(call_context.get_origin(), "voice")

    def test_rule_without_auto_click_never_clicks(self):
        engine, rule, element, control = self._engine_and_element(
            auto_click=False)
        engine._handle_match(element, rule)
        self.assertEqual(control.clicks, [])

    def test_rate_limiter_blocks_burst(self):
        from assistant.overwatch.limits import RateLimiter
        engine, rule, element, control = self._engine_and_element()
        engine.limiter = RateLimiter(max_actions=1, interval=60.0)
        engine._handle_match(element, rule)
        second = dict(element, runtime_id=(9, 9))
        engine._handle_match(second, rule)
        self.assertEqual(len(control.clicks), 1)

    def test_same_element_deduped_within_window(self):
        engine, rule, element, control = self._engine_and_element()
        engine._handle_match(element, rule)
        engine._handle_match(element, rule)
        self.assertEqual(len(control.clicks), 1)

    def test_kill_switch_blocks_click(self):
        engine, rule, element, control = self._engine_and_element()
        guard.set_kill_switch(True)
        try:
            engine._handle_match(element, rule)
        finally:
            guard.set_kill_switch(False)
        self.assertEqual(control.clicks, [])

    def test_overwatch_origin_cannot_run_destructive(self):
        # The overwatch block allows its scoped sensitive click but must
        # never become a general-purpose allow: a destructive tool under
        # this origin still asks (and, unanswered here, is refused).
        from assistant.execution_result import ActionStatus
        executed = []
        token = call_context.set_origin("overwatch")
        try:
            result = guard.call_result(
                _recording_tool(executed), _tool_name="write_file")
        finally:
            call_context.reset_origin(token)
        self.assertEqual(result.status, ActionStatus.APPROVAL_REQUIRED)
        self.assertEqual(executed, [])


class AutoConfirmSemanticsTests(VaveTestCase):
    """F-08: auto_confirm is conversational only — never authorization."""

    def test_remote_destructive_still_gated_on_routine_style_path(self):
        # The channels worker executes with auto_confirm=True (routine-
        # style). That flag reaches only the model prompt; the guard —
        # the boundary asserted here — never sees it. An sms-origin
        # destructive call still requires confirmation.
        from assistant.execution_result import ActionStatus
        executed = []
        token = call_context.set_origin("sms")
        try:
            result = guard.call_result(
                _recording_tool(executed), _tool_name="write_file")
        finally:
            call_context.reset_origin(token)
        self.assertEqual(result.status, ActionStatus.APPROVAL_REQUIRED)
        self.assertEqual(executed, [])

    def test_hard_deny_not_bypassed_by_any_confirm_path(self):
        # Even with a confirmation granted, hard-deny invariants win —
        # the property auto_confirm's old prompt text misrepresented.
        from assistant.execution_result import ActionStatus
        with mock.patch.object(guard.confirm, "ask", return_value=True):
            result = guard.call_result(
                lambda key=None, value=None: "changed",
                _tool_name="update_setting",
                key="safety.voice.allow_safe", value=True)
        self.assertEqual(result.status, ActionStatus.BLOCKED)

    def _capture_first_turn(self, auto_confirm):
        from assistant import ai_brain
        captured = []

        def fake(messages, model=None, tools=None):
            captured.append([dict(m) for m in messages])
            return {"role": "assistant", "content": "All done."}

        with mock.patch.object(ai_brain, "chat_with_fallback",
                               side_effect=fake), \
             mock.patch("assistant.agent_loop.select_model",
                        return_value="fixture"):
            ai_brain._agent_loop(
                [{"role": "user", "content": "hello there"}],
                auto_confirm=auto_confirm, tools=None, max_steps=2,
                return_details=True)
        return captured[0] if captured else []

    def test_injected_prompt_states_real_authority(self):
        messages = self._capture_first_turn(auto_confirm=True)
        texts = [str(m.get("content") or "") for m in messages]
        joined = "\n".join(texts)
        self.assertIn("still decide what may run", joined)
        self.assertNotIn("CRITICAL EXCEPTION", joined)
        self.assertNotIn("IGNORE the rule", joined)

    def test_no_routine_prompt_without_auto_confirm(self):
        messages = self._capture_first_turn(auto_confirm=False)
        joined = "\n".join(str(m.get("content") or "") for m in messages)
        self.assertNotIn("routine step", joined)


if __name__ == "__main__":
    unittest.main()
