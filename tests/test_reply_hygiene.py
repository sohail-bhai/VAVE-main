"""A reply is words or a clear error - never the raw syntax of a tool call.

The bug this pins: qwen2.5:3b sometimes writes its tool call as plain text
in `content`. Two shapes slipped past the old fallback parser - arguments
that nest two deep, and calls naming tools we do not have - and VAVE spoke
the raw JSON aloud as the answer. Reproduced at the model seam tests use
(ai_brain.query_local_llm_chat); the exact request VAVE sends is
`{"model": ..., "messages": ..., "tools": LLM_TOOLS}` to Ollama's
/api/chat. The contract lives in agent_tools.reply_text.
"""
import unittest
from unittest import mock


class ExtractionTests(unittest.TestCase):
    """A tool call written as text still becomes a real call."""

    def test_arguments_that_nest_are_read_whole(self):
        # The old brace regex matched one level of nesting, so this matched
        # a truncated fragment, failed to parse, and the JSON was spoken.
        from assistant import agent_tools

        text = ('{"name": "open_app", "arguments": {"app_name": "notepad"}, '
                '"reasoning": {"confidence": {"score": 0.9}}}')
        calls = agent_tools._extract_tool_calls_from_text(text)
        self.assertEqual([{"type": "function",
                           "function": {"name": "open_app",
                                        "arguments": {"app_name": "notepad"}}}],
                         calls)

    def test_the_openai_wrapper_written_as_text_is_read(self):
        from assistant import agent_tools

        text = ('{"tool_calls": [{"type": "function", "function": '
                '{"name": "type_text", "arguments": "{\\"text\\": \\"milk\\"}"}}]}')
        calls = agent_tools._extract_tool_calls_from_text(text)
        self.assertEqual(1, len(calls))
        self.assertEqual("type_text", calls[0]["function"]["name"])
        self.assertEqual({"text": "milk"}, calls[0]["function"]["arguments"])

    def test_braces_inside_a_json_string_do_not_break_the_read(self):
        from assistant import agent_tools

        text = ('{"name": "type_text", '
                '"arguments": "{\\"text\\": \\"a {nested} note\\"}"}')
        calls = agent_tools._extract_tool_calls_from_text(text)
        self.assertEqual(1, len(calls))
        self.assertEqual({"text": "a {nested} note"},
                         calls[0]["function"]["arguments"])

    def test_an_invented_tool_is_seen_but_not_run(self):
        # Running a name we do not have would be guessing. The call is left
        # for the reply path, which turns it into a clear error.
        from assistant import agent_tools

        text = '{"name": "open_application", "arguments": {"app_name": "x"}}'
        self.assertEqual([], agent_tools._extract_tool_calls_from_text(text))
        self.assertEqual(["open_application"], agent_tools._tool_syntax_names(text))


class ReplyTextTests(unittest.TestCase):
    """The user-facing contract: useful answer or clear error."""

    def test_prose_with_a_call_in_it_comes_back_as_prose(self):
        from assistant import agent_tools

        reply = agent_tools.reply_text(
            'Let me do that for you.\n'
            '{"name": "open_app", "arguments": {"app_name": "notepad"}}')
        self.assertEqual("Let me do that for you.", reply)

    def test_a_reply_that_is_only_tool_syntax_is_a_clear_error(self):
        from assistant import agent_tools

        reply = agent_tools.reply_text(
            '{"name": "open_application", "arguments": {"app_name": "notepad"}}')
        self.assertIn("open_application", reply)
        self.assertIn("nothing happened", reply)
        self.assertNotIn("{", reply)

    def test_a_truncated_call_is_not_read_out_either(self):
        from assistant import agent_tools

        reply = agent_tools.reply_text(
            '{"name": "open_app", "arguments": {"app_name": "not')
        self.assertNotIn("{", reply)
        self.assertIn("nothing happened", reply)

    def test_words_that_are_not_a_call_are_left_alone(self):
        from assistant import agent_tools

        said = "The setting lives in {\"place\": \"settings\"}, I think."
        self.assertEqual(said, agent_tools.reply_text(said))

    def test_an_empty_reply_stays_empty_for_the_loops_own_fallback(self):
        from assistant import agent_tools

        self.assertEqual("", agent_tools.reply_text(""))
        self.assertEqual("", agent_tools.reply_text(None))


class LoopTests(unittest.TestCase):
    """End to end at the model seam, with the tool calls captured, not run."""

    def setUp(self):
        from assistant import ai_brain

        self.ai_brain = ai_brain
        self.executed = []

        def rec(name):
            def run_tool(**kwargs):
                self.executed.append((name, kwargs))
                return f"{name} ok"
            return run_tool

        self.fakes = {"open_app": rec("open_app"),
                      "type_text": rec("type_text")}

    def _run(self, request, replies):
        queue = list(replies)

        def model(messages, **kwargs):
            return {"role": "assistant",
                    "content": queue.pop(0) if len(queue) > 1 else queue[0]}

        conversation = [{"role": "system", "content": "system"},
                        {"role": "user", "content": request}]
        with mock.patch.object(self.ai_brain, "query_local_llm_chat", model), \
             mock.patch.dict(self.ai_brain.AVAILABLE_FUNCTIONS,
                             self.fakes, clear=False):
            return self.ai_brain._agent_loop(conversation, max_steps=8,
                                             tools=[])

    def test_a_tool_call_written_in_text_runs_instead_of_being_spoken(self):
        reply = self._run("open notepad", [
            '{"name": "open_app", "arguments": {"app_name": "notepad"}, '
            '"reasoning": {"confidence": {"score": 0.9}}}',
            "Notepad is open.",
        ])
        self.assertEqual("Notepad is open.", reply)
        self.assertEqual([("open_app", {"app_name": "notepad"})],
                         [(name, kwargs) for name, kwargs in self.executed])

    def test_a_call_that_cannot_run_ends_in_a_clear_error_not_json(self):
        # One nudge asks for a usable form; when the same unrunnable syntax
        # comes back, the user is told plainly that nothing happened.
        reply = self._run("open notepad", [
            '{"name": "open_application", "arguments": {"app_name": "notepad"}}',
        ])
        self.assertIn("open_application", reply)
        self.assertIn("nothing happened", reply)
        self.assertNotIn("{", reply)
        self.assertEqual([], self.executed)

    def test_a_plain_answer_is_said_as_it_is(self):
        # Words pass through untouched - the machinery never touches prose.
        reply = self._run("what time is it", ["It is just past noon."])
        self.assertEqual("It is just past noon.", reply)