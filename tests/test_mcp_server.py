"""The MCP server must expose VAVE's tools without becoming a back door.

An external model driving this machine is the most dangerous caller we have:
no dashboard, no spoken confirmation. These pin the protocol answers, the
capability refusal, and that every call still goes through guard.call.
"""

import io
import json
import unittest
from unittest import mock

from assistant import mcp_server


class ProtocolTests(unittest.TestCase):
    def test_initialize_names_the_protocol_and_the_server(self):
        response = mcp_server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})

        self.assertEqual("2.0", response["jsonrpc"])
        self.assertEqual(1, response["id"])
        self.assertEqual(mcp_server.PROTOCOL_VERSION,
                         response["result"]["protocolVersion"])
        self.assertEqual("vave", response["result"]["serverInfo"]["name"])

    def test_a_notification_gets_no_response(self):
        self.assertIsNone(mcp_server.handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_an_unknown_method_is_a_jsonrpc_error(self):
        response = mcp_server.handle(
            {"jsonrpc": "2.0", "id": 9, "method": "resources/read"})

        self.assertEqual(-32601, response["error"]["code"])

    def test_ping_answers(self):
        self.assertEqual({}, mcp_server.handle(
            {"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"])


class ToolListTests(unittest.TestCase):
    def test_the_real_tools_are_advertised_with_their_schema(self):
        tools = mcp_server.tool_list()
        names = {tool["name"] for tool in tools}

        self.assertIn("tell_time", names)
        self.assertGreater(len(tools), 20)
        for tool in tools:
            self.assertTrue(tool["description"] is not None)
            self.assertEqual("object", tool["inputSchema"].get("type"))


class CallToolTests(unittest.TestCase):
    def test_a_safe_tool_runs_through_the_guard(self):
        # The guard path is real; speech output is not part of what is under
        # test, and leaving it on starts the audio worker for real.
        from assistant import speech
        was_enabled = speech.is_speech_enabled()
        speech.set_speech_enabled(False)
        self.addCleanup(speech.set_speech_enabled, was_enabled)

        result = mcp_server.call_tool("tell_time", {})

        self.assertFalse(result["isError"])
        self.assertEqual("text", result["content"][0]["type"])

    def test_an_unknown_tool_is_an_error_not_a_crash(self):
        result = mcp_server.call_tool("no_such_tool", {})

        self.assertTrue(result["isError"])
        self.assertIn("Unknown tool", result["content"][0]["text"])

    def test_a_high_risk_tool_is_refused_without_the_operator_flag(self):
        # run_terminal_command is CRITICAL (system.shell.run) by mapping, so the
        # refusal is proved against the real catalog, not a patched one.
        with mock.patch("assistant.guard.call") as guard_call:
            result = mcp_server.call_tool("run_terminal_command",
                                          {"command": "echo hi"})

        self.assertTrue(result["isError"])
        self.assertIn("Refused", result["content"][0]["text"])
        guard_call.assert_not_called()

    def test_the_operator_flag_allows_it(self):
        with mock.patch("assistant.guard.call",
                        return_value="ran") as guard_call:
            result = mcp_server.call_tool("run_terminal_command",
                                          {"command": "echo hi"},
                                          allow_risky=True)

        self.assertFalse(result["isError"])
        guard_call.assert_called_once()

    def test_a_tool_that_raises_becomes_an_error_result(self):
        with mock.patch("assistant.guard.call", side_effect=RuntimeError("boom")):
            result = mcp_server.call_tool("tell_time", {})

        self.assertTrue(result["isError"])
        self.assertIn("boom", result["content"][0]["text"])

    def test_a_refusal_from_the_policy_engine_is_reported_as_a_refusal(self):
        with mock.patch("assistant.guard.call",
                        side_effect=PermissionError("not allowed")):
            result = mcp_server.call_tool("tell_time", {})

        self.assertTrue(result["isError"])
        self.assertIn("not allowed", result["content"][0]["text"])


class ServeTests(unittest.TestCase):
    def test_newline_delimited_requests_are_answered_in_order(self):
        requests = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        ]) + "\n"
        out = io.StringIO()

        mcp_server.serve(io.StringIO(requests), out)

        answers = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([1, 2], [answer["id"] for answer in answers])
        self.assertIn("tools", answers[1]["result"])

    def test_a_malformed_line_does_not_stop_the_server(self):
        requests = "{not json\n" + json.dumps(
            {"jsonrpc": "2.0", "id": 3, "method": "ping"}) + "\n"
        out = io.StringIO()

        mcp_server.serve(io.StringIO(requests), out)

        answers = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(-32700, answers[0]["error"]["code"])
        self.assertEqual(3, answers[1]["id"])


if __name__ == "__main__":
    unittest.main()
